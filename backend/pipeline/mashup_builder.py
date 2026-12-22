from __future__ import annotations

import gc
import hashlib
import json
import logging
import math
import re
import subprocess
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

import httpx
import librosa
import numpy as np
import soundfile as sf
from rapidfuzz import fuzz
from scipy.signal import butter, resample_poly, sosfilt, sosfiltfilt
from unidecode import unidecode

from ..runtime_env import ensure_runtime_env, find_ffmpeg
from ..transpiler.code_transpiler import (
    build_project_json,
    derive_chapter_function_name,
    export_lrc,
    export_srt,
)
from ..transpiler.jizura_bridge import project_json_to_jizura
from .align_and_beat import align_verified_lyrics, analyze_beats
from .ingest import _sha256_file, ingest_media
from .lyrics_verifier import (
    _HALLUC_RE,
    _load_whisper_with_fallback,
    _query_lrclib,
    compute_vocal_activity_mask,
    detect_vocal_islands,
    is_probably_english,
    normalize_text,
    reconcile_asr_with_reference,
)
from .models import (
    LyricSegment,
    MediaInfo,
    ReferenceCandidate,
    VerifiedLyricsResult,
    WordTiming,
)
from .separate import separate_vocals

logger = logging.getLogger(__name__)

TARGET_SR = 48000
ProgressCallback = Callable[[str, int, str], None]

# Krumhansl-Schmuckler tonal profiles (pitch classes C..B)
_KS_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88], dtype=np.float64)
_KS_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17], dtype=np.float64)
_PITCH_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

_HAS_RUBBERBAND_CACHE: bool | None = None


@dataclass
class MashupTrackSpec:
    source: str
    title: str
    artist: str = ""
    lrclib_id: int | None = None
    start_sec: float | None = None
    duration_sec: float = 18.0
    anchor_lyrics: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MashupChapterInfo:
    chapter_index: int
    title: str
    artist: str
    function_name: str
    source_url: str
    source_trim_start_sec: float
    source_trim_end_sec: float
    native_bpm: float
    effective_bpm: float
    tempo_ratio: float
    is_tempo_bridge: bool
    native_key: str
    native_minor_pc: int
    pitch_shift_semitones: int
    mashup_start_ms: int
    mashup_end_ms: int
    vocal_start_ms: int
    vocal_end_ms: int
    verified_lines: int
    total_lines: int
    shifted_key: str = ""
    uncovered_vocal_ms: int = 0
    coverage_ok: bool = True
    vocal_median_f0_hz: float = 0.0
    spectral_centroid_hz: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _slug(text: str) -> str:
    asc = unidecode(text or "track").lower()
    return re.sub(r"[^a-z0-9]+", "-", asc).strip("-")[:40] or "track"


