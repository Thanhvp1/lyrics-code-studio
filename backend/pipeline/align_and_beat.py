from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Any, Callable

import librosa
import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfiltfilt

from ..runtime_env import ensure_runtime_env
from .models import BeatAnalysis, LyricSegment, WordTiming

logger = logging.getLogger(__name__)


def _group_vocal_blocks(segments: list[LyricSegment], max_gap_ms: int = 1600, max_block_ms: int = 24000) -> list[list[LyricSegment]]:
    if not segments:
        return []
    blocks: list[list[LyricSegment]] = [[segments[0]]]
    for seg in segments[1:]:
        cur = blocks[-1]
        gap = seg.start_ms - cur[-1].end_ms
        block_dur = seg.end_ms - cur[0].start_ms
        if gap <= max_gap_ms and block_dur <= max_block_ms:
            cur.append(seg)
        else:
            blocks.append([seg])
    return blocks


def _proportional_fallback(text: str, start_ms: int, end_ms: int) -> list[WordTiming]:
    toks = [t for t in text.split() if t]
    if not toks:
        return []
    dur = max(len(toks) * 60, end_ms - start_ms)
    weights = [max(2, len(t)) for t in toks]
    wsum = sum(weights)
    out: list[WordTiming] = []
    cur = start_ms
    for i, (tok, w) in enumerate(zip(toks, weights)):
        step = int(round(dur * w / wsum))
        nxt = start_ms + dur if i == len(toks) - 1 else min(start_ms + dur - 25, cur + max(40, step))
        out.append(WordTiming(word=tok, start_ms=cur, end_ms=max(cur + 35, nxt), confidence=0.6))
        cur = nxt
    return out


def _map_aligned_words_to_segments(block: list[LyricSegment], flat_words: list[WordTiming]) -> list[LyricSegment]:
    """Slice a flat aligned word sequence back into the exact line structure of `block`."""
    out: list[LyricSegment] = []
    cursor = 0
    total = len(flat_words)
    for seg in block:
        seg_tokens = seg.text.split()
        n = len(seg_tokens)
        if cursor + n <= total and n > 0:
            chosen = flat_words[cursor : cursor + n]
            cursor += n
            words = [
                WordTiming(word=tok, start_ms=cw.start_ms, end_ms=cw.end_ms, confidence=cw.confidence)
                for tok, cw in zip(seg_tokens, chosen)
            ]
        elif len(seg.words) == n and n > 0:
            words = seg.words
        else:
            words = _proportional_fallback(seg.text, seg.start_ms, seg.end_ms)

        out.append(
            LyricSegment(
                index=seg.index,
                start_ms=words[0].start_ms if words else seg.start_ms,
                end_ms=words[-1].end_ms if words else seg.end_ms,
                text=seg.text,
                raw_asr_text=seg.raw_asr_text,
                words=words,
                source=seg.source,
                match_score=seg.match_score,
                matched_track=seg.matched_track,
                is_english=seg.is_english,
            )
        )
    return out


