from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfilt

# Adapted from lemomo-ai/lemo-opuscar/core/audio/sfx.py
SR = 48000


def _t(d: float) -> np.ndarray:
    return np.arange(max(1, int(round(d * SR)))) / SR


def _env_exp(d: float, tau: float) -> np.ndarray:
    return np.exp(-_t(d) / max(1e-5, tau))


def _hp(x: np.ndarray, f: float, order: int = 2) -> np.ndarray:
    return sosfilt(butter(order, f, "high", fs=SR, output="sos"), x)


def _lp(x: np.ndarray, f: float, order: int = 2) -> np.ndarray:
    return sosfilt(butter(order, f, "low", fs=SR, output="sos"), x)


def _norm(x: np.ndarray, peak: float = 1.0) -> np.ndarray:
    m = float(np.abs(x).max()) if x.size else 0.0
    return (x * (peak / m)) if m > 1e-8 else x


def key_thock(rng: np.random.Generator, pitch: float = 1.0, v: float = 0.6) -> np.ndarray:
    """Warm mechanical keyboard thock + subtle high transient."""
    d = 0.052
    tt = _t(d)
    noise = rng.standard_normal(len(tt))
    tr = _hp(noise, 2600.0) * _env_exp(d, 0.0016)
    res = (
        0.55 * np.sin(2 * np.pi * 2400.0 * pitch * tt + rng.random() * 6.28) * _env_exp(d, 0.009)
        + 0.35 * np.sin(2 * np.pi * 1150.0 * pitch * tt) * _env_exp(d, 0.015)
    )
    body = np.sin(2 * np.pi * 175.0 * pitch * tt) * _env_exp(d, 0.012) * 0.65
    return _norm(tr * 0.72 + res + body) * v


def error_lock_beep(v: float = 0.8) -> np.ndarray:
    """Subtle sci-fi diagnostic double-blip for throw Error / kime hits."""
    d = 0.16
    tt = _t(d)
    tone1 = np.sin(2 * np.pi * 880.0 * tt) * ((tt < 0.06).astype(np.float64)) * _env_exp(d, 0.04)
    tone2 = np.sin(2 * np.pi * 660.0 * np.maximum(0.0, tt - 0.055)) * ((tt >= 0.055).astype(np.float64)) * np.exp(-np.maximum(0.0, tt - 0.055) / 0.045)
    return _norm(tone1 * 0.65 + tone2 * 0.85) * v


def sub_thump(rng: np.random.Generator, v: float = 0.7, f: float = 72.0) -> np.ndarray:
    d = 0.28
    tt = _t(d)
    noise = rng.standard_normal(len(tt))
    sig = np.sin(2 * np.pi * f * tt * (1.0 - 0.28 * tt)) * _env_exp(d, 0.065) + _lp(noise, 280.0) * _env_exp(d, 0.018) * 0.45
    return _norm(sig) * v


def _add_mono(buf: np.ndarray, sig: np.ndarray, start_ms: int, gain: float = 1.0, pan: float = 0.0) -> None:
    s0 = int(round((max(0, start_ms) / 1000.0) * SR))
    if s0 >= buf.shape[0] or sig.size == 0:
        return
    n = min(sig.size, buf.shape[0] - s0)
    ang = (float(np.clip(pan, -1.0, 1.0)) + 1.0) * (np.pi / 4.0)
    buf[s0 : s0 + n, 0] += sig[:n] * (gain * np.cos(ang))
    buf[s0 : s0 + n, 1] += sig[:n] * (gain * np.sin(ang))


def render_project_foley(project: dict[str, Any], out_wav: Path) -> Path:
    """Synthesize subtle typing & error-lock foley track ducked away from vocal onsets."""
    duration_ms = max(500, int(project.get("meta", {}).get("durationMs", 10000)))
    seed = int(project.get("meta", {}).get("fxConfig", {}).get("seed", 20261222))
    rng = np.random.default_rng(seed & 0xFFFFFFFF)

    n_samples = int(round((duration_ms / 1000.0) * SR))
    buf = np.zeros((n_samples, 2), dtype=np.float64)

    lines = project.get("lines") or []
    vocal_onsets = [
        int(ln.get("vocalStartMs", ln.get("startMs", 0)))
        for ln in lines
        if ln.get("kind") not in ("declaration", "closer")
    ]

    last_click_ms = -1000
    for ln in lines:
        kind = str(ln.get("kind", "statement"))
        raw = str(ln.get("rawCode", ""))
        ts_list = ln.get("charTimestampsMs") or []
        if kind == "error" or ln.get("errorSquiggleRange"):
            s_ms = int(ln.get("startMs", 0))
            _add_mono(buf, sub_thump(rng, v=0.85, f=68.0), s_ms, gain=0.75, pan=0.0)
            _add_mono(buf, error_lock_beep(v=0.7), s_ms + 15, gain=0.42, pan=0.12)

        for i, t_ms in enumerate(ts_list):
            if i < len(raw) and raw[i].isspace():
                continue
            tm = int(t_ms)
            if tm - last_click_ms < 58:
                continue
            # Avoid masking vocal attack onsets (±42ms guard per lemo-opuscar living-screencast rule)
            if any(abs(tm - vo) <= 42 for vo in vocal_onsets):
                continue
            pitch = 0.88 + float(rng.random()) * 0.28
            pan = float(np.clip((i / max(1, len(raw))) * 0.6 - 0.3, -0.4, 0.4))
            _add_mono(buf, key_thock(rng, pitch=pitch, v=0.55), tm, gain=0.35, pan=pan)
            last_click_ms = tm

    peak = float(np.abs(buf).max()) if buf.size else 0.0
    if peak > 1e-8:
        # Target peak -18 dBFS (~0.125) so background music stays crystal-clear
        buf *= 0.125 / peak

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_wav), buf.astype(np.float32), SR, subtype="PCM_16")
    return out_wav
