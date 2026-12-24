from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

VIDEO_FX_PRESETS: tuple[str, ...] = (
    "neon-ktv",
    "cinematic-mv",
    "dreamy-glow",
    "cyber-club",
    "natural-clean",
)
LAYOUT_ZONES: tuple[str, ...] = ("center-free-tb", "center-free-lr", "full-stage", "top-safe")
AUDIO_POLISH_MODES: tuple[str, ...] = ("off", "live-karaoke", "studio-loudness")

VIDEO_FX_PRESET_LABELS: dict[str, str] = {
    "neon-ktv": "Neon KTV Cứu Sáng",
    "cinematic-mv": "Điện Ảnh Teal & Orange",
    "dreamy-glow": "Mộng Mơ Halation",
    "cyber-club": "Cyberpunk RGB Club",
    "natural-clean": "Màu Gốc Tự Nhiên",
}


@dataclass(frozen=True)
class PresetParams:
    brightness: float
    contrast: float
    saturation: float
    gamma: float
    bloom_opacity: float
    bloom_sigma: float
    vignette_angle: str
    rgb_shift: int
    grain: int


PRESET_PARAMS: dict[str, PresetParams] = {
    "neon-ktv": PresetParams(
        brightness=0.045,
        contrast=1.08,
        saturation=1.22,
        gamma=1.16,
        bloom_opacity=0.22,
        bloom_sigma=14.0,
        vignette_angle="PI/5",
        rgb_shift=0,
        grain=0,
    ),
    "cinematic-mv": PresetParams(
        brightness=0.015,
        contrast=1.14,
        saturation=1.08,
        gamma=1.05,
        bloom_opacity=0.14,
        bloom_sigma=16.0,
        vignette_angle="PI/4.5",
        rgb_shift=0,
        grain=2,
    ),
    "dreamy-glow": PresetParams(
        brightness=0.04,
        contrast=1.02,
        saturation=1.10,
        gamma=1.12,
        bloom_opacity=0.30,
        bloom_sigma=20.0,
        vignette_angle="PI/5.5",
        rgb_shift=0,
        grain=3,
    ),
    "cyber-club": PresetParams(
        brightness=0.02,
        contrast=1.18,
        saturation=1.30,
        gamma=1.08,
        bloom_opacity=0.20,
        bloom_sigma=12.0,
        vignette_angle="PI/4.5",
        rgb_shift=3,
        grain=0,
    ),
    "natural-clean": PresetParams(
        brightness=0.015,
        contrast=1.03,
        saturation=1.03,
        gamma=1.05,
        bloom_opacity=0.0,
        bloom_sigma=0.0,
        vignette_angle="PI/6",
        rgb_shift=0,
        grain=0,
    ),
}


def _clamp01(val: Any, default: float) -> float:
    try:
        v = float(val)
    except (TypeError, ValueError):
        return default
    if math.isnan(v):
        return default
    return max(0.0, min(1.0, v))


def normalize_video_fx(cfg: dict[str, Any] | None, has_source_video: bool = False) -> dict[str, Any]:
    """Normalize Footage FX options stored inside `project.meta.fxConfig`."""
    raw = cfg or {}
    bg_video = bool(raw.get("bgVideo", False)) if "bgVideo" in raw else False
    preset = str(raw.get("videoFxPreset") or "neon-ktv")
    if preset not in VIDEO_FX_PRESETS:
        preset = "neon-ktv"
    zone = str(raw.get("layoutZone") or "center-free-tb")
    if zone not in LAYOUT_ZONES:
        zone = "center-free-tb"
    default_polish = "live-karaoke" if (bg_video or has_source_video) else "off"
    audio_polish = str(raw.get("audioPolish") or default_polish)
    if audio_polish not in AUDIO_POLISH_MODES:
        audio_polish = default_polish

    from .dance_fx import normalize_dance_fx

    out = {
        "bgVideo": bg_video,
        "videoFxPreset": preset,
        "beatZoom": round(_clamp01(raw.get("beatZoom"), 0.45), 3),
        "beatFlash": round(_clamp01(raw.get("beatFlash"), 0.35), 3),
        "scrimAmount": round(_clamp01(raw.get("scrimAmount"), 0.40), 3),
        "overlayGlow": round(_clamp01(raw.get("overlayGlow"), 0.75), 3),
        "layoutZone": zone,
        "audioPolish": audio_polish,
    }
    out.update(normalize_dance_fx(raw))
    return out


def _compact_drop_terms(drop_ms: list[int] | None, start_sec: float = 0.0, duration_sec: float = 60.0, decay: float = 9.5, limit: int = 10) -> list[str]:
    if not drop_ms:
        return []
    in_range: list[float] = []
    for ms in drop_ms:
        t = float(ms) / 1000.0 - float(start_sec)
        if 0.05 <= t <= duration_sec - 0.05:
            in_range.append(t)
    # Keep well-spaced drops so impulse terms stay punchy and expression stays short
    selected: list[float] = []
    for t in sorted(in_range):
        if not selected or (t - selected[-1]) >= 2.2:
            selected.append(t)
        if len(selected) >= limit:
            break
    return [f"exp(-{decay:.1f}*abs(t-{t:.2f}))" for t in selected]