def snap_to_vocal_onsets(
    segments: list[LyricSegment],
    vocals_wav: Path,
    duration_ms: int,
) -> list[LyricSegment]:
    """Snap phrase-initial words to actual vocal attack energy and enforce strict monotonicity."""
    if not segments:
        return []

    audio, sr = sf.read(str(vocals_wav), dtype="float32", always_2d=True)
    mono = audio.mean(axis=1)
    hop_ms = 10
    hop = max(1, int(sr * hop_ms / 1000))
    n_frames = max(1, len(mono) // hop)
    frames = mono[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    onset_env = librosa.onset.onset_strength(y=mono, sr=sr, hop_length=hop)
    # Match length
    min_len = min(len(rms), len(onset_env))
    rms = rms[:min_len]
    onset_env = onset_env[:min_len]
    peak_rms = float(np.percentile(rms, 98)) if min_len > 0 else 0.1
    quiet_thresh = max(1e-4, peak_rms * 0.08)

    prev_end = 0
    snapped_segments: list[LyricSegment] = []

    for seg in segments:
        words = seg.words if seg.words else _proportional_fallback(seg.text, seg.start_ms, seg.end_ms)
        if not words:
            continue

        new_words: list[WordTiming] = []
        for wi, w in enumerate(words):
            ws = max(prev_end, min(duration_ms - 40, int(w.start_ms)))
            we = max(ws + 35, min(duration_ms, int(w.end_ms)))

            # Snap phrase-initial word start within [-40ms, +120ms] to real vocal attack
            if wi == 0 and min_len > 10:
                f_center = ws // hop_ms
                f0 = max(prev_end // hop_ms, f_center - 4)
                f1 = min(min_len - 1, f_center + 12)
                if f1 > f0:
                    local_rms = rms[f0 : f1 + 1]
                    local_ons = onset_env[f0 : f1 + 1]
                    active = np.where(local_rms >= quiet_thresh)[0]
                    if len(active) > 0:
                        # Prefer first onset near vocal energy rise
                        cand_start = f0 + int(active[0])
                        if active[0] > 0:
                            peak_idx = int(np.argmax(local_ons[: min(len(local_ons), active[0] + 5)]))
                            if local_ons[peak_idx] > np.mean(onset_env) * 1.1:
                                cand_start = f0 + peak_idx
                        cand_ms = cand_start * hop_ms
                        if cand_ms < we - 35 and cand_ms >= prev_end:
                            ws = cand_ms

            # Clamp absurdly long held trailing vowels for natural typing pacing (max 680ms per word)
            if we - ws > 950:
                we = ws + 680
            if we <= ws + 30:
                we = min(duration_ms, ws + 60)

            new_words.append(WordTiming(word=w.word, start_ms=ws, end_ms=we, confidence=w.confidence))
            prev_end = we

        snapped_segments.append(
            LyricSegment(
                index=seg.index,
                start_ms=new_words[0].start_ms,
                end_ms=new_words[-1].end_ms,
                text=seg.text,
                raw_asr_text=seg.raw_asr_text,
                words=new_words,
                source=seg.source,
                match_score=seg.match_score,
                matched_track=seg.matched_track,
                is_english=seg.is_english,
            )
        )
    return snapped_segments


_ALIGN_MODEL_CACHE: dict[str, tuple[Any, str]] = {}


def _get_stable_ts_aligner(stable_whisper: Any) -> tuple[Any, str]:
    if "small" in _ALIGN_MODEL_CACHE:
        return _ALIGN_MODEL_CACHE["small"]
    align_model = None
    align_dev = "cpu"
    try:
        import ctranslate2

        if int(ctranslate2.get_cuda_device_count()) > 0:
            logger.info("Loading stable-ts faster-whisper aligner ('small' CUDA float16)...")
            align_model = stable_whisper.load_faster_whisper("small", device="cuda", compute_type="float16")
            align_dev = "cuda"
    except Exception as cuda_exc:
        logger.warning("CUDA stable-ts load skipped (%s); falling back to CPU int8...", cuda_exc)
        align_model = None

    if align_model is None:
        logger.info("Loading stable-ts faster-whisper aligner ('small' CPU int8 for fast forced alignment)...")
        align_model = stable_whisper.load_faster_whisper("small", device="cpu", compute_type="int8", cpu_threads=4)
        align_dev = "cpu"

    _ALIGN_MODEL_CACHE["small"] = (align_model, align_dev)
    return align_model, align_dev


def align_verified_lyrics(
    vocals_wav: Path,
    verified_segments: list[LyricSegment],
    duration_ms: int,
    language: str = "vi",
    use_stable_ts: bool = True,
    on_progress: Callable[[str, int, str], None] | None = None,
) -> list[LyricSegment]:
    """Run windowed forced alignment via stable-ts on isolated vocals.wav, then snap to vocal onsets."""
    if not verified_segments:
        return []

    ensure_runtime_env()
    aligned_segments: list[LyricSegment] = []

    if use_stable_ts:
        try:
            import stable_whisper

            align_model, align_dev = _get_stable_ts_aligner(stable_whisper)

            from math import gcd
            from scipy.signal import resample_poly

            vocal_np, sr = sf.read(str(vocals_wav), dtype="float32", always_2d=True)
            vocal_mono = vocal_np.mean(axis=1)
            if int(sr) != 16000:
                g = gcd(int(sr), 16000)
                vocal_16k = np.ascontiguousarray(
                    resample_poly(vocal_mono, 16000 // g, int(sr) // g),
                    dtype=np.float32,
                )
            else:
                vocal_16k = np.ascontiguousarray(vocal_mono, dtype=np.float32)
            blocks = _group_vocal_blocks(verified_segments)
            n_blocks = len(blocks)

            # 100% In-RAM forced alignment (zero temporary .wav files written to C:\Temp!)
            for b_idx, block in enumerate(blocks):
                if on_progress:
                    pct = 72 + int(round(12.0 * (b_idx + 1) / max(1, n_blocks)))
                    on_progress(
                        "align",
                        min(85, pct),
                        f"[4/6] Đang căn nhịp từng từ trên RAM ({b_idx + 1}/{n_blocks} cụm, {align_dev.upper()})...",
                    )
                pad_ms = 500
                win_start_ms = max(0, block[0].start_ms - pad_ms)
                win_end_ms = min(duration_ms, block[-1].end_ms + pad_ms)
                s0 = int(16 * win_start_ms)
                s1 = min(len(vocal_16k), int(16 * win_end_ms))
                if s1 - s0 < 3200:
                    aligned_segments.extend(block)
                    continue

                slice_16k = np.ascontiguousarray(vocal_16k[s0:s1], dtype=np.float32)
                text_block = " ".join(s.text for s in block).strip()
                expected_words = text_block.split()

                try:
                    try:
                        res = align_model.align(
                            slice_16k,
                            text_block,
                            language=language if language in ("vi", "en") else "vi",
                            vad=False,
                            suppress_silence=True,
                        )
                    except RuntimeError as rt_err:
                        if align_dev == "cuda" and "cublas" in str(rt_err).lower():
                            logger.warning("CUDA align runtime DLL error (%s); switching aligner to CPU int8", rt_err)
                            align_model = stable_whisper.load_faster_whisper("small", device="cpu", compute_type="int8", cpu_threads=4)
                            align_dev = "cpu"
                            res = align_model.align(
                                slice_16k,
                                text_block,
                                language=language if language in ("vi", "en") else "vi",
                                vad=False,
                                suppress_silence=True,
                            )
                        else:
                            raise
                    flat_words: list[WordTiming] = []
                    for r_seg in res.segments:
                        for w in (r_seg.words or []):
                            wt = (w.word or "").strip()
                            if not wt:
                                continue
                            ws = win_start_ms + max(0, int(round(w.start * 1000)))
                            we = win_start_ms + max(0, int(round(w.end * 1000)))
                            if we <= ws:
                                we = ws + 40
                            flat_words.append(
                                WordTiming(
                                    word=wt,
                                    start_ms=ws,
                                    end_ms=we,
                                    confidence=float(getattr(w, "probability", 0.9) or 0.9),
                                )
                            )
                    valid = len(flat_words) == len(expected_words) and all(
                        w.end_ms > w.start_ms and win_start_ms <= w.start_ms <= win_end_ms + 300
                        for w in flat_words
                    )
                    if valid:
                        aligned_segments.extend(_map_aligned_words_to_segments(block, flat_words))
                        continue
                    logger.debug(
                        "stable-ts block %d count mismatch (%d vs %d), falling back to ASR timings",
                        b_idx,
                        len(flat_words),
                        len(expected_words),
                    )
                except Exception as exc:
                    logger.debug("stable-ts block %d align failed (%s), using ASR timings", b_idx, exc)

                aligned_segments.extend(block)
        except Exception as exc:
            logger.warning("stable-ts aligner unavailable (%s), using ASR word timings + onset snap", exc)
            aligned_segments = list(verified_segments)
    else:
        aligned_segments = list(verified_segments)

    return snap_to_vocal_onsets(aligned_segments, vocals_wav, duration_ms)


def _ellis_dp_beats(onset: np.ndarray, rate: float, duration_sec: float) -> tuple[float, list[int]]:
    """Python port of JIZURA's (852wa/JIZURA/src/10_audio.js) harmonic-comb + Ellis (2007) DP beat tracker."""
    n = len(onset)
    if n < 16:
        period = 0.5
        return 120.0, [int(round(t * 1000)) for t in np.arange(0.0, duration_sec, period)]

    o_mean = float(np.mean(onset))
    ac_on = np.maximum(0.0, onset - o_mean * 0.5)
    min_lag = max(4, int(round(rate * 60.0 / 185.0)))
    max_lag = min(n - 2, int(round(rate * 60.0 / 68.0)))
    min_acf = max(2, min_lag // 2)
    max_acf = min(n - 2, max_lag * 3 + 2)

    if max_lag <= min_lag:
        return 120.0, [int(round(t * 1000)) for t in np.arange(0.0, duration_sec, 0.5)]

    acf = np.zeros(max_acf + 1, dtype=np.float64)
    for lag in range(min_acf, max_acf + 1):
        acf[lag] = float(np.dot(ac_on[lag:], ac_on[:-lag])) / max(1, n - lag)

    def at_acf(l: int) -> float:
        return float(acf[l]) if min_acf <= l <= max_acf else 0.0

    scores = np.zeros(max_lag + 2, dtype=np.float64)
    best_s = -1.0
    best_lag = int(round(rate * 0.5))
    for lag in range(min_lag, max_lag + 1):
        comb = at_acf(lag) + 0.5 * at_acf(lag * 2) + 0.25 * at_acf(lag * 3) + 0.18 * at_acf(int(round(lag * 0.5)))
        bpm0 = 60.0 * rate / lag
        w = np.exp(-0.5 * ((np.log2(bpm0 / 128.0) / 0.65) ** 2))
        sc = comb * w
        scores[lag] = sc
        if sc > best_s:
            best_s = sc
            best_lag = lag

    lag_f = float(best_lag)
    if min_lag < best_lag < max_lag:
        a, b, c = scores[best_lag - 1], scores[best_lag], scores[best_lag + 1]
        d = a - 2.0 * b + c
        if d < -1e-12:
            lag_f = best_lag + float(np.clip(0.5 * (a - c) / d, -0.5, 0.5))
    period = lag_f / rate
    bpm = round(60.0 / period, 1)

    if best_s <= 1e-6 or float(np.sum(onset)) < 1e-3:
        return bpm, [int(round(t * 1000)) for t in np.arange(0.0, duration_sec, period)]

    # Ellis (2007) Dynamic Programming
    p_min = max(8, int(round(lag_f * 0.58)))
    p_max = max(p_min + 2, int(round(lag_f * 1.75)))
    alpha = 32.0
    p_arr = np.arange(p_min, p_max + 1, dtype=np.float64)
    pen = alpha * (np.log(p_arr / lag_f) ** 2)

    dp = np.zeros(n, dtype=np.float64)
    back = np.full(n, -1, dtype=np.int32)
    for f in range(n):
        hi_p = min(p_max, f)
        if hi_p >= p_min:
            prev_vals = dp[f - hi_p : f - p_min + 1][::-1]
            cands = prev_vals - pen[: hi_p - p_min + 1]
            idx = int(np.argmax(cands))
            if cands[idx] > 0.0:
                dp[f] = onset[f] + cands[idx]
                back[f] = f - (p_min + idx)
                continue
        dp[f] = onset[f]

    last_act = n - 1
    while last_act > 0 and onset[last_act] < 0.08:
        last_act -= 1
    s0 = max(0, last_act - int(round(lag_f * 1.2)))
    s1 = min(n - 1, last_act + int(round(lag_f * 0.4)))
    end_f = s0 + int(np.argmax(dp[s0 : s1 + 1]))

    frames: list[int] = []
    f = end_f
    while f >= 0:
        frames.append(f)
        f = int(back[f])
    frames.reverse()

    # Sub-frame parabolic refinement
    times: list[float] = []
    for f in frames:
        if 0 < f < n - 1 and onset[f] >= onset[f - 1] and onset[f] >= onset[f + 1]:
            a, b, c = float(onset[f - 1]), float(onset[f]), float(onset[f + 1])
            d = a - 2.0 * b + c
            if d < -1e-9:
                times.append((f + float(np.clip(0.5 * (a - c) / d, -0.45, 0.45))) / rate)
                continue
        times.append(f / rate)

    if len(times) < 2:
        return bpm, [int(round(t * 1000)) for t in np.arange(0.0, duration_sec, period)]

    # Extrapolate intro, fill breakdown gaps, extrapolate outro
    p_head = float(np.clip(times[1] - times[0], period * 0.8, period * 1.25))
    intro: list[float] = []
    t = times[0] - p_head
    while t >= -1e-4:
        intro.append(max(0.0, t))
        t -= p_head
    intro.reverse()

    full = list(intro)
    for i, ti in enumerate(times):
        if i > 0:
            gap = ti - times[i - 1]
            steps = int(round(gap / period))
            if steps >= 2 and gap > period * 1.65:
                for k in range(1, steps):
                    full.append(times[i - 1] + gap * k / steps)
        full.append(ti)

    p_tail = float(np.clip(times[-1] - times[-2], period * 0.8, period * 1.25))
    t = full[-1] + p_tail
    while t < duration_sec:
        full.append(t)
        t += p_tail

    beats_ms: list[int] = []
    for bt in full:
        ms = int(round(bt * 1000))
        if 0 <= ms <= int(round(duration_sec * 1000)) and (not beats_ms or ms - beats_ms[-1] > 80):
            beats_ms.append(ms)
    return bpm, beats_ms


def _band_envelope(mono: np.ndarray, sr: int, low_hz: float, high_hz: float, hop: int) -> np.ndarray:
    nyq = sr / 2.0
    if high_hz >= nyq:
        sos = butter(4, max(20.0, low_hz) / nyq, btype="highpass", output="sos")
    elif low_hz <= 0:
        sos = butter(4, min(nyq - 50.0, high_hz) / nyq, btype="lowpass", output="sos")
    else:
        sos = butter(4, [low_hz / nyq, min(nyq - 50.0, high_hz) / nyq], btype="bandpass", output="sos")
    filtered = sosfiltfilt(sos, mono)
    n_frames = max(1, len(filtered) // hop)
    trimmed = filtered[: n_frames * hop].reshape(n_frames, hop)
    return np.sqrt(np.mean(trimmed * trimmed, axis=1) + 1e-12).astype(np.float32)


def _smooth_decay(arr: np.ndarray, decay: float = 0.82) -> list[int]:
    p95 = float(np.percentile(arr, 95)) if len(arr) > 0 else 1.0
    p95 = max(1e-6, p95)
    out: list[int] = []
    prev = 0.0
    for val in arr:
        norm = min(1.0, float(val) / p95)
        cur = max(norm, prev * decay)
        prev = cur
        out.append(int(round(cur * 100)))
    return out


def analyze_beats(
    no_vocals_wav: Path,
    master_wav: Path,
    fps: int = 30,
    duration_ms: int | None = None,
) -> BeatAnalysis:
    """Multiband beat tracking (adapted from 852wa/JIZURA) + bass-drop detection."""
    src = no_vocals_wav if no_vocals_wav.exists() else master_wav
    audio, sr = sf.read(str(src), dtype="float32", always_2d=True)
    mono = audio.mean(axis=1)
    dur_sec = (duration_ms / 1000.0) if duration_ms else (len(mono) / float(sr))

    # 100 Hz analysis rate for DP beat tracking
    beat_rate = 100
    beat_hop = max(1, int(round(sr / beat_rate)))
    eff_rate = sr / beat_hop

    e_low = _band_envelope(mono, sr, 25.0, 170.0, beat_hop)
    e_mid = _band_envelope(mono, sr, 170.0, 1800.0, beat_hop)
    e_high = _band_envelope(mono, sr, 1800.0, 9000.0, beat_hop)

    def novelty(band: np.ndarray) -> np.ndarray:
        lg = np.log(1e-5 + band)
        n = len(lg)
        nov = np.zeros(n, dtype=np.float64)
        for f in range(1, n):
            d1 = max(0.0, float(lg[f] - lg[f - 1]))
            loc = float(np.mean(lg[max(0, f - 8) : f]))
            d_loc = max(0.0, float(lg[f]) - loc)
            nov[f] = d1 + 0.45 * d_loc
        sc = float(np.percentile(nov, 95)) or float(np.percentile(nov, 99)) or 1.0
        return nov / sc

    raw_nov = 1.35 * novelty(e_low) + 1.0 * novelty(e_mid) + 0.75 * novelty(e_high)
    onset = np.convolve(raw_nov, [0.25, 0.5, 0.25], mode="same")
    osc = float(np.percentile(onset, 95)) or float(np.max(onset)) or 1.0
    onset = np.minimum(2.5, onset / osc)

    bpm, beats_ms = _ellis_dp_beats(onset, eff_rate, dur_sec)

    # Frame-rate multiband envelopes for Remotion beat-reactive pulse & glow
    vid_hop = max(1, int(round(sr / fps)))
    bass_raw = _band_envelope(mono, sr, 25.0, 140.0, vid_hop)
    mid_raw = _band_envelope(mono, sr, 140.0, 2200.0, vid_hop)
    high_raw = _band_envelope(mono, sr, 2200.0, 9000.0, vid_hop)

    bass_env = _smooth_decay(bass_raw, decay=0.80)
    mid_env = _smooth_decay(mid_raw, decay=0.82)
    high_env = _smooth_decay(high_raw, decay=0.78)

    # Detect major bass drops (2-second rolling energy jump > 1.7x)
    win = max(1, fps * 2)
    drop_ms: list[int] = []
    if len(bass_raw) > win * 2:
        last_drop = -fps * 8
        for f in range(win, len(bass_raw) - win):
            if f - last_drop < fps * 8:
                continue
            before = float(np.mean(bass_raw[f - win : f])) + 1e-6
            after = float(np.mean(bass_raw[f : f + win]))
            if after > before * 1.75 and after > float(np.percentile(bass_raw, 70)):
                drop_ms.append(int(round(f * 1000.0 / fps)))
                last_drop = f

    return BeatAnalysis(
        bpm=bpm,
        beats_ms=beats_ms,
        drop_ms=drop_ms,
        fps=fps,
        bass_envelope=bass_env,
        mid_envelope=mid_env,
        high_envelope=high_env,
    )
