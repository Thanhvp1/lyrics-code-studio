from __future__ import annotations

import contextlib
import gc
import hashlib
import logging
import math
import os
import subprocess
import sys
import types
from pathlib import Path
from typing import Any, Iterator

import librosa
import numpy as np
import soundfile as sf
import yaml
from scipy.signal import butter, resample_poly, sosfiltfilt

logger = logging.getLogger(__name__)

SVC_SR = 44100
TARGET_SR = 48000
SEED_VC_REPO_URL = "https://github.com/Plachtaa/seed-vc.git"
SEED_VC_HF_REPO = "Plachta/Seed-VC"
SEED_VC_CKPT = "DiT_seed_v2_uvit_whisper_base_f0_44k_bigvgan_pruned_ft_ema_v2.pth"
SEED_VC_CFG = "config_dit_mel_seed_uvit_whisper_base_f0_44k.yml"
RMVPE_HF_REPO = "lj1995/VoiceConversionWebUI"
RMVPE_FILE = "rmvpe.pt"
CAMPPLUS_HF_REPO = "funasr/campplus"
CAMPPLUS_FILE = "campplus_cn_common.bin"

_ENGINE_SINGLETON: SeedVCSingingEngine | None = None


@contextlib.contextmanager
def _torch_load_weights_only_false() -> Iterator[None]:
    """Allow legacy PyTorch checkpoint dicts to load under PyTorch >= 2.6."""
    import torch

    orig_load = torch.load

    def _patched_load(*args: Any, **kwargs: Any) -> Any:
        kwargs.setdefault("weights_only", False)
        return orig_load(*args, **kwargs)

    torch.load = _patched_load  # type: ignore[assignment]
    try:
        yield
    finally:
        torch.load = orig_load  # type: ignore[assignment]


def _ensure_dac_stub() -> None:
    """Stub unused dac.nn.quantize so Seed-VC imports cleanly without descript-audio-codec (numpy<2 pin)."""
    if "dac.nn.quantize" in sys.modules:
        return
    try:
        import dac.nn.quantize  # type: ignore  # noqa: F401

        return
    except Exception:
        pass
    dac_mod = types.ModuleType("dac")
    dac_nn_mod = types.ModuleType("dac.nn")
    dac_q_mod = types.ModuleType("dac.nn.quantize")
    dac_q_mod.VectorQuantize = None  # type: ignore[attr-defined]
    dac_nn_mod.quantize = dac_q_mod  # type: ignore[attr-defined]
    dac_mod.nn = dac_nn_mod  # type: ignore[attr-defined]
    sys.modules["dac"] = dac_mod
    sys.modules["dac.nn"] = dac_nn_mod
    sys.modules["dac.nn.quantize"] = dac_q_mod


def _ensure_torch_compat_shims() -> None:
    """Provide no-op torch.jit.script shim when running on PyTorch builds where it was removed."""
    import torch

    if not hasattr(torch.jit, "script"):
        torch.jit.script = lambda fn, *args, **kwargs: fn  # type: ignore[attr-defined]