def build_beat_impulse_expr(
    bpm: float = 120.0,
    phase_sec: float = 0.0,
    drop_ms: list[int] | None = None,
    start_sec: float = 0.0,
    duration_sec: float = 60.0,
    beat_zoom: float = 0.45,
    beat_flash: float = 0.35,
) -> tuple[str, str]:
    """Return `(zoom_scale_expr, flash_brightness_expr)` for FFmpeg frame-evaluated FX."""
    safe_bpm = max(55.0, min(200.0, float(bpm or 120.0)))
    period = 60.0 / safe_bpm
    ph = max(0.0, float(phase_sec or 0.0)) % period

    zoom_amp = max(0.0, min(1.0, float(beat_zoom)))
    flash_amp = max(0.0, min(1.0, float(beat_flash)))

    pulse = f"pow(0.5+0.5*cos(2*PI*(t-{ph:.3f})/{period:.4f}),4)"
    drop_terms = _compact_drop_terms(drop_ms, start_sec=start_sec, duration_sec=duration_sec, decay=9.5, limit=10)
    drop_sum = "+".join(drop_terms) if drop_terms else "0"

    if zoom_amp > 0.005:
        base_beat = 0.032 * zoom_amp
        drop_kick = 0.048 * zoom_amp
        zoom_expr = f"1+{base_beat:.4f}*{pulse}+{drop_kick:.4f}*min(1,{drop_sum})"
    else:
        zoom_expr = "1"

    if flash_amp > 0.005 and drop_terms:
        flash_kick = 0.085 * flash_amp
        flash_expr = f"{flash_kick:.4f}*min(1,{drop_sum})"
    elif flash_amp > 0.005:
        flash_expr = f"{0.024 * flash_amp:.4f}*{pulse}"
    else:
        flash_expr = "0"

    return zoom_expr, flash_expr


def build_video_fx_filtergraph(
    width: int,
    height: int,
    fps: int = 60,
    cfg: dict[str, Any] | None = None,
    bpm: float = 120.0,
    phase_sec: float = 0.0,
    drop_ms: list[int] | None = None,
    start_sec: float = 0.0,
    duration_sec: float = 60.0,
    extra_grain: bool = False,
) -> str:
    """Build the FFmpeg filtergraph segment transforming `[0:v]` into `[bg_fx]` (RGBA)."""
    vfx = normalize_video_fx(cfg, has_source_video=True)
    p = PRESET_PARAMS[vfx["videoFxPreset"]]
    zoom_expr, flash_expr = build_beat_impulse_expr(
        bpm=bpm,
        phase_sec=phase_sec,
        drop_ms=drop_ms,
        start_sec=start_sec,
        duration_sec=duration_sec,
        beat_zoom=vfx["beatZoom"],
        beat_flash=vfx["beatFlash"],
    )

    w_i, h_i = int(width), int(height)
    base_prefix = (
        f"[0:v]scale={w_i}:{h_i}:force_original_aspect_ratio=increase:flags=bicubic,"
        f"crop={w_i}:{h_i}"
    )

    pre_fps_tail: list[str] = []
    if p.rgb_shift > 0:
        pre_fps_tail.append(f"rgbashift=rh={p.rgb_shift}:bh=-{p.rgb_shift}")
    pre_fps_tail.append(f"vignette=angle={p.vignette_angle}")
    pre_fps_tail.append(f"fps={int(fps)}")

    post_fps: list[str] = []
    if vfx["beatZoom"] > 0.01:
        post_fps.append(
            f"scale=w='trunc({w_i}*({zoom_expr})/4)*4':h='trunc({h_i}*({zoom_expr})/4)*4':eval=frame:flags=fast_bilinear"
        )
        post_fps.append(f"crop={w_i}:{h_i}:'(iw-{w_i})/2':'(ih-{h_i})/2'")

    bright_expr = f"{p.brightness:.4f}+{flash_expr}" if flash_expr != "0" else f"{p.brightness:.4f}"
    eval_part = ":eval=frame" if flash_expr != "0" else ""
    post_fps.append(
        f"eq=brightness='{bright_expr}':contrast={p.contrast:.3f}:saturation={p.saturation:.3f}:gamma={p.gamma:.3f}{eval_part}"
    )

    grain_amt = max(p.grain, 4 if extra_grain else 0)
    if grain_amt > 0:
        post_fps.append(f"noise=c0s={grain_amt}:c0f=t")
    post_fps.append("format=rgba")

    tail_str = ",".join(pre_fps_tail + post_fps)
    if p.bloom_opacity > 0.005:
        q_sigma = max(0.5, p.bloom_sigma / 4.0)
        return (
            f"{base_prefix},split=2[bg_base][bg_hi];"
            f"[bg_hi]scale=trunc(iw/8)*2:trunc(ih/8)*2:flags=fast_bilinear,"
            f"eq=brightness=-0.24:contrast=1.48,gblur=sigma={q_sigma:.2f},"
            f"scale={w_i}:{h_i}:flags=bilinear[bg_bloom];"
            f"[bg_base][bg_bloom]blend=all_mode=screen:all_opacity={p.bloom_opacity:.3f},"
            f"{tail_str}[bg_fx]"
        )

    return f"{base_prefix},{tail_str}[bg_fx]"


def build_audio_polish_filter(mode: str | None) -> str:
    """Return an FFmpeg audio filter chain string for the chosen polish preset."""
    m = str(mode or "off").lower()
    if m == "live-karaoke":
        return (
            "highpass=f=55,"
            "equalizer=f=220:t=q:w=1.2:g=-1.8,"
            "equalizer=f=3200:t=q:w=1.1:g=2.2,"
            "acompressor=threshold=-18dB:ratio=2.8:attack=12:release=160:makeup=2.5dB,"
            "alimiter=limit=0.93:level=false"
        )
    if m == "studio-loudness":
        return (
            "highpass=f=40,"
            "acompressor=threshold=-16dB:ratio=2.2:attack=15:release=180:makeup=1.8dB,"
            "alimiter=limit=0.95:level=false"
        )
    return ""