def _ffmpeg_has_rubberband() -> bool:
    global _HAS_RUBBERBAND_CACHE
    if _HAS_RUBBERBAND_CACHE is not None:
        return _HAS_RUBBERBAND_CACHE
    ffmpeg_bin = find_ffmpeg() or "ffmpeg"
    try:
        out = subprocess.check_output(
            [ffmpeg_bin, "-hide_banner", "-filters"],
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        _HAS_RUBBERBAND_CACHE = any(" rubberband " in line for line in out.splitlines())
    except Exception:
        _HAS_RUBBERBAND_CACHE = False
    return _HAS_RUBBERBAND_CACHE


def _biquad_highshelf(fc: float, gain_db: float, q: float, fs: float) -> np.ndarray:
    A = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * fc / fs
    cw = math.cos(w0)
    sw = math.sin(w0)
    alpha = sw / (2.0 * q)
    sa = 2.0 * math.sqrt(A) * alpha
    b0 = A * ((A + 1) + (A - 1) * cw + sa)
    b1 = -2 * A * ((A - 1) + (A + 1) * cw)
    b2 = A * ((A + 1) + (A - 1) * cw - sa)
    a0 = (A + 1) - (A - 1) * cw + sa
    a1 = 2 * ((A - 1) - (A + 1) * cw)
    a2 = (A + 1) - (A - 1) * cw - sa
    return np.array([[b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]], dtype=np.float64)


def _biquad_highpass_rlb(fc: float, q: float, fs: float) -> np.ndarray:
    w0 = 2.0 * math.pi * fc / fs
    cw = math.cos(w0)
    sw = math.sin(w0)
    alpha = sw / (2.0 * q)
    b0 = (1.0 + cw) / 2.0
    b1 = -(1.0 + cw)
    b2 = (1.0 + cw) / 2.0
    a0 = 1.0 + alpha
    a1 = -2.0 * cw
    a2 = 1.0 - alpha
    return np.array([[b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]], dtype=np.float64)


def measure_integrated_lufs(audio_stereo: np.ndarray, sr: int = TARGET_SR) -> float:
    """Measure ITU-R BS.1770 K-weighted integrated loudness (zero external deps)."""
    if audio_stereo.size == 0:
        return -70.0
    x = audio_stereo.astype(np.float64, copy=False)
    if x.ndim == 1:
        x = np.stack([x, x], axis=1)
    # Stage 1: +4dB high-shelf @ 1681.97Hz (Q=0.707)
    sos1 = _biquad_highshelf(1681.974450955533, 3.999843853973347, 0.7071752369554196, float(sr))
    # Stage 2: RLB high-pass @ 38.13Hz (Q=0.500)
    sos2 = _biquad_highpass_rlb(38.13547087602444, 0.5003270373238773, float(sr))
    kw = sosfilt(sos2, sosfilt(sos1, x, axis=0), axis=0)
    block_len = int(round(0.400 * sr))
    hop_len = int(round(0.100 * sr))
    if len(kw) < block_len:
        z = float(np.mean(np.sum(kw * kw, axis=1)))
        return -0.691 + 10.0 * math.log10(max(1e-12, z))

    ms = np.sum(kw * kw, axis=1)
    csum = np.concatenate(([0.0], np.cumsum(ms)))
    starts = np.arange(0, len(kw) - block_len + 1, hop_len)
    block_z = (csum[starts + block_len] - csum[starts]) / float(block_len)
    block_lufs = -0.691 + 10.0 * np.log10(np.maximum(1e-12, block_z))

    # Absolute gate at -70 LUFS
    abs_mask = block_lufs > -70.0
    if not np.any(abs_mask):
        return -70.0
    abs_mean = float(np.mean(block_z[abs_mask]))
    rel_gate = -0.691 + 10.0 * math.log10(max(1e-12, abs_mean)) - 10.0
    rel_mask = abs_mask & (block_lufs > rel_gate)
    if not np.any(rel_mask):
        return -0.691 + 10.0 * math.log10(max(1e-12, abs_mean))
    final_z = float(np.mean(block_z[rel_mask]))
    return -0.691 + 10.0 * math.log10(max(1e-12, final_z))


def _apply_smooth_limiter(audio: np.ndarray, sr: int, ceiling_db: float = -1.0) -> tuple[np.ndarray, float]:
    """Zero-latency-shift smooth envelope limiter ensuring max abs sample <= ceiling."""
    ceiling = 10.0 ** (ceiling_db / 20.0)
    peak_env = np.max(np.abs(audio), axis=1).astype(np.float64)
    # 5ms centered lookahead maximum via sliding window
    win = max(3, int(round(0.005 * sr)) | 1)
    pad = win // 2
    padded = np.pad(peak_env, (pad, pad), mode="edge")
    # Fast chunked rolling max using numpy stride trick
    view = np.lib.stride_tricks.sliding_window_view(padded, win)
    lookahead_pk = np.max(view, axis=1)
    target_gain = np.where(lookahead_pk > ceiling, ceiling / np.maximum(lookahead_pk, 1e-9), 1.0)

    # Smooth release (65ms exponential envelope)
    rel_coeff = math.exp(-1.0 / max(1.0, 0.065 * sr))
    gain = np.empty_like(target_gain)
    cur = 1.0
    for i in range(len(target_gain)):
        tg = float(target_gain[i])
        if tg < cur:
            cur = tg
        else:
            cur = rel_coeff * cur + (1.0 - rel_coeff) * tg
        gain[i] = cur

    limited = (audio * gain[:, None]).astype(np.float32)
    # Final hard safety clamp only for sub-dB inter-sample overshoot
    max_abs = float(np.max(np.abs(limited))) if limited.size else 0.0
    if max_abs > ceiling:
        limited *= float(ceiling / max_abs)
        max_abs = ceiling
    return limited, max_abs


def master_lufs_and_limit(
    vocals_bus: np.ndarray,
    inst_bus: np.ndarray,
    sr: int = TARGET_SR,
    target_lufs: float = -14.0,
    ceiling_db: float = -1.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float, float]:
    """Zero-sample-shift K-weighted -14 LUFS loudness normalization + true-peak limiting."""
    raw = (vocals_bus + inst_bus).astype(np.float32)
    # Gentle global intro/outro fades
    fade_in_n = min(len(raw) // 8, int(round(0.20 * sr)))
    fade_out_n = min(len(raw) // 6, int(round(0.90 * sr)))
    if fade_in_n > 1:
        r_in = np.sin(0.5 * math.pi * np.linspace(0.0, 1.0, fade_in_n, dtype=np.float32))[:, None]
        raw[:fade_in_n] *= r_in
        vocals_bus = vocals_bus.copy()
        inst_bus = inst_bus.copy()
        vocals_bus[:fade_in_n] *= r_in
        inst_bus[:fade_in_n] *= r_in
    else:
        vocals_bus = vocals_bus.copy()
        inst_bus = inst_bus.copy()
    if fade_out_n > 1:
        r_out = np.cos(0.5 * math.pi * np.linspace(0.0, 1.0, fade_out_n, dtype=np.float32))[:, None]
        raw[-fade_out_n:] *= r_out
        vocals_bus[-fade_out_n:] *= r_out
        inst_bus[-fade_out_n:] *= r_out

    cur_lufs = measure_integrated_lufs(raw, sr=sr)
    gain_db = max(-12.0, min(14.0, target_lufs - cur_lufs))
    g_lin = float(10.0 ** (gain_db / 20.0))

    raw_scaled = raw * g_lin
    v_scaled = vocals_bus * g_lin
    i_scaled = inst_bus * g_lin

    master_lim, max_abs = _apply_smooth_limiter(raw_scaled, sr=sr, ceiling_db=ceiling_db)
    # Keep stem buses gain-matched for diagnostics
    v_lim = np.clip(v_scaled, -1.0, 1.0).astype(np.float32)
    i_lim = np.clip(i_scaled, -1.0, 1.0).astype(np.float32)
    final_lufs = measure_integrated_lufs(master_lim, sr=sr)
    return master_lim, v_lim, i_lim, final_lufs, max_abs


def _add_stereo_echo_tail(
    audio: np.ndarray,
    sr: int,
    beat_period_sec: float,
    gain_db: float = -19.0,
    taps: int = 2,
    hp_hz: float = 320.0,
    lp_hz: float = 3800.0,
) -> np.ndarray:
    """Create a subtle band-limited stereo dub echo decay strictly after source energy ends."""
    if audio.size == 0:
        return audio
    out = audio.copy().astype(np.float32)
    # Band-limit wet copy
    nyq = 0.5 * sr
    sos_hp = butter(3, min(0.45, hp_hz / nyq), btype="highpass", output="sos")
    sos_lp = butter(3, min(0.45, lp_hz / nyq), btype="lowpass", output="sos")
    wet = sosfiltfilt(sos_lp, sosfiltfilt(sos_hp, audio.astype(np.float64), axis=0), axis=0).astype(np.float32)
    base_gain = float(10.0 ** (gain_db / 20.0))
    delay_n = max(int(0.16 * sr), min(int(0.55 * sr), int(round(beat_period_sec * 0.5 * sr))))
    n_len = len(out)
    for k in range(1, taps + 1):
        d = k * delay_n
        if d >= n_len:
            break
        tap_gain = base_gain * (0.55 ** (k - 1))
        # Subtle ping-pong stereo spread
        if k % 2 == 1:
            out[d:, 0] += wet[: n_len - d, 1] * tap_gain
            out[d:, 1] += wet[: n_len - d, 0] * (tap_gain * 0.65)
        else:
            out[d:, 0] += wet[: n_len - d, 0] * (tap_gain * 0.65)
            out[d:, 1] += wet[: n_len - d, 1] * tap_gain
    return out


def fetch_chapter_reference(spec: MashupTrackSpec, cache_dir: Path) -> ReferenceCandidate:
    """Fetch canonical reference lyrics by LRCLIB ID (cached), falling back to search or anchor_lyrics."""
    lrclib_cache = cache_dir / "lrclib"
    lrclib_cache.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "LyricsCodeStudio/4.1 (+local-mashup)"}

    if spec.lrclib_id is not None:
        cpath = lrclib_cache / f"{int(spec.lrclib_id)}.json"
        item: dict[str, Any] | None = None
        if cpath.exists():
            try:
                item = json.loads(cpath.read_text(encoding="utf-8"))
            except Exception:
                item = None
        if item is None:
            try:
                with httpx.Client(timeout=10.0, headers=headers, follow_redirects=True) as client:
                    resp = client.get(f"https://lrclib.net/api/get/{int(spec.lrclib_id)}")
                    if resp.status_code == 200:
                        item = resp.json()
                        cpath.write_text(json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception as exc:
                logger.warning("LRCLIB get/%s failed: %s", spec.lrclib_id, exc)
        if isinstance(item, dict) and (item.get("plainLyrics") or item.get("syncedLyrics")):
            return ReferenceCandidate(
                source="lrclib",
                track_name=str(spec.title or item.get("trackName") or ""),
                artist_name=str(spec.artist or item.get("artistName") or ""),
                plain_lyrics=str(item.get("plainLyrics") or ""),
                synced_lyrics=str(item.get("syncedLyrics") or ""),
                duration_sec=item.get("duration"),
            )

    # Search fallback
    try:
        q = f"{spec.title} {spec.artist}".strip()
        with httpx.Client(timeout=10.0, headers=headers, follow_redirects=True) as client:
            cands = _query_lrclib(client, q)
            if cands:
                best = cands[0]
                best.track_name = spec.title or best.track_name
                best.artist_name = spec.artist or best.artist_name
                return best
    except Exception as exc:
        logger.warning("LRCLIB search failed for %r: %s", spec.title, exc)

    return ReferenceCandidate(
        source="manual_file",
        track_name=spec.title,
        artist_name=spec.artist,
        plain_lyrics="\n".join(spec.anchor_lyrics),
    )


def _read_stereo_resampled(wav_path: Path, target_sr: int = TARGET_SR) -> np.ndarray:
    data, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    if int(sr) != target_sr:
        g = math.gcd(int(sr), target_sr)
        data = resample_poly(data, target_sr // g, int(sr) // g, axis=0).astype(np.float32)
    return data


def _transcribe_wav_range(
    whisper_model: Any,
    wav_path: Path,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    language: str = "vi",
    beam_size: int = 2,
) -> list[LyricSegment]:
    data, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    s0 = max(0, int(round(start_sec * sr)))
    s1 = len(mono) if end_sec is None else min(len(mono), int(round(end_sec * sr)))
    if s1 - s0 < int(0.4 * sr):
        return []
    clip = mono[s0:s1]
    if int(sr) != 16000:
        g = math.gcd(int(sr), 16000)
        clip_16k = resample_poly(clip, 16000 // g, int(sr) // g).astype(np.float32)
    else:
        clip_16k = clip.astype(np.float32)
    clip_16k = np.ascontiguousarray(clip_16k, dtype=np.float32)

    offset_ms = int(round(start_sec * 1000.0))
    segs_gen, _ = whisper_model.transcribe(
        clip_16k,
        language=language,
        word_timestamps=True,
        condition_on_previous_text=False,
        beam_size=beam_size,
        temperature=0.0,
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=360, speech_pad_ms=220, threshold=0.28),
        no_speech_threshold=0.58,
        log_prob_threshold=-1.25,
    )
    out: list[LyricSegment] = []
    for seg in segs_gen:
        text = unicodedata.normalize("NFC", (seg.text or "").strip())
        if not text or _HALLUC_RE.search(text):
            continue
        seg_s = offset_ms + max(0, int(round(seg.start * 1000.0)))
        seg_e = offset_ms + max(int(round(seg.start * 1000.0)) + 50, int(round(seg.end * 1000.0)))
        words: list[WordTiming] = []
        if getattr(seg, "words", None):
            for w in seg.words:
                wt = unicodedata.normalize("NFC", (w.word or "").strip())
                if not wt:
                    continue
                ws = offset_ms + max(0, int(round(w.start * 1000.0)))
                we = offset_ms + max(int(round(w.start * 1000.0)) + 25, int(round(w.end * 1000.0)))
                words.append(WordTiming(word=wt, start_ms=ws, end_ms=we, confidence=float(getattr(w, "probability", 0.85))))
        if not words:
            toks = text.split()
            step = max(40, (seg_e - seg_s) // max(1, len(toks)))
            words = [WordTiming(t, seg_s + idx * step, seg_s + (idx + 1) * step, 0.7) for idx, t in enumerate(toks)]
        out.append(
            LyricSegment(
                index=len(out),
                start_ms=words[0].start_ms,
                end_ms=words[-1].end_ms,
                text=text,
                raw_asr_text=text,
                words=words,
                is_english=is_probably_english(text),
            )
        )
    return out


def _snap_valley_sec(
    mono: np.ndarray,
    sr: int,
    lo_sec: float,
    hi_sec: float,
    hop_ms: int = 20,
) -> float:
    lo_sec = max(0.0, lo_sec)
    hi_sec = min(len(mono) / float(sr), hi_sec)
    if hi_sec <= lo_sec + 0.04:
        return 0.5 * (lo_sec + hi_sec)
    s0 = int(round(lo_sec * sr))
    s1 = int(round(hi_sec * sr))
    hop = max(1, int(sr * hop_ms / 1000))
    seg = mono[s0:s1]
    n_f = max(1, len(seg) // hop)
    frames = seg[: n_f * hop].reshape(n_f, hop)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    idx = int(np.argmin(rms))
    return (s0 + idx * hop + hop // 2) / float(sr)


def locate_chorus_window(
    spec: MashupTrackSpec,
    vocals_wav: Path,
    no_vocals_wav: Path,
    chapter_ref: ReferenceCandidate,
    whisper_model: Any,
) -> tuple[float, float, list[LyricSegment]]:
    """Locate the cleanest complete chorus phrase window [start_sec, end_sec] aligned on vocal valleys."""
    v_data, v_sr = sf.read(str(vocals_wav), dtype="float32", always_2d=True)
    v_mono = v_data.mean(axis=1)
    track_dur = len(v_mono) / float(v_sr)

    i_data, i_sr = sf.read(str(no_vocals_wav), dtype="float32", always_2d=True)
    i_mono = i_data.mean(axis=1)

    target_dur = max(10.0, float(spec.duration_sec or 18.0))
    ref_candidates = [chapter_ref]
    if spec.anchor_lyrics:
        anchor_cand = ReferenceCandidate(
            source="manual_file",
            track_name=spec.title,
            artist_name=spec.artist,
            plain_lyrics="\n".join(spec.anchor_lyrics),
        )
        # Keep official LRCLIB as primary reference so diacritics stay exact
        if chapter_ref.source != "manual_file":
            ref_candidates = [chapter_ref]
        else:
            ref_candidates = [anchor_cand]

    if spec.start_sec is not None:
        scan_s = max(0.0, float(spec.start_sec) - 0.9)
        scan_e = min(track_dur, float(spec.start_sec) + target_dur + 2.8)
        raw_segs = _transcribe_wav_range(whisper_model, vocals_wav, start_sec=scan_s, end_sec=scan_e, language="vi", beam_size=2)
        reconciled = reconcile_asr_with_reference(raw_segs, ref_candidates, language="vi").segments
        if not reconciled:
            return max(0.0, float(spec.start_sec)), min(track_dur, float(spec.start_sec) + target_dur), []
        chosen = [s for s in reconciled if s.end_ms >= int((spec.start_sec - 0.25) * 1000) and s.start_ms <= int((spec.start_sec + target_dur + 2.2) * 1000)]
        if not chosen:
            chosen = reconciled
        win_s = _snap_valley_sec(v_mono, v_sr, chosen[0].start_ms / 1000.0 - 0.65, chosen[0].start_ms / 1000.0 - 0.12)
        win_e = _snap_valley_sec(v_mono, v_sr, chosen[-1].end_ms / 1000.0 + 0.18, chosen[-1].end_ms / 1000.0 + 0.85)
        return max(0.0, win_s), min(track_dur, max(win_s + 6.0, win_e)), chosen

    # Full-track scan for optimal chorus drop window
    raw_segs = _transcribe_wav_range(whisper_model, vocals_wav, start_sec=0.0, end_sec=None, language="vi", beam_size=1)
    # Also try island rescue if sparse
    if len(raw_segs) < 5:
        rms_db, thresh_db, hop_ms = compute_vocal_activity_mask(vocals_wav)
        islands = detect_vocal_islands(rms_db, thresh_db, hop_ms, int(track_dur * 1000))
        extra: list[LyricSegment] = []
        for is_ms, ie_ms in islands:
            if ie_ms - is_ms < 2500:
                continue
            extra.extend(
                _transcribe_wav_range(whisper_model, vocals_wav, start_sec=is_ms / 1000.0, end_sec=ie_ms / 1000.0, language="vi", beam_size=1)
            )
        if len(extra) > len(raw_segs):
            raw_segs = extra

    reconciled = reconcile_asr_with_reference(raw_segs, ref_candidates, language="vi").segments
    if not reconciled:
        # Energy fallback: pick highest-energy middle window
        mid = max(0.0, min(track_dur - target_dur, track_dur * 0.32))
        return mid, min(track_dur, mid + target_dur), []

    # Precompute instrumental energy envelope (100ms hop)
    hop_i = max(1, int(i_sr * 0.1))
    n_fi = max(1, len(i_mono) // hop_i)
    i_rms = np.sqrt(np.mean(i_mono[: n_fi * hop_i].reshape(n_fi, hop_i) ** 2, axis=1) + 1e-12)
    p95_rms = float(np.percentile(i_rms, 95)) + 1e-9

    # Precompute line repetition count in reference (chorus lines repeat!)
    ref_counts: dict[str, int] = {}
    for rl in chapter_ref.lines():
        k = normalize_text(rl, ascii_fold=True)
        if k:
            ref_counts[k] = ref_counts.get(k, 0) + 1

    norm_anchors = [normalize_text(a, ascii_fold=True) for a in spec.anchor_lyrics if a.strip()]

    def _score_window(group: list[LyricSegment]) -> float:
        s_ms = group[0].start_ms
        e_ms = group[-1].end_ms
        dur_s = (e_ms - s_ms) / 1000.0
        win_text = normalize_text(" ".join(g.text for g in group), ascii_fold=True)

        if norm_anchors:
            matched_cnt = 0
            sim_sum = 0.0
            for na in norm_anchors:
                sc = float(fuzz.partial_ratio(na, win_text))
                sim_sum += sc
                if sc >= 68.0:
                    matched_cnt += 1
            anchor_ratio = (matched_cnt / len(norm_anchors)) * 0.6 + (sim_sum / (100.0 * len(norm_anchors))) * 0.4
            # Slight bonus for matching the FIRST anchor line near the start of the window
            head_txt = normalize_text(" ".join(g.text for g in group[:2]), ascii_fold=True)
            head_sim = float(fuzz.partial_ratio(norm_anchors[0], head_txt)) / 100.0
            anchor_score = 45.0 * anchor_ratio + 15.0 * head_sim
        else:
            rep_hits = sum(1 for g in group if ref_counts.get(normalize_text(g.text, True), 0) >= 2)
            anchor_score = 35.0 * (rep_hits / max(1, len(group)))

        ver_ratio = sum(1 for g in group if g.source != "asr") / max(1, len(group))
        f0 = max(0, s_ms // 100)
        f1 = min(len(i_rms), max(f0 + 1, e_ms // 100))
        norm_bass = min(1.3, float(np.mean(i_rms[f0:f1])) / p95_rms)

        gap_pen = 0.0
        for a, b in zip(group, group[1:]):
            if b.start_ms - a.end_ms > 5000:
                gap_pen += 15.0

        dur_pen = abs(dur_s - target_dur) * 1.4
        # Slight penalty for extremely late outro windows (> 82% of song) when chorus repeats earlier
        late_pen = 4.0 if (s_ms / 1000.0) > track_dur * 0.80 else 0.0
        return anchor_score + 20.0 * ver_ratio + 20.0 * norm_bass - gap_pen - dur_pen - late_pen

    best_score = -1e9
    best_group: list[LyricSegment] | None = None
    n_seg = len(reconciled)

    for lo_dur, hi_dur in ((max(11.5, target_dur - 4.5), target_dur + 4.5), (9.0, target_dur + 7.5)):
        for a in range(n_seg):
            for b in range(a, n_seg):
                d_s = (reconciled[b].end_ms - reconciled[a].start_ms) / 1000.0
                if d_s > hi_dur:
                    break
                if d_s < lo_dur:
                    continue
                grp = reconciled[a : b + 1]
                sc = _score_window(grp)
                if sc > best_score:
                    best_score = sc
                    best_group = grp
        if best_group is not None:
            break

    if not best_group:
        best_group = reconciled[: min(6, len(reconciled))]

    win_s = _snap_valley_sec(v_mono, v_sr, best_group[0].start_ms / 1000.0 - 0.65, best_group[0].start_ms / 1000.0 - 0.12)
    win_e = _snap_valley_sec(v_mono, v_sr, best_group[-1].end_ms / 1000.0 + 0.18, best_group[-1].end_ms / 1000.0 + 0.85)
    logger.info(
        "[%s] Selected chorus window %.2fs - %.2fs (dur=%.2fs, lines=%d, score=%.1f)",
        spec.title,
        win_s,
        win_e,
        win_e - win_s,
        len(best_group),
        best_score,
    )
    return max(0.0, win_s), min(track_dur, max(win_s + 6.0, win_e)), best_group


def estimate_key_and_bpm(inst_slice_stereo: np.ndarray, sr: int = TARGET_SR) -> tuple[float, int, str]:
    """Estimate native BPM and relative-minor pitch class (0..11) from a band-limited instrumental slice."""
    mono = inst_slice_stereo.mean(axis=1).astype(np.float32)
    tgt = 22050
    if sr != tgt:
        g = math.gcd(sr, tgt)
        y = resample_poly(mono, tgt // g, sr // g).astype(np.float32)
    else:
        y = mono

    tempo_raw, _ = librosa.beat.beat_track(y=y, sr=tgt, units="time")
    bpm = float(np.atleast_1d(tempo_raw)[0]) if np.size(tempo_raw) > 0 else 120.0
    if not math.isfinite(bpm) or bpm < 40.0 or bpm > 220.0:
        bpm = 120.0

    # Key detection via 110Hz-3600Hz band-limited Krumhansl-Schmuckler chroma correlation
    # (prevents sub-bass kick resonance from skewing tonal center)
    try:
        nyq = 0.5 * tgt
        sos_bp = butter(3, [110.0 / nyq, min(0.48, 3600.0 / nyq)], btype="bandpass", output="sos")
        y_bp = sosfiltfilt(sos_bp, y.astype(np.float64)).astype(np.float32)
        y_harm = librosa.effects.harmonic(y_bp)
        chroma = librosa.feature.chroma_cqt(y=y_harm, sr=tgt)
        profile = np.mean(chroma, axis=1).astype(np.float64)
        best_corr = -1e9
        best_label = "Am"
        best_minor_pc = 9
        for pc in range(12):
            maj_rot = np.roll(_KS_MAJOR, pc)
            min_rot = np.roll(_KS_MINOR, pc)
            cm = float(np.corrcoef(profile, maj_rot)[0, 1])
            cn = float(np.corrcoef(profile, min_rot)[0, 1])
            if cm > best_corr:
                best_corr = cm
                best_label = _PITCH_NAMES[pc]
                best_minor_pc = (pc - 3) % 12
            if cn > best_corr:
                best_corr = cn
                best_label = f"{_PITCH_NAMES[pc]}m"
                best_minor_pc = pc
    except Exception:
        best_label = "Am"
        best_minor_pc = 9

    return round(bpm, 2), best_minor_pc, best_label


def camelot_step_cost(pc_prev: int, pc_cur: int) -> float:
    """Cost of moving between two minor pitch classes on the Camelot Circle of Fifths."""
    d = (int(pc_cur) - int(pc_prev)) % 12
    if d == 0:
        return 0.0   # Unison (same key)
    if d in (5, 7):
        return 0.6   # Perfect fourth / fifth (±1 Camelot step, shares 6/7 notes)
    if d in (3, 9):
        return 8.0   # Minor-third jump
    return 50.0      # Dissonant whole-step / tritone clash


def solve_optimal_key_chain(native_minor_pcs: list[int], max_shift: int = 2) -> list[int]:
    """Solve globally optimal per-chapter semitone shifts in [-max_shift, +max_shift] via DP."""
    n = len(native_minor_pcs)
    if n == 0:
        return []
    shifts = list(range(-max_shift, max_shift + 1))
    dp: list[dict[int, tuple[float, int | None]]] = [{} for _ in range(n)]
    for s in shifts:
        dp[0][s] = (abs(s) * 0.35, None)
    for i in range(1, n):
        for s_cur in shifts:
            pc_cur = (native_minor_pcs[i] + s_cur) % 12
            best = (1e18, None)
            for s_prev, (prev_cost, _) in dp[i - 1].items():
                pc_prev = (native_minor_pcs[i - 1] + s_prev) % 12
                cand = prev_cost + camelot_step_cost(pc_prev, pc_cur) + abs(s_cur) * 0.35
                if cand < best[0]:
                    best = (cand, s_prev)
            dp[i][s_cur] = best
    end_s = min(dp[-1], key=lambda s: dp[-1][s][0])
    out = [0] * n
    cur: int | None = end_s
    for i in range(n - 1, -1, -1):
        assert cur is not None
        out[i] = cur
        cur = dp[i][cur][1]
    return out


def solve_single_tonic_key_chain(
    native_minor_pcs: list[int],
    max_shift: int = 3,
    target_minor_pc: int | None = None,
) -> tuple[int, list[int]]:
    """Find ONE single tonic minor pitch-class K* minimizing max shift and sum-of-squares across all chapters."""
    if not native_minor_pcs:
        return 0, []
    candidates = [int(target_minor_pc) % 12] if target_minor_pc is not None else list(range(12))
    best_pc = candidates[0]
    best_shifts = [0] * len(native_minor_pcs)
    best_cost: tuple[int, float] = (999, 1e18)
    for cand_pc in candidates:
        shifts = [((cand_pc - int(pc) + 6) % 12) - 6 for pc in native_minor_pcs]
        max_abs = max((abs(s) for s in shifts), default=0)
        sum_sq = float(sum(s * s for s in shifts))
        score = (0 if max_abs <= max_shift else max_abs, sum_sq)
        if score < best_cost:
            best_cost = score
            best_pc = cand_pc
            best_shifts = shifts
    return int(best_pc), best_shifts


def compute_natural_tempo_plan(
    native_bpm: float,
    target_bpm: float,
    max_stretch_pct: float = 0.10,
) -> tuple[float, float, float, bool]:
    """Match native BPM to the closest metric subdivision of target_bpm within natural ±10% vocal bounds.

    Returns (tempo_ratio, effective_bpm, grid_bpm, is_tempo_bridge).
    """
    multipliers = (1.0, 2.0, 0.5, 1.5, 2.0 / 3.0)
    best_m = min(multipliers, key=lambda m: abs(target_bpm * m - native_bpm))
    eff_target = target_bpm * best_m
    raw_ratio = eff_target / max(40.0, native_bpm)
    lo, hi = 1.0 - max_stretch_pct, 1.0 + max_stretch_pct
    if lo <= raw_ratio <= hi:
        tempo_ratio = raw_ratio
        is_tempo_bridge = False
    else:
        tempo_ratio = max(lo, min(hi, raw_ratio))
        is_tempo_bridge = True
    effective_bpm = native_bpm * tempo_ratio
    grid_bpm = effective_bpm / best_m
    return round(tempo_ratio, 5), round(effective_bpm, 2), round(grid_bpm, 2), is_tempo_bridge


def compute_tempo_and_pitch_plan(
    native_bpm: float,
    native_minor_pc: int,
    target_bpm: float,
    anchor_minor_pc: int | None,
) -> tuple[float, float, bool, int, int]:
    """Backwards-compatible wrapper combining octave-aware tempo matching and safe ±2 semitone shift."""
    candidates = [target_bpm, target_bpm / 2.0, target_bpm * 2.0]
    eff_target = min(candidates, key=lambda t: abs(t - native_bpm))
    raw_ratio = eff_target / max(40.0, native_bpm)
    if 0.84 <= raw_ratio <= 1.18:
        tempo_ratio = raw_ratio
        is_tempo_bridge = False
    else:
        tempo_ratio = max(0.88, min(1.10, raw_ratio))
        is_tempo_bridge = True
    effective_bpm = native_bpm * tempo_ratio

    if anchor_minor_pc is None:
        shift = 0
        shifted_pc = native_minor_pc
    else:
        best_shift = 0
        best_abs = 99
        for goal_pc in (anchor_minor_pc, (anchor_minor_pc + 7) % 12, (anchor_minor_pc + 5) % 12):
            diff = (goal_pc - native_minor_pc + 6) % 12 - 6
            if abs(diff) <= 2 and abs(diff) < best_abs:
                best_shift = int(diff)
                best_abs = abs(diff)
        shift = best_shift
        shifted_pc = (native_minor_pc + shift) % 12

    return round(tempo_ratio, 5), round(effective_bpm, 2), is_tempo_bridge, shift, shifted_pc


def _clean_vietnamese_punctuation(text: str) -> str:
    txt = unicodedata.normalize("NFC", (text or "").strip())
    # Insert gentle pause comma for authentic doubled vocal lyric words (e.g. "sẽ sẽ yêu" -> "sẽ, sẽ yêu")
    txt = re.sub(r"\b(sẽ)\s+(sẽ)\b", r"\1, \2", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt


def audit_vocal_coverage(
    vocals_core: np.ndarray,
    aligned_segments: list[LyricSegment],
    sr: int = TARGET_SR,
    min_island_ms: int = 650,
) -> tuple[int, bool]:
    """Verify no strong active vocal island (>=650ms) inside a chapter clip is left uncovered by lyrics."""
    if vocals_core.size == 0:
        return 0, True
    mono = vocals_core.mean(axis=1) if vocals_core.ndim == 2 else vocals_core
    hop_ms = 20
    hop = max(1, int(sr * hop_ms / 1000))
    n_f = len(mono) // hop
    if n_f < 10:
        return 0, True
    frames = mono[: n_f * hop].reshape(n_f, hop)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    rms_db = 20.0 * np.log10(rms + 1e-9)
    peak_db = float(np.percentile(rms_db, 98))
    thresh_db = max(-34.0, peak_db - 21.0)
    active = rms_db >= thresh_db

    uncovered_ms = 0
    i = 0
    while i < n_f:
        if not active[i]:
            i += 1
            continue
        j = i + 1
        while j < n_f and active[j]:
            j += 1
        dur_ms = (j - i) * hop_ms
        if dur_ms >= min_island_ms:
            s_ms = i * hop_ms
            e_ms = j * hop_ms
            ov = 0
            for seg in aligned_segments:
                a = max(s_ms, seg.start_ms)
                b = min(e_ms, seg.end_ms)
                if b > a:
                    ov += b - a
            if ov / float(max(1, dur_ms)) < 0.30:
                uncovered_ms += dur_ms
        i = j
    return int(uncovered_ms), uncovered_ms == 0


def _synthesize_pivot_pad(
    length_n: int,
    sr: int,
    pc_prev: int,
    pc_cur: int,
    rms_ref: float,
    gain_db: float = -22.0,
) -> np.ndarray:
    """Warm stereo ambient pivot-chord drone connecting two adjacent Camelot minor keys."""
    if length_n < 64:
        return np.zeros((max(0, length_n), 2), dtype=np.float32)
    # Pick common tones shared by both natural minor scales (prefer root/fifth of incoming key)
    prev_scale = {(pc_prev + iv) % 12 for iv in (0, 2, 3, 5, 7, 8, 10)}
    cur_scale = {(pc_cur + iv) % 12 for iv in (0, 2, 3, 5, 7, 8, 10)}
    common = sorted(prev_scale & cur_scale)
    picks: list[int] = []
    for preferred in (pc_cur, (pc_cur + 7) % 12, pc_prev, (pc_prev + 7) % 12):
        if preferred in common and preferred not in picks:
            picks.append(preferred)
    if not picks:
        picks = [pc_cur, (pc_cur + 7) % 12]
    picks = picks[:2]

    t = np.arange(length_n, dtype=np.float64) / float(sr)
    l_sig = np.zeros(length_n, dtype=np.float64)
    r_sig = np.zeros(length_n, dtype=np.float64)
    for k, pc in enumerate(picks):
        midi_base = 48 + (pc % 12)  # C3..B3 warm pad octave
        if midi_base > 57:
            midi_base -= 12
        freq = 440.0 * (2.0 ** ((midi_base - 69.0) / 12.0))
        detune = 1.0025 if k == 0 else 0.9975
        w_l = 0.65 * np.sin(2.0 * math.pi * freq * t) + 0.25 * np.sin(2.0 * math.pi * (freq * 2.0) * t)
        w_r = 0.65 * np.sin(2.0 * math.pi * (freq * detune) * t) + 0.25 * np.sin(2.0 * math.pi * (freq * 2.0 * detune) * t)
        l_sig += w_l
        r_sig += w_r

    nyq = 0.5 * sr
    sos_lp = butter(3, min(0.45, 1100.0 / nyq), btype="lowpass", output="sos")
    pad = np.stack([l_sig, r_sig], axis=1)
    pad = sosfiltfilt(sos_lp, pad, axis=0)
    env = (np.sin(math.pi * np.linspace(0.0, 1.0, length_n, dtype=np.float64)) ** 2)[:, None]
    pad *= env
    cur_rms = float(np.sqrt(np.mean(pad * pad) + 1e-12))
    target_rms = max(0.002, rms_ref * float(10.0 ** (gain_db / 20.0)))
    pad *= target_rms / max(1e-9, cur_rms)
    return pad.astype(np.float32)


def _build_atempo_chain(ratio: float) -> str:
    parts: list[str] = []
    r = max(0.25, min(4.0, float(ratio)))
    while r > 2.0:
        parts.append("atempo=2.0")
        r /= 2.0
    while r < 0.5:
        parts.append("atempo=0.5")
        r /= 0.5
    parts.append(f"atempo={r:.6f}")
    return ",".join(parts)


def stretch_and_pitch_stem(
    in_wav: Path,
    out_wav: Path,
    tempo_ratio: float,
    semitones: int,
    target_sr: int = TARGET_SR,
    is_vocal: bool = False,
) -> None:
    """Apply studio phase-locked time-stretch and pitch-shift to a stem WAV (48kHz stereo float32)."""
    ffmpeg_bin = find_ffmpeg() or "ffmpeg"
    pitch_ratio = 2.0 ** (float(semitones) / 12.0)

    if abs(tempo_ratio - 1.0) < 0.002 and semitones == 0:
        af = f"aresample={target_sr}"
    elif _ffmpeg_has_rubberband():
        if is_vocal:
            af = (
                f"rubberband=tempo={tempo_ratio:.6f}:pitch={pitch_ratio:.6f}:"
                f"transients=smooth:detector=soft:pitchq=quality:smoothing=on:"
                f"formant=preserved:channels=together,aresample={target_sr}"
            )
        else:
            af = (
                f"rubberband=tempo={tempo_ratio:.6f}:pitch={pitch_ratio:.6f}:"
                f"transients=crisp:detector=compound:pitchq=quality:window=long:"
                f"formant=shifted:channels=together,aresample={target_sr}"
            )
    else:
        net_tempo = tempo_ratio / pitch_ratio
        af = f"asetrate={target_sr}*{pitch_ratio:.6f},aresample={target_sr},{_build_atempo_chain(net_tempo)}"

    cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        "-i",
        str(in_wav),
        "-af",
        af,
        "-ac",
        "2",
        "-ar",
        str(target_sr),
        "-c:a",
        "pcm_f32le",
        str(out_wav),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg stem stretch failed ({out_wav.name}): {res.stderr[-600:]}")


def mix_stem_aware_mashup(
    chapter_arrays: list[dict[str, Any]],
    sr: int = TARGET_SR,
    target_bpm: float = 88.0,
    crossfade_beats: float = 8.0,
    target_lufs: float = -14.0,
    min_vocal_gap_sec: float = 2.45,
) -> dict[str, Any]:
    """Mix stretched (vocals, inst) chapter arrays with zero vocal overlap, 3-band EQ crossfade,
    ambient pivot-chord glue pad, shared stereo hall echo, and zero-sample-shift -14 LUFS mastering.
    """
    if not chapter_arrays:
        raise ValueError("No chapters provided to mix_stem_aware_mashup")

    prepared: list[dict[str, Any]] = []
    n_ch = len(chapter_arrays)

    for idx, ch in enumerate(chapter_arrays):
        v = np.asarray(ch["vocals"], dtype=np.float32)
        ins = np.asarray(ch["inst"], dtype=np.float32)
        n = min(len(v), len(ins))
        v = v[:n]
        ins = ins[:n]
        segs: list[LyricSegment] = ch["segments"]

        # Shared-gain RMS loudness balance preserving original vocal-to-beat ratio
        mix_probe = v + ins
        mono_sq = np.mean(mix_probe * mix_probe, axis=1)
        rms_active = float(np.sqrt(np.mean(mono_sq[mono_sq > 1e-6]) + 1e-12)) if np.any(mono_sq > 1e-6) else 0.15
        g_bal = max(0.35, min(3.2, 0.16 / max(0.03, rms_active)))
        v = v * g_bal
        ins = ins * g_bal

        if segs:
            first_ms = max(0, segs[0].start_ms)
            last_ms = min(int(n * 1000.0 / sr), segs[-1].end_ms)
        else:
            first_ms = 0
            last_ms = int(n * 1000.0 / sr)

        max_pre_ms = 1800 if idx == 0 else 2800
        max_post_ms = 3200 if idx == n_ch - 1 else 7000
        trim_head_ms = max(0, first_ms - max_pre_ms)
        trim_tail_ms = min(int(n * 1000.0 / sr), last_ms + max_post_ms)

        h0 = int(round(trim_head_ms * sr / 1000.0))
        h1 = max(h0 + int(sr * 1.0), min(n, int(round(trim_tail_ms * sr / 1000.0))))
        v_trim = v[h0:h1].copy()
        i_trim = ins[h0:h1].copy()

        shifted_segs: list[LyricSegment] = []
        for s in segs:
            n_words = [
                WordTiming(
                    word=w.word,
                    start_ms=max(0, w.start_ms - trim_head_ms),
                    end_ms=max(30, w.end_ms - trim_head_ms),
                    confidence=w.confidence,
                )
                for w in s.words
            ]
            shifted_segs.append(
                LyricSegment(
                    index=s.index,
                    start_ms=max(0, s.start_ms - trim_head_ms),
                    end_ms=max(35, s.end_ms - trim_head_ms),
                    text=s.text,
                    raw_asr_text=s.raw_asr_text,
                    words=n_words,
                    source=s.source,
                    match_score=s.match_score,
                    matched_track=s.matched_track,
                    is_english=s.is_english,
                )
            )

        fv_s = int(round((shifted_segs[0].start_ms if shifted_segs else 0) * sr / 1000.0))
        lv_s = int(round((shifted_segs[-1].end_ms if shifted_segs else len(v_trim) * 1000.0 / sr) * sr / 1000.0))
        lv_s = min(len(v_trim), max(fv_s + int(0.05 * sr), lv_s))

        # Shared stereo hall echo decay on outgoing vocal tail
        grid_bpm = float(ch.get("grid_bpm") or ch.get("effective_bpm") or target_bpm)
        beat_period_sec = 60.0 / max(50.0, grid_bpm)
        if idx < n_ch - 1:
            g_end0 = min(len(v_trim), lv_s + int(round(0.08 * sr)))
            g_fade = min(len(v_trim) - g_end0, int(round(0.20 * sr)))
            if g_fade > 1:
                v_trim[g_end0 : g_end0 + g_fade] *= np.cos(
                    0.5 * math.pi * np.linspace(0.0, 1.0, g_fade, dtype=np.float32)
                )[:, None]
                v_trim[g_end0 + g_fade :] = 0.0
            v_trim = _add_stereo_echo_tail(v_trim, sr, beat_period_sec=beat_period_sec, gain_db=-18.5, taps=3)
        if idx > 0:
            g_in1 = max(0, fv_s - int(round(0.01 * sr)))
            g_in0 = max(0, fv_s - int(round(0.14 * sr)))
            v_trim[:g_in0] = 0.0
            if g_in1 - g_in0 > 1:
                v_trim[g_in0:g_in1] *= np.sin(
                    0.5 * math.pi * np.linspace(0.0, 1.0, g_in1 - g_in0, dtype=np.float32)
                )[:, None]

        ch_meta = dict(ch.get("meta") or {})
        shifted_pc = int((ch_meta.get("native_minor_pc", 9) + ch_meta.get("pitch_shift_semitones", 0)) % 12)
        prepared.append(
            {
                "vocals": v_trim,
                "inst": i_trim,
                "segments": shifted_segs,
                "first_vocal_samp": fv_s,
                "last_vocal_samp": lv_s,
                "effective_bpm": float(ch.get("effective_bpm") or target_bpm),
                "grid_bpm": grid_bpm,
                "shifted_pc": shifted_pc,
                "is_tempo_bridge": bool(ch.get("is_tempo_bridge", False)),
                "title": str(ch.get("title") or f"chapter_{idx + 1}"),
                "meta": ch_meta,
            }
        )

    # Beat-snapped 8-beat crossfade placement satisfying zero vocal overlap (safe clamp for short unit-test clips)
    min_ch_dur_sec = min(len(ch["inst"]) / float(sr) for ch in prepared)
    raw_xfade_sec = max(3.4, min(5.6, float(crossfade_beats) * 60.0 / max(65.0, float(target_bpm))))
    xfade_sec = min(raw_xfade_sec, max(1.35, min_ch_dur_sec * 0.42))
    xfade_n = int(round(xfade_sec * sr))
    min_gap_n = int(round(min_vocal_gap_sec * sr))

    offsets: list[int] = [0]
    for idx in range(1, n_ch):
        prev = prepared[idx - 1]
        cur = prepared[idx]
        prev_off = offsets[-1]
        prev_end = prev_off + len(prev["inst"])
        prev_last_v = prev_off + prev["last_vocal_samp"]

        ideal_off = max(0, prev_end - xfade_n)
        min_safe_off = prev_last_v + min_gap_n - cur["first_vocal_samp"]
        raw_off = max(ideal_off, min_safe_off)

        beat_n = max(1, int(round((60.0 / max(50.0, prev["grid_bpm"])) * sr)))
        delta_beats = round((raw_off - prev_off) / float(beat_n))
        snapped_off = prev_off + int(delta_beats * beat_n)
        if snapped_off + cur["first_vocal_samp"] < prev_last_v + min_gap_n:
            snapped_off += beat_n
        offsets.append(max(prev_off + int(sr * 1.0), snapped_off))

    total_n = max(offsets[i] + len(prepared[i]["inst"]) for i in range(n_ch))
    vocals_bus = np.zeros((total_n, 2), dtype=np.float32)
    inst_bus = np.zeros((total_n, 2), dtype=np.float32)

    nyq = 0.5 * sr
    sos_low = butter(4, min(0.45, 200.0 / nyq), btype="lowpass", output="sos")
    sos_high = butter(4, min(0.45, 3500.0 / nyq), btype="highpass", output="sos")

    def _split_3band(buf: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        b64 = buf.astype(np.float64)
        lo = sosfiltfilt(sos_low, b64, axis=0)
        hi = sosfiltfilt(sos_high, b64, axis=0)
        mid = b64 - lo - hi
        return lo, mid, hi

    transition_reports: list[dict[str, Any]] = []

    for idx, ch in enumerate(prepared):
        off = offsets[idx]
        inst_seg = ch["inst"].copy()
        voc_seg = ch["vocals"].copy()
        seg_n = len(inst_seg)

        # 3-band complementary EQ fade-IN from previous chapter
        if idx > 0:
            prev = prepared[idx - 1]
            prev_end = offsets[idx - 1] + len(prev["inst"])
            ov_len = max(0, min(seg_n, prev_end - off))
            if ov_len > 32:
                p = np.linspace(0.0, 1.0, ov_len, dtype=np.float64)
                lo, mid, hi = _split_3band(inst_seg[:ov_len])
                g_lo = np.sin(0.5 * math.pi * np.clip((p - 0.18) / 0.82, 0.0, 1.0))[:, None]
                g_mid = np.sin(0.5 * math.pi * p)[:, None]
                g_hi = np.sin(0.5 * math.pi * p)[:, None]
                inst_seg[:ov_len] = (lo * g_lo + mid * g_mid + hi * g_hi).astype(np.float32)
            else:
                ram = min(seg_n, int(0.05 * sr))
                inst_seg[:ram] *= np.sin(0.5 * math.pi * np.linspace(0.0, 1.0, ram, dtype=np.float32))[:, None]

        # 3-band complementary EQ fade-OUT + Ambient Pivot-Chord Pad into next chapter
        if idx < n_ch - 1:
            nxt = prepared[idx + 1]
            nxt_off = offsets[idx + 1]
            ov_len = max(0, min(seg_n, (off + seg_n) - nxt_off))
            if ov_len > 32:
                ov_start = seg_n - ov_len
                p = np.linspace(0.0, 1.0, ov_len, dtype=np.float64)
                lo, mid, hi = _split_3band(inst_seg[ov_start:])
                g_lo = np.cos(0.5 * math.pi * np.clip(p * 1.45, 0.0, 1.0))[:, None]
                g_mid = np.cos(0.5 * math.pi * p)[:, None]
                g_hi = np.cos(0.5 * math.pi * np.clip(p * 1.25, 0.0, 1.0))[:, None]
                swapped = (lo * g_lo + mid * g_mid + hi * g_hi).astype(np.float32)

                # Ambient Pivot-Chord Pad (-22 dB) melting shared harmonic tones across the seam
                local_rms = float(np.sqrt(np.mean(inst_seg[ov_start:] ** 2) + 1e-12))
                pad = _synthesize_pivot_pad(ov_len, sr, ch["shifted_pc"], nxt["shifted_pc"], rms_ref=local_rms, gain_db=-22.0)
                if nxt["is_tempo_bridge"]:
                    swapped = _add_stereo_echo_tail(
                        swapped,
                        sr,
                        beat_period_sec=60.0 / max(50.0, ch["grid_bpm"]),
                        gain_db=-18.0,
                        taps=2,
                        hp_hz=260.0,
                        lp_hz=2200.0,
                    )
                inst_seg[ov_start:] = swapped + pad
            else:
                ram = min(seg_n, int(0.22 * sr))
                inst_seg[-ram:] *= np.cos(0.5 * math.pi * np.linspace(0.0, 1.0, ram, dtype=np.float32))[:, None]

            prev_v_end_ms = int(round((off + ch["last_vocal_samp"]) * 1000.0 / sr))
            nxt_v_start_ms = int(round((nxt_off + nxt["first_vocal_samp"]) * 1000.0 / sr))
            step_cost = camelot_step_cost(ch["shifted_pc"], nxt["shifted_pc"])
            transition_reports.append(
                {
                    "from": ch["title"],
                    "to": nxt["title"],
                    "fromKey": f"{_PITCH_NAMES[ch['shifted_pc']]}m",
                    "toKey": f"{_PITCH_NAMES[nxt['shifted_pc']]}m",
                    "camelotCost": round(step_cost, 2),
                    "crossfadeMs": int(round(ov_len * 1000.0 / sr)),
                    "vocalGapMs": nxt_v_start_ms - prev_v_end_ms,
                    "vocalOverlapMs": max(0, prev_v_end_ms - nxt_v_start_ms),
                    "mode": "eq3_pivot_pad_bridge" if nxt["is_tempo_bridge"] else "eq3_pivot_pad_8beat",
                }
            )

        inst_bus[off : off + seg_n] += inst_seg
        vocals_bus[off : off + seg_n] += voc_seg

    master_lim, v_lim, i_lim, final_lufs, max_abs = master_lufs_and_limit(
        vocals_bus=vocals_bus,
        inst_bus=inst_bus,
        sr=sr,
        target_lufs=target_lufs,
        ceiling_db=-1.0,
    )

    unified_segments: list[LyricSegment] = []
    chapter_timings: list[dict[str, Any]] = []
    for idx, ch in enumerate(prepared):
        off_ms = int(round(offsets[idx] * 1000.0 / sr))
        end_ms = int(round((offsets[idx] + len(ch["inst"])) * 1000.0 / sr))
        v_s_ms = int(round((offsets[idx] + ch["first_vocal_samp"]) * 1000.0 / sr))
        v_e_ms = int(round((offsets[idx] + ch["last_vocal_samp"]) * 1000.0 / sr))
        chapter_timings.append(
            {
                "chapter_index": idx,
                "mashup_start_ms": off_ms,
                "mashup_end_ms": end_ms,
                "vocal_start_ms": v_s_ms,
                "vocal_end_ms": v_e_ms,
                "meta": ch["meta"],
            }
        )
        for s in ch["segments"]:
            ws = [
                WordTiming(
                    word=w.word,
                    start_ms=w.start_ms + off_ms,
                    end_ms=w.end_ms + off_ms,
                    confidence=w.confidence,
                )
                for w in s.words
            ]
            unified_segments.append(
                LyricSegment(
                    index=len(unified_segments),
                    start_ms=s.start_ms + off_ms,
                    end_ms=s.end_ms + off_ms,
                    text=s.text,
                    raw_asr_text=s.raw_asr_text,
                    words=ws,
                    source=s.source,
                    match_score=s.match_score,
                    matched_track=s.matched_track or ch["title"],
                    is_english=s.is_english,
                )
            )

    return {
        "master": master_lim,
        "vocals": v_lim,
        "inst": i_lim,
        "sr": sr,
        "duration_ms": int(round(len(master_lim) * 1000.0 / sr)),
        "integrated_lufs": round(final_lufs, 2),
        "peak_linear": round(max_abs, 4),
        "peak_dbtp": round(20.0 * math.log10(max(1e-9, max_abs)), 2),
        "segments": unified_segments,
        "chapter_timings": chapter_timings,
        "transitions": transition_reports,
    }


def _write_analysis_16k(master_wav: Path, out_16k_wav: Path) -> None:
    data, sr = sf.read(str(master_wav), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if int(sr) != 16000:
        g = math.gcd(int(sr), 16000)
        mono = resample_poly(mono, 16000 // g, int(sr) // g).astype(np.float32)
    sf.write(str(out_16k_wav), mono, 16000, subtype="PCM_16")


def _transcribe_island_segments(
    whisper_model: Any,
    vocals_core_wav: Path,
    language: str = "vi",
) -> list[LyricSegment]:
    """Transcribe active vocal islands with vad_filter=False per tight island to eliminate 30s boilerplate dropouts."""
    data, sr = sf.read(str(vocals_core_wav), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if int(sr) != 16000:
        g = math.gcd(int(sr), 16000)
        audio_16k = resample_poly(mono, 16000 // g, int(sr) // g).astype(np.float32)
    else:
        audio_16k = mono.astype(np.float32)
    audio_16k = np.ascontiguousarray(audio_16k, dtype=np.float32)
    total_ms = int(round(len(audio_16k) * 1000.0 / 16000.0))

    rms_db, thresh_db, hop_ms = compute_vocal_activity_mask(vocals_core_wav)
    islands = detect_vocal_islands(
        rms_db,
        thresh_db,
        hop_ms,
        total_ms,
        min_silence_ms=620,
        min_active_ms=260,
        pad_ms=220,
        max_island_ms=22000,
    )
    if not islands:
        islands = [(0, total_ms)]

    all_segs: list[LyricSegment] = []
    for is_ms, ie_ms in islands:
        s0 = max(0, int(is_ms * 16))
        s1 = min(len(audio_16k), max(s0 + 1600, int(ie_ms * 16)))
        clip = np.ascontiguousarray(audio_16k[s0:s1], dtype=np.float32)
        if len(clip) < 1600:
            continue
        segs_gen, _ = whisper_model.transcribe(
            clip,
            language=language,
            word_timestamps=True,
            condition_on_previous_text=False,
            beam_size=2,
            temperature=(0.0, 0.2),
            vad_filter=False,
            no_speech_threshold=0.62,
            log_prob_threshold=-1.35,
        )
        for seg in segs_gen:
            text = unicodedata.normalize("NFC", (seg.text or "").strip())
            if not text or _HALLUC_RE.search(text):
                continue
            seg_s = is_ms + max(0, int(round(seg.start * 1000.0)))
            seg_e = is_ms + max(int(round(seg.start * 1000.0)) + 50, int(round(seg.end * 1000.0)))
            words: list[WordTiming] = []
            if getattr(seg, "words", None):
                for w in seg.words:
                    wt = unicodedata.normalize("NFC", (w.word or "").strip())
                    if not wt:
                        continue
                    ws = is_ms + max(0, int(round(w.start * 1000.0)))
                    we = is_ms + max(int(round(w.start * 1000.0)) + 25, int(round(w.end * 1000.0)))
                    words.append(WordTiming(word=wt, start_ms=ws, end_ms=we, confidence=float(getattr(w, "probability", 0.85))))
            if not words:
                toks = text.split()
                step = max(40, (seg_e - seg_s) // max(1, len(toks)))
                words = [WordTiming(t, seg_s + idx * step, seg_s + (idx + 1) * step, 0.7) for idx, t in enumerate(toks)]
            all_segs.append(
                LyricSegment(
                    index=len(all_segs),
                    start_ms=words[0].start_ms,
                    end_ms=words[-1].end_ms,
                    text=text,
                    raw_asr_text=text,
                    words=words,
                    is_english=is_probably_english(text),
                )
            )

    all_segs.sort(key=lambda s: (s.start_ms, s.end_ms))
    deduped: list[LyricSegment] = []
    for seg in all_segs:
        if deduped:
            prev = deduped[-1]
            ov = prev.end_ms - seg.start_ms
            if ov > 220 and fuzz.ratio(normalize_text(prev.text, True), normalize_text(seg.text, True)) >= 80:
                continue
            if seg.start_ms < prev.end_ms:
                new_s = min(seg.end_ms - 60, prev.end_ms)
                if new_s >= seg.end_ms - 60:
                    continue
                seg.start_ms = new_s
        seg.index = len(deduped)
        deduped.append(seg)
    return deduped


def run_mashup_pipeline(
    specs: list[MashupTrackSpec],
    projects_root: Path,
    cache_dir: Path,
    project_id: str,
    title: str = "Mashup 4 Bài Hát",
    artist: str = "Lyrics Code Studio V4.1",
    target_bpm: float = 88.0,
    crossfade_beats: float = 8.0,
    lang: str = "ts",
    preset: str = "macro-3d-vscode",
    aspect: str = "9:16",
    fps: int = 60,
    whisper_model_size: str = "large-v3-turbo",
    visual_mode: str = "code3d",
    min_vocal_gap_sec: float = 2.45,
    voice_mode: str = "unified_svc",
    voice_profile: str = "male_warm",
    reference_voice: str | None = None,
    key_mode: str = "single_tonic",
    svc_diffusion_steps: int = 10,
    on_progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    """End-to-end multi-song DSP/SVC mashup builder with single-tonic key locking, Seed-VC neural singing
    voice unification, 8-beat 3-band EQ crossfades, pivot-chord pad glue, and vocal-island verified lyrics.
    """
    ensure_runtime_env()
    if len(specs) < 2:
        raise ValueError("Cần ít nhất 2 bài hát để tạo mashup.")

    def report(stage: str, pct: int, msg: str) -> None:
        logger.info("[%s %d%%] %s", stage, pct, msg)
        if on_progress:
            on_progress(stage, pct, msg)

    project_dir = projects_root / project_id
    project_dir.mkdir(parents=True, exist_ok=True)
    work_dir = project_dir / "chapters_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    sources_cache = cache_dir / "mashup_sources"
    sources_cache.mkdir(parents=True, exist_ok=True)

    (project_dir / "mashup_spec.json").write_text(
        json.dumps(
            {
                "project_id": project_id,
                "title": title,
                "artist": artist,
                "target_bpm": target_bpm,
                "crossfade_beats": crossfade_beats,
                "lang": lang,
                "preset": preset,
                "aspect": aspect,
                "fps": fps,
                "visual_mode": visual_mode,
                "voice_mode": voice_mode,
                "voice_profile": voice_profile,
                "reference_voice": reference_voice,
                "key_mode": key_mode,
                "tracks": [s.to_dict() for s in specs],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # Phase 1: Ingest full audio & cache Demucs stems + LRCLIB references
    ingested: list[dict[str, Any]] = []
    for i, sp in enumerate(specs):
        report("ingest", 5 + i * 7, f"[1/6] Tải & tách vocal ({i + 1}/{len(specs)}): {sp.title}...")
        legacy_dir = sources_cache / _slug(f"{sp.title}-{sp.artist}")
        legacy_meta = legacy_dir / "meta.json"
        use_legacy = False
        if legacy_meta.exists() and (legacy_dir / "master_audio.wav").exists():
            try:
                use_legacy = json.loads(legacy_meta.read_text(encoding="utf-8")).get("source") == sp.source
            except Exception:
                use_legacy = False
        if use_legacy:
            track_dir = legacy_dir
        else:
            src_hash = hashlib.sha1(sp.source.encode("utf-8")).hexdigest()[:8]
            track_dir = sources_cache / f"{_slug(sp.title)}-{src_hash}"
        master_cached = track_dir / "master_audio.wav"
        meta_cached = track_dir / "meta.json"
        cached_ok = False
        if master_cached.exists() and meta_cached.exists():
            md = json.loads(meta_cached.read_text(encoding="utf-8"))
            cached_ok = md.get("source") == sp.source
        if cached_ok:
            allowed = set(MediaInfo.__dataclass_fields__.keys())
            media_info = MediaInfo(**{k: v for k, v in md.items() if k in allowed})
            media_info.master_audio_path = str(master_cached)
            media_info.analysis_16k_path = str(track_dir / "analysis_16k.wav")
        else:
            media_info = ingest_media(sp.source, track_dir, title_hint=sp.title, artist_hint=sp.artist)
            meta_cached.write_text(json.dumps(media_info.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

        voc_wav, inst_wav = separate_vocals(
            master_wav=Path(media_info.master_audio_path),
            cache_dir=cache_dir,
            audio_sha256=media_info.audio_sha256,
            skip_separation=False,
        )
        ref = fetch_chapter_reference(sp, cache_dir=cache_dir)
        ingested.append({"spec": sp, "media": media_info, "vocals": voc_wav, "inst": inst_wav, "ref": ref})

    # Phase 2: Load ONE shared faster-whisper model, locate/slice windows, solve GLOBAL Camelot key chain
    report("chorus", 34, "[2/6] Đang tải mô hình Whisper & phân tích cung nhạc toàn cục...")
    whisper_model, model_tag = _load_whisper_with_fallback(whisper_model_size, prefer_cuda=True)
    logger.info("Shared Whisper loaded for mashup: %s", model_tag)

    sliced_meta: list[dict[str, Any]] = []
    for i, item in enumerate(ingested):
        sp: MashupTrackSpec = item["spec"]
        ref: ReferenceCandidate = item["ref"]
        report("chorus", 36 + i * 4, f"[3/6] Cắt điệp khúc & đo BPM/tone ({i + 1}/{len(ingested)}): {sp.title}...")
        if sp.start_sec is not None:
            win_s = max(0.0, float(sp.start_sec))
            v_info = sf.info(str(item["vocals"]))
            win_e = min(float(v_info.duration), win_s + max(6.0, float(sp.duration_sec or 18.0)))
        else:
            win_s, win_e, _ = locate_chorus_window(sp, item["vocals"], item["inst"], ref, whisper_model)

        # Slice raw stems at 48kHz with 4.8s instrumental overhang on non-final chapters for 8-beat EQ crossfade
        v_full = _read_stereo_resampled(item["vocals"], TARGET_SR)
        i_full = _read_stereo_resampled(item["inst"], TARGET_SR)
        max_len = min(len(v_full), len(i_full))
        s0 = max(0, int(round(win_s * TARGET_SR)))
        s1_v = min(max_len, int(round(win_e * TARGET_SR)))
        extra_tail_n = int(round(7.2 * TARGET_SR)) if i < len(ingested) - 1 else int(round(2.4 * TARGET_SR))
        s1_i = min(max_len, s1_v + extra_tail_n)
        v_slice_core = v_full[s0:s1_v]
        i_slice = i_full[s0:s1_i]
        if len(i_slice) > len(v_slice_core):
            pad_z = np.zeros((len(i_slice) - len(v_slice_core), 2), dtype=np.float32)
            v_slice = np.concatenate([v_slice_core, pad_z], axis=0)
        else:
            v_slice = v_slice_core

        v_raw_p = work_dir / f"ch{i + 1}_vocals_raw.wav"
        i_raw_p = work_dir / f"ch{i + 1}_inst_raw.wav"
        sf.write(str(v_raw_p), v_slice, TARGET_SR, subtype="FLOAT")
        sf.write(str(i_raw_p), i_slice, TARGET_SR, subtype="FLOAT")

        native_bpm, minor_pc, key_label = estimate_key_and_bpm(i_full[s0:s1_v], sr=TARGET_SR)
        sliced_meta.append(
            {
                "spec": sp,
                "ref": ref,
                "win_s": round(win_s, 3),
                "win_e": round(win_e, 3),
                "v_raw_p": v_raw_p,
                "i_raw_p": i_raw_p,
                "v_core_raw_len": len(v_slice_core),
                "native_bpm": native_bpm,
                "native_minor_pc": minor_pc,
                "native_key": key_label,
            }
        )

    native_pcs = [m["native_minor_pc"] for m in sliced_meta]
    if key_mode == "single_tonic":
        tonic_pc, optimal_shifts = solve_single_tonic_key_chain(native_pcs, max_shift=3)
        unified_tonic_key = f"{_PITCH_NAMES[tonic_pc]}m"
        logger.info(
            "Single-tonic harmonic key lock (%s): %s",
            unified_tonic_key,
            " -> ".join(
                f"{m['native_key']}({s:+d}st=>{_PITCH_NAMES[(m['native_minor_pc'] + s) % 12]}m)"
                for m, s in zip(sliced_meta, optimal_shifts)
            ),
        )
    else:
        optimal_shifts = solve_optimal_key_chain(native_pcs, max_shift=2)
        unified_tonic_key = ""
        logger.info(
            "Optimal Camelot key chain: %s",
            " -> ".join(
                f"{m['native_key']}({s:+d}st=>{_PITCH_NAMES[(m['native_minor_pc'] + s) % 12]}m)"
                for m, s in zip(sliced_meta, optimal_shifts)
            ),
        )

    # Compute tempo plans & stretch all 2*N stems in parallel on 4 physical CPU cores
    report("stretch", 49, f"[3/6] Đang căn nhịp & dịch cung nhạc nền về {unified_tonic_key or 'Camelot'} (rubberband HQ, 4 luồng)...")
    chapter_plans: list[dict[str, Any]] = []
    stretch_jobs: list[tuple[Path, Path, float, int, bool]] = []
    for i, (m, shift_st) in enumerate(zip(sliced_meta, optimal_shifts)):
        tempo_ratio, eff_bpm, grid_bpm, is_bridge = compute_natural_tempo_plan(
            native_bpm=m["native_bpm"],
            target_bpm=target_bpm,
            max_stretch_pct=0.10,
        )
        shifted_pc = (m["native_minor_pc"] + shift_st) % 12
        shifted_key_label = f"{_PITCH_NAMES[shifted_pc]}m"
        v_str_p = work_dir / f"ch{i + 1}_vocals.wav"
        i_str_p = work_dir / f"ch{i + 1}_inst.wav"
        vocal_semi = 0 if voice_mode == "unified_svc" else int(shift_st)
        stretch_jobs.append((m["v_raw_p"], v_str_p, tempo_ratio, vocal_semi, True))
        stretch_jobs.append((m["i_raw_p"], i_str_p, tempo_ratio, int(shift_st), False))
        chapter_plans.append(
            {
                "m": m,
                "shift_st": int(shift_st),
                "tempo_ratio": tempo_ratio,
                "eff_bpm": eff_bpm,
                "grid_bpm": grid_bpm,
                "is_bridge": is_bridge,
                "shifted_key_label": shifted_key_label,
                "v_str_p": v_str_p,
                "i_str_p": i_str_p,
            }
        )

    with ThreadPoolExecutor(max_workers=min(4, len(stretch_jobs))) as pool:
        futs = [
            pool.submit(stretch_and_pitch_stem, src_p, dst_p, tr, st, TARGET_SR, is_v)
            for (src_p, dst_p, tr, st, is_v) in stretch_jobs
        ]
        for fut in futs:
            fut.result()

    chapter_raw: list[dict[str, Any]] = []
    for i, plan in enumerate(chapter_plans):
        m = plan["m"]
        shift_st = plan["shift_st"]
        tempo_ratio = plan["tempo_ratio"]
        eff_bpm = plan["eff_bpm"]
        grid_bpm = plan["grid_bpm"]
        is_bridge = plan["is_bridge"]
        shifted_key_label = plan["shifted_key_label"]
        v_str_p = plan["v_str_p"]
        i_str_p = plan["i_str_p"]
        sp = m["spec"]
        ref = m["ref"]

        # Save core vocal slice (without silent overhang) for island transcription & vocal coverage audit
        v_str_np, _ = sf.read(str(v_str_p), dtype="float32", always_2d=True)
        v_core_n = min(len(v_str_np), max(int(0.5 * TARGET_SR), int(round(m["v_core_raw_len"] / max(0.5, tempo_ratio)))))
        v_core_str_np = v_str_np[:v_core_n]
        v_core_str_p = work_dir / f"ch{i + 1}_vocals_core.wav"
        sf.write(str(v_core_str_p), v_core_str_np, TARGET_SR, subtype="FLOAT")
        v_str_dur_ms = int(round(v_core_n * 1000.0 / TARGET_SR))

        # Audio-first vocal-island transcription + LRCLIB/anchor reconciliation (never blind-seed!)
        report("verify", 52 + i * 4, f"[3/6] Kiểm định lời hát theo phổ vocal thực tế ({i + 1}/{len(sliced_meta)}): {sp.title}...")
        ch_asr = _transcribe_island_segments(whisper_model, v_core_str_p, language="vi")
        ref_cands: list[ReferenceCandidate] = []
        if sp.anchor_lyrics:
            ref_cands.append(
                ReferenceCandidate(
                    source="manual_file",
                    track_name=sp.title,
                    artist_name=sp.artist,
                    plain_lyrics="\n".join(sp.anchor_lyrics),
                )
            )
        if ref.lines():
            ref_cands.append(ref)
        ch_ver = reconcile_asr_with_reference(ch_asr, ref_cands, language="vi")

        # Fallback if Whisper islands returned zero segments or dropped an active vocal chunk (>=2.2s uncovered)
        track_lbl = f"{sp.title} - {sp.artist}".strip(" -")
        prelim_uncov_ms, _ = audit_vocal_coverage(v_core_str_np, ch_ver.segments, sr=TARGET_SR)
        asr_dropped_chunk = bool(
            sp.anchor_lyrics
            and (not ch_ver.segments or (prelim_uncov_ms >= 2200 and len(ch_ver.segments) < len(sp.anchor_lyrics)))
        )
        if asr_dropped_chunk:
            logger.warning(
                "[%s] Island ASR incomplete (%d/%d lines, uncovered=%dms); seeding anchor_lyrics for stable-ts forced alignment.",
                sp.title,
                len(ch_ver.segments),
                len(sp.anchor_lyrics),
                prelim_uncov_ms,
            )
            clean_lines = [_clean_vietnamese_punctuation(ln) for ln in sp.anchor_lyrics if ln.strip()]
            weights = [max(4, len(ln)) for ln in clean_lines]
            w_tot = sum(weights)
            seeded: list[LyricSegment] = []
            cur_ms = 200
            usable_ms = max(1200, v_str_dur_ms - 400)
            for li, (ln_txt, lw) in enumerate(zip(clean_lines, weights)):
                dur_l = max(450, int(round(usable_ms * lw / w_tot)))
                end_l = min(v_str_dur_ms - 100, cur_ms + dur_l) if li < len(clean_lines) - 1 else max(cur_ms + 450, v_str_dur_ms - 120)
                toks = ln_txt.split()
                step = max(40, (end_l - cur_ms) // max(1, len(toks)))
                words = [WordTiming(t, cur_ms + ti * step, cur_ms + (ti + 1) * step, 0.90) for ti, t in enumerate(toks)]
                seeded.append(
                    LyricSegment(
                        index=li,
                        start_ms=words[0].start_ms,
                        end_ms=words[-1].end_ms,
                        text=ln_txt,
                        raw_asr_text=ln_txt,
                        words=words,
                        source="reference_verified",
                        match_score=95.0,
                        matched_track=track_lbl,
                        is_english=is_probably_english(ln_txt),
                    )
                )
                cur_ms = min(v_str_dur_ms - 300, end_l + 60)
            ch_ver = VerifiedLyricsResult(
                language="vi",
                segments=seeded,
                identified_tracks=[{"track_name": sp.title, "artist_name": sp.artist}],
                queries_used=[sp.source],
                sources_queried=["lrclib", "manual_anchor_fallback"],
                overall_confidence=95.0,
                verified_line_count=len(seeded),
                total_line_count=len(seeded),
                dropped_hallucinations=0,
            )

        chapter_raw.append(
            {
                "spec": sp,
                "ref": ref,
                "win_s": m["win_s"],
                "win_e": m["win_e"],
                "native_bpm": m["native_bpm"],
                "effective_bpm": eff_bpm,
                "grid_bpm": grid_bpm,
                "tempo_ratio": tempo_ratio,
                "is_tempo_bridge": is_bridge,
                "native_key": m["native_key"],
                "shifted_key": shifted_key_label,
                "native_minor_pc": m["native_minor_pc"],
                "pitch_shift_semitones": shift_st,
                "v_str_p": v_str_p,
                "v_core_str_p": v_core_str_p,
                "v_core_str_np": v_core_str_np,
                "i_str_p": i_str_p,
                "verified": ch_ver,
            }
        )

    del whisper_model
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass

    # Phase 3: Per-chapter forced alignment via stable-ts + 40ms vocal onset snap + coverage audit
    chapter_arrays: list[dict[str, Any]] = []
    for i, ch in enumerate(chapter_raw):
        sp = ch["spec"]
        report("align", 68 + i * 4, f"[4/6] Căn chỉnh từng từ chuẩn stable-ts ({i + 1}/{len(chapter_raw)}): {sp.title}...")
        v_np, _ = sf.read(str(ch["v_str_p"]), dtype="float32", always_2d=True)
        i_np, _ = sf.read(str(ch["i_str_p"]), dtype="float32", always_2d=True)
        v_core_dur_ms = int(round(len(ch["v_core_str_np"]) * 1000.0 / TARGET_SR))
        segs = align_verified_lyrics(
            vocals_wav=ch["v_core_str_p"],
            verified_segments=ch["verified"].segments,
            duration_ms=v_core_dur_ms,
            language="vi",
            use_stable_ts=True,
        )
        track_lbl = f"{sp.title} - {sp.artist}".strip(" -")
        for s in segs:
            s.text = _clean_vietnamese_punctuation(s.text)
            s.matched_track = track_lbl
        if segs and ch["v_core_str_np"].size > 0:
            mono_tail = ch["v_core_str_np"].mean(axis=1) if ch["v_core_str_np"].ndim == 2 else ch["v_core_str_np"]
            hop_t = max(1, int(TARGET_SR * 0.02))
            n_ft = len(mono_tail) // hop_t
            if n_ft >= 10:
                rms_t = np.sqrt(np.mean(mono_tail[: n_ft * hop_t].reshape(n_ft, hop_t) ** 2, axis=1) + 1e-12)
                db_t = 20.0 * np.log10(rms_t + 1e-9)
                thr_t = max(-34.0, float(np.percentile(db_t, 98)) - 21.0)
                idx_end = min(n_ft - 1, max(0, segs[-1].end_ms // 20))
                # Bridge a tiny breath dip (<= 260ms) into the sustained final vowel decay (<= 1800ms)
                scan = idx_end
                gap_limit = min(n_ft, idx_end + 13)
                while scan < gap_limit and db_t[scan] < thr_t:
                    scan += 1
                if scan < gap_limit:
                    tail_end = scan
                    tail_limit = min(n_ft, scan + 90)
                    while tail_end < tail_limit and db_t[tail_end] >= thr_t:
                        tail_end += 1
                    new_end_ms = min(v_core_dur_ms, tail_end * 20)
                    if new_end_ms > segs[-1].end_ms and (new_end_ms - segs[-1].end_ms) <= 1800:
                        segs[-1].end_ms = new_end_ms
                        if segs[-1].words:
                            segs[-1].words[-1].end_ms = max(segs[-1].words[-1].end_ms, new_end_ms)
        uncov_ms, cov_ok = audit_vocal_coverage(ch["v_core_str_np"], segs, sr=TARGET_SR)
        logger.info(
            "[%s] Lyrics aligned: %d lines | uncoveredVocalMs=%d | coverageOk=%s | key=%s->%s (%+dst)",
            sp.title,
            len(segs),
            uncov_ms,
            cov_ok,
            ch["native_key"],
            ch["shifted_key"],
            ch["pitch_shift_semitones"],
        )

        ch_fn = derive_chapter_function_name(sp.title, lang=lang)
        chapter_arrays.append(
            {
                "vocals": v_np,
                "inst": i_np,
                "segments": segs,
                "effective_bpm": ch["effective_bpm"],
                "grid_bpm": ch["grid_bpm"],
                "is_tempo_bridge": ch["is_tempo_bridge"],
                "title": sp.title,
                "meta": {
                    "title": sp.title,
                    "artist": sp.artist,
                    "function_name": ch_fn,
                    "source_url": sp.source,
                    "source_trim_start_sec": ch["win_s"],
                    "source_trim_end_sec": ch["win_e"],
                    "native_bpm": ch["native_bpm"],
                    "effective_bpm": ch["effective_bpm"],
                    "tempo_ratio": ch["tempo_ratio"],
                    "is_tempo_bridge": ch["is_tempo_bridge"],
                    "native_key": ch["native_key"],
                    "shifted_key": ch["shifted_key"],
                    "native_minor_pc": ch["native_minor_pc"],
                    "pitch_shift_semitones": ch["pitch_shift_semitones"],
                    "verified_lines": sum(1 for s in segs if s.source != "asr"),
                    "total_lines": len(segs),
                    "uncovered_vocal_ms": uncov_ms,
                    "coverage_ok": cov_ok,
                },
            }
        )

    gc.collect()

    # Phase 3.5: Zero-shot singing voice unification (Seed-VC + harmonic-locked octave folding + LTAS + shared plate reverb)
    from .vocal_unifier import release_svc_engine, unify_mashup_chapter_vocals

    report("svc", 81, f"[4.5/6] Đồng nhất 1 giọng hát duy nhất ({voice_mode}/{voice_profile}, key={unified_tonic_key or 'camelot'})...")
    unified_cores, svc_report = unify_mashup_chapter_vocals(
        chapter_vocals_core_48k=[ch["v_core_str_np"] for ch in chapter_raw],
        chapter_metas=[ca["meta"] for ca in chapter_arrays],
        harmonic_shifts=[ch["pitch_shift_semitones"] for ch in chapter_raw],
        cache_dir=cache_dir,
        voice_mode=voice_mode,
        voice_profile=voice_profile,
        reference_voice_path=reference_voice,
        diffusion_steps=svc_diffusion_steps,
        on_progress=report,
    )
    release_svc_engine()

    per_f0 = svc_report.get("perChapterMedianF0Hz") or [0.0] * len(chapter_arrays)
    per_cent = svc_report.get("perChapterCentroidHz") or [0.0] * len(chapter_arrays)
    for i, (ca, u_core) in enumerate(zip(chapter_arrays, unified_cores)):
        v_buf = np.zeros_like(ca["vocals"], dtype=np.float32)
        copy_n = min(len(v_buf), len(u_core))
        v_buf[:copy_n] = u_core[:copy_n]
        ca["vocals"] = v_buf
        ca["meta"]["vocal_median_f0_hz"] = float(per_f0[i]) if i < len(per_f0) else 0.0
        ca["meta"]["spectral_centroid_hz"] = float(per_cent[i]) if i < len(per_cent) else 0.0
        if voice_mode == "unified_svc":
            # Also save unified vocal core for inspection/metrics
            sf.write(str(work_dir / f"ch{i + 1}_vocals_unified_core.wav"), u_core, TARGET_SR, subtype="FLOAT")

    gc.collect()

    # Phase 4: 8-beat 3-band EQ crossfade + ambient pivot-chord pad + -14 LUFS mastering
    report("mix", 84, "[5/6] Đang hòa âm 4 chương (8-beat 3-band EQ + Pivot-Chord Pad + -14 LUFS)...")
    mix = mix_stem_aware_mashup(
        chapter_arrays=chapter_arrays,
        sr=TARGET_SR,
        target_bpm=target_bpm,
        crossfade_beats=crossfade_beats,
        target_lufs=-14.0,
        min_vocal_gap_sec=min_vocal_gap_sec,
    )

    master_wav = project_dir / "master_audio.wav"
    vocals_mashup_wav = project_dir / "vocals_mashup.wav"
    inst_mashup_wav = project_dir / "no_vocals_mashup.wav"
    analysis_16k_wav = project_dir / "analysis_16k.wav"

    sf.write(str(master_wav), mix["master"], TARGET_SR, subtype="PCM_16")
    sf.write(str(vocals_mashup_wav), mix["vocals"], TARGET_SR, subtype="FLOAT")
    sf.write(str(inst_mashup_wav), mix["inst"], TARGET_SR, subtype="FLOAT")
    _write_analysis_16k(master_wav, analysis_16k_wav)

    # Phase 5: Beat analysis on unified mashup instrumental & compile AST + JIZURA
    report("transpile", 92, "[6/6] Đang phân tích lưới nhịp tổng & biên dịch Multi-Function Code AST...")
    beats = analyze_beats(
        no_vocals_wav=inst_mashup_wav,
        master_wav=master_wav,
        fps=fps,
        duration_ms=mix["duration_ms"],
    )

    unified_segs: list[LyricSegment] = mix["segments"]
    ver_cnt = sum(1 for s in unified_segs if s.source != "asr")
    tot_cnt = len(unified_segs)
    overall_conf = (sum(s.match_score for s in unified_segs if s.source != "asr") / ver_cnt) if ver_cnt else 45.0

    chapters_info: list[dict[str, Any]] = []
    for ct in mix["chapter_timings"]:
        m = ct["meta"]
        info = MashupChapterInfo(
            chapter_index=ct["chapter_index"],
            title=m["title"],
            artist=m["artist"],
            function_name=m["function_name"],
            source_url=m["source_url"],
            source_trim_start_sec=m["source_trim_start_sec"],
            source_trim_end_sec=m["source_trim_end_sec"],
            native_bpm=m["native_bpm"],
            effective_bpm=m["effective_bpm"],
            tempo_ratio=m["tempo_ratio"],
            is_tempo_bridge=m["is_tempo_bridge"],
            native_key=m["native_key"],
            native_minor_pc=m["native_minor_pc"],
            pitch_shift_semitones=m["pitch_shift_semitones"],
            mashup_start_ms=ct["mashup_start_ms"],
            mashup_end_ms=ct["mashup_end_ms"],
            vocal_start_ms=ct["vocal_start_ms"],
            vocal_end_ms=ct["vocal_end_ms"],
            verified_lines=m["verified_lines"],
            total_lines=m["total_lines"],
            shifted_key=m["shifted_key"],
            uncovered_vocal_ms=m["uncovered_vocal_ms"],
            coverage_ok=m["coverage_ok"],
            vocal_median_f0_hz=float(m.get("vocal_median_f0_hz") or 0.0),
            spectral_centroid_hz=float(m.get("spectral_centroid_hz") or 0.0),
        )
        chapters_info.append(info.to_dict())

    verified_result = VerifiedLyricsResult(
        language="vi",
        segments=unified_segs,
        identified_tracks=[{"track_name": c["title"], "artist_name": c["artist"]} for c in chapters_info],
        queries_used=[s.source for s in specs],
        sources_queried=["lrclib", "htdemucs", "faster-whisper", "stable-ts", "seed-vc-44k"] if voice_mode == "unified_svc" else ["lrclib", "htdemucs", "faster-whisper", "stable-ts"],
        overall_confidence=overall_conf,
        verified_line_count=ver_cnt,
        total_line_count=tot_cnt,
        dropped_hallucinations=0,
    )

    audio_sha = _sha256_file(master_wav)
    media_meta = MediaInfo(
        source="mashup",
        is_url=False,
        title=title,
        artist=artist,
        track=title,
        description=" × ".join(s.title for s in specs),
        hashtags=[],
        duration_ms=mix["duration_ms"],
        master_audio_path=str(master_wav),
        analysis_16k_path=str(analysis_16k_wav),
        audio_sha256=audio_sha,
        source_url=specs[0].source,
    )

    fx_cfg = {
        "visualMode": visual_mode,
        "targetFps": fps,
        "cameraMode": "congabuon-gimbal",
        "entranceMode": "congabuon-flow",
        "lyricStageMode": "pure-macro-code",
        "showLineNumbers": True,
        "showInterludeBar": True,
        "showReflection": True,
    }
    project_json = build_project_json(
        project_id=project_id,
        meta=media_meta,
        verified=verified_result,
        beats=beats,
        lang=lang,
        preset=preset,
        aspect=aspect,
        fps=fps,
        fx_config=fx_cfg,
        chapters=chapters_info,
    )

    clash_count = sum(1 for tr in mix["transitions"] if float(tr.get("camelotCost", 0.0)) >= 8.0)
    mashup_report = {
        "projectId": project_id,
        "title": title,
        "targetBpm": target_bpm,
        "detectedMashupBpm": round(beats.bpm, 1),
        "sampleRate": TARGET_SR,
        "durationMs": mix["duration_ms"],
        "durationSec": round(mix["duration_ms"] / 1000.0, 2),
        "integratedLufs": mix["integrated_lufs"],
        "peakLinear": mix["peak_linear"],
        "peakDbtp": mix["peak_dbtp"],
        "rubberbandUsed": _ffmpeg_has_rubberband(),
        "keyMode": key_mode,
        "unifiedTonicKey": unified_tonic_key or (chapters_info[0]["shifted_key"] if chapters_info else ""),
        "keyChain": " -> ".join(c["shifted_key"] for c in chapters_info),
        "camelotClashCount": clash_count,
        "voiceMode": voice_mode,
        "voiceProfile": voice_profile,
        "referenceVoiceLabel": svc_report.get("referenceLabel"),
        "f0SpreadSemitones": svc_report.get("f0SpreadSemitones"),
        "spectralCentroidSpreadHz": svc_report.get("spectralCentroidSpreadHz"),
        "speakerCosineSimilarityMin": svc_report.get("speakerCosineSimilarityMin"),
        "speakerCosineSimilarityMean": svc_report.get("speakerCosineSimilarityMean"),
        "vocalUnification": svc_report,
        "verifiedLines": ver_cnt,
        "totalLines": tot_cnt,
        "loadingInterludeCount": len((project_json.get("fxPlan") or {}).get("interludes") or []),
        "chapters": chapters_info,
        "transitions": mix["transitions"],
    }

    (project_dir / "meta.json").write_text(json.dumps(media_meta.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    (project_dir / "mashup_report.json").write_text(json.dumps(mashup_report, ensure_ascii=False, indent=2), encoding="utf-8")
    (project_dir / "verification_report.json").write_text(json.dumps(verified_result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    (project_dir / "project.json").write_text(json.dumps(project_json, ensure_ascii=False, indent=2), encoding="utf-8")

    jz_data = project_json_to_jizura(project_json, refresh_lyrics=True)
    jz_data["style"] = "noir"
    jz_data["mood"] = "emotional"
    jz_data["extra"] = False
    jz_data["extra2"] = False
    jz_data["kinetic"] = False
    jz_data["horror"] = False
    jz_data["wa"] = False
    jz_data.setdefault("_studioMeta", {})["visualMode"] = visual_mode
    (project_dir / "jizura_project.json").write_text(json.dumps(jz_data, ensure_ascii=False, indent=2), encoding="utf-8")

    (project_dir / "lyrics_verified.lrc").write_text(export_lrc(unified_segs), encoding="utf-8")
    (project_dir / "lyrics_verified.srt").write_text(export_srt(unified_segs), encoding="utf-8")
    (project_dir / "stems.json").write_text(
        json.dumps({"vocals": str(vocals_mashup_wav), "no_vocals": str(inst_mashup_wav)}, indent=2),
        encoding="utf-8",
    )

    report(
        "done",
        100,
        f"Hoàn tất mashup V3 {len(specs)} bài ({mix['duration_ms']/1000:.2f}s, {mix['integrated_lufs']:.1f} LUFS, key={mashup_report['keyChain']}, F0_spread={svc_report.get('f0SpreadSemitones')}st, {ver_cnt}/{tot_cnt} dòng xác thực)!",
    )
    return project_json