def _resolve_seed_vc_dir(cache_dir: Path) -> Path:
    candidates = [
        Path("/home/antigravity/vendor/seed-vc"),
        Path(__file__).resolve().parents[3] / "vendor" / "seed-vc",
        cache_dir / "seed_vc_repo",
    ]
    for cand in candidates:
        if (cand / "modules" / "commons.py").is_file():
            return cand
    target = cache_dir / "seed_vc_repo"
    target.parent.mkdir(parents=True, exist_ok=True)
    logger.info("Cloning Plachtaa/seed-vc into %s ...", target)
    res = subprocess.run(
        ["git", "clone", "--depth", "1", SEED_VC_REPO_URL, str(target)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        raise RuntimeError(f"Failed to clone Seed-VC repo: {res.stderr[-600:]}")
    return target


def _to_mono_float(audio: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 2:
        return arr.mean(axis=1)
    return arr


def _ensure_stereo(audio: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        return np.stack([arr, arr], axis=1)
    if arr.shape[1] == 1:
        return np.repeat(arr, 2, axis=1)
    return arr[:, :2]


def _resample_audio(audio: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    if int(orig_sr) == int(target_sr):
        return np.asarray(audio, dtype=np.float32)
    g = math.gcd(int(orig_sr), int(target_sr))
    up = int(target_sr) // g
    down = int(orig_sr) // g
    if audio.ndim == 1:
        return resample_poly(audio, up, down).astype(np.float32)
    return resample_poly(audio, up, down, axis=0).astype(np.float32)


def deroom_vocal_for_svc(audio_48k: np.ndarray, sr: int = TARGET_SR) -> np.ndarray:
    """Apply 95Hz HPF, 12kHz LPF, and soft downward expansion so old reverb tails don't smear SVC encoders."""
    mono = _to_mono_float(audio_48k)
    if len(mono) < sr // 10:
        return mono.copy()
    nyq = 0.5 * sr
    sos_hp = butter(2, min(0.45, 95.0 / nyq), btype="highpass", output="sos")
    sos_lp = butter(2, min(0.45, 12000.0 / nyq), btype="lowpass", output="sos")
    y = sosfiltfilt(sos_hp, mono.astype(np.float64))
    y = sosfiltfilt(sos_lp, y)

    hop = max(1, int(sr * 0.01))
    n_f = len(y) // hop
    if n_f >= 10:
        env = np.sqrt(np.mean(y[: n_f * hop].reshape(n_f, hop) ** 2, axis=1) + 1e-12)
        env_db = 20.0 * np.log10(env + 1e-9)
        peak_db = float(np.percentile(env_db, 98))
        thr_db = max(-48.0, peak_db - 26.0)
        gain_f = np.ones(n_f, dtype=np.float64)
        below = env_db < thr_db
        gain_f[below] = np.power(10.0, np.maximum(-24.0, (env_db[below] - thr_db) * 0.9) / 20.0)
        # Smooth envelope gain to avoid pumping clicks
        k = np.hanning(7)
        k /= np.sum(k)
        gain_f = np.convolve(np.pad(gain_f, (3, 3), mode="edge"), k, mode="valid")
        gain_s = np.interp(np.arange(len(y)), (np.arange(n_f) + 0.5) * hop, gain_f)
        y *= gain_s

    peak = float(np.max(np.abs(y)))
    if peak > 0.95:
        y *= 0.95 / peak
    return y.astype(np.float32)


def extract_clean_reference_excerpt(
    vocal_audio: np.ndarray,
    sr: int,
    target_dur_sec: float = 7.5,
    out_sr: int = SVC_SR,
) -> np.ndarray:
    """Pick the highest-energy clean singing span (<=7.5s) for Seed-VC prompt conditioning."""
    cleaned = deroom_vocal_for_svc(vocal_audio, sr=sr)
    win_n = int(round(target_dur_sec * sr))
    if len(cleaned) <= win_n:
        excerpt = cleaned
    else:
        hop = max(1, int(sr * 0.25))
        n_steps = max(1, (len(cleaned) - win_n) // hop + 1)
        best_score = -1.0
        best_s = 0
        for idx in range(n_steps):
            s0 = idx * hop
            seg = cleaned[s0 : s0 + win_n]
            sub_h = max(1, int(sr * 0.05))
            n_sub = len(seg) // sub_h
            if n_sub < 10:
                continue
            rms = np.sqrt(np.mean(seg[: n_sub * sub_h].reshape(n_sub, sub_h) ** 2, axis=1) + 1e-12)
            active_frac = float(np.mean(rms > max(0.015, float(np.percentile(rms, 95)) * 0.12)))
            energy = float(np.percentile(rms, 75))
            score = energy * (0.4 + 0.6 * active_frac)
            if score > best_score:
                best_score = score
                best_s = s0
        excerpt = cleaned[best_s : best_s + win_n]

    y_out = _resample_audio(excerpt, sr, out_sr)
    # Apply gentle 30ms fade edges
    fade_n = min(len(y_out) // 4, int(round(0.03 * out_sr)))
    if fade_n > 2:
        y_out[:fade_n] *= np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
        y_out[-fade_n:] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)
    peak = float(np.max(np.abs(y_out)))
    if peak > 1e-4:
        y_out = y_out * (0.85 / peak)
    return y_out.astype(np.float32)


def compute_harmonic_locked_f0(
    f0_hz: np.ndarray,
    shift_harmonic: int,
    ref_median_f0_hz: float,
    min_gap_frames: int = 18,
) -> tuple[np.ndarray, list[int]]:
    """Shift F0 strictly by integer `shift_harmonic` semitones (0.00 cents error vs beat),
    then fold each contiguous vocal phrase by an integer octave multiple k in {-1, 0, +1}
    so all singers and male/female duets sit inside the target singer's natural tessitura.
    """
    out = np.asarray(f0_hz, dtype=np.float64).copy()
    voiced = out > 1.0
    if not np.any(voiced):
        return out.astype(np.float32), []

    # Step 1: exact harmonic key lock
    out[voiced] *= 2.0 ** (float(shift_harmonic) / 12.0)

    # Step 2: partition voiced frames into phrase clusters bridging short consonant dips
    v_idx = np.flatnonzero(voiced)
    clusters: list[tuple[int, int]] = []
    c_start = int(v_idx[0])
    c_prev = int(v_idx[0])
    for idx in v_idx[1:]:
        idx_i = int(idx)
        if idx_i - c_prev > min_gap_frames:
            clusters.append((c_start, c_prev + 1))
            c_start = idx_i
        c_prev = idx_i
    clusters.append((c_start, c_prev + 1))

    target_hz = max(60.0, float(ref_median_f0_hz))
    chosen_octs: list[int] = []
    prev_oct = 0

    for s_i, e_i in clusters:
        seg = out[s_i:e_i]
        seg_v = seg > 1.0
        n_v = int(np.sum(seg_v))
        if n_v < 8:
            oct_k = prev_oct
        else:
            phrase_med = float(np.median(seg[seg_v]))
            oct_k = min(
                (-1, 0, 1),
                key=lambda k: abs(math.log2(max(1e-6, phrase_med * (2.0 ** k)) / target_hz)),
            )
            prev_oct = oct_k
        if oct_k != 0:
            seg[seg_v] *= 2.0 ** oct_k
            out[s_i:e_i] = seg
        chosen_octs.append(int(oct_k))

    return out.astype(np.float32), chosen_octs


def _vocal_gate_mask(source_core_48k: np.ndarray, sr: int = TARGET_SR) -> np.ndarray:
    """Build a smooth 25ms-attack / 90ms-release activity gate preserving dead-silent rests."""
    mono = _to_mono_float(source_core_48k)
    n = len(mono)
    if n < sr // 20:
        return np.ones(n, dtype=np.float32)
    hop = max(1, int(sr * 0.01))
    n_f = max(1, (n + hop - 1) // hop)
    padded = np.zeros(n_f * hop, dtype=np.float32)
    padded[:n] = mono
    rms = np.sqrt(np.mean(padded.reshape(n_f, hop) ** 2, axis=1) + 1e-12)
    rms_db = 20.0 * np.log10(rms + 1e-9)
    open_mask = (rms_db >= -47.0).astype(np.float32)
    # Dilate active frames slightly so breaths and soft consonants are never clipped
    dil = np.convolve(open_mask, np.ones(15, dtype=np.float32), mode="same") > 0.0
    target = dil.astype(np.float32)
    # Attack 25ms (~2.5 frames), release 90ms (~9 frames)
    att = math.exp(-1.0 / 2.5)
    rel = math.exp(-1.0 / 9.0)
    smooth = np.zeros(n_f, dtype=np.float32)
    cur = 0.0
    for i in range(n_f):
        t_val = float(target[i])
        coeff = att if t_val > cur else rel
        cur = coeff * cur + (1.0 - coeff) * t_val
        smooth[i] = cur
    return np.interp(np.arange(n), (np.arange(n_f) + 0.5) * hop, smooth).astype(np.float32)


def compute_ltas_profile_db(audio: np.ndarray, sr: int = TARGET_SR, n_fft: int = 2048, hop: int = 512) -> np.ndarray:
    """Compute active-frame Long-Term Average Spectrum (dB) over 1/3-octave smoothed magnitude."""
    mono = _to_mono_float(audio)
    if len(mono) < n_fft:
        mono = np.pad(mono, (0, n_fft - len(mono)))
    stft_mag = np.abs(librosa.stft(mono, n_fft=n_fft, hop_length=hop, window="hann"))
    frame_rms = np.sqrt(np.mean(stft_mag ** 2, axis=0) + 1e-12)
    thr = max(float(np.percentile(frame_rms, 95)) * 0.14, 1e-5)
    active = frame_rms >= thr
    if np.sum(active) < 3:
        active = np.ones(stft_mag.shape[1], dtype=bool)
    avg_mag = np.mean(stft_mag[:, active], axis=1) + 1e-9
    mag_db = 20.0 * np.log10(avg_mag)
    return _smooth_third_octave(mag_db, sr=sr, n_fft=n_fft)


def _smooth_third_octave(curve_db: np.ndarray, sr: int, n_fft: int) -> np.ndarray:
    freqs = np.linspace(0.0, 0.5 * sr, len(curve_db))
    out = curve_db.copy().astype(np.float64)
    # 1/3-octave ratio = 2^(1/6) half-width
    hi_r = 2.0 ** (1.0 / 6.0)
    lo_r = 1.0 / hi_r
    for i in range(1, len(freqs)):
        f = freqs[i]
        if f < 40.0:
            continue
        b0 = max(1, int(np.searchsorted(freqs, f * lo_r)))
        b1 = min(len(freqs), max(b0 + 1, int(np.searchsorted(freqs, f * hi_r))))
        out[i] = float(np.mean(curve_db[b0:b1]))
    return out


def match_ltas_spectral_envelope(
    vocal_audio: np.ndarray,
    target_ltas_db: np.ndarray,
    sr: int = TARGET_SR,
    max_gain_db: float = 4.5,
    n_fft: int = 2048,
    hop: int = 512,
) -> np.ndarray:
    """Apply smooth 1/3-octave zero-phase STFT EQ matching to align vocal brightness/timbre across chapters."""
    mono = _to_mono_float(vocal_audio)
    orig_len = len(mono)
    if orig_len < n_fft:
        return mono.copy()

    src_ltas_db = compute_ltas_profile_db(mono, sr=sr, n_fft=n_fft, hop=hop)
    freqs = np.linspace(0.0, 0.5 * sr, len(src_ltas_db))

    # Align midband average level (350..3200 Hz) so LTAS focuses purely on timbre slope, not overall volume
    mid_mask = (freqs >= 350.0) & (freqs <= 3200.0)
    src_mid = float(np.mean(src_ltas_db[mid_mask]))
    tgt_mid = float(np.mean(target_ltas_db[mid_mask]))
    diff_db = (target_ltas_db - tgt_mid) - (src_ltas_db - src_mid)
    diff_db = _smooth_third_octave(diff_db, sr=sr, n_fft=n_fft)
    diff_db = np.clip(diff_db, -max_gain_db, max_gain_db)

    # Zero correction below 110Hz and smooth roll-off above 9.5kHz
    weight = np.ones_like(freqs)
    lo_band = freqs < 160.0
    weight[lo_band] = np.clip((freqs[lo_band] - 110.0) / 50.0, 0.0, 1.0)
    hi_band = freqs > 8500.0
    weight[hi_band] = np.clip((10500.0 - freqs[hi_band]) / 2000.0, 0.0, 1.0)
    gain_lin = np.power(10.0, (diff_db * weight) / 20.0).astype(np.float32)

    spec = librosa.stft(mono, n_fft=n_fft, hop_length=hop, window="hann")
    spec *= gain_lin[:, None]
    out = librosa.istft(spec, hop_length=hop, window="hann", length=orig_len).astype(np.float32)

    # Preserve input active RMS
    in_rms = float(np.sqrt(np.mean(mono * mono) + 1e-12))
    out_rms = float(np.sqrt(np.mean(out * out) + 1e-12))
    if out_rms > 1e-6:
        out *= in_rms / out_rms
    return np.clip(out, -0.99, 0.99).astype(np.float32)


def _build_plate_reverb_ir(sr: int = TARGET_SR, rt60_sec: float = 0.85, pre_delay_ms: float = 22.0) -> np.ndarray:
    """Deterministic stereo synthetic plate reverb IR (220Hz-5.5kHz bandpass diffuse tail)."""
    rng = np.random.default_rng(20261222)
    ir_len = int(round(sr * (rt60_sec + pre_delay_ms / 1000.0)))
    pre_n = int(round(sr * pre_delay_ms / 1000.0))
    t = np.arange(max(1, ir_len - pre_n), dtype=np.float64) / float(sr)
    decay = np.exp(-6.9078 * t / max(0.2, rt60_sec))
    attack = 1.0 - np.exp(-t / 0.015)

    ir = np.zeros((ir_len, 2), dtype=np.float64)
    ir[pre_n:, 0] = rng.standard_normal(len(t)) * decay * attack
    ir[pre_n:, 1] = rng.standard_normal(len(t)) * decay * attack
    # Subtle decorrelated early reflections
    for delay_ms, gain, pan in ((26.0, 0.38, -0.55), (39.0, 0.30, 0.50), (54.0, 0.24, -0.25), (71.0, 0.18, 0.35)):
        idx = int(round(sr * delay_ms / 1000.0))
        if idx < ir_len:
            ir[idx, 0] += gain * (0.5 - 0.5 * pan)
            ir[idx, 1] += gain * (0.5 + 0.5 * pan)

    nyq = 0.5 * sr
    sos_bp = butter(2, [min(0.45, 220.0 / nyq), min(0.45, 5500.0 / nyq)], btype="bandpass", output="sos")
    ir = sosfiltfilt(sos_bp, ir, axis=0)
    rms = float(np.sqrt(np.mean(ir * ir) + 1e-12))
    ir /= max(1e-6, rms)
    return ir.astype(np.float32)


def apply_shared_studio_vocal_chain(
    vocal_48k: np.ndarray,
    sr: int = TARGET_SR,
    target_active_rms_db: float = -18.5,
    reverb_gain_db: float = -21.5,
) -> np.ndarray:
    """Gentle 3:1 soft-knee compression, subtle warmth, level match, and shared stereo plate reverb."""
    mono = _to_mono_float(vocal_48k).astype(np.float64)
    n = len(mono)
    if n < sr // 20:
        return _ensure_stereo(mono)

    # 1. Active RMS normalization before bus compression
    hop = max(1, int(sr * 0.02))
    n_f = max(1, n // hop)
    rms_f = np.sqrt(np.mean(mono[: n_f * hop].reshape(n_f, hop) ** 2, axis=1) + 1e-12)
    rms_db_f = 20.0 * np.log10(rms_f + 1e-9)
    active_f = rms_db_f >= max(-42.0, float(np.percentile(rms_db_f, 95)) - 20.0)
    cur_active_rms = float(np.sqrt(np.mean(rms_f[active_f] ** 2) + 1e-12)) if np.any(active_f) else 0.05
    tgt_rms = float(10.0 ** (target_active_rms_db / 20.0))
    mono *= min(6.0, max(0.15, tgt_rms / max(1e-5, cur_active_rms)))

    # 2. Gentle 3:1 soft-knee bus compressor
    comp_env = np.sqrt(np.mean(mono[: n_f * hop].reshape(n_f, hop) ** 2, axis=1) + 1e-12)
    comp_db = 20.0 * np.log10(comp_env + 1e-9)
    thr_db = -18.0
    knee_db = 6.0
    ratio = 3.0
    gr_db = np.zeros_like(comp_db)
    over = comp_db - thr_db
    knee_mask = (over > -0.5 * knee_db) & (over < 0.5 * knee_db)
    above_mask = over >= 0.5 * knee_db
    slope = (1.0 / ratio) - 1.0
    gr_db[knee_mask] = slope * ((over[knee_mask] + 0.5 * knee_db) ** 2) / (2.0 * knee_db)
    gr_db[above_mask] = slope * over[above_mask]
    # Smooth gain reduction
    sm_k = np.hanning(9)
    sm_k /= np.sum(sm_k)
    gr_db = np.convolve(np.pad(gr_db, (4, 4), mode="edge"), sm_k, mode="valid")
    gr_lin = np.interp(np.arange(n), (np.arange(n_f) + 0.5) * hop, np.power(10.0, gr_db / 20.0))
    mono *= gr_lin

    # 3. Subtle analog saturation warmth (drive=1.08) + re-match active RMS
    mono = np.tanh(mono * 1.08) / math.tanh(1.08)
    rms_f2 = np.sqrt(np.mean(mono[: n_f * hop].reshape(n_f, hop) ** 2, axis=1) + 1e-12)
    cur_active_rms2 = float(np.sqrt(np.mean(rms_f2[active_f] ** 2) + 1e-12)) if np.any(active_f) else tgt_rms
    mono *= min(4.0, max(0.25, tgt_rms / max(1e-5, cur_active_rms2)))

    # 4. Shared Stereo Plate Reverb (-21.5 dB wet)
    ir = _build_plate_reverb_ir(sr=sr, rt60_sec=0.85, pre_delay_ms=22.0)
    wet = np.zeros((n, 2), dtype=np.float32)
    fft_n = 1 << int(math.ceil(math.log2(n + len(ir))))
    X = np.fft.rfft(mono.astype(np.float32), n=fft_n)
    for ch in range(2):
        H = np.fft.rfft(ir[:, ch], n=fft_n)
        conv = np.fft.irfft(X * H, n=fft_n)[:n]
        wet[:, ch] = conv.astype(np.float32)

    dry_rms = float(np.sqrt(np.mean(mono * mono) + 1e-12))
    wet_rms = float(np.sqrt(np.mean(wet * wet) + 1e-12))
    if wet_rms > 1e-6:
        wet *= (dry_rms * float(10.0 ** (reverb_gain_db / 20.0))) / wet_rms

    stereo = np.stack([mono.astype(np.float32), mono.astype(np.float32)], axis=1) + wet
    peak = float(np.max(np.abs(stereo)))
    if peak > 0.96:
        stereo *= 0.96 / peak
    return stereo.astype(np.float32)


def measure_f0_and_centroid(audio: np.ndarray, sr: int = TARGET_SR) -> tuple[float, float]:
    """Return (median_f0_hz, active_spectral_centroid_hz) for a vocal clip."""
    mono = _to_mono_float(audio)
    y16 = _resample_audio(mono, sr, 16000)
    if len(y16) < 1600:
        return 0.0, 0.0
    f0, _, _ = librosa.pyin(y16, fmin=70.0, fmax=750.0, sr=16000, hop_length=256)
    vf0 = f0[~np.isnan(f0)]
    med_f0 = float(np.median(vf0)) if len(vf0) else 0.0

    cent = librosa.feature.spectral_centroid(y=y16, sr=16000, hop_length=256)[0]
    rms = librosa.feature.rms(y=y16, hop_length=256)[0]
    thr = float(np.percentile(rms, 60))
    active_c = cent[rms >= thr]
    med_cent = float(np.median(active_c)) if len(active_c) else float(np.median(cent))
    return round(med_f0, 2), round(med_cent, 1)


def _select_reference_chapter_index(
    chapter_metas: list[dict[str, Any]],
    chapter_vocals_48k: list[np.ndarray],
    voice_profile: str,
) -> int:
    prof = (voice_profile or "male_warm").strip().lower()
    titles = [f"{m.get('title', '')} {m.get('artist', '')}".lower() for m in chapter_metas]

    if prof == "male_warm":
        for i, t in enumerate(titles):
            if "họ yêu ai" in t or "doãn hiếu" in t or "ho yeu ai" in t:
                return i
        f0s = [measure_f0_and_centroid(v, TARGET_SR)[0] for v in chapter_vocals_48k]
        males = [i for i, f in enumerate(f0s) if 110.0 <= f <= 265.0]
        if males:
            return min(males, key=lambda i: f0s[i])
        return min(range(len(f0s)), key=lambda i: f0s[i] if f0s[i] > 0 else 999.0)

    if prof == "female_emotional":
        for i, t in enumerate(titles):
            if "em thua cô ta" in t or "min quỳnh anh" in t or "em thua co ta" in t:
                return i
        f0s = [measure_f0_and_centroid(v, TARGET_SR)[0] for v in chapter_vocals_48k]
        return max(range(len(f0s)), key=lambda i: f0s[i])

    if prof == "tenor_ballad":
        for i, t in enumerate(titles):
            if "chia tay" in t or "bùi anh tuấn" in t or "chia tay" in t:
                return i
        f0s = [measure_f0_and_centroid(v, TARGET_SR)[0] for v in chapter_vocals_48k]
        mids = sorted(range(len(f0s)), key=lambda i: f0s[i])
        return mids[len(mids) // 2]

    return 0


class SeedVCSingingEngine:
    """Zero-shot singing voice conversion engine wrapping Plachta/Seed-VC 44.1kHz F0 DiT + RMVPE + BigVGAN v2."""

    def __init__(self, cache_dir: Path, diffusion_steps: int = 10, inference_cfg_rate: float = 0.7) -> None:
        import torch
        import torchaudio
        import yaml as _yaml
        from huggingface_hub import hf_hub_download
        from munch import Munch
        from transformers import AutoFeatureExtractor, WhisperModel

        self.cache_dir = Path(cache_dir)
        self.models_dir = self.cache_dir / "svc_models"
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.diffusion_steps = int(diffusion_steps)
        self.inference_cfg_rate = float(inference_cfg_rate)

        self.use_cuda = bool(torch.cuda.is_available())
        self.device = torch.device("cuda" if self.use_cuda else "cpu")
        self.fp16 = self.use_cuda
        if not self.use_cuda:
            torch.set_num_threads(os.cpu_count() or 4)
        self.torch = torch
        self.torchaudio = torchaudio

        seed_vc_dir = _resolve_seed_vc_dir(self.cache_dir)
        if str(seed_vc_dir) not in sys.path:
            sys.path.insert(0, str(seed_vc_dir))
        _ensure_dac_stub()
        _ensure_torch_compat_shims()

        from modules.audio import mel_spectrogram
        from modules.bigvgan import bigvgan
        from modules.campplus.DTDNN import CAMPPlus
        from modules.commons import build_model, load_checkpoint, recursive_munch
        from modules.rmvpe import RMVPE

        logger.info("Loading Seed-VC 44.1kHz Singing F0 engine on %s (fp16=%s)...", self.device, self.fp16)

        dit_ckpt = hf_hub_download(
            repo_id=SEED_VC_HF_REPO,
            filename=SEED_VC_CKPT,
            cache_dir=str(self.models_dir),
        )
        dit_cfg = hf_hub_download(
            repo_id=SEED_VC_HF_REPO,
            filename=SEED_VC_CFG,
            cache_dir=str(self.models_dir),
        )
        rmvpe_ckpt = hf_hub_download(
            repo_id=RMVPE_HF_REPO,
            filename=RMVPE_FILE,
            cache_dir=str(self.models_dir),
        )
        campplus_ckpt = hf_hub_download(
            repo_id=CAMPPLUS_HF_REPO,
            filename=CAMPPLUS_FILE,
            cache_dir=str(self.models_dir),
        )

        config = _yaml.safe_load(open(dit_cfg, "r", encoding="utf-8"))
        model_params = recursive_munch(config["model_params"])
        model_params.dit_type = "DiT"
        self.sr = int(config["preprocess_params"]["sr"])
        self.hop_length = int(config["preprocess_params"]["spect_params"]["hop_length"])
        self.mel_fn_args = {
            "n_fft": int(config["preprocess_params"]["spect_params"]["n_fft"]),
            "win_size": int(config["preprocess_params"]["spect_params"]["win_length"]),
            "hop_size": self.hop_length,
            "num_mels": int(config["preprocess_params"]["spect_params"]["n_mels"]),
            "sampling_rate": self.sr,
            "fmin": int(config["preprocess_params"]["spect_params"].get("fmin", 0)),
            "fmax": None if str(config["preprocess_params"]["spect_params"].get("fmax", "None")) == "None" else 8000,
            "center": False,
        }
        self._mel_fn = lambda x: mel_spectrogram(x, **self.mel_fn_args)

        with _torch_load_weights_only_false():
            dit_model = build_model(model_params, stage="DiT")
            dit_model, _, _, _ = load_checkpoint(
                dit_model,
                None,
                dit_ckpt,
                load_only_params=True,
                ignore_modules=[],
                is_distributed=False,
            )
            for key in dit_model:
                dit_model[key].eval().to(self.device)
            if hasattr(dit_model, "cfm"):
                dit_model.cfm.estimator.setup_caches(max_batch_size=1, max_seq_length=8192)
            self.model = dit_model

            self.f0_extractor = RMVPE(rmvpe_ckpt, is_half=False, device=self.device)

            camp = CAMPPlus(feat_dim=80, embedding_size=192)
            camp.load_state_dict(torch.load(campplus_ckpt, map_location="cpu"))
            camp.eval().to(self.device)
            self.campplus = camp

            vocoder_name = str(model_params.vocoder.name)
            try:
                voc = bigvgan.BigVGAN.from_pretrained(
                    vocoder_name,
                    use_cuda_kernel=False,
                    cache_dir=str(self.models_dir),
                )
            except TypeError:
                voc_cfg = hf_hub_download(
                    repo_id=vocoder_name,
                    filename="config.json",
                    cache_dir=str(self.models_dir),
                )
                hf_hub_download(
                    repo_id=vocoder_name,
                    filename="bigvgan_generator.pt",
                    cache_dir=str(self.models_dir),
                )
                voc_dir = str(Path(voc_cfg).parent)
                voc = bigvgan.BigVGAN._from_pretrained(
                    model_id=voc_dir,
                    revision=None,
                    cache_dir=str(self.models_dir),
                    force_download=False,
                    proxies=None,
                    resume_download=False,
                    local_files_only=True,
                    token=None,
                    map_location="cpu",
                    strict=False,
                    use_cuda_kernel=False,
                )
            voc.remove_weight_norm()
            self.vocoder = voc.eval().to(self.device)

        whisper_name = str(model_params.speech_tokenizer.name)
        w_dtype = torch.float16 if self.fp16 else torch.float32
        try:
            w_model = WhisperModel.from_pretrained(whisper_name, dtype=w_dtype, cache_dir=str(self.models_dir))
        except TypeError:
            w_model = WhisperModel.from_pretrained(whisper_name, torch_dtype=w_dtype, cache_dir=str(self.models_dir))
        del w_model.decoder
        self.whisper_encoder = w_model.to(self.device).eval()
        self.whisper_fe = AutoFeatureExtractor.from_pretrained(whisper_name, cache_dir=str(self.models_dir))

        logger.info("Seed-VC 44.1kHz Singing F0 engine ready (sr=%d, hop=%d, steps=%d).", self.sr, self.hop_length, self.diffusion_steps)

    def _semantic_tokens(self, waves_16k: Any) -> Any:
        torch = self.torch
        if waves_16k.size(-1) <= 16000 * 30:
            chunks = [waves_16k]
            return self._semantic_single(chunks[0])
        overlap_s = 5
        out_list = []
        buf = None
        pos = 0
        while pos < waves_16k.size(-1):
            if buf is None:
                chunk = waves_16k[:, pos : pos + 16000 * 30]
            else:
                chunk = torch.cat([buf, waves_16k[:, pos : pos + 16000 * (30 - overlap_s)]], dim=-1)
            s_chunk = self._semantic_single(chunk)
            out_list.append(s_chunk if pos == 0 else s_chunk[:, 50 * overlap_s :])
            buf = chunk[:, -16000 * overlap_s :]
            pos += 30 * 16000 if pos == 0 else chunk.size(-1) - 16000 * overlap_s
        return torch.cat(out_list, dim=1)

    def _semantic_single(self, waves_16k: Any) -> Any:
        torch = self.torch
        inp = self.whisper_fe(
            [waves_16k.squeeze(0).cpu().numpy()],
            sampling_rate=16000,
            return_tensors="pt",
            return_attention_mask=True,
        )
        feats = self.whisper_encoder._mask_input_features(
            inp.input_features,
            attention_mask=inp.attention_mask,
        ).to(self.device)
        with torch.no_grad():
            enc_out = self.whisper_encoder.encoder(
                feats.to(self.whisper_encoder.encoder.dtype),
                head_mask=None,
                output_attentions=False,
                output_hidden_states=False,
                return_dict=True,
            )
        s = enc_out.last_hidden_state.to(torch.float32)
        return s[:, : waves_16k.size(-1) // 320 + 1]

    def compute_speaker_embedding(self, audio_48k: np.ndarray, sr: int = TARGET_SR) -> np.ndarray:
        torch = self.torch
        mono = _to_mono_float(audio_48k)
        y16 = _resample_audio(mono, sr, 16000)
        t16 = torch.from_numpy(y16).unsqueeze(0).to(self.device)
        with torch.no_grad():
            feat = self.torchaudio.compliance.kaldi.fbank(t16, num_mel_bins=80, dither=0, sample_frequency=16000)
            feat = feat - feat.mean(dim=0, keepdim=True)
            emb = self.campplus(feat.unsqueeze(0)).squeeze(0).cpu().numpy().astype(np.float32)
        norm = float(np.linalg.norm(emb) + 1e-9)
        return emb / norm

    def prepare_reference(self, ref_44k: np.ndarray) -> dict[str, Any]:
        torch = self.torch
        ref_t = torch.from_numpy(ref_44k).unsqueeze(0).float().to(self.device)
        ori_16k = self.torchaudio.functional.resample(ref_t, self.sr, 16000)
        with torch.no_grad():
            s_ori = self._semantic_tokens(ori_16k)
            mel2 = self._mel_fn(ref_t)
            t2_len = torch.LongTensor([mel2.size(2)]).to(self.device)
            feat2 = self.torchaudio.compliance.kaldi.fbank(ori_16k, num_mel_bins=80, dither=0, sample_frequency=16000)
            feat2 = feat2 - feat2.mean(dim=0, keepdim=True)
            style2 = self.campplus(feat2.unsqueeze(0))
            f0_ori_np = self.f0_extractor.infer_from_audio(ori_16k[0].cpu().numpy(), thred=0.03)
            f0_ori_t = torch.from_numpy(f0_ori_np).to(self.device)[None]
            prompt_cond, _, _, _, _ = self.model.length_regulator(s_ori, ylens=t2_len, n_quantizers=3, f0=f0_ori_t)

        voiced = f0_ori_np[f0_ori_np > 1.0]
        ref_med_hz = float(np.median(voiced)) if len(voiced) else 196.0
        return {
            "mel2": mel2,
            "style2": style2,
            "prompt_condition": prompt_cond,
            "ref_median_f0_hz": ref_med_hz,
            "ref_f0_np": f0_ori_np,
        }

    def convert_vocal(
        self,
        source_core_48k: np.ndarray,
        ref_state: dict[str, Any],
        shift_harmonic: int,
        diffusion_steps: int | None = None,
    ) -> tuple[np.ndarray, list[int]]:
        torch = self.torch
        steps = int(diffusion_steps or self.diffusion_steps)
        orig_len_48k = len(source_core_48k)

        deroomed_48k = deroom_vocal_for_svc(source_core_48k, sr=TARGET_SR)
        src_44k = _resample_audio(deroomed_48k, TARGET_SR, self.sr)
        src_t = torch.from_numpy(src_44k).unsqueeze(0).float().to(self.device)
        src_16k = self.torchaudio.functional.resample(src_t, self.sr, 16000)

        with torch.no_grad():
            s_alt = self._semantic_tokens(src_16k)
            mel = self._mel_fn(src_t)
            t_len = torch.LongTensor([mel.size(2)]).to(self.device)

            f0_alt_raw = self.f0_extractor.infer_from_audio(src_16k[0].cpu().numpy(), thred=0.03)
            tessitura_hz = float(ref_state.get("tessitura_target_f0_hz") or ref_state["ref_median_f0_hz"])
            f0_locked_np, octs = compute_harmonic_locked_f0(
                f0_hz=f0_alt_raw,
                shift_harmonic=shift_harmonic,
                ref_median_f0_hz=tessitura_hz,
                min_gap_frames=18,
            )
            f0_locked_t = torch.from_numpy(f0_locked_np).to(self.device)[None]

            cond, _, _, _, _ = self.model.length_regulator(s_alt, ylens=t_len, n_quantizers=3, f0=f0_locked_t)

            mel2 = ref_state["mel2"]
            style2 = ref_state["style2"]
            prompt_cond = ref_state["prompt_condition"]
            max_context_window = int((self.sr // self.hop_length) * 19.5)
            overlap_frame_len = 16
            overlap_wave_len = overlap_frame_len * self.hop_length
            max_source_window = max(64, max_context_window - mel2.size(2))

            processed_frames = 0
            chunks: list[np.ndarray] = []
            prev_tail: np.ndarray | None = None

            def _xfade(c1: np.ndarray, c2: np.ndarray, ov: int) -> np.ndarray:
                fade_out = np.cos(np.linspace(0.0, np.pi / 2.0, ov, dtype=np.float32)) ** 2
                fade_in = np.cos(np.linspace(np.pi / 2.0, 0.0, ov, dtype=np.float32)) ** 2
                out_c = c2.copy()
                k = min(ov, len(c2), len(c1))
                out_c[:k] = c2[:k] * fade_in[:k] + c1[-k:] * fade_out[:k]
                return out_c

            while processed_frames < cond.size(1):
                chunk_cond = cond[:, processed_frames : processed_frames + max_source_window]
                is_last = processed_frames + max_source_window >= cond.size(1)
                cat_cond = torch.cat([prompt_cond, chunk_cond], dim=1)
                if self.fp16:
                    with torch.autocast(device_type=self.device.type, dtype=torch.float16):
                        vc_target = self.model.cfm.inference(
                            cat_cond,
                            torch.LongTensor([cat_cond.size(1)]).to(self.device),
                            mel2,
                            style2,
                            None,
                            steps,
                            inference_cfg_rate=self.inference_cfg_rate,
                        )
                else:
                    vc_target = self.model.cfm.inference(
                        cat_cond,
                        torch.LongTensor([cat_cond.size(1)]).to(self.device),
                        mel2,
                        style2,
                        None,
                        steps,
                        inference_cfg_rate=self.inference_cfg_rate,
                    )
                vc_target = vc_target[:, :, mel2.size(-1) :]
                vc_wave = self.vocoder(vc_target.float()).squeeze().cpu().numpy().astype(np.float32)

                if processed_frames == 0:
                    if is_last:
                        chunks.append(vc_wave)
                        break
                    chunks.append(vc_wave[:-overlap_wave_len])
                    prev_tail = vc_wave[-overlap_wave_len:]
                elif is_last:
                    assert prev_tail is not None
                    chunks.append(_xfade(prev_tail, vc_wave, overlap_wave_len))
                    break
                else:
                    assert prev_tail is not None
                    chunks.append(_xfade(prev_tail, vc_wave[:-overlap_wave_len], overlap_wave_len))
                    prev_tail = vc_wave[-overlap_wave_len:]
                processed_frames += max(1, vc_target.size(2) - overlap_frame_len)

        conv_44k = np.concatenate(chunks) if chunks else np.zeros(len(src_44k), dtype=np.float32)
        conv_48k = _resample_audio(conv_44k, self.sr, TARGET_SR)
        if len(conv_48k) > orig_len_48k:
            conv_48k = conv_48k[:orig_len_48k]
        elif len(conv_48k) < orig_len_48k:
            conv_48k = np.pad(conv_48k, (0, orig_len_48k - len(conv_48k)))

        # Restore original silence gaps cleanly
        gate = _vocal_gate_mask(source_core_48k, sr=TARGET_SR)
        conv_48k *= gate
        conv_48k = np.nan_to_num(conv_48k, nan=0.0, posinf=0.0, neginf=0.0)
        return conv_48k.astype(np.float32), octs


def get_svc_engine(cache_dir: Path, diffusion_steps: int = 10) -> SeedVCSingingEngine:
    global _ENGINE_SINGLETON
    if _ENGINE_SINGLETON is None:
        _ENGINE_SINGLETON = SeedVCSingingEngine(cache_dir=cache_dir, diffusion_steps=diffusion_steps)
    return _ENGINE_SINGLETON


def release_svc_engine() -> None:
    global _ENGINE_SINGLETON
    if _ENGINE_SINGLETON is not None:
        _ENGINE_SINGLETON = None
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass


def measure_vocal_homogeneity_metrics(
    vocals_core_48k: list[np.ndarray],
    engine: SeedVCSingingEngine | None = None,
    sr: int = TARGET_SR,
) -> dict[str, Any]:
    """Measure F0 spread (semitones), Spectral Centroid spread (Hz), and CAMPPlus speaker similarity."""
    f0s: list[float] = []
    cents: list[float] = []
    embs: list[np.ndarray] = []

    for v in vocals_core_48k:
        mf0, mcent = measure_f0_and_centroid(v, sr=sr)
        f0s.append(mf0)
        cents.append(mcent)
        if engine is not None:
            embs.append(engine.compute_speaker_embedding(v, sr=sr))

    valid_f0s = [f for f in f0s if f > 1.0]
    if len(valid_f0s) >= 2:
        f0_spread_st = 12.0 * math.log2(max(valid_f0s) / min(valid_f0s))
    else:
        f0_spread_st = 0.0
    cent_spread = (max(cents) - min(cents)) if len(cents) >= 2 else 0.0

    cos_vals: list[float] = []
    if len(embs) >= 2:
        for i in range(len(embs)):
            for j in range(i + 1, len(embs)):
                cos_vals.append(float(np.dot(embs[i], embs[j])))
    return {
        "perChapterMedianF0Hz": [round(x, 2) for x in f0s],
        "perChapterCentroidHz": [round(x, 1) for x in cents],
        "f0SpreadSemitones": round(f0_spread_st, 2),
        "spectralCentroidSpreadHz": round(cent_spread, 1),
        "speakerCosineSimilarityMin": round(min(cos_vals), 4) if cos_vals else None,
        "speakerCosineSimilarityMean": round(sum(cos_vals) / len(cos_vals), 4) if cos_vals else None,
    }


def _sha1_bytes(arr: np.ndarray) -> str:
    return hashlib.sha1(np.ascontiguousarray(arr, dtype=np.float32).tobytes()).hexdigest()[:16]


def unify_mashup_chapter_vocals(
    chapter_vocals_core_48k: list[np.ndarray],
    chapter_metas: list[dict[str, Any]],
    harmonic_shifts: list[int],
    cache_dir: Path,
    voice_mode: str = "unified_svc",
    voice_profile: str = "male_warm",
    reference_voice_path: str | None = None,
    diffusion_steps: int = 10,
    on_progress: Any = None,
) -> tuple[list[np.ndarray], dict[str, Any]]:
    """Unify all chapter vocals onto ONE singer identity, tessitura, LTAS curve, and studio reverb."""
    mode = (voice_mode or "unified_svc").strip().lower()
    if mode == "original":
        metrics = measure_vocal_homogeneity_metrics(chapter_vocals_core_48k, engine=None)
        return [_ensure_stereo(v) for v in chapter_vocals_core_48k], {"voiceMode": mode, **metrics}

    svc_cache = Path(cache_dir) / "svc_vocals"
    svc_cache.mkdir(parents=True, exist_ok=True)

    # Select or load clean 7.5s reference voice excerpt (keeps CPU DiT self-attention fast)
    if reference_voice_path and Path(reference_voice_path).is_file():
        ref_raw, ref_sr = sf.read(reference_voice_path, dtype="float32", always_2d=True)
        ref_44k = extract_clean_reference_excerpt(ref_raw, sr=ref_sr, target_dur_sec=7.5, out_sr=SVC_SR)
        ref_idx = -1
        ref_label = Path(reference_voice_path).name
    else:
        ref_idx = _select_reference_chapter_index(chapter_metas, chapter_vocals_core_48k, voice_profile)
        ref_44k = extract_clean_reference_excerpt(chapter_vocals_core_48k[ref_idx], sr=TARGET_SR, target_dur_sec=7.5, out_sr=SVC_SR)
        ref_label = f"{chapter_metas[ref_idx].get('title', 'ref')} ({voice_profile})"

    ref_48k = _resample_audio(ref_44k, SVC_SR, TARGET_SR)
    target_ltas_db = compute_ltas_profile_db(ref_48k, sr=TARGET_SR)
    ref_sha = _sha1_bytes(ref_44k)

    # Compute true tessitura target F0 in the unified key (shifts ref full-chapter median F0 by harmonic_shifts[ref_idx])
    prof_key = (voice_profile or "male_warm").strip().lower()
    if ref_idx >= 0:
        ref_full_f0, _ = measure_f0_and_centroid(chapter_vocals_core_48k[ref_idx], sr=TARGET_SR)
        raw_tgt_f0 = (ref_full_f0 if ref_full_f0 > 60.0 else 220.0) * (2.0 ** (float(harmonic_shifts[ref_idx]) / 12.0))
        if prof_key == "male_warm":
            tessitura_target_f0_hz = min(222.0, max(175.0, raw_tgt_f0))
        elif prof_key == "tenor_ballad":
            tessitura_target_f0_hz = min(275.0, max(210.0, raw_tgt_f0))
        elif prof_key == "female_emotional":
            tessitura_target_f0_hz = min(380.0, max(290.0, raw_tgt_f0))
        else:
            tessitura_target_f0_hz = raw_tgt_f0
    else:
        custom_f0, _ = measure_f0_and_centroid(ref_48k, sr=TARGET_SR)
        tessitura_target_f0_hz = custom_f0 if custom_f0 > 60.0 else 200.0
    tessitura_target_f0_hz = float(round(tessitura_target_f0_hz, 2))
    logger.info(
        "[SVC] Reference=%s | ref_idx=%d | tessitura_target_f0_hz=%.2f Hz | steps=%d",
        ref_label,
        ref_idx,
        tessitura_target_f0_hz,
        diffusion_steps,
    )

    engine: SeedVCSingingEngine | None = None
    ref_state: dict[str, Any] | None = None

    converted_mono: list[np.ndarray] = []
    chapter_octaves: list[list[int]] = []

    if mode == "unified_svc":
        for i, (voc_core, meta, sh) in enumerate(zip(chapter_vocals_core_48k, chapter_metas, harmonic_shifts)):
            src_mono = _to_mono_float(voc_core)
            src_sha = _sha1_bytes(src_mono)
            ckey = hashlib.sha1(
                f"{src_sha}|{ref_sha}|{int(sh)}|{voice_profile}|{diffusion_steps}|{int(round(tessitura_target_f0_hz))}|v3_svc_ltas".encode("utf-8")
            ).hexdigest()[:20]
            cached_wav = svc_cache / f"ch_{ckey}.wav"
            if cached_wav.exists():
                logger.info("[SVC Cache Hit] %s -> %s", meta.get("title"), cached_wav.name)
                y_c, c_sr = sf.read(str(cached_wav), dtype="float32", always_2d=False)
                if int(c_sr) != TARGET_SR:
                    y_c = _resample_audio(y_c, c_sr, TARGET_SR)
                if len(y_c) > len(src_mono):
                    y_c = y_c[: len(src_mono)]
                elif len(y_c) < len(src_mono):
                    y_c = np.pad(y_c, (0, len(src_mono) - len(y_c)))
                converted_mono.append(y_c.astype(np.float32))
                chapter_octaves.append([])
                continue

            if engine is None:
                if on_progress:
                    on_progress("svc", 50, f"[3/6] Đang tải Seed-VC 44.1kHz Singing F0 ({voice_profile})...")
                engine = get_svc_engine(cache_dir=cache_dir, diffusion_steps=diffusion_steps)
                ref_state = engine.prepare_reference(ref_44k)
                ref_state["tessitura_target_f0_hz"] = tessitura_target_f0_hz

            if on_progress:
                on_progress(
                    "svc",
                    52 + i * 5,
                    f"[3/6] Đang đồng nhất giọng hát Seed-VC ({i + 1}/{len(chapter_vocals_core_48k)}): {meta.get('title')} ({sh:+d}st -> {ref_label})...",
                )
            assert ref_state is not None
            conv_48k, octs = engine.convert_vocal(
                source_core_48k=src_mono,
                ref_state=ref_state,
                shift_harmonic=int(sh),
                diffusion_steps=diffusion_steps,
            )
            sf.write(str(cached_wav), conv_48k, TARGET_SR, subtype="FLOAT")
            converted_mono.append(conv_48k)
            chapter_octaves.append(octs)
    else:
        # Lightweight DSP-only mode: LTAS matching + shared studio reverb on pitch-shifted vocals
        converted_mono = [_to_mono_float(v) for v in chapter_vocals_core_48k]
        chapter_octaves = [[] for _ in chapter_vocals_core_48k]

    # Step 3: 1/3-Octave LTAS Spectral Match + Shared Studio Vocal Chain across ALL 4 chapters
    unified_stereo: list[np.ndarray] = []
    for mono in converted_mono:
        matched = match_ltas_spectral_envelope(mono, target_ltas_db, sr=TARGET_SR, max_gain_db=4.5)
        studio = apply_shared_studio_vocal_chain(matched, sr=TARGET_SR, target_active_rms_db=-18.5, reverb_gain_db=-21.5)
        unified_stereo.append(studio)

    # Measure final acoustic homogeneity and before-unification baseline when engine is warm
    baseline_metrics: dict[str, Any] | None = None
    if engine is not None:
        baseline_metrics = measure_vocal_homogeneity_metrics(chapter_vocals_core_48k, engine=engine)
        metrics = measure_vocal_homogeneity_metrics(unified_stereo, engine=engine)
    else:
        metrics = measure_vocal_homogeneity_metrics(unified_stereo, engine=None)

    return unified_stereo, {
        "voiceMode": mode,
        "voiceProfile": voice_profile,
        "referenceLabel": ref_label,
        "referenceChapterIndex": ref_idx,
        "tessituraTargetF0Hz": tessitura_target_f0_hz,
        "diffusionSteps": diffusion_steps if mode == "unified_svc" else 0,
        "octaveFolds": chapter_octaves,
        "baselineBeforeUnification": baseline_metrics,
        **metrics,
    }
