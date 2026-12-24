from __future__ import annotations

import logging
import math
import subprocess
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np
from scipy.ndimage import binary_fill_holes
from scipy.signal import savgol_filter

logger = logging.getLogger(__name__)

DANCE_FX_PRESETS: tuple[str, ...] = (
    "capcut-dreamy-slowmo",
    "kinetic-motion-pro",
    "idol-neon-focus",
    "cyber-saber-club",
    "dreamy-spotlight-slowmo",
    "clean-focus-pro",
)
DANCE_CUT_MODES: tuple[str, ...] = ("highlight", "full")
SLOWMO_MODES: tuple[str, ...] = ("off", "optical-flow-60fps")
DANCE_TEXT_MODES: tuple[str, ...] = ("off", "karaoke-bottom", "minimal", "behind")

DANCE_FX_PRESET_LABELS: dict[str, str] = {
    "capcut-dreamy-slowmo": "CapCut Dreamy Slow-Mo (Thơ Mộng · Gợn Sóng · Tuyết Rơi)",
    "kinetic-motion-pro": "Kinetic Motion Pro (Chuyển Động Sạch — Không Nhiễu)",
    "idol-neon-focus": "Idol Neon Focus (Tách Nền + Aura)",
    "cyber-saber-club": "Cyber Saber Club (Dual Rim + Shockwave)",
    "dreamy-spotlight-slowmo": "Dreamy Spotlight (Vàng Ấm + Slow-Mo)",
    "clean-focus-pro": "Clean Focus Pro (Spotlight + Bokeh Tự Nhiên)",
}

DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[1] / ".cache" / "models" / "selfie_segmenter.tflite"

# Default highlight cuts & 10 beat-locked choreography speed-ramp anchors for vertical KTV solo dance clips
DEFAULT_DANCE_SEGMENTS: list[tuple[float, float]] = [
    (32.5, 61.8),   # Act 1: Bunny-ear pose + front combo + 360° "Acme de la vie" spin
    (83.2, 97.1),   # Act 2a: Solo laser groove (before bystander crosses at 97.7s)
    (99.0, 122.2),  # Act 2b: Laser climax combo + final spin
]
DEFAULT_VELOCITY_WINDOWS: list[dict[str, float]] = [
    {"center_sec": 33.2, "half_width_sec": 0.68, "min_speed": 0.44, "pre_boost": 1.30},
    {"center_sec": 37.2, "half_width_sec": 0.62, "min_speed": 0.48, "pre_boost": 1.28},
    {"center_sec": 43.4, "half_width_sec": 0.72, "min_speed": 0.44, "pre_boost": 1.30},
    {"center_sec": 49.4, "half_width_sec": 0.64, "min_speed": 0.48, "pre_boost": 1.28},
    {"center_sec": 55.6, "half_width_sec": 0.85, "min_speed": 0.42, "pre_boost": 1.32},
    {"center_sec": 60.2, "half_width_sec": 0.62, "min_speed": 0.48, "pre_boost": 1.28},
    {"center_sec": 86.8, "half_width_sec": 0.68, "min_speed": 0.45, "pre_boost": 1.30},
    {"center_sec": 93.4, "half_width_sec": 0.70, "min_speed": 0.45, "pre_boost": 1.30},
    {"center_sec": 105.6, "half_width_sec": 0.70, "min_speed": 0.45, "pre_boost": 1.30},
    {"center_sec": 114.0, "half_width_sec": 0.88, "min_speed": 0.42, "pre_boost": 1.32},
]


@dataclass(frozen=True)
class DancePresetStyle:
    # BGR tuples for OpenCV
    aura_top_bgr: tuple[int, int, int]
    aura_bot_bgr: tuple[int, int, int]
    ghost_a_bgr: tuple[int, int, int]
    ghost_b_bgr: tuple[int, int, int]
    spark_bgr: tuple[int, int, int]
    bg_brightness: float
    bg_gamma: float
    bg_sat: float
    fg_brightness: float
    fg_gamma: float
    fg_sat: float
    rgb_whip_scale: float
    aura_mult: float
    ghost_mult: float
    spark_mult: float = 1.0
    shockwave_mult: float = 1.0
    whip_flash_scale: float = 1.0
    whip_zoom_scale: float = 1.0
    gimbal_roll_deg: float = 0.0
    slowmo_dolly: float = 0.0
    kick_punch_scale: float = 1.0
    fg_sharpen: float = 0.0


DANCE_PRESET_STYLES: dict[str, DancePresetStyle] = {
    "capcut-dreamy-slowmo": DancePresetStyle(
        aura_top_bgr=(215, 225, 255),
        aura_bot_bgr=(195, 175, 255),
        ghost_a_bgr=(220, 225, 250),
        ghost_b_bgr=(205, 190, 255),
        spark_bgr=(245, 248, 255),
        bg_brightness=0.020,
        bg_gamma=1.07,
        bg_sat=0.90,
        fg_brightness=0.026,
        fg_gamma=1.09,
        fg_sat=0.98,
        rgb_whip_scale=0.0,
        aura_mult=0.0,
        ghost_mult=0.0,
        spark_mult=0.0,
        shockwave_mult=0.0,
        whip_flash_scale=0.0,
        whip_zoom_scale=0.85,
        gimbal_roll_deg=1.10,
        slowmo_dolly=0.088,
        kick_punch_scale=0.72,
        fg_sharpen=0.12,
    ),
    "kinetic-motion-pro": DancePresetStyle(
        aura_top_bgr=(240, 240, 240),
        aura_bot_bgr=(240, 240, 240),
        ghost_a_bgr=(220, 220, 220),
        ghost_b_bgr=(220, 220, 220),
        spark_bgr=(240, 245, 255),
        bg_brightness=0.015,
        bg_gamma=1.06,
        bg_sat=0.96,
        fg_brightness=0.025,
        fg_gamma=1.09,
        fg_sat=1.07,
        rgb_whip_scale=0.0,
        aura_mult=0.0,
        ghost_mult=0.0,
        spark_mult=0.0,
        shockwave_mult=0.0,
        whip_flash_scale=0.0,
        whip_zoom_scale=1.25,
        gimbal_roll_deg=1.35,
        slowmo_dolly=0.068,
        kick_punch_scale=1.15,
        fg_sharpen=0.16,
    ),
    "idol-neon-focus": DancePresetStyle(
        aura_top_bgr=(212, 245, 0),    # #00F5D4 Cyan
        aura_bot_bgr=(147, 46, 255),   # #FF2E93 Magenta
        ghost_a_bgr=(212, 245, 0),
        ghost_b_bgr=(147, 46, 255),
        spark_bgr=(255, 220, 120),
        bg_brightness=0.02,
        bg_gamma=1.10,
        bg_sat=0.90,
        fg_brightness=0.04,
        fg_gamma=1.15,
        fg_sat=1.16,
        rgb_whip_scale=1.0,
        aura_mult=1.0,
        ghost_mult=1.0,
    ),
    "cyber-saber-club": DancePresetStyle(
        aura_top_bgr=(255, 210, 0),    # Electric Blue-Cyan
        aura_bot_bgr=(92, 32, 255),    # Hot Red-Pink
        ghost_a_bgr=(255, 190, 20),
        ghost_b_bgr=(80, 40, 255),
        spark_bgr=(255, 240, 160),
        bg_brightness=0.01,
        bg_gamma=1.04,
        bg_sat=1.15,
        fg_brightness=0.05,
        fg_gamma=1.14,
        fg_sat=1.22,
        rgb_whip_scale=1.35,
        aura_mult=1.20,
        ghost_mult=1.15,
    ),
    "dreamy-spotlight-slowmo": DancePresetStyle(
        aura_top_bgr=(102, 209, 255),  # #FFD166 Warm Gold
        aura_bot_bgr=(180, 130, 255),  # Soft Rose
        ghost_a_bgr=(120, 215, 255),
        ghost_b_bgr=(190, 145, 255),
        spark_bgr=(140, 230, 255),
        bg_brightness=0.04,
        bg_gamma=1.14,
        bg_sat=0.94,
        fg_brightness=0.05,
        fg_gamma=1.16,
        fg_sat=1.10,
        rgb_whip_scale=0.65,
        aura_mult=0.85,
        ghost_mult=0.80,
    ),
    "clean-focus-pro": DancePresetStyle(
        aura_top_bgr=(240, 240, 240),
        aura_bot_bgr=(240, 240, 240),
        ghost_a_bgr=(220, 220, 220),
        ghost_b_bgr=(220, 220, 220),
        spark_bgr=(240, 245, 255),
        bg_brightness=0.02,
        bg_gamma=1.06,
        bg_sat=0.88,
        fg_brightness=0.04,
        fg_gamma=1.12,
        fg_sat=1.10,
        rgb_whip_scale=0.0,
        aura_mult=0.0,
        ghost_mult=0.0,
        spark_mult=0.0,
        shockwave_mult=0.0,
        whip_flash_scale=0.20,
    ),
}


def _clamp01(val: Any, default: float) -> float:
    try:
        v = float(val)
    except (TypeError, ValueError):
        return default
    if math.isnan(v) or math.isinf(v):
        return default
    return max(0.0, min(1.0, v))


def normalize_dance_fx(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Normalize 2.5D Dance / Subject Focus FX options inside `project.meta.fxConfig`."""
    raw = cfg or {}
    preset = str(raw.get("danceFxPreset") or "idol-neon-focus")
    if preset not in DANCE_FX_PRESETS:
        preset = "idol-neon-focus"
    is_kinetic = preset == "kinetic-motion-pro"
    is_capcut_dreamy = preset == "capcut-dreamy-slowmo"
    is_clean_preset = preset in ("kinetic-motion-pro", "capcut-dreamy-slowmo")
    slowmo = str(raw.get("slowMoMode") or "off")
    if slowmo not in SLOWMO_MODES:
        slowmo = "off"
    cut_mode = str(raw.get("danceCutMode") or "highlight")
    if cut_mode not in DANCE_CUT_MODES:
        cut_mode = "highlight"

    raw_tm = str(raw.get("danceTextMode") or "")
    if raw_tm in DANCE_TEXT_MODES:
        text_mode = raw_tm
    elif is_clean_preset and "textBehindSubject" not in raw:
        text_mode = "off"
    else:
        text_mode = "behind" if bool(raw.get("textBehindSubject", True)) else "off"
    text_behind = bool(raw.get("textBehindSubject", text_mode in ("minimal", "behind")))
    if raw_tm in ("off", "karaoke-bottom"):
        text_behind = False
    elif raw_tm in ("minimal", "behind"):
        text_behind = True

    default_spot = 0.24 if is_capcut_dreamy else (0.28 if is_kinetic else 0.65)
    default_bokeh = 0.28 if is_capcut_dreamy else (0.26 if is_kinetic else 0.55)
    default_mblur = 0.45 if is_capcut_dreamy else (0.55 if is_kinetic else 0.0)
    default_punch = 0.62 if is_capcut_dreamy else (0.68 if is_kinetic else 0.45)

    return {
        "subjectFocusMode": bool(raw.get("subjectFocusMode", False)),
        "danceFxPreset": preset,
        "neonAura": round(_clamp01(raw.get("neonAura"), 0.0 if is_clean_preset else 0.78), 3),
        "ghostTrail": round(_clamp01(raw.get("ghostTrail"), 0.0 if is_clean_preset else 0.55), 3),
        "subjectSpotlight": round(_clamp01(raw.get("subjectSpotlight"), default_spot), 3),
        "bgBokeh": round(_clamp01(raw.get("bgBokeh"), default_bokeh), 3),
        "autoTrackCam": bool(raw.get("autoTrackCam", True)),
        "slowMoMode": slowmo,
        "textBehindSubject": text_behind,
        "danceCutMode": cut_mode,
        "motionBlur": round(_clamp01(raw.get("motionBlur"), default_mblur), 3),
        "cameraPunch": round(_clamp01(raw.get("cameraPunch"), default_punch), 3),
        "danceTextMode": text_mode,
        "slowMoEmphasis": round(_clamp01(raw.get("slowMoEmphasis"), 0.0 if is_clean_preset else (0.72 if preset == "dreamy-spotlight-slowmo" else 0.0)), 3),
        "slowMoLetterbox": bool(raw.get("slowMoLetterbox", False)),
        "waterRipple": round(_clamp01(raw.get("waterRipple"), 0.74 if is_capcut_dreamy else 0.0), 3),
        "snowfall": round(_clamp01(raw.get("snowfall"), 0.80 if is_capcut_dreamy else 0.0), 3),
        "dreamyBloom": round(_clamp01(raw.get("dreamyBloom"), 0.76 if is_capcut_dreamy else (0.42 if preset == "dreamy-spotlight-slowmo" else 0.0)), 3),
    }


@dataclass(frozen=True)
class VelocityRampWindow:
    center_sec: float
    half_width_sec: float = 0.78
    min_speed: float = 0.45
    pre_boost: float = 1.16
    plateau_sec: float = 0.0
    post_boost: float = 1.0


@dataclass
class VelocityRampSpec:
    windows: list[VelocityRampWindow] = field(default_factory=list)
    enabled: bool = True

    def speed_at(self, src_t: float) -> float:
        if not self.enabled or not self.windows:
            return 1.0
        speed = 1.0
        for w in self.windows:
            hp = max(0.0, float(w.plateau_sec)) * 0.5
            hw = max(hp + 0.12, float(w.half_width_sec))
            ramp_w = max(0.12, hw - hp)
            min_v = max(0.20, min(1.0, float(w.min_speed)))
            dist = src_t - float(w.center_sec)
            ad = abs(dist)
            if ad <= hp:
                # Flat Bullet-Time plateau holding minimum speed steadily
                speed = min(speed, min_v)
            elif ad <= hw:
                # Smooth raised-cosine shoulder from 1.0 down to min_speed at plateau edge
                u = (ad - hp) / ramp_w
                c = 0.5 * (1.0 + math.cos(math.pi * u))
                dip_speed = 1.0 - (1.0 - min_v) * c
                speed = min(speed, dip_speed)
            elif -(hw + 0.65 * ramp_w) <= dist < -hw:
                # Brief pre-hit acceleration ramp right before entering slow-motion
                u = (dist + hw + 0.65 * ramp_w) / (0.65 * ramp_w)
                boost = 1.0 + (max(1.0, float(w.pre_boost)) - 1.0) * math.sin(math.pi * u)
                speed = max(speed, boost)
            elif hw < dist <= (hw + 0.55 * ramp_w) and float(w.post_boost) > 1.0:
                # Crisp snap-out acceleration ramp when exiting slow-motion
                u = (dist - hw) / (0.55 * ramp_w)
                boost = 1.0 + (float(w.post_boost) - 1.0) * math.sin(math.pi * u)
                speed = max(speed, boost)
        return max(0.20, min(2.0, speed))

    def build_timeline(
        self,
        src_start: float,
        src_end: float,
        out_fps: int = 60,
        target_out_duration: float | None = None,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Integrate instantaneous velocity into strictly increasing source timestamps at `out_fps`."""
        s0 = float(src_start)
        s1 = float(src_end)
        if s1 <= s0 + 0.05:
            return np.array([s0], dtype=np.float64), np.array([1.0], dtype=np.float64)
        fps = max(1, int(out_fps))

        def _integrate(rate_scale: float) -> tuple[list[float], list[float]]:
            times: list[float] = []
            speeds: list[float] = []
            t = s0
            while t < s1 - 1e-6:
                v = self.speed_at(t) * rate_scale
                times.append(t)
                speeds.append(v)
                t += max(1e-4, v / fps)
            return times, speeds

        times, speeds = _integrate(1.0)
        if target_out_duration is not None and target_out_duration > 0.2 and len(times) > 1:
            natural_dur = len(times) / fps
            rate_scale = max(0.55, min(1.65, natural_dur / float(target_out_duration)))
            n_target = max(2, int(round(float(target_out_duration) * fps)))
            # Re-integrate with adjusted rate scale then resample strictly monotonically onto n_target frames
            times, speeds = _integrate(rate_scale)
            raw_t = np.array(times, dtype=np.float64)
            raw_v = np.array(speeds, dtype=np.float64)
            u_old = np.linspace(0.0, 1.0, len(raw_t))
            u_new = np.linspace(0.0, 1.0, n_target)
            out_t = np.interp(u_new, u_old, raw_t)
            out_v = np.interp(u_new, u_old, raw_v)
            # Enforce strict monotonic increase
            out_t[-1] = min(s1, max(out_t[-1], out_t[-2] + 1e-6))
            for i in range(1, len(out_t)):
                if out_t[i] <= out_t[i - 1]:
                    out_t[i] = out_t[i - 1] + 1e-6
            out_t = np.clip(out_t, s0, s1)
            return out_t, out_v

        return np.array(times, dtype=np.float64), np.array(speeds, dtype=np.float64)


def compute_slowmo_entry_pulses(inst_vs: np.ndarray, fps: int = 60) -> np.ndarray:
    """Detect rapid deceleration into slow-motion and emit smooth 0..1 optical shutter impulses."""
    n = len(inst_vs)
    pulses = np.zeros((n,), dtype=np.float32)
    if n < 3:
        return pulses
    f = max(1.0, float(fps))
    decay = math.exp(-1.0 / max(1.0, 0.11 * f))
    cur = 0.0
    for i in range(1, n):
        v_prev = float(inst_vs[i - 1])
        v_cur = float(inst_vs[i])
        decel = (v_prev - v_cur) * f
        if v_cur < 1.02 and decel > 0.75:
            # Peak right as the speed ramp drops briskly into the Bullet-Time plateau
            trig = min(1.0, max(0.0, (decel - 0.75) / 1.45))
            if trig > cur:
                cur = trig
        else:
            cur *= decay
        pulses[i] = cur
    return pulses


def compute_slowmo_entry_waves_and_swells(inst_vs: np.ndarray, fps: int = 60) -> tuple[np.ndarray, np.ndarray]:
    """Return `(wave_progs, swells)` arrays driving expanding water-drop ripples and light-leak/Pro-Mist swells."""
    n = len(inst_vs)
    wave_progs = np.zeros((n,), dtype=np.float32)
    swells = np.zeros((n,), dtype=np.float32)
    if n < 3:
        return wave_progs, swells
    f = max(1.0, float(fps))
    wave_len = max(12, int(round(1.25 * f)))
    swell_attack = max(4, int(round(0.28 * f)))
    swell_decay = max(10, int(round(0.77 * f)))
    cooldown = max(20, int(round(1.6 * f)))

    last_trig = -cooldown - 1
    for i in range(1, n):
        v_prev = float(inst_vs[i - 1])
        v_cur = float(inst_vs[i])
        decel = (v_prev - v_cur) * f
        crossed_entry = v_prev > 0.84 and v_cur <= 0.84
        brisk_entry = v_cur < 0.90 and decel > 0.65
        if (crossed_entry or brisk_entry) and (i - last_trig >= cooldown):
            last_trig = i
            # Expanding radial water-drop ripple progress (0.02 -> 1.0 over 1.25s)
            w_end = min(n, i + wave_len)
            for k in range(i, w_end):
                u = (k - i) / max(1.0, float(wave_len - 1))
                wave_progs[k] = max(wave_progs[k], float(0.02 + 0.98 * u))
            # Smooth raised-bell + decay swell over 1.05s for sunset light-leak & Pro-Mist bloom
            s_end = min(n, i + swell_attack + swell_decay)
            for k in range(i, s_end):
                d = k - i
                if d < swell_attack:
                    u = d / max(1.0, float(swell_attack))
                    val = 0.5 * (1.0 - math.cos(math.pi * u))
                else:
                    u = (d - swell_attack) / max(1.0, float(swell_decay))
                    val = (1.0 - u) ** 1.65
                swells[k] = max(swells[k], float(val))
    return wave_progs, swells


def _make_alpha_weight_luts() -> tuple[np.ndarray, np.ndarray]:
    idx = np.arange(256, dtype=np.float32)
    w1 = np.clip((idx - 35.0) / (210.0 - 35.0), 0.0, 1.0).astype(np.float32)
    w1[210:] = 1.0
    w1[:36] = 0.0
    w2 = (1.0 - w1).astype(np.float32)
    return w1, w2


_ALPHA_W1_LUT, _ALPHA_W2_LUT = _make_alpha_weight_luts()
_COLOR_LUT_CACHE: dict[tuple[float, float], np.ndarray] = {}
_SAT_MAT_CACHE: dict[float, np.ndarray] = {}
_SPOT_GRID_CACHE: dict[tuple[int, int], tuple[np.ndarray, np.ndarray]] = {}
_PEARL_RIM_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))


def _build_color_lut(brightness: float, gamma: float) -> np.ndarray:
    key = (round(float(brightness), 4), round(float(gamma), 4))
    cached = _COLOR_LUT_CACHE.get(key)
    if cached is not None:
        return cached
    x = np.arange(256, dtype=np.float32) / 255.0
    y = np.clip(x + key[0], 0.0, 1.0)
    y = np.power(y, 1.0 / max(0.25, key[1]))
    lut = np.clip(y * 255.0 + 0.5, 0, 255).astype(np.uint8)
    _COLOR_LUT_CACHE[key] = lut
    return lut


def _get_sat_matrix(sat_mult: float) -> np.ndarray:
    s = round(float(sat_mult), 4)
    cached = _SAT_MAT_CACHE.get(s)
    if cached is not None:
        return cached
    wb, wg, wr = 0.114, 0.587, 0.299
    inv = 1.0 - s
    mat = np.array(
        [
            [wb * inv + s, wg * inv, wr * inv],
            [wb * inv, wg * inv + s, wr * inv],
            [wb * inv, wg * inv, wr * inv + s],
        ],
        dtype=np.float32,
    )
    _SAT_MAT_CACHE[s] = mat
    return mat


def _apply_sat_and_lut(bgr: np.ndarray, lut: np.ndarray, sat_mult: float) -> np.ndarray:
    out = cv2.LUT(bgr, lut)
    if abs(sat_mult - 1.0) < 0.02:
        return out
    return cv2.transform(out, _get_sat_matrix(sat_mult))


class OpticalFlowFrameInterpolator:
    """Fast cached bidirectional DIS optical-flow interpolator (computes flow at low-res, warps full-res)."""

    def __init__(self, width: int, height: int, flow_w: int = 360, flow_h: int = 640) -> None:
        self.width = int(width)
        self.height = int(height)
        self.flow_w = int(flow_w)
        self.flow_h = int(flow_h)
        self.sx = self.width / float(self.flow_w)
        self.sy = self.height / float(self.flow_h)
        self._dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
        self._cached_pair: tuple[int, int] | None = None
        self._f01_q: np.ndarray | None = None
        self._f10_q: np.ndarray | None = None
        self._neg_f01_qx: np.ndarray | None = None
        self._neg_f01_qy: np.ndarray | None = None
        self._neg_f10_qx: np.ndarray | None = None
        self._neg_f10_qy: np.ndarray | None = None
        gy_f, gx_f = np.mgrid[0:self.height, 0:self.width].astype(np.float32)
        self._gx_full = gx_f
        self._gy_full = gy_f
        self._map_x = np.empty((self.height, self.width), dtype=np.float32)
        self._map_y = np.empty((self.height, self.width), dtype=np.float32)
        gy_q, gx_q = np.mgrid[0:self.flow_h, 0:self.flow_w].astype(np.float32)
        self._gx_q = gx_q
        self._gy_q = gy_q

    def _ensure_flow(self, pair_key: tuple[int, int], g0_q: np.ndarray, g1_q: np.ndarray) -> None:
        if self._cached_pair == pair_key and self._f01_q is not None and self._f10_q is not None:
            return
        if g0_q.shape != (self.flow_h, self.flow_w):
            g0_q = cv2.resize(g0_q, (self.flow_w, self.flow_h), interpolation=cv2.INTER_AREA)
        if g1_q.shape != (self.flow_h, self.flow_w):
            g1_q = cv2.resize(g1_q, (self.flow_w, self.flow_h), interpolation=cv2.INTER_AREA)
        f01 = self._dis.calc(g0_q, g1_q, None)
        f10 = self._dis.calc(g1_q, g0_q, None)
        self._f01_q = f01
        self._f10_q = f10
        self._neg_f01_qx = np.ascontiguousarray(f01[:, :, 0] * (-self.sx), dtype=np.float32)
        self._neg_f01_qy = np.ascontiguousarray(f01[:, :, 1] * (-self.sy), dtype=np.float32)
        self._neg_f10_qx = np.ascontiguousarray(f10[:, :, 0] * (-self.sx), dtype=np.float32)
        self._neg_f10_qy = np.ascontiguousarray(f10[:, :, 1] * (-self.sy), dtype=np.float32)
        self._cached_pair = pair_key

    def interpolate(
        self,
        pair_key: tuple[int, int],
        f0_bgr: np.ndarray,
        f1_bgr: np.ndarray,
        alpha: float,
        g0_q: np.ndarray | None = None,
        g1_q: np.ndarray | None = None,
        m0_q: np.ndarray | None = None,
        m1_q: np.ndarray | None = None,
        use_optical_flow: bool = True,
    ) -> tuple[np.ndarray, np.ndarray | None]:
        a = max(0.0, min(1.0, float(alpha)))
        if a <= 0.04:
            return f0_bgr, m0_q
        if a >= 0.96:
            return f1_bgr, m1_q
        if not use_optical_flow:
            return (f0_bgr if a < 0.5 else f1_bgr), (m0_q if a < 0.5 else m1_q)

        if g0_q is None:
            g0_q = cv2.cvtColor(cv2.resize(f0_bgr, (self.flow_w, self.flow_h), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        if g1_q is None:
            g1_q = cv2.cvtColor(cv2.resize(f1_bgr, (self.flow_w, self.flow_h), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)

        self._ensure_flow(pair_key, g0_q, g1_q)
        assert self._neg_f01_qx is not None and self._neg_f01_qy is not None
        assert self._neg_f10_qx is not None and self._neg_f10_qy is not None
        assert self._f01_q is not None and self._f10_q is not None

        dx0 = cv2.resize(self._neg_f01_qx * a, (self.width, self.height), interpolation=cv2.INTER_LINEAR)
        dy0 = cv2.resize(self._neg_f01_qy * a, (self.width, self.height), interpolation=cv2.INTER_LINEAR)
        cv2.add(self._gx_full, dx0, dst=self._map_x)
        cv2.add(self._gy_full, dy0, dst=self._map_y)
        w0 = cv2.remap(
            f0_bgr,
            self._map_x,
            self._map_y,
            interpolation=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )

        b1 = 1.0 - a
        dx1 = cv2.resize(self._neg_f10_qx * b1, (self.width, self.height), interpolation=cv2.INTER_LINEAR)
        dy1 = cv2.resize(self._neg_f10_qy * b1, (self.width, self.height), interpolation=cv2.INTER_LINEAR)
        cv2.add(self._gx_full, dx1, dst=self._map_x)
        cv2.add(self._gy_full, dy1, dst=self._map_y)
        w1 = cv2.remap(
            f1_bgr,
            self._map_x,
            self._map_y,
            interpolation=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        frame_out = cv2.addWeighted(w0, b1, w1, a, 0.0)

        mask_out = None
        if m0_q is not None and m1_q is not None:
            mh, mw = m0_q.shape[:2]
            if (mw, mh) == (self.flow_w, self.flow_h):
                wm0 = cv2.remap(
                    m0_q,
                    self._gx_q - a * self._f01_q[:, :, 0],
                    self._gy_q - a * self._f01_q[:, :, 1],
                    interpolation=cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_REPLICATE,
                )
                wm1 = cv2.remap(
                    m1_q,
                    self._gx_q - (1.0 - a) * self._f10_q[:, :, 0],
                    self._gy_q - (1.0 - a) * self._f10_q[:, :, 1],
                    interpolation=cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_REPLICATE,
                )
                mask_out = cv2.addWeighted(wm0, 1.0 - a, wm1, a, 0.0)
            else:
                mask_out = cv2.addWeighted(m0_q, 1.0 - a, m1_q, a, 0.0)
        return frame_out, mask_out


class SubjectSegmenterTracker:
    """AI person segmentation using MediaPipe Selfie Segmenter + main-dancer affinity lock."""

    def __init__(
        self,
        model_path: Path | None = None,
        use_mediapipe: bool = True,
        work_w: int = 360,
        work_h: int = 640,
    ) -> None:
        self.work_w = int(work_w)
        self.work_h = int(work_h)
        self.model_path = Path(model_path) if model_path is not None else DEFAULT_MODEL_PATH
        self._segmenter = None
        self._mp = None
        self._prev_gray: np.ndarray | None = None
        self._prev_cx: float | None = None
        self._dilate_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
        self._core_erode_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        self._morph_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))

        if use_mediapipe and self.model_path.is_file():
            try:
                import mediapipe as mp
                from mediapipe.tasks import python as mp_python
                from mediapipe.tasks.python import vision

                opts = vision.ImageSegmenterOptions(
                    base_options=mp_python.BaseOptions(model_asset_path=str(self.model_path)),
                    running_mode=vision.RunningMode.IMAGE,
                    output_confidence_masks=True,
                    output_category_mask=False,
                )
                self._segmenter = vision.ImageSegmenter.create_from_options(opts)
                self._mp = mp
            except Exception as exc:
                logger.warning("MediaPipe segmenter unavailable (%s); falling back to HSV+motion mask.", exc)
                self._segmenter = None

    def close(self) -> None:
        if self._segmenter is not None:
            try:
                self._segmenter.close()
            except Exception:
                pass
            self._segmenter = None

    def __enter__(self) -> "SubjectSegmenterTracker":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def _raw_confidence_mask(self, bgr_q: np.ndarray, gray_q: np.ndarray) -> np.ndarray:
        if self._segmenter is not None and self._mp is not None:
            rgb = cv2.cvtColor(bgr_q, cv2.COLOR_BGR2RGB)
            mp_img = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
            res = self._segmenter.segment(mp_img)
            if res.confidence_masks:
                if len(res.confidence_masks) >= 6:
                    # Multiclass model: 0=background, 1=hair, 2=body-skin, 3=face-skin, 4=clothes, 5=accessories
                    bg_conf = np.squeeze(res.confidence_masks[0].numpy_view()).astype(np.float32)
                    conf = 1.0 - bg_conf
                else:
                    conf = np.squeeze(res.confidence_masks[0].numpy_view()).astype(np.float32)
                if conf.shape != (bgr_q.shape[0], bgr_q.shape[1]):
                    conf = cv2.resize(conf, (bgr_q.shape[1], bgr_q.shape[0]), interpolation=cv2.INTER_LINEAR)
                return np.clip(conf, 0.0, 1.0)

        # Deterministic offline fallback: HSV warm/crimson outfit + motion energy
        hsv = cv2.cvtColor(bgr_q, cv2.COLOR_BGR2HSV)
        h, s, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
        crimson = (((h <= 18) | (h >= 158)) & (s >= 45) & (v >= 28)).astype(np.uint8) * 255
        if self._prev_gray is not None:
            diff = cv2.absdiff(gray_q, self._prev_gray)
            mot = (diff >= 18).astype(np.uint8) * 255
            raw = cv2.bitwise_or(crimson, mot)
        else:
            raw = crimson
        raw = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, self._morph_k)
        raw = cv2.morphologyEx(raw, cv2.MORPH_OPEN, self._morph_k)
        return raw.astype(np.float32) / 255.0

    def segment_frame(self, bgr_q: np.ndarray) -> tuple[np.ndarray, tuple[float, float, float, float]]:
        """Return `(mask_u8_360x640, (cx_norm, cy_norm, y_top_norm, y_bot_norm))`."""
        if bgr_q.shape[1] != self.work_w or bgr_q.shape[0] != self.work_h:
            bgr_q = cv2.resize(bgr_q, (self.work_w, self.work_h), interpolation=cv2.INTER_AREA)
        gray_q = cv2.cvtColor(bgr_q, cv2.COLOR_BGR2GRAY)
        raw_conf = self._raw_confidence_mask(bgr_q, gray_q)
        motion = cv2.absdiff(gray_q, self._prev_gray).astype(np.float32) if self._prev_gray is not None else np.zeros_like(gray_q, dtype=np.float32)
        mask_u8, bbox = self._isolate_main_dancer_mask(bgr_q, raw_conf, motion)
        self._prev_gray = gray_q
        self._prev_cx = bbox[0]
        return mask_u8, bbox

    def _isolate_main_dancer_mask(
        self,
        bgr_q: np.ndarray,
        raw_conf: np.ndarray,
        motion: np.ndarray,
    ) -> tuple[np.ndarray, tuple[float, float, float, float]]:
        H, W = raw_conf.shape[:2]
        hsv = cv2.cvtColor(bgr_q, cv2.COLOR_BGR2HSV)
        h_ch, s_ch, v_ch = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
        crimson_map = (((h_ch <= 16) | (h_ch >= 160)) & (s_ch >= 55) & (v_ch >= 32))
        # Intersect crimson with person confidence so red wall art / lasers never steal the anchor
        crimson_person = crimson_map & (raw_conf > 0.28)
        crimson_person[int(0.80 * H):, :] = False

        nl_c, _, stats_c, _ = cv2.connectedComponentsWithStats(crimson_person.astype(np.uint8), connectivity=8)
        best_c_area = 0
        crim_cx: float | None = None
        crim_box: tuple[int, int, int, int] | None = None
        for i in range(1, nl_c):
            area = int(stats_c[i, cv2.CC_STAT_AREA])
            if area >= 250 and area > best_c_area:
                best_c_area = area
                x0 = int(stats_c[i, cv2.CC_STAT_LEFT])
                y0 = int(stats_c[i, cv2.CC_STAT_TOP])
                bw = int(stats_c[i, cv2.CC_STAT_WIDTH])
                bh = int(stats_c[i, cv2.CC_STAT_HEIGHT])
                crim_cx = (x0 + 0.5 * bw) / float(W)
                crim_box = (x0, y0, bw, bh)

        if crim_cx is not None:
            anchor_cx = (0.72 * crim_cx + 0.28 * self._prev_cx) if self._prev_cx is not None else crim_cx
        else:
            anchor_cx = self._prev_cx if self._prev_cx is not None else 0.50

        # Suppress static seated bystanders outside dancer's horizontal corridor; suppress wall murals above collar
        x_norm = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]
        corridor = np.clip(1.0 - (np.abs(x_norm - anchor_cx) - 0.17) / 0.08, 0.0, 1.0)
        y_gate = np.ones((H, 1), dtype=np.float32)
        if crim_box is not None:
            min_head_y = max(0, crim_box[1] - int(max(0.22 * H, crim_box[3] * 0.85)))
            if min_head_y > 0:
                y_gate[:min_head_y, 0] = np.linspace(0.0, 1.0, min_head_y, dtype=np.float32) ** 2
        active_limb = ((motion >= 18.0) & (raw_conf > 0.48) & (np.abs(x_norm - anchor_cx) < 0.30)).astype(np.float32)
        eff_conf = raw_conf * np.maximum(corridor, active_limb) * y_gate

        binary = (eff_conf > 0.30).astype(np.uint8)
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)

        target_cx = anchor_cx
        best_idx = -1
        best_score = -1.0
        for i in range(1, num_labels):
            area = int(stats[i, cv2.CC_STAT_AREA])
            if area < 1000:
                continue
            x0 = int(stats[i, cv2.CC_STAT_LEFT])
            bw = int(stats[i, cv2.CC_STAT_WIDTH])
            cx_n = (x0 + 0.5 * bw) / float(W)
            comp = labels == i
            crimson_ratio = float(np.mean(crimson_map[comp]))
            mot_mean = float(np.mean(motion[comp]))
            aff = math.exp(-3.5 * ((cx_n - target_cx) ** 2))
            score = (area ** 0.72) * aff * (1.0 + 3.5 * crimson_ratio + 0.08 * min(20.0, mot_mean))
            if score > best_score:
                best_score = score
                best_idx = i

        if best_idx < 0:
            mask_f = np.clip(eff_conf, 0.0, 1.0)
            return (mask_f * 255.0).astype(np.uint8), (target_cx, 0.50, 0.12, 0.92)

        win_mask = (labels == best_idx).astype(np.uint8)
        wx0 = int(stats[best_idx, cv2.CC_STAT_LEFT])
        wy0 = int(stats[best_idx, cv2.CC_STAT_TOP])
        wx1 = wx0 + int(stats[best_idx, cv2.CC_STAT_WIDTH])
        wy1 = wy0 + int(stats[best_idx, cv2.CC_STAT_HEIGHT])
        pad_x = int(0.05 * W)
        pad_y = int(0.05 * H)
        for i in range(1, num_labels):
            if i == best_idx:
                continue
            area = int(stats[i, cv2.CC_STAT_AREA])
            if area < 180:
                continue
            bx0 = int(stats[i, cv2.CC_STAT_LEFT])
            by0 = int(stats[i, cv2.CC_STAT_TOP])
            bx1 = bx0 + int(stats[i, cv2.CC_STAT_WIDTH])
            by1 = by0 + int(stats[i, cv2.CC_STAT_HEIGHT])
            if bx1 >= wx0 - pad_x and bx0 <= wx1 + pad_x and by1 >= wy0 - pad_y and by0 <= wy1 + pad_y:
                comp = labels == i
                if float(np.mean(eff_conf[comp])) >= 0.56 and float(np.mean(motion[comp])) >= 8.0:
                    win_mask[comp] = 1

        # Close and flood-fill external contours so hoodie back prints stay 100% opaque
        closed = cv2.morphologyEx(win_mask, cv2.MORPH_CLOSE, self._dilate_k)
        filled = np.zeros_like(closed)
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if contours:
            cv2.drawContours(filled, contours, -1, 1, thickness=cv2.FILLED)
        else:
            filled = closed

        # Back-spin dark-hair crown recovery above crimson hoodie collar when selfie model misses back of head
        ys_f, _ = np.where(filled > 0)
        y_top_px = int(ys_f.min()) if len(ys_f) else 0
        if crim_box is not None and 0.23 * H <= y_top_px <= 0.44 * H:
            cx0, _, cbw, _ = crim_box
            top_band = filled[y_top_px:min(H, y_top_px + 32), :]
            _, txs = np.where(top_band > 0)
            neck_x = int(np.mean(txs)) if len(txs) else int(cx0 + cbw * 0.5)
            rx = int(max(24, min(46, cbw * 0.30)))
            ry = int(max(34, min(62, rx * 1.32)))
            head_cy = max(ry + 4, y_top_px - int(ry * 0.55))
            head_el = np.zeros_like(filled)
            cv2.ellipse(head_el, (neck_x, head_cy), (rx, ry), 0, 0, 360, 1, -1)
            hair_like = ((v_ch < 92) | (raw_conf > 0.05) | (motion >= 6.0)).astype(np.uint8)
            head_add = cv2.morphologyEx(head_el & hair_like, cv2.MORPH_CLOSE, self._dilate_k)
            filled = np.maximum(filled, head_add)

        core_solid = cv2.erode(filled, self._core_erode_k)
        dil = cv2.dilate(filled, self._morph_k).astype(np.float32)
        soft = np.maximum(np.clip(eff_conf * dil, 0.0, 1.0), core_solid.astype(np.float32) * 0.94)
        soft = cv2.GaussianBlur(soft, (7, 7), 1.5)
        mask_u8 = np.clip(soft * 255.0 + 0.5, 0, 255).astype(np.uint8)

        ys, xs = np.where(filled > 0)
        if len(xs) > 0:
            cx_n = float(np.mean(xs)) / float(W)
            cy_n = float(np.mean(ys)) / float(H)
            y_top_n = float(np.min(ys)) / float(H)
            y_bot_n = float(np.max(ys)) / float(H)
        else:
            cx_n, cy_n, y_top_n, y_bot_n = target_cx, 0.50, 0.12, 0.92
        return mask_u8, (cx_n, cy_n, y_top_n, y_bot_n)


def smooth_trajectory(tracks: list[tuple[float, float, float, float]]) -> np.ndarray:
    """Smooth `(cx, cy, y_top, y_bot)` normalized dancer bounding trajectory via Savitzky-Golay."""
    arr = np.array(tracks, dtype=np.float32)
    n = len(arr)
    if n < 7:
        return arr
    win = min(41, n if n % 2 == 1 else n - 1)
    if win >= 5:
        for col in range(arr.shape[1]):
            arr[:, col] = savgol_filter(arr[:, col], window_length=win, polyorder=2)
    return np.clip(arr, 0.02, 0.98)


def compute_horizontal_velocity(tracks: np.ndarray, fps: float) -> np.ndarray:
    """Return smoothed normalized horizontal velocity `d(cx)/dt` clamped to `[-1.2, 1.2]`."""
    n = len(tracks)
    if n < 3:
        return np.zeros((n,), dtype=np.float32)
    vx = np.gradient(tracks[:, 0].astype(np.float32)) * max(1.0, float(fps))
    win = min(15, n if n % 2 == 1 else n - 1)
    if win >= 5:
        vx = savgol_filter(vx, window_length=win, polyorder=2)
    elif n >= 3:
        kernel = np.ones(3, dtype=np.float32) / 3.0
        vx = np.convolve(vx, kernel, mode="same")
    return np.clip(vx.astype(np.float32), -1.2, 1.2)


_MOTION_KERNEL_CACHE: dict[tuple[int, int], np.ndarray] = {}


def _apply_directional_motion_blur(bgr: np.ndarray, dx: float, dy: float, strength: float, max_ksize: int = 19) -> np.ndarray:
    """Apply fast cached 1D directional shutter motion blur aligned with `(dx, dy)`."""
    s = max(0.0, min(1.0, float(strength)))
    ksize = int(round(1 + s * (max_ksize - 1))) | 1
    if ksize < 3:
        return bgr
    ang_q = int(round(math.degrees(math.atan2(dy, dx)) / 5.0)) * 5
    key = (ksize, ang_q)
    kern = _MOTION_KERNEL_CACHE.get(key)
    if kern is None:
        k = np.zeros((ksize, ksize), dtype=np.float32)
        c = ksize // 2
        rad = math.radians(ang_q)
        ca, sa = math.cos(rad), math.sin(rad)
        half = ksize * 0.5
        cv2.line(
            k,
            (int(round(c - ca * half)), int(round(c - sa * half))),
            (int(round(c + ca * half)), int(round(c + sa * half))),
            1.0,
            1,
            cv2.LINE_AA,
        )
        ks = float(k.sum())
        kern = (k / ks) if ks > 1e-5 else np.eye(ksize, dtype=np.float32) / ksize
        _MOTION_KERNEL_CACHE[key] = kern
    return cv2.filter2D(bgr, -1, kern, borderType=cv2.BORDER_REPLICATE)


def _compute_spotlight_gain(w: int, h: int, cx_n: float, cy_n: float, amount: float) -> np.ndarray:
    """Return `(h, w, 1)` float32 radial spotlight gain map centered on `(cx_n, cy_n)`."""
    if amount <= 0.01:
        return np.ones((h, w, 1), dtype=np.float32)
    key = (int(w), int(h))
    grid = _SPOT_GRID_CACHE.get(key)
    if grid is None:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        grid = (xx / max(1.0, float(w)), yy / max(1.0, float(h)))
        _SPOT_GRID_CACHE[key] = grid
    xx_n, yy_n = grid
    dx = (xx_n - cx_n) / 0.42
    dy = (yy_n - cy_n) / 0.52
    d2 = dx * dx + dy * dy
    spot = np.exp(-1.15 * d2)
    # Lift subject neighborhood slightly (+14%), dim outer KTV room walls (-38% * amount)
    gain = (1.0 - 0.38 * amount) + (0.52 * amount) * spot
    return np.clip(gain, 0.35, 1.18)[:, :, None]


def _draw_shockwave_and_sparks(
    glow_q: np.ndarray,
    cx_n: float,
    cy_n: float,
    spark_bgr: tuple[int, int, int],
    beat_pulse: float,
    drop_pulse: float,
    time_sec: float,
    spark_mult: float = 1.0,
    shockwave_mult: float = 1.0,
) -> None:
    """Draw expanding beat shockwave rings & rising bokeh sparks on quarter-res glow buffer."""
    gh, gw = glow_q.shape[:2]
    cx = int(cx_n * gw)
    cy = int(cy_n * gh)
    if shockwave_mult > 0.01 and drop_pulse > 0.08:
        prog = 1.0 - drop_pulse
        radius = int(gw * (0.14 + 0.58 * prog))
        thickness = max(2, int(round(2 + 8 * drop_pulse)))
        col = tuple(int(c * min(1.0, drop_pulse * 1.15 * shockwave_mult)) for c in spark_bgr)
        cv2.circle(glow_q, (cx, cy), radius, col, thickness, cv2.LINE_AA)
        cv2.circle(glow_q, (cx, cy), max(8, radius - 14), tuple(int(c * 0.45) for c in col), max(1, thickness // 2), cv2.LINE_AA)

    if spark_mult <= 0.01:
        return

    # 18 deterministic rising neon sparks drifting around the dancer perimeter
    n_sparks = 18
    intensity = (0.38 + 0.62 * max(beat_pulse, drop_pulse)) * spark_mult
    for k in range(n_sparks):
        seed = (k * 2654435761) & 0xFFFFFFFF
        px_base = ((seed & 0xFF) / 255.0) * 0.88 + 0.06
        speed_y = 0.09 + ((seed >> 8) & 0xFF) / 255.0 * 0.14
        phase = ((seed >> 16) & 0xFF) / 255.0
        py_n = 1.05 - ((time_sec * speed_y + phase) % 1.15)
        sway = 0.035 * math.sin(time_sec * 1.8 + k * 1.3)
        sx = int((px_base + sway) * gw)
        sy = int(py_n * gh)
        if 0 <= sx < gw and 0 <= sy < gh:
            rad = max(1, int(round(1.5 + (k % 3) * 0.8 + 1.4 * beat_pulse)))
            col = tuple(int(c * intensity * (0.55 + 0.45 * ((k % 4) / 3.0))) for c in spark_bgr)
            cv2.circle(glow_q, (sx, sy), rad, col, -1, cv2.LINE_AA)


def _blend_premul_rgba(canvas_bgr: np.ndarray, rgb_bgr: np.ndarray, alpha_u8: np.ndarray) -> np.ndarray:
    """Fast integer premultiplied-RGB + 8-bit alpha composite over opaque BGR canvas."""
    if not np.any(alpha_u8):
        return canvas_bgr
    a_u16 = alpha_u8[:, :, None].astype(np.uint16)
    inv_a = 255 - a_u16
    base = (canvas_bgr.astype(np.uint16) * inv_a) >> 8
    return np.clip(base + rgb_bgr.astype(np.uint16), 0, 255).astype(np.uint8)


_RIPPLE_GRID_CACHE: dict[tuple[int, int], tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
_DREAMY_LUT_CACHE: dict[tuple[float, float], np.ndarray] = {}
_LEAK_GRAD_CACHE: dict[tuple[int, int, int], np.ndarray] = {}


def _build_poetic_dreamy_lut(bloom_amt: float, sf_curve: float) -> np.ndarray:
    """Cached 3-channel (256, 1, 3) BGR LUT for milky-matte twilight shadows & rosy-peach highlights."""
    key = (round(float(bloom_amt), 2), round(float(sf_curve), 2))
    cached = _DREAMY_LUT_CACHE.get(key)
    if cached is not None:
        return cached
    k = max(0.0, min(1.0, float(bloom_amt))) * (0.60 + 0.40 * max(0.0, min(1.0, float(sf_curve))))
    x = np.linspace(0.0, 1.0, 256, dtype=np.float32)
    # Soft matte shadow lift + gentle highlight film roll-off (harmonious whole-frame grade)
    base = x * (1.0 - 0.050 * k) + 0.050 * k
    # Gentle S-curve keeping midtones creamy without crushing blacks
    scurve = base + (0.040 * k) * np.sin(2.0 * math.pi * (x - 0.30)) * (1.0 - x) * x * 4.0
    shadow_w = np.clip(1.0 - x * 1.6, 0.0, 1.0)
    high_w = np.clip((x - 0.25) / 0.75, 0.0, 1.0) * (1.0 - 0.25 * x)
    # Cool winter lavender-slate shadow lift (ref3) + warm rosy-peach skin/highlights (ref1)
    ch_b = scurve + (0.030 * k) * shadow_w - (0.015 * k) * high_w
    ch_g = scurve + (0.007 * k) * shadow_w + (0.007 * k) * high_w
    ch_r = scurve + (0.004 * k) * shadow_w + (0.038 * k) * high_w
    lut = np.empty((256, 1, 3), dtype=np.uint8)
    lut[:, 0, 0] = np.clip(ch_b * 255.0 + 0.5, 0, 255).astype(np.uint8)
    lut[:, 0, 1] = np.clip(ch_g * 255.0 + 0.5, 0, 255).astype(np.uint8)
    lut[:, 0, 2] = np.clip(ch_r * 255.0 + 0.5, 0, 255).astype(np.uint8)
    _DREAMY_LUT_CACHE[key] = lut
    return lut


def _get_leak_grad(qw: int, qh: int, leak_side: int) -> np.ndarray:
    side = int(leak_side) % 2
    key = (int(qw), int(qh), side)
    cached = _LEAK_GRAD_CACHE.get(key)
    if cached is not None:
        return cached
    yy, xx = np.mgrid[0:qh, 0:qw].astype(np.float32)
    xn = xx / max(1.0, float(qw - 1))
    yn = yy / max(1.0, float(qh - 1))
    if side == 0:
        d = (xn * 0.75 + yn * 0.65)
    else:
        d = ((1.0 - xn) * 0.75 + yn * 0.65)
    fall = np.exp(-3.1 * d * d)[:, :, None]
    # Warm amber-peach-rose sunset film-burn leak (BGR)
    leak_col = np.array([92.0, 166.0, 255.0], dtype=np.float32)[None, None, :]
    # Subtle soft secondary rose bloom band from opposite lower edge
    opp = ((1.0 - xn) if side == 0 else xn) * 0.55 + (1.0 - yn) * 0.75
    rose_fall = np.exp(-4.8 * opp * opp)[:, :, None] * 0.38
    rose_col = np.array([150.0, 128.0, 255.0], dtype=np.float32)[None, None, :]
    grad = (fall * leak_col + rose_fall * rose_col).astype(np.float32)
    _LEAK_GRAD_CACHE[key] = grad
    return grad


def _apply_water_ripple(
    frame_bgr: np.ndarray,
    mask_full: np.ndarray | None,
    cx_n: float,
    cy_n: float,
    y_top_n: float,
    ripple_amt: float,
    entry_wave_prog: float,
    sf_curve: float,
    time_sec: float,
) -> np.ndarray:
    """Apply fast low-res displacement liquid water-drop ring & ambient peripheral shimmer (0% face warp)."""
    amt = max(0.0, min(1.0, float(ripple_amt)))
    prog = float(entry_wave_prog)
    sf = max(0.0, min(1.0, float(sf_curve)))
    has_ring = 0.001 < prog < 0.999
    if amt <= 0.015 or (not has_ring and sf <= 0.05):
        return frame_bgr

    H, W = frame_bgr.shape[:2]
    key = (W, H)
    cached = _RIPPLE_GRID_CACHE.get(key)
    if cached is None:
        rw = max(60, W // 6)
        rh = max(106, H // 6)
        ly, lx = np.mgrid[0:rh, 0:rw].astype(np.float32)
        gx_low = lx / max(1.0, float(rw - 1))
        gy_low = ly / max(1.0, float(rh - 1))
        by_f, bx_f = np.mgrid[0:H, 0:W].astype(np.float32)
        map_x_buf = np.empty((H, W), dtype=np.float32)
        map_y_buf = np.empty((H, W), dtype=np.float32)
        cached = (gx_low, gy_low, bx_f, by_f, map_x_buf, map_y_buf)
        _RIPPLE_GRID_CACHE[key] = cached
    gx_low, gy_low, base_x_full, base_y_full, map_x_buf, map_y_buf = cached
    rh, rw = gx_low.shape

    aspect = W / max(1.0, float(H))
    rx = (gx_low - float(cx_n)) * aspect
    ry = gy_low - float(cy_n)
    r = np.sqrt(rx * rx + ry * ry + 1e-6)

    # Protect dancer's face/head from noticeable refraction warp
    face_cy = max(0.10, float(y_top_n) + 0.10)
    face_d2 = ((gx_low - float(cx_n)) / 0.14) ** 2 + ((gy_low - face_cy) / 0.12) ** 2
    face_shield = 1.0 - 0.85 * np.exp(-face_d2)

    dx_low = np.zeros((rh, rw), dtype=np.float32)
    dy_low = np.zeros((rh, rw), dtype=np.float32)
    crest_low: np.ndarray | None = None

    if has_ring:
        r_front = 0.04 + 0.62 * prog
        ring_env = np.exp(-((r - r_front) / 0.058) ** 2) * ((1.0 - prog) ** 1.22)
        wave = np.sin(66.0 * (r - r_front)) * ring_env * face_shield
        amp_px = (W * 0.016) * amt
        inv_r = 1.0 / r
        dx_low += (rx * inv_r) * wave * amp_px
        dy_low += (ry * inv_r) * wave * amp_px
        crest_low = np.clip(wave, 0.0, 1.0) * (20.0 * amt)

    if sf > 0.05:
        if mask_full is not None:
            mask_low = cv2.resize(mask_full, (rw, rh), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
            bg_w = np.clip(1.0 - 0.90 * mask_low, 0.0, 1.0)
        else:
            bg_w = face_shield
        amp_bg = (W * 0.0034) * amt * sf
        dx_low += amp_bg * bg_w * np.sin(gy_low * 15.0 + float(time_sec) * 2.4)
        dy_low += amp_bg * bg_w * np.cos(gx_low * 13.0 + float(time_sec) * 2.0) * 0.75

    dx_full = cv2.resize(dx_low, (W, H), interpolation=cv2.INTER_LINEAR)
    dy_full = cv2.resize(dy_low, (W, H), interpolation=cv2.INTER_LINEAR)
    cv2.add(base_x_full, dx_full, dst=map_x_buf)
    cv2.add(base_y_full, dy_full, dst=map_y_buf)
    out = cv2.remap(
        frame_bgr,
        map_x_buf,
        map_y_buf,
        interpolation=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT_101,
    )
    if crest_low is not None and float(crest_low.max()) > 0.5:
        crest_3_low = np.clip(
            crest_low[:, :, None] * np.array([1.0, 0.96, 0.90], dtype=np.float32)[None, None, :] + 0.5,
            0.0,
            255.0,
        ).astype(np.uint8)
        crest_bgr_full = cv2.resize(crest_3_low, (W, H), interpolation=cv2.INTER_LINEAR)
        out = cv2.add(out, crest_bgr_full)
    return out


def _apply_poetic_dreamy_grade(
    frame_bgr: np.ndarray,
    bloom_amt: float,
    sf_curve: float,
    entry_swell: float,
    leak_side: int = 0,
) -> np.ndarray:
    """Whole-frame milky-peach poetic film LUT + 1/4 Black Pro-Mist halation + sunset light-leak swell."""
    amt = max(0.0, min(1.0, float(bloom_amt)))
    if amt <= 0.015:
        return frame_bgr
    sf = max(0.0, min(1.0, float(sf_curve)))
    swell = max(0.0, min(1.0, float(entry_swell)))

    H, W = frame_bgr.shape[:2]
    lut = _build_poetic_dreamy_lut(amt, sf)
    graded = cv2.LUT(frame_bgr, lut)

    qw, qh = max(90, W // 4), max(160, H // 4)
    q_f = cv2.resize(graded, (qw, qh), interpolation=cv2.INTER_AREA).astype(np.float32)
    hi_q = np.clip((q_f - 146.0) * (255.0 / 109.0), 0.0, 255.0)
    hi_q *= np.array([0.88, 0.95, 1.10], dtype=np.float32)[None, None, :]
    halo_scale = amt * (0.17 + 0.19 * sf + 0.15 * swell)
    glow_q = cv2.GaussianBlur(hi_q, (21, 21), 0) * halo_scale

    mist_w = 0.0
    if swell > 0.015:
        glow_q += _get_leak_grad(qw, qh, leak_side) * (0.34 * amt * swell)
        mist_w = min(0.28, 0.23 * amt * swell)

    delta_q = glow_q * (1.0 - (0.5 / 255.0) * q_f)
    delta_u8_q = np.clip(delta_q + 0.5, 0.0, 255.0).astype(np.uint8)
    delta_full = cv2.resize(delta_u8_q, (W, H), interpolation=cv2.INTER_LINEAR)
    screened = cv2.add(graded, delta_full)

    if mist_w > 0.01:
        mist_q = cv2.GaussianBlur(q_f, (17, 17), 0)
        mist_full = cv2.resize(np.clip(mist_q, 0.0, 255.0).astype(np.uint8), (W, H), interpolation=cv2.INTER_LINEAR)
        screened = cv2.addWeighted(screened, 1.0 - mist_w, mist_full, mist_w, 0)
    return screened


def composite_subject_focus_frame(
    frame_bgr: np.ndarray,
    mask_u8: np.ndarray,
    cx_norm: float = 0.50,
    cy_norm: float = 0.50,
    y_top_norm: float = 0.10,
    y_bot_norm: float = 0.94,
    preset_id: str = "idol-neon-focus",
    cfg: dict[str, Any] | None = None,
    beat_pulse: float = 0.0,
    drop_pulse: float = 0.0,
    time_sec: float = 0.0,
    midground_bgr_premul: np.ndarray | None = None,
    midground_alpha_u8: np.ndarray | None = None,
    ghost_history: deque[tuple[np.ndarray, np.ndarray]] | None = None,
    transition_whip: float = 0.0,
    preserve_exact_fg_core: bool = False,
    inst_speed: float = 1.0,
    vx_norm: float = 0.0,
    kick_pulse: float = 0.0,
    whip_dir: float = 1.0,
    slowmo_entry_pulse: float = 0.0,
    entry_wave_prog: float = 0.0,
    slowmo_entry_swell: float = 0.0,
) -> np.ndarray:
    """Composite the 3-layer 2.5D Depth Sandwich guaranteeing 0% occlusion inside `mask >= 210`.

    Layer 0: Auto-reframed bokeh background + dynamic tracking spotlight + velocity shutter blur.
    Layer 1: Optional ghost trail clones + shockwave/sparks + behind-subject JIZURA RGBA + rim aura.
    Layer 2: Razor-sharp foreground dancer cutout (`mask >= 210` forced strictly opaque `255`).
    """
    H, W = frame_bgr.shape[:2]
    dcfg = normalize_dance_fx(cfg)
    style = DANCE_PRESET_STYLES.get(preset_id or dcfg["danceFxPreset"], DANCE_PRESET_STYLES["idol-neon-focus"])
    bp = max(0.0, min(1.0, float(beat_pulse)))
    dp = max(0.0, min(1.0, float(drop_pulse)))
    whip = max(0.0, min(1.0, float(transition_whip)))

    # Normalize mask to quarter working size & full size
    qw, qh = max(90, W // 4), max(160, H // 4)
    if mask_u8.shape[:2] != (H, W):
        mask_full = cv2.resize(mask_u8, (W, H), interpolation=cv2.INTER_LINEAR)
    else:
        mask_full = mask_u8
    mask_q = cv2.resize(mask_full, (qw, qh), interpolation=cv2.INTER_AREA)

    # Synchronized Bullet-Time Focus Pull envelopes (0.0 at normal speed -> 1.0 in slow-mo plateau)
    raw_sf = max(0.0, min(1.0, (0.92 - float(inst_speed)) / 0.54))
    sf_curve = 0.5 * (1.0 - math.cos(math.pi * raw_sf))
    emph = float(dcfg["slowMoEmphasis"])
    sf = 0.0 if preserve_exact_fg_core else (sf_curve * emph)
    entry_hit = 0.0 if preserve_exact_fg_core else (max(0.0, min(1.0, float(slowmo_entry_pulse))) * emph)

    # Precompute sleek 4.0% cinema letterbox bar height so camera framing guarantees headroom below top bar
    bar_frac = (
        sf_curve * min(1.0, emph * 1.12)
        if (dcfg["slowMoLetterbox"] and sf > 0.015 and not preserve_exact_fg_core)
        else 0.0
    )
    bar_h_raw = int(round(H * 0.040 * bar_frac)) if bar_frac > 0.0 else 0
    bar_h = bar_h_raw if (bar_h_raw >= 2 and bar_h_raw * 2 < H - 16) else 0

    # 3-DOF Gimbal follow + Hero Slow-Mo Dolly-In + Shutter Snap + Kick Micro-Punch + Whip-Zoom
    src_bgr = frame_bgr
    eff_cx, eff_cy = float(cx_norm), float(cy_norm)
    punch_amt = float(dcfg["cameraPunch"])
    tall_scale = 0.72 + 0.28 * min(1.0, max(0.0, float(y_top_norm) / 0.10))
    dolly_amp = (style.slowmo_dolly + 0.088 * emph) * tall_scale
    dolly_z = dolly_amp * sf_curve * (0.55 + 0.45 * punch_amt) + 0.030 * entry_hit
    kick_eff = float(kick_pulse) if float(kick_pulse) > 0.0 else bp
    kick_z = 0.044 * style.kick_punch_scale * punch_amt * kick_eff
    whip_z = 0.13 * style.whip_zoom_scale * (whip * whip)
    roll_deg = (
        max(-1.0, min(1.0, float(vx_norm) * 2.4)) * style.gimbal_roll_deg * punch_amt
        + (1.6 * float(whip_dir) * (whip * whip) if style.gimbal_roll_deg > 0.01 else 0.0)
    )
    rot_guard = abs(math.sin(math.radians(roll_deg))) * 1.85 if abs(roll_deg) > 0.04 else 0.0
    if not preserve_exact_fg_core and (dcfg["autoTrackCam"] or kick_z > 0.004 or dolly_z > 0.004 or whip > 0.01 or bar_h >= 2):
        z = 1.0 + (0.032 if dcfg["autoTrackCam"] else 0.0) + dolly_z + kick_z + whip_z + rot_guard
        if z > 1.005 or abs(roll_deg) > 0.04 or bar_h >= 2:
            half_span = 0.5 / max(1.0, z)
            pan_whip = (0.045 * float(whip_dir) * (whip * whip)) if (style.whip_flash_scale == 0.0 and whip > 0.02) else 0.0
            target_x = 0.5 + 0.52 * (eff_cx - 0.5) + pan_whip
            target_x = max(half_span, min(1.0 - half_span, target_x))
            # Headroom-safe vertical framing anchored cleanly below the top cinema letterbox bar
            rot_y_loss = abs(math.sin(math.radians(roll_deg))) * (W * 0.52 / max(1.0, float(H)))
            bar_norm_safe = max(0.0, (bar_h / max(1.0, float(H))) - rot_y_loss)
            min_ty = half_span - bar_norm_safe / max(1.0, z)
            max_ty = (1.0 - half_span) + bar_norm_safe / max(1.0, z)
            base_ty = 0.5 + 0.15 * (0.5 * (y_top_norm + y_bot_norm) - 0.5)
            hero_ty = 0.38 * y_top_norm + 0.62 * eff_cy
            target_y = base_ty * (1.0 - 0.40 * sf) + hero_ty * (0.40 * sf)
            desired_top_out = (bar_h / max(1.0, float(H))) + 0.032 * (0.35 + 0.65 * sf_curve)
            head_max_ty = float(y_top_norm) + (0.5 - desired_top_out) / max(1.0, z)
            target_y = min(target_y, head_max_ty)
            target_y = max(min_ty, min(max_ty, target_y))
            M = cv2.getRotationMatrix2D((target_x * W, target_y * H), roll_deg, z)
            M[0, 2] += W * 0.5 - target_x * W
            M[1, 2] += H * 0.5 - target_y * H
            src_bgr = cv2.warpAffine(frame_bgr, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            mask_full = cv2.warpAffine(mask_full, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            mask_q = cv2.resize(mask_full, (qw, qh), interpolation=cv2.INTER_AREA)
            old_px, old_py = eff_cx * W, eff_cy * H
            eff_cx = max(0.08, min(0.92, float(M[0, 0] * old_px + M[0, 1] * old_py + M[0, 2]) / float(W)))
            eff_cy = max(0.12, min(0.88, float(M[1, 0] * old_px + M[1, 1] * old_py + M[1, 2]) / float(H)))

    # === LAYER 0: Dynamic "Time-Freeze" Background Bokeh + Cool Dim + Tracking Spotlight + Shutter Blur ===
    bg_q = cv2.resize(src_bgr, (qw, qh), interpolation=cv2.INTER_AREA)
    eff_bg_b = style.bg_brightness - 0.038 * sf
    eff_bg_g = max(0.55, style.bg_gamma - 0.14 * sf)
    eff_bg_sat = max(0.25, style.bg_sat * (1.0 - 0.40 * sf))
    bg_lut = _build_color_lut(eff_bg_b, eff_bg_g)
    bg_q = _apply_sat_and_lut(bg_q, bg_lut, eff_bg_sat)
    bokeh_amt = min(1.0, float(dcfg["bgBokeh"]) + 0.62 * sf)
    if bokeh_amt > 0.02:
        k = max(3, int(round(3 + 20 * bokeh_amt)) | 1)
        bg_q = cv2.GaussianBlur(bg_q, (k, k), 0)
    mblur_amt = float(dcfg["motionBlur"])
    if not preserve_exact_fg_core and mblur_amt > 0.02 and float(inst_speed) > 1.08:
        ramp_s = max(0.0, min(1.0, (float(inst_speed) - 1.08) / 0.26)) * mblur_amt
        bg_q = _apply_directional_motion_blur(
            bg_q,
            dx=(float(vx_norm) if abs(float(vx_norm)) > 0.03 else 1.0),
            dy=0.12,
            strength=ramp_s,
            max_ksize=15,
        )
    eff_spot = min(1.0, float(dcfg["subjectSpotlight"]) + 0.56 * sf)
    spot_gain = _compute_spotlight_gain(qw, qh, eff_cx, eff_cy, eff_spot)
    if sf > 0.015:
        cool_tint = (
            np.array([1.0 + 0.09 * sf, 1.0 - 0.02 * sf, 1.0 - 0.09 * sf], dtype=np.float32)[None, None, :]
            * (1.0 - 0.22 * sf)
        )
        bg_q = np.clip(bg_q.astype(np.float32) * (spot_gain * cool_tint), 0, 255).astype(np.uint8)
    else:
        bg_q = np.clip(bg_q.astype(np.float32) * spot_gain, 0, 255).astype(np.uint8)

    # === LAYER 1 (quarter-res sub-effects behind dancer): Ghost Trail + Shockwave/Sparks + Neon/Pearl Rim ===
    fg_q = cv2.resize(src_bgr, (qw, qh), interpolation=cv2.INTER_AREA)
    layer1_q = np.zeros_like(bg_q, dtype=np.float32)

    ghost_strength = float(dcfg["ghostTrail"]) * style.ghost_mult
    if ghost_strength > 0.02 and ghost_history is not None:
        offsets = [(-3, style.ghost_a_bgr, 0.50), (-6, style.ghost_b_bgr, 0.34)]
        hist_len = len(ghost_history)
        for lag, tint_bgr, mult in offsets:
            idx = hist_len + lag
            if 0 <= idx < hist_len:
                g_bgr, g_mask = ghost_history[idx]
                gm_f = (g_mask.astype(np.float32) / 255.0)[:, :, None]
                tint = np.array(tint_bgr, dtype=np.float32)[None, None, :] / 255.0
                shift_px = int(round((1 if lag == -3 else -1) * (5 + 8 * bp)))
                if shift_px != 0:
                    M_g = np.array([[1.0, 0.0, float(shift_px)], [0.0, 1.0, 0.0]], dtype=np.float32)
                    g_bgr = cv2.warpAffine(g_bgr, M_g, (qw, qh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
                    gm_f = cv2.warpAffine(gm_f[:, :, 0], M_g, (qw, qh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)[:, :, None]
                echo = (g_bgr.astype(np.float32) * (0.45 + 0.55 * tint)) * gm_f * (ghost_strength * mult)
                layer1_q += echo
        ghost_history.append((fg_q.copy(), mask_q.copy()))
    elif ghost_history is not None and style.ghost_mult > 0.02:
        ghost_history.append((fg_q.copy(), mask_q.copy()))

    if style.spark_mult > 0.01 or style.shockwave_mult > 0.01:
        glow_buf = np.zeros_like(bg_q)
        _draw_shockwave_and_sparks(
            glow_buf,
            eff_cx,
            eff_cy,
            style.spark_bgr,
            bp,
            dp,
            time_sec,
            spark_mult=style.spark_mult,
            shockwave_mult=style.shockwave_mult,
        )
        if np.any(glow_buf):
            glow_blur = cv2.GaussianBlur(glow_buf, (9, 9), 0)
            layer1_q += glow_blur.astype(np.float32) * 0.90 + glow_buf.astype(np.float32) * 0.65

    aura_strength = float(dcfg["neonAura"]) * style.aura_mult
    if aura_strength > 0.02:
        rad = max(3, int(round(5 + 6 * bp + 4 * dp)))
        k_el = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (rad * 2 + 1, rad * 2 + 1))
        outer = cv2.dilate(mask_q, k_el)
        rim = cv2.subtract(outer, mask_q)
        rim_soft = cv2.GaussianBlur(rim, (13, 13), 0).astype(np.float32) / 255.0
        # Animated vertical dual-tone saber gradient
        grad_t = np.linspace(0.0, 1.0, qh, dtype=np.float32)[:, None]
        grad_t = 0.5 + 0.5 * np.sin((grad_t * 2.0 + time_sec * 0.65) * math.pi)
        top_c = np.array(style.aura_top_bgr, dtype=np.float32)
        bot_c = np.array(style.aura_bot_bgr, dtype=np.float32)
        grad_bgr = (top_c[None, None, :] * (1.0 - grad_t[:, :, None]) + bot_c[None, None, :] * grad_t[:, :, None])
        layer1_q += grad_bgr * (rim_soft[:, :, None] * (aura_strength * (1.05 + 0.55 * bp)))

    # Tight upper-body optical hair-light rim (active exclusively during slow-mo windows)
    pearl_amp = 0.22 * sf + 0.18 * entry_hit
    if pearl_amp > 0.015:
        outer_p = cv2.dilate(mask_q, _PEARL_RIM_KERNEL)
        rim_p = cv2.subtract(outer_p, mask_q)
        rim_p_soft = cv2.GaussianBlur(rim_p, (5, 5), 0).astype(np.float32) * (pearl_amp / 255.0)
        y_falloff = np.clip(1.28 - 1.05 * np.linspace(0.0, 1.0, qh, dtype=np.float32)[:, None], 0.0, 1.0)
        pearl_bgr = np.array([238.0, 246.0, 255.0], dtype=np.float32)[None, None, :]
        layer1_q += pearl_bgr * (rim_p_soft * y_falloff)[:, :, None]

    if np.any(layer1_q):
        bg_plus_l1_q = np.clip(bg_q.astype(np.float32) + layer1_q, 0, 255).astype(np.uint8)
    else:
        bg_plus_l1_q = bg_q

    # Layer 1c: Behind-subject JIZURA kinetic typography (blended at native overlay resolution BEFORE upscale & Layer 2!)
    has_mid_text = midground_bgr_premul is not None and midground_alpha_u8 is not None
    if has_mid_text and dcfg["textBehindSubject"]:
        mid_rgb = midground_bgr_premul
        mid_a = midground_alpha_u8
        mh, mw = mid_rgb.shape[:2]
        if mid_a.shape[:2] != (mh, mw):
            mid_a = cv2.resize(mid_a, (mw, mh), interpolation=cv2.INTER_LINEAR)
        # Defense-in-depth: never let accidental full-screen opaque plates hide the dance video
        if float((mid_a > 120).mean()) > 0.52:
            mid_a = ((mid_a.astype(np.uint16) * 56) >> 8).astype(np.uint8)
            mid_rgb = ((mid_rgb.astype(np.uint16) * 56) >> 8).astype(np.uint8)
        canvas_mid = cv2.resize(bg_plus_l1_q, (mw, mh), interpolation=cv2.INTER_LINEAR)
        canvas_mid = _blend_premul_rgba(canvas_mid, mid_rgb, mid_a)
        canvas_bgr = canvas_mid if (mh, mw) == (H, W) else cv2.resize(canvas_mid, (W, H), interpolation=cv2.INTER_LINEAR)
    else:
        canvas_bgr = cv2.resize(bg_plus_l1_q, (W, H), interpolation=cv2.INTER_LINEAR)

    # === LAYER 2: Razor-Sharp Foreground Dancer Cutout (STRICT 0% OCCLUSION CORE) ===
    if preserve_exact_fg_core:
        fg_sharp = src_bgr
    else:
        eff_fg_b = style.fg_brightness + 0.024 * sf + 0.036 * entry_hit
        eff_fg_g = style.fg_gamma + 0.07 * sf + 0.05 * entry_hit
        eff_fg_s = style.fg_sat + 0.06 * sf
        fg_lut = _build_color_lut(eff_fg_b, eff_fg_g)
        fg_sharp = _apply_sat_and_lut(src_bgr, fg_lut, eff_fg_s)
        eff_sharpen = style.fg_sharpen + 0.18 * sf
        if eff_sharpen > 0.01:
            fg_blur = cv2.GaussianBlur(fg_sharp, (0, 0), 1.15)
            fg_sharp = cv2.addWeighted(fg_sharp, 1.0 + eff_sharpen, fg_blur, -eff_sharpen, 0)

    # Map mask >= 210 strictly to 1.000 opaque and <= 25 to 0.0, smooth feather in between
    w1 = cv2.LUT(mask_full, _ALPHA_W1_LUT)
    w2 = cv2.LUT(mask_full, _ALPHA_W2_LUT)
    out = cv2.blendLinear(fg_sharp, canvas_bgr, w1, w2)

    if has_mid_text and not dcfg["textBehindSubject"] and dcfg["danceTextMode"] not in ("off", "karaoke-bottom"):
        mid_rgb = midground_bgr_premul
        mid_a = midground_alpha_u8
        if mid_rgb.shape[:2] != (H, W):
            mid_rgb = cv2.resize(mid_rgb, (W, H), interpolation=cv2.INTER_LINEAR)
        if mid_a.shape[:2] != (H, W):
            mid_a = cv2.resize(mid_a, (W, H), interpolation=cv2.INTER_LINEAR)
        out = _blend_premul_rgba(out, mid_rgb, mid_a)

    # Seamless Whip-Zoom directional pan blur (kinetic-motion-pro) or legacy RGB/flash whip
    if whip > 0.04 and not preserve_exact_fg_core:
        if style.rgb_whip_scale > 0.01 or style.whip_flash_scale > 0.01:
            whipped = out
            if style.rgb_whip_scale > 0.01:
                shift = max(1, int(round(14 * whip * style.rgb_whip_scale)))
                whipped = out.copy()
                whipped[:, shift:, 2] = out[:, :-shift, 2]
                whipped[:, :-shift, 0] = out[:, shift:, 0]
            flash = int(round(75 * whip * style.whip_flash_scale))
            if flash > 0:
                out = np.clip(whipped.astype(np.int16) + flash, 0, 255).astype(np.uint8)
            else:
                out = whipped
        elif mblur_amt > 0.02:
            out = _apply_directional_motion_blur(
                out,
                dx=float(whip_dir),
                dy=0.08,
                strength=min(1.0, whip * (0.65 + 0.55 * mblur_amt)),
                max_ksize=23,
            )

    # Whole-frame poetic optical lens FX (water-wave ripple + milky-peach film LUT + Pro-Mist halation + sunset light-leak)
    if not preserve_exact_fg_core:
        ripple_amt = float(dcfg["waterRipple"])
        if ripple_amt > 0.015:
            out = _apply_water_ripple(
                out,
                mask_full=mask_full,
                cx_n=eff_cx,
                cy_n=eff_cy,
                y_top_n=float(y_top_norm),
                ripple_amt=ripple_amt,
                entry_wave_prog=float(entry_wave_prog),
                sf_curve=sf_curve,
                time_sec=float(time_sec),
            )
        bloom_amt = float(dcfg["dreamyBloom"])
        if bloom_amt > 0.015:
            out = _apply_poetic_dreamy_grade(
                out,
                bloom_amt=bloom_amt,
                sf_curve=sf_curve,
                entry_swell=float(slowmo_entry_swell),
                leak_side=(0 if float(whip_dir) >= 0.0 else 1),
            )

    # Animated Anamorphic 2.39:1 Cinema Letterbox Bars (glides open exclusively during slow-mo)
    if bar_h >= 2:
        matte = np.array([12.0, 9.0, 7.0], dtype=np.float32)
        alpha_m = 0.90
        out[:bar_h] = np.clip(out[:bar_h].astype(np.float32) * (1.0 - alpha_m) + matte * alpha_m, 0, 255).astype(np.uint8)
        out[H - bar_h:] = np.clip(out[H - bar_h:].astype(np.float32) * (1.0 - alpha_m) + matte * alpha_m, 0, 255).astype(np.uint8)
        feather = min(8, max(2, H // 240))
        if bar_h + feather < H - bar_h - feather:
            fade_top = np.linspace(0.28 * bar_frac, 0.0, feather, dtype=np.float32)[:, None, None]
            fade_bot = fade_top[::-1]
            out[bar_h:bar_h + feather] = np.clip(out[bar_h:bar_h + feather].astype(np.float32) * (1.0 - fade_top), 0, 255).astype(np.uint8)
            out[H - bar_h - feather:H - bar_h] = np.clip(out[H - bar_h - feather:H - bar_h].astype(np.float32) * (1.0 - fade_bot), 0, 255).astype(np.uint8)
        line_a = 0.30 * bar_frac
        line_col = np.array([225.0, 236.0, 248.0], dtype=np.float32)
        out[bar_h] = np.clip(out[bar_h].astype(np.float32) * (1.0 - line_a) + line_col * line_a, 0, 255).astype(np.uint8)
        out[H - 1 - bar_h] = np.clip(out[H - 1 - bar_h].astype(np.float32) * (1.0 - line_a) + line_col * line_a, 0, 255).astype(np.uint8)

    return out


def _probe_video_meta(video_path: Path) -> tuple[int, int, float, float]:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate,duration:stream_side_data=rotation",
            "-of", "json", str(video_path),
        ],
        text=True,
    )
    import json

    info = json.loads(out)
    st = info["streams"][0]
    w, h = int(st["width"]), int(st["height"])
    rot = 0.0
    for sd in st.get("side_data_list") or []:
        if "rotation" in sd:
            rot = float(sd["rotation"])
    if abs(rot) in (90.0, 270.0):
        w, h = h, w
    fr = st.get("avg_frame_rate") or st.get("r_frame_rate") or "30/1"
    if "/" in fr:
        n, d = fr.split("/", 1)
        fps = float(n) / max(1.0, float(d))
    else:
        fps = float(fr)
    dur = float(st.get("duration") or 0.0)
    if dur <= 0.0:
        fmt_out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video_path)],
            text=True,
        ).strip()
        dur = float(fmt_out or 0.0)
    return w, h, fps, dur


def _decode_clip_frames_pipe(video_path: Path, start_sec: float, dur_sec: float, width: int, height: int, fps: float) -> subprocess.Popen[bytes]:
    vf = f"fps={fps:.4f},scale={width}:{height}:force_original_aspect_ratio=increase:flags=bicubic,crop={width}:{height},format=bgr24"
    return subprocess.Popen(
        [
            "ffmpeg", "-v", "error",
            "-ss", f"{start_sec:.3f}", "-t", f"{dur_sec:.3f}",
            "-i", str(video_path),
            "-vf", vf,
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
        ],
        stdout=subprocess.PIPE,
    )


def _compute_pulse(t_sec: float, beats_sec: np.ndarray, drops_sec: np.ndarray) -> tuple[float, float]:
    bp = 0.0
    if len(beats_sec):
        idx = int(np.searchsorted(beats_sec, t_sec))
        d = 10.0
        if idx > 0:
            d = min(d, abs(t_sec - float(beats_sec[idx - 1])))
        if idx < len(beats_sec):
            d = min(d, abs(float(beats_sec[idx]) - t_sec))
        bp = math.exp(-7.5 * d)
    dp = 0.0
    if len(drops_sec):
        idx = int(np.searchsorted(drops_sec, t_sec))
        for k in (idx - 1, idx):
            if 0 <= k < len(drops_sec):
                dt = t_sec - float(drops_sec[k])
                if -0.04 <= dt <= 0.65:
                    dp = max(dp, math.exp(-5.0 * max(0.0, dt)))
    return min(1.0, bp), min(1.0, dp)


def _compute_kick_pulse(t_sec: float, beats_sec: np.ndarray) -> float:
    """Crisp asymmetric kick-drum punch envelope decaying fast after each beat."""
    if not len(beats_sec):
        return 0.0
    idx = int(np.searchsorted(beats_sec, t_sec, side="right")) - 1
    if idx < 0:
        return 0.0
    dt = t_sec - float(beats_sec[idx])
    if 0.0 <= dt <= 0.30:
        return float(math.exp(-14.5 * dt))
    return 0.0


def _read_exact(stream: Any, n_bytes: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n_bytes:
        chunk = stream.read(n_bytes - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


_VI_BOLD_FONT_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)


def _resolve_vietnamese_bold_font(px_size: int) -> Any:
    """Resolve a portable bold TrueType font with complete Vietnamese Unicode diacritics."""
    from PIL import ImageFont

    size = max(12, int(px_size))
    for path_str in _VI_BOLD_FONT_CANDIDATES:
        fp = Path(path_str)
        if fp.is_file():
            try:
                return ImageFont.truetype(str(fp), size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def build_karaoke_cues_from_lines(lines_or_cues: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Normalize `meta.karaokeCues` or `project.lines` into clean sung MV lyric cues."""
    if not lines_or_cues:
        return []
    skip_kinds = {"declaration", "closer", "comment_glow"}
    cues: list[dict[str, Any]] = []
    for item in lines_or_cues:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "")
        if kind in skip_kinds:
            continue
        text = str(item.get("text") if item.get("text") is not None else item.get("lyricSource") or "").strip()
        if not text or text.startswith("//"):
            continue
        s_ms = int(item.get("startMs", item.get("start_ms", 0)) or 0)
        e_ms = int(item.get("endMs", item.get("end_ms", s_ms + 1200)) or (s_ms + 1200))
        if e_ms <= s_ms + 80:
            continue
        raw_words = item.get("words") or []
        norm_words: list[dict[str, Any]] = []
        for w in raw_words:
            if not isinstance(w, dict):
                continue
            wt = str(w.get("word") or w.get("text") or "").strip()
            if not wt:
                continue
            ws = int(w.get("startMs", w.get("start_ms", s_ms)) or s_ms)
            we = int(w.get("endMs", w.get("end_ms", ws + 120)) or (ws + 120))
            norm_words.append({"word": wt, "startMs": max(s_ms, ws), "endMs": max(ws + 30, min(e_ms + 250, we))})
        cues.append({"startMs": s_ms, "endMs": e_ms, "text": text, "words": norm_words})
    cues.sort(key=lambda c: c["startMs"])
    return cues


class DanceKaraokeLyricOverlay:
    """Fast pre-rendered 60fps lower-third MV karaoke subtitle renderer (0% upper-body occlusion)."""

    def __init__(
        self,
        cues: list[dict[str, Any]],
        width: int = 1080,
        height: int = 1920,
        palette: str = "champagne",
    ) -> None:
        from PIL import Image, ImageDraw

        self.width = int(width)
        self.height = int(height)
        self.palette = str(palette or "champagne")
        self.strip_h = max(44, int(round(self.height * 0.11)))
        self.y_center = int(round(self.height * 0.862))
        self.slide_px = max(2, int(round(self.height * 0.007)))
        self.sweep_feather = max(4, int(round(self.width * 0.012)))
        self._items: list[dict[str, Any]] = []

        norm_cues = build_karaoke_cues_from_lines(cues)
        if not norm_cues:
            return

        base_px = max(16, int(round(self.width * 0.046)))
        max_text_w = self.width * 0.86
        stroke_w = max(1, int(round(self.width * 0.0032)))
        shadow_sigma = max(2.0, self.width * 0.007)
        glow_sigma = max(1.8, self.width * 0.0055)
        tmp_draw = ImageDraw.Draw(Image.new("RGBA", (8, 8), (0, 0, 0, 0)))

        n = len(norm_cues)
        for idx, cue in enumerate(norm_cues):
            text = cue["text"]
            s_sec = cue["startMs"] / 1000.0
            e_sec = cue["endMs"] / 1000.0
            gap_prev = (s_sec - norm_cues[idx - 1]["endMs"] / 1000.0) if idx > 0 else 1.0
            gap_next = (norm_cues[idx + 1]["startMs"] / 1000.0 - e_sec) if idx + 1 < n else 1.0
            lead_in = min(0.14, max(0.0, gap_prev * 0.5))
            tail_out = min(0.20, max(0.0, gap_next * 0.5))

            px = base_px
            font = _resolve_vietnamese_bold_font(px)
            tw = float(tmp_draw.textlength(text, font=font))
            while tw > max_text_w and px > 12:
                px -= 2
                font = _resolve_vietnamese_bold_font(px)
                tw = float(tmp_draw.textlength(text, font=font))

            x0 = int(round((self.width - tw) * 0.5))
            bbox = tmp_draw.textbbox((0, 0), text, font=font, stroke_width=stroke_w)
            glyph_h = max(1, bbox[3] - bbox[1])
            y0 = int(round((self.strip_h - glyph_h) * 0.5 - bbox[1]))

            # 1) Unsung frosted pearl-white layer + soft dark Gaussian drop-shadow
            sh_img = Image.new("RGBA", (self.width, self.strip_h), (0, 0, 0, 0))
            sh_draw = ImageDraw.Draw(sh_img)
            sh_draw.text(
                (x0, y0 + max(1, int(round(self.height * 0.0015)))),
                text,
                font=font,
                fill=(0, 0, 0, 220),
                stroke_width=stroke_w + 1,
                stroke_fill=(0, 0, 0, 220),
            )
            sh_arr = np.asarray(sh_img, dtype=np.float32)
            sh_a = cv2.GaussianBlur(sh_arr[:, :, 3], (0, 0), shadow_sigma) * 0.62
            sh_premul = np.zeros((self.strip_h, self.width, 3), dtype=np.float32)

            fg_u_img = Image.new("RGBA", (self.width, self.strip_h), (0, 0, 0, 0))
            fg_u_draw = ImageDraw.Draw(fg_u_img)
            fg_u_draw.text(
                (x0, y0),
                text,
                font=font,
                fill=(255, 255, 255, 222),
                stroke_width=stroke_w,
                stroke_fill=(12, 14, 20, 232),
            )
            fg_u = np.asarray(fg_u_img, dtype=np.float32)
            fg_u_a = fg_u[:, :, 3] / 255.0
            fg_u_bgr = fg_u[:, :, [2, 1, 0]] * fg_u_a[:, :, None]
            sh_a_f = sh_a / 255.0
            unsung_a = fg_u_a + sh_a_f * (1.0 - fg_u_a)
            unsung_premul = fg_u_bgr + sh_premul * (1.0 - fg_u_a[:, :, None])

            # 2) Active highlight layer + subtle warm outer glow
            if self.palette == "rose-champagne":
                gl_rgba = (255, 200, 185, 220)
                gl_stroke_rgba = (255, 185, 175, 180)
                gl_bgr_vec = [185.0, 200.0, 255.0]
                fg_rgba = (255, 228, 205, 255)
            else:
                gl_rgba = (255, 215, 110, 220)
                gl_stroke_rgba = (255, 215, 110, 180)
                gl_bgr_vec = [110.0, 215.0, 255.0]
                fg_rgba = (255, 230, 140, 255)
            gl_img = Image.new("RGBA", (self.width, self.strip_h), (0, 0, 0, 0))
            gl_draw = ImageDraw.Draw(gl_img)
            gl_draw.text(
                (x0, y0),
                text,
                font=font,
                fill=gl_rgba,
                stroke_width=stroke_w,
                stroke_fill=gl_stroke_rgba,
            )
            gl_arr = np.asarray(gl_img, dtype=np.float32)
            gl_a = cv2.GaussianBlur(gl_arr[:, :, 3], (0, 0), glow_sigma) * 0.42
            gl_a_f = gl_a / 255.0
            gl_bgr = np.array(gl_bgr_vec, dtype=np.float32)[None, None, :] * gl_a_f[:, :, None]

            fg_a_img = Image.new("RGBA", (self.width, self.strip_h), (0, 0, 0, 0))
            fg_a_draw = ImageDraw.Draw(fg_a_img)
            fg_a_draw.text(
                (x0, y0),
                text,
                font=font,
                fill=fg_rgba,
                stroke_width=stroke_w,
                stroke_fill=(12, 14, 20, 236),
            )
            fg_a = np.asarray(fg_a_img, dtype=np.float32)
            fg_a_a = fg_a[:, :, 3] / 255.0
            fg_a_bgr = fg_a[:, :, [2, 1, 0]] * fg_a_a[:, :, None]
            # Combine shadow -> warm gold glow -> active champagne text
            back_a = gl_a_f + sh_a_f * (1.0 - gl_a_f)
            back_bgr = gl_bgr + sh_premul * (1.0 - gl_a_f[:, :, None])
            active_a = fg_a_a + back_a * (1.0 - fg_a_a)
            active_premul = fg_a_bgr + back_bgr * (1.0 - fg_a_a[:, :, None])

            # 3) Measure exact horizontal pixel spans for word-by-word karaoke sweep
            words = cue["words"]
            word_spans: list[tuple[float, float, float, float]] = []
            if words:
                prefix = ""
                for wi, w in enumerate(words):
                    wt = w["word"]
                    lead = (prefix + " ") if wi > 0 else ""
                    wx0 = x0 + float(tmp_draw.textlength(lead, font=font))
                    full = lead + wt
                    wx1 = x0 + float(tmp_draw.textlength(full, font=font))
                    prefix = full
                    word_spans.append((wx0, max(wx0 + 1.0, wx1), w["startMs"] / 1000.0, w["endMs"] / 1000.0))
            else:
                word_spans.append((float(x0), float(x0) + max(1.0, tw), s_sec, e_sec))

            self._items.append({
                "start": s_sec,
                "end": e_sec,
                "vis_start": s_sec - lead_in,
                "vis_end": e_sec + tail_out,
                "lead_in": lead_in,
                "tail_out": tail_out,
                "x0": float(x0),
                "x1": float(x0) + tw,
                "word_spans": word_spans,
                "unsung_premul": np.clip(unsung_premul, 0, 255).astype(np.float32),
                "unsung_alpha": np.clip(unsung_a, 0.0, 1.0).astype(np.float32),
                "active_premul": np.clip(active_premul, 0, 255).astype(np.float32),
                "active_alpha": np.clip(active_a, 0.0, 1.0).astype(np.float32),
            })

        self._xs = np.arange(self.width, dtype=np.float32)[None, :]

    def _compute_sweep_x(self, item: dict[str, Any], t_sec: float) -> float:
        spans = item["word_spans"]
        if not spans:
            return float(item["x0"])
        if t_sec <= spans[0][2]:
            return float(spans[0][0]) - self.sweep_feather
        for idx, (wx0, wx1, ws, we) in enumerate(spans):
            if t_sec < ws:
                return float(wx0)
            if t_sec <= we:
                u = (t_sec - ws) / max(0.03, we - ws)
                return float(wx0 + (wx1 - wx0) * max(0.0, min(1.0, u)))
            if idx + 1 < len(spans) and t_sec < spans[idx + 1][2]:
                return float(wx1)
        return float(spans[-1][1]) + self.sweep_feather

    def render_onto(self, frame_bgr: np.ndarray, t_sec: float) -> np.ndarray:
        """Composite active lower-third word-synced karaoke strip cleanly without touching upper body."""
        active = None
        for item in self._items:
            if item["vis_start"] <= t_sec <= item["vis_end"]:
                active = item
                break
        if active is None:
            return frame_bgr

        # Smooth cubic slide-up entrance and gentle fade-out
        env_a = 1.0
        dy = 0
        if t_sec < active["start"] and active["lead_in"] > 1e-4:
            u = max(0.0, min(1.0, (t_sec - active["vis_start"]) / active["lead_in"]))
            ease = 1.0 - (1.0 - u) ** 3
            env_a = ease
            dy = int(round((1.0 - ease) * self.slide_px))
        elif t_sec > active["end"] and active["tail_out"] > 1e-4:
            u = max(0.0, min(1.0, (active["vis_end"] - t_sec) / active["tail_out"]))
            env_a = u * u * (3.0 - 2.0 * u)
        if env_a <= 0.01:
            return frame_bgr

        sweep_x = self._compute_sweep_x(active, t_sec)
        blend_w = np.clip((sweep_x + self.sweep_feather * 0.5 - self._xs) / max(1.0, float(self.sweep_feather)), 0.0, 1.0)
        inv_w = 1.0 - blend_w

        strip_rgb = active["active_premul"] * blend_w[:, :, None] + active["unsung_premul"] * inv_w[:, :, None]
        strip_a = (active["active_alpha"] * blend_w + active["unsung_alpha"] * inv_w) * float(env_a)

        H, W = frame_bgr.shape[:2]
        y_top = self.y_center - self.strip_h // 2 + dy
        sy0 = max(0, -y_top)
        dy0 = max(0, y_top)
        copy_h = min(self.strip_h - sy0, H - dy0)
        if copy_h <= 0 or W != self.width:
            return frame_bgr

        out = frame_bgr
        roi = out[dy0:dy0 + copy_h, :, :].astype(np.float32)
        sa = strip_a[sy0:sy0 + copy_h, :, None]
        sc = strip_rgb[sy0:sy0 + copy_h, :, :]
        out[dy0:dy0 + copy_h, :, :] = np.clip(roi * (1.0 - sa) + sc, 0, 255).astype(np.uint8)
        return out


def _make_snow_fleck_sprite(size_px: int, tint_bgr: tuple[float, float, float]) -> tuple[np.ndarray, np.ndarray]:
    s = max(4, int(size_px))
    ss = s * 2
    yy, xx = np.mgrid[0:ss, 0:ss].astype(np.float32)
    c = (ss - 1) * 0.5
    r = np.sqrt((xx - c) ** 2 + (yy - c) ** 2) / max(1.0, c)
    # Crisp bright core + delicate frost halo
    core = np.clip(1.0 - r * 1.45, 0.0, 1.0) ** 1.6
    halo = np.exp(-3.4 * r * r) * 0.55
    a_ss = np.clip(core + halo, 0.0, 1.0)
    a = cv2.resize(a_ss, (s, s), interpolation=cv2.INTER_AREA).astype(np.float32)
    col = np.array(tint_bgr, dtype=np.float32)[None, None, :]
    premul = col * a[:, :, None]
    return premul, a


def _make_bokeh_orb_sprite(size_px: int, tint_bgr: tuple[float, float, float]) -> tuple[np.ndarray, np.ndarray]:
    s = max(12, int(size_px))
    ss = s * 2
    yy, xx = np.mgrid[0:ss, 0:ss].astype(np.float32)
    c = (ss - 1) * 0.5
    r = np.sqrt((xx - c) ** 2 + (yy - c) ** 2) / max(1.0, c)
    # Soft out-of-focus lens bokeh disc with very slight luminous rim
    disc = np.clip((1.0 - r) / 0.22, 0.0, 1.0)
    rim = np.exp(-((r - 0.80) / 0.14) ** 2) * 0.18
    a_ss = np.clip(disc * (0.78 + rim), 0.0, 1.0)
    a_ss = cv2.GaussianBlur(a_ss, (0, 0), max(1.0, ss * 0.055))
    a = cv2.resize(a_ss, (s, s), interpolation=cv2.INTER_AREA).astype(np.float32)
    col = np.array(tint_bgr, dtype=np.float32)[None, None, :]
    return col * a[:, :, None], a


def _make_crystal_sprite(size_px: int, angle_deg: float, tint_bgr: tuple[float, float, float]) -> tuple[np.ndarray, np.ndarray]:
    s = max(10, int(size_px))
    ss = s * 2
    canvas = np.zeros((ss, ss), dtype=np.float32)
    c = (ss - 1) * 0.5
    arm_len = c * 0.86
    thick_main = max(1, int(round(ss * 0.032)))
    thick_barb = max(1, int(round(ss * 0.024)))
    for k in range(6):
        ang = math.radians(angle_deg + k * 60.0)
        ca, sa = math.cos(ang), math.sin(ang)
        ex = int(round(c + ca * arm_len))
        ey = int(round(c + sa * arm_len))
        cv2.line(canvas, (int(round(c)), int(round(c))), (ex, ey), 1.0, thick_main, cv2.LINE_AA)
        for frac, b_len_f in ((0.46, 0.28), (0.72, 0.22)):
            bx = c + ca * (arm_len * frac)
            by = c + sa * (arm_len * frac)
            blen = arm_len * b_len_f
            for sign in (-1.0, 1.0):
                bang = ang + sign * math.radians(48.0)
                cv2.line(
                    canvas,
                    (int(round(bx)), int(round(by))),
                    (int(round(bx + math.cos(bang) * blen)), int(round(by + math.sin(bang) * blen))),
                    0.92,
                    thick_barb,
                    cv2.LINE_AA,
                )
    cv2.circle(canvas, (int(round(c)), int(round(c))), max(1, int(round(ss * 0.07))), 1.0, -1, cv2.LINE_AA)
    glow = cv2.GaussianBlur(canvas, (0, 0), max(1.0, ss * 0.07)) * 0.55
    a_ss = np.clip(canvas + glow, 0.0, 1.0)
    a = cv2.resize(a_ss, (s, s), interpolation=cv2.INTER_AREA).astype(np.float32)
    col = np.array(tint_bgr, dtype=np.float32)[None, None, :]
    return col * a[:, :, None], a


class DreamySnowfallOverlay:
    """Velocity-coupled 3-layer poetic falling snow & winter bokeh renderer."""

    def __init__(self, width: int = 1080, height: int = 1920, seed: int = 20261224) -> None:
        self.width = max(16, int(width))
        self.height = max(16, int(height))
        self.phase = 0.0
        scale = self.width / 1080.0
        rng = np.random.default_rng(int(seed))

        tint_frost = (255.0, 250.0, 248.0)
        tint_warm = (232.0, 242.0, 255.0)
        fleck_sprites = [_make_snow_fleck_sprite(max(3, int(round(sz * scale))), tint_frost) for sz in (4, 6, 8, 10)]
        crystal_sprites = [
            _make_crystal_sprite(max(10, int(round(sz * scale))), ang, tint_frost if idx % 2 == 0 else tint_warm)
            for idx, (sz, ang) in enumerate(((16, 0.0), (20, 15.0), (24, 30.0), (28, 45.0)))
        ]
        bokeh_sprites = [_make_bokeh_orb_sprite(max(14, int(round(sz * scale))), tint_warm) for sz in (38, 48, 58)]

        self._particles: list[dict[str, Any]] = []
        # Layer A: 48 crisp fine winter snow flecks
        for i in range(48):
            sp_i = int(rng.integers(0, len(fleck_sprites)))
            self._particles.append({
                "x0": float(rng.uniform(0.01, 0.99)),
                "y0": float(rng.uniform(0.0, 1.0)),
                "speed_y": float(rng.uniform(0.055, 0.135)),
                "drift_x": float(rng.uniform(-0.018, 0.022)),
                "sway_amp": float(rng.uniform(0.012, 0.032)),
                "sway_freq": float(rng.uniform(0.8, 1.8)),
                "sway_phase": float(rng.uniform(0.0, math.tau)),
                "base_alpha": float(rng.uniform(0.46, 0.86)),
                "twinkle_freq": float(rng.uniform(1.1, 2.8)),
                "sprite": fleck_sprites[sp_i],
                "is_large": False,
            })
        # Layer B: 22 delicate 6-pointed dendritic ice-crystal snowflakes
        for i in range(22):
            sp_i = int(rng.integers(0, len(crystal_sprites)))
            self._particles.append({
                "x0": float(rng.uniform(0.03, 0.97)),
                "y0": float(rng.uniform(0.0, 1.0)),
                "speed_y": float(rng.uniform(0.045, 0.095)),
                "drift_x": float(rng.uniform(-0.020, 0.024)),
                "sway_amp": float(rng.uniform(0.020, 0.045)),
                "sway_freq": float(rng.uniform(0.7, 1.5)),
                "sway_phase": float(rng.uniform(0.0, math.tau)),
                "base_alpha": float(rng.uniform(0.44, 0.78)),
                "twinkle_freq": float(rng.uniform(0.9, 2.2)),
                "sprite": crystal_sprites[sp_i],
                "is_large": True,
            })
        # Layer C: 10 soft out-of-focus foreground winter bokeh orbs biased to outer thirds
        for i in range(10):
            sp_i = int(rng.integers(0, len(bokeh_sprites)))
            x0 = float(rng.uniform(0.01, 0.24)) if (i % 2 == 0) else float(rng.uniform(0.76, 0.99))
            self._particles.append({
                "x0": x0,
                "y0": float(rng.uniform(0.0, 1.0)),
                "speed_y": float(rng.uniform(0.032, 0.068)),
                "drift_x": float(rng.uniform(-0.010, 0.012)),
                "sway_amp": float(rng.uniform(0.014, 0.026)),
                "sway_freq": float(rng.uniform(0.5, 1.1)),
                "sway_phase": float(rng.uniform(0.0, math.tau)),
                "base_alpha": float(rng.uniform(0.11, 0.20)),
                "twinkle_freq": float(rng.uniform(0.5, 1.2)),
                "sprite": bokeh_sprites[sp_i],
                "is_large": True,
            })

    def advance_and_render(
        self,
        frame_bgr: np.ndarray,
        dt: float,
        inst_speed: float,
        sf_curve: float,
        amount: float,
        cx_n: float = 0.50,
        y_top_n: float = 0.12,
    ) -> np.ndarray:
        """Advance internal velocity-coupled phase and composite poetic falling snowflakes onto `frame_bgr`."""
        speed_scale = 0.22 + 0.78 * max(0.20, min(1.30, float(inst_speed)))
        self.phase += max(0.0, float(dt)) * speed_scale

        amt = max(0.0, min(1.0, float(amount)))
        if amt <= 0.015:
            return frame_bgr

        H, W = frame_bgr.shape[:2]
        gain = amt * (0.76 + 0.28 * max(0.0, min(1.0, float(sf_curve))))
        face_cy = max(0.10, float(y_top_n) + 0.09)
        ph = self.phase
        out = frame_bgr

        for p in self._particles:
            premul, alpha_m = p["sprite"]
            sh, sw = alpha_m.shape
            px_n = (p["x0"] + p["drift_x"] * ph + p["sway_amp"] * math.sin(ph * p["sway_freq"] + p["sway_phase"])) % 1.0
            py_n = (p["y0"] + p["speed_y"] * ph) % 1.08 - 0.04

            twinkle = 0.84 + 0.16 * math.sin(ph * p["twinkle_freq"] + p["sway_phase"])
            eff_a = p["base_alpha"] * gain * twinkle
            if p["is_large"]:
                fd2 = ((px_n - float(cx_n)) / 0.11) ** 2 + ((py_n - face_cy) / 0.09) ** 2
                if fd2 < 1.0:
                    eff_a *= 0.35 + 0.65 * fd2
            if eff_a <= 0.015:
                continue

            x0 = int(round(px_n * W - sw * 0.5))
            y0 = int(round(py_n * H - sh * 0.5))
            x1 = x0 + sw
            y1 = y0 + sh
            dx0, dy0 = max(0, x0), max(0, y0)
            dx1, dy1 = min(W, x1), min(H, y1)
            if dx1 <= dx0 or dy1 <= dy0:
                continue
            sx0, sy0 = dx0 - x0, dy0 - y0
            sx1, sy1 = sx0 + (dx1 - dx0), sy0 + (dy1 - dy0)

            sa = (alpha_m[sy0:sy1, sx0:sx1] * eff_a)[:, :, None]
            sc = premul[sy0:sy1, sx0:sx1, :] * eff_a
            roi = out[dy0:dy1, dx0:dx1, :].astype(np.float32)
            out[dy0:dy1, dx0:dx1, :] = np.clip(roi * (1.0 - sa) + sc, 0.0, 255.0).astype(np.uint8)
        return out


def render_dance_subject_focus_video(
    source_video: Path,
    audio_wav: Path,
    output_mp4: Path,
    width: int = 1080,
    height: int = 1920,
    fps: int = 60,
    cfg: dict[str, Any] | None = None,
    beats: dict[str, Any] | None = None,
    segments: list[tuple[float, float]] | None = None,
    velocity_windows: list[dict[str, float]] | None = None,
    midground_overlay_mp4: Path | None = None,
    lyric_cues: list[dict[str, Any]] | None = None,
    audio_polish: str = "studio-loudness",
    progress_cb: Callable[[int, str], None] | None = None,
    ffmpeg_bin: str = "ffmpeg",
    crf: int = 22,
) -> dict[str, Any]:
    """Render a full 2.5D AI Subject-Focus dance video with DIS optical-flow 60fps slow-motion."""
    from .video_fx import build_audio_polish_filter

    source_video = Path(source_video)
    audio_wav = Path(audio_wav)
    output_mp4 = Path(output_mp4)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    dcfg = normalize_dance_fx(cfg)

    _, _, src_fps_raw, src_dur = _probe_video_meta(source_video)
    decode_fps = max(24.0, min(60.0, round(src_fps_raw, 2) if src_fps_raw > 10 else 30.0))

    aud_dur_str = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(audio_wav)],
        text=True,
    ).strip() if audio_wav.is_file() else ""
    target_total_dur = float(aud_dur_str) if aud_dur_str else 0.0

    # Resolve clip segments
    if segments:
        segs = [(max(0.0, float(a)), min(src_dur, float(b))) for a, b in segments if float(b) - float(a) > 0.5]
    elif dcfg["danceCutMode"] == "full" or src_dur < 65.0:
        segs = [(0.0, max(0.5, src_dur))]
    else:
        segs = [(max(0.0, a), min(src_dur, b)) for a, b in DEFAULT_DANCE_SEGMENTS if b <= src_dur + 0.5 and b - a > 1.0]
        if not segs:
            segs = [(0.0, max(0.5, src_dur))]

    total_src_len = sum(b - a for a, b in segs)
    if target_total_dur <= 0.2:
        target_total_dur = total_src_len

    # Velocity windows
    vel_enabled = dcfg["slowMoMode"] == "optical-flow-60fps"
    raw_wins = velocity_windows if velocity_windows is not None else (DEFAULT_VELOCITY_WINDOWS if dcfg["danceCutMode"] == "highlight" and src_dur > 100.0 else [])
    vel_spec = VelocityRampSpec(
        windows=[
            VelocityRampWindow(
                center_sec=float(w.get("center_sec", 0.0)),
                half_width_sec=float(w.get("half_width_sec", 0.78)),
                min_speed=float(w.get("min_speed", 0.45)),
                pre_boost=float(w.get("pre_boost", 1.16)),
                plateau_sec=float(w.get("plateau_sec", 0.0)),
                post_boost=float(w.get("post_boost", 1.0)),
            )
            for w in raw_wins
        ],
        enabled=vel_enabled,
    )

    # Beat arrays
    b_dict = beats or {}
    beats_sec = np.array([float(x) / 1000.0 for x in (b_dict.get("beatsMs") or [])], dtype=np.float64)
    drops_sec = np.array([float(x) / 1000.0 for x in (b_dict.get("dropMs") or [])], dtype=np.float64)

    # Pre-build frame timelines per segment so total duration matches `audio_wav` accurately
    seg_timelines: list[tuple[float, float, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
    # Compute natural durations first so each clip absorbs slow-mo fairly
    nat_durs = []
    for a, b in segs:
        t_nat, _ = vel_spec.build_timeline(a, b, out_fps=fps, target_out_duration=None)
        nat_durs.append(len(t_nat) / float(fps))
    nat_sum = max(0.1, sum(nat_durs))

    total_out_frames = 0
    for idx_s, (a, b) in enumerate(segs):
        t_dur = target_total_dur * (nat_durs[idx_s] / nat_sum)
        src_ts, inst_vs = vel_spec.build_timeline(a, b, out_fps=fps, target_out_duration=t_dur)
        entry_ps = compute_slowmo_entry_pulses(inst_vs, fps=fps)
        wave_progs, entry_swells = compute_slowmo_entry_waves_and_swells(inst_vs, fps=fps)
        seg_timelines.append((a, b, src_ts, inst_vs, entry_ps, wave_progs, entry_swells))
        total_out_frames += len(src_ts)

    # Pass A: Fast 360x640 segmentation + trajectory smoothing across all clips
    work_w, work_h = 360, 640
    seg_masks: list[list[np.ndarray]] = []
    seg_tracks: list[np.ndarray] = []
    q_frame_bytes = work_w * work_h * 3

    with SubjectSegmenterTracker(work_w=work_w, work_h=work_h) as tracker:
        for idx_s, (a, b, _, _, _, _, _) in enumerate(seg_timelines):
            if progress_cb:
                progress_cb(int(5 + 22 * (idx_s / max(1, len(seg_timelines)))), f"Đang tách nhân vật AI đoạn {idx_s + 1}/{len(seg_timelines)}…")
            logger.info("[DanceFX] Pass A segmenting clip %d/%d (%.2fs -> %.2fs @ %.2ffps)", idx_s + 1, len(seg_timelines), a, b, decode_fps)
            proc_q = _decode_clip_frames_pipe(source_video, a, b - a, work_w, work_h, decode_fps)
            masks_clip: list[np.ndarray] = []
            tracks_clip: list[tuple[float, float, float, float]] = []
            assert proc_q.stdout is not None
            while True:
                raw = _read_exact(proc_q.stdout, q_frame_bytes)
                if raw is None:
                    break
                bgr_q = np.frombuffer(raw, dtype=np.uint8).reshape((work_h, work_w, 3))
                m_u8, bbox = tracker.segment_frame(bgr_q)
                masks_clip.append(m_u8)
                tracks_clip.append(bbox)
            proc_q.wait()
            seg_masks.append(masks_clip)
            seg_tracks.append(smooth_trajectory(tracks_clip))
    seg_vx: list[np.ndarray] = [compute_horizontal_velocity(tr, decode_fps) for tr in seg_tracks]

    # Optional midground JIZURA side-by-side overlay decoder
    ov_proc: subprocess.Popen[bytes] | None = None
    ov_w = ov_h = 0
    if midground_overlay_mp4 is not None and Path(midground_overlay_mp4).is_file():
        ow_raw, oh_raw, _, _ = _probe_video_meta(Path(midground_overlay_mp4))
        ov_w = ow_raw // 2
        ov_h = oh_raw
        ov_proc = subprocess.Popen(
            [
                ffmpeg_bin, "-v", "error", "-i", str(midground_overlay_mp4),
                "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
            ],
            stdout=subprocess.PIPE,
        )
        logger.info("[DanceFX] Streaming behind-subject JIZURA overlay (%dx%d side-by-side)", ow_raw, oh_raw)

    # Start final FFmpeg libx264 + AAC encoder
    af_polish = build_audio_polish_filter(audio_polish)
    fade_out_st = max(0.0, target_total_dur - 1.25)
    af_chain = (f"{af_polish}," if af_polish else "") + f"afade=t=in:st=0:d=0.22,afade=t=out:st={fade_out_st:.3f}:d=1.25"
    enc_cmd = [
        ffmpeg_bin, "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s:v", f"{width}x{height}", "-r", str(fps), "-i", "-",
    ]
    if audio_wav.is_file():
        enc_cmd += ["-i", str(audio_wav), "-af", af_chain, "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2"]
    else:
        enc_cmd += ["-an"]
    enc_cmd += [
        "-map_metadata", "-1",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(int(crf)),
        "-maxrate", "4600k", "-bufsize", "9200k",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-shortest",
        str(output_mp4),
    ]
    enc_proc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE)
    assert enc_proc.stdin is not None

    interpolator = OpticalFlowFrameInterpolator(width=width, height=height, flow_w=work_w, flow_h=work_h)
    karaoke_palette = "rose-champagne" if dcfg["danceFxPreset"] == "capcut-dreamy-slowmo" else "champagne"
    karaoke_overlay = (
        DanceKaraokeLyricOverlay(lyric_cues, width=width, height=height, palette=karaoke_palette)
        if (dcfg["danceTextMode"] == "karaoke-bottom" and lyric_cues)
        else None
    )
    if karaoke_overlay is not None:
        logger.info("[DanceFX] Enabled clean lower-third MV karaoke overlay (%d cues, palette=%s)", len(karaoke_overlay._items), karaoke_palette)
    snow_amt = float(dcfg["snowfall"])
    snow_overlay = (
        DreamySnowfallOverlay(width=width, height=height, seed=int((cfg or {}).get("seed") or 20261224))
        if snow_amt > 0.015
        else None
    )
    if snow_overlay is not None:
        logger.info("[DanceFX] Enabled velocity-coupled 3-layer DreamySnowfallOverlay (amount=%.2f)", snow_amt)
    ghost_hist: deque[tuple[np.ndarray, np.ndarray]] = deque(maxlen=10)
    full_frame_bytes = width * height * 3
    ov_frame_bytes = (ov_w * 2) * ov_h * 3 if ov_proc is not None else 0
    out_frame_idx = 0

    try:
        for idx_s, (a, b, src_ts, inst_vs, entry_ps, wave_progs, entry_swells) in enumerate(seg_timelines):
            masks_clip = seg_masks[idx_s]
            tracks_clip = seg_tracks[idx_s]
            vx_clip = seg_vx[idx_s]
            whip_dir = 1.0 if (idx_s % 2 == 0) else -1.0
            n_src = len(masks_clip)
            if n_src == 0:
                continue
            logger.info(
                "[DanceFX] Pass B compositing clip %d/%d (%d src -> %d out @ %dfps)",
                idx_s + 1, len(seg_timelines), n_src, len(src_ts), fps,
            )
            dec_proc = _decode_clip_frames_pipe(source_video, a, b - a, width, height, decode_fps)
            assert dec_proc.stdout is not None

            # Streaming reader keeping only (cur_idx, cur_bgr, cur_gray_q) and (next_idx, next_bgr, next_gray_q)
            loaded_idx = -1
            buf_frames: dict[int, np.ndarray] = {}
            buf_gray: dict[int, np.ndarray] = {}

            def _fetch_src(target_i: int) -> tuple[int, np.ndarray]:
                nonlocal loaded_idx
                target_i = max(0, min(n_src - 1, target_i))
                while loaded_idx < target_i:
                    raw = _read_exact(dec_proc.stdout, full_frame_bytes)
                    if raw is None:
                        break
                    loaded_idx += 1
                    f_bgr = np.frombuffer(raw, dtype=np.uint8).reshape((height, width, 3)).copy()
                    buf_frames[loaded_idx] = f_bgr
                    # Evict old frames beyond window
                    for old_k in [k for k in buf_frames if k < loaded_idx - 2]:
                        del buf_frames[old_k]
                    for old_k in [k for k in buf_gray if k < loaded_idx - 2]:
                        del buf_gray[old_k]
                if target_i in buf_frames:
                    return target_i, buf_frames[target_i]
                last_k = max(buf_frames.keys())
                return last_k, buf_frames[last_k]

            def _fetch_gray(frame_i: int, f_bgr: np.ndarray) -> np.ndarray:
                g_q = buf_gray.get(frame_i)
                if g_q is None:
                    g_q = cv2.cvtColor(cv2.resize(f_bgr, (work_w, work_h), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
                    buf_gray[frame_i] = g_q
                return g_q

            last_pct = -10
            seg_out_len = len(src_ts)
            for local_i in range(seg_out_len):
                src_t = float(src_ts[local_i])
                inst_v = float(inst_vs[local_i])
                pos = (src_t - a) * decode_fps
                i0 = max(0, min(n_src - 1, int(math.floor(pos))))
                i1 = max(0, min(n_src - 1, i0 + 1))
                alpha = max(0.0, min(1.0, pos - i0))

                k0, f0_bgr = _fetch_src(i0)
                k1, f1_bgr = _fetch_src(i1) if i1 != i0 else (k0, f0_bgr)
                m0_q = masks_clip[i0]
                m1_q = masks_clip[i1]
                use_flow = vel_enabled and (inst_v < 0.88)
                g0_q = _fetch_gray(k0, f0_bgr) if use_flow else None
                g1_q = _fetch_gray(k1, f1_bgr) if use_flow else None

                frame_bgr, mask_q = interpolator.interpolate(
                    pair_key=(idx_s * 100000 + i0, idx_s * 100000 + i1),
                    f0_bgr=f0_bgr,
                    f1_bgr=f1_bgr,
                    alpha=alpha,
                    g0_q=g0_q,
                    g1_q=g1_q,
                    m0_q=m0_q,
                    m1_q=m1_q,
                    use_optical_flow=use_flow,
                )
                if mask_q is None:
                    mask_q = m0_q

                tr0 = tracks_clip[i0]
                tr1 = tracks_clip[i1]
                cx_n = float(tr0[0] * (1.0 - alpha) + tr1[0] * alpha)
                cy_n = float(tr0[1] * (1.0 - alpha) + tr1[1] * alpha)
                yt_n = float(tr0[2] * (1.0 - alpha) + tr1[2] * alpha)
                yb_n = float(tr0[3] * (1.0 - alpha) + tr1[3] * alpha)

                t_out = out_frame_idx / float(fps)
                bp, dp = _compute_pulse(t_out, beats_sec, drops_sec)
                kp = _compute_kick_pulse(t_out, beats_sec)
                vx_n = float(vx_clip[i0] * (1.0 - alpha) + vx_clip[i1] * alpha) if len(vx_clip) else 0.0

                # Kinetic Whip-Zoom transition at start/end seams of highlight cuts
                whip = 0.0
                if idx_s > 0 and local_i < 8:
                    whip = max(whip, (8 - local_i) / 8.0)
                if idx_s + 1 < len(seg_timelines) and local_i >= seg_out_len - 7:
                    whip = max(whip, (local_i - (seg_out_len - 7) + 1) / 7.0)

                mid_rgb = mid_a = None
                if ov_proc is not None and ov_proc.stdout is not None:
                    raw_ov = _read_exact(ov_proc.stdout, ov_frame_bytes)
                    if raw_ov is not None:
                        ov_full = np.frombuffer(raw_ov, dtype=np.uint8).reshape((ov_h, ov_w * 2, 3))
                        mid_rgb = ov_full[:, :ov_w, :]
                        mid_a = ov_full[:, ov_w:, 0]

                comp = composite_subject_focus_frame(
                    frame_bgr=frame_bgr,
                    mask_u8=mask_q,
                    cx_norm=cx_n,
                    cy_norm=cy_n,
                    y_top_norm=yt_n,
                    y_bot_norm=yb_n,
                    preset_id=dcfg["danceFxPreset"],
                    cfg=dcfg,
                    beat_pulse=bp,
                    drop_pulse=dp,
                    time_sec=t_out,
                    midground_bgr_premul=mid_rgb,
                    midground_alpha_u8=mid_a,
                    ghost_history=ghost_hist,
                    transition_whip=whip,
                    inst_speed=inst_v,
                    vx_norm=vx_n,
                    kick_pulse=kp,
                    whip_dir=whip_dir,
                    slowmo_entry_pulse=float(entry_ps[local_i]),
                    entry_wave_prog=float(wave_progs[local_i]),
                    slowmo_entry_swell=float(entry_swells[local_i]),
                )
                if snow_overlay is not None:
                    raw_sf_s = max(0.0, min(1.0, (0.92 - inst_v) / 0.54))
                    sf_c_s = 0.5 * (1.0 - math.cos(math.pi * raw_sf_s))
                    comp = snow_overlay.advance_and_render(
                        comp,
                        dt=1.0 / max(1.0, float(fps)),
                        inst_speed=inst_v,
                        sf_curve=sf_c_s,
                        amount=snow_amt,
                        cx_n=cx_n,
                        y_top_n=yt_n,
                    )
                if karaoke_overlay is not None:
                    comp = karaoke_overlay.render_onto(comp, t_out)
                enc_proc.stdin.write(memoryview(comp))
                out_frame_idx += 1

                pct = int(round(100.0 * out_frame_idx / max(1, total_out_frames)))
                if pct >= last_pct + 10:
                    last_pct = pct
                    logger.info("[DanceFX] Render progress: %d%% (%d/%d frames)", pct, out_frame_idx, total_out_frames)
                    if progress_cb:
                        progress_cb(min(96, 28 + int(pct * 0.68)), f"Đang ghép 2.5D ({pct}%)…")

            dec_proc.stdout.close()
            dec_proc.wait()
            buf_frames.clear()
            buf_gray.clear()
    finally:
        if ov_proc is not None:
            if ov_proc.stdout is not None:
                ov_proc.stdout.close()
            ov_proc.wait()
        enc_proc.stdin.close()
        enc_proc.wait()

    if enc_proc.returncode != 0:
        raise RuntimeError(f"FFmpeg encode failed with return code {enc_proc.returncode}")

    size_bytes = output_mp4.stat().st_size if output_mp4.is_file() else 0
    return {
        "engine": "dance-2.5d-opencv",
        "frames": out_frame_idx,
        "durationSec": round(out_frame_idx / float(fps), 3),
        "fps": fps,
        "width": width,
        "height": height,
        "outputBytes": size_bytes,
        "segments": segs,
        "preset": dcfg["danceFxPreset"],
        "slowMoMode": dcfg["slowMoMode"],
    }


def extract_dual_back_foreground_mask(bgr: np.ndarray) -> np.ndarray:
    """Extract a pixel-accurate uint8 matte `(H, W)` for 2 lower back-facing sticker-outlined characters.

    Strictly guarantees `0` across the upper code-lyrics zone (`y < 0.356 * H`) and solid `255`
    inside both lower characters plus their cream-white sticker outline halo.
    """
    if bgr.ndim != 3 or bgr.shape[2] != 3:
        raise ValueError(f"Expected BGR image (H, W, 3), got shape {bgr.shape}")
    H, W = bgr.shape[:2]
    gw = max(64, W // 2)
    gh = max(64, H // 2)
    small = cv2.resize(bgr, (gw, gh), interpolation=cv2.INTER_AREA)

    b_ch = small[:, :, 0].astype(np.int16)
    g_ch = small[:, :, 1].astype(np.int16)
    r_ch = small[:, :, 2].astype(np.int16)

    y_border_min = int(0.358 * gh)
    cream = (
        (r_ch >= 214)
        & (g_ch >= 198)
        & (b_ch >= 158)
        & ((r_ch - b_ch) <= 58)
        & (r_ch >= g_ch - 6)
    ).astype(np.uint8)
    cream[:y_border_min, :] = 0

    min_border_area = max(24, int(150 * (gw / 540.0) * (gh / 960.0)))
    num_l, labels, stats, _ = cv2.connectedComponentsWithStats(cream, connectivity=8)
    border_clean = np.zeros((gh, gw), dtype=np.uint8)
    for lbl in range(1, num_l):
        if int(stats[lbl, cv2.CC_STAT_AREA]) >= min_border_area:
            border_clean[labels == lbl] = 1

    # GrabCut seed map isolating both lower back-facing characters while excluding upper scene & center V-gap
    gc = np.full((gh, gw), cv2.GC_PR_BGD, dtype=np.uint8)
    gc[: int(0.354 * gh), :] = cv2.GC_BGD
    gc[int(0.354 * gh) : int(0.625 * gh), int(0.39 * gw) : int(0.585 * gw)] = cv2.GC_BGD
    gc[int(0.354 * gh) : int(0.410 * gh), : int(0.42 * gw)] = cv2.GC_BGD

    mat_roi_y0, mat_roi_y1 = int(0.50 * gh), int(0.64 * gh)
    mat_roi_x0, mat_roi_x1 = int(0.50 * gw), int(0.66 * gw)
    blue_mat = (b_ch[mat_roi_y0:mat_roi_y1, mat_roi_x0:mat_roi_x1] - r_ch[mat_roi_y0:mat_roi_y1, mat_roi_x0:mat_roi_x1]) >= 18
    gc[mat_roi_y0:mat_roi_y1, mat_roi_x0:mat_roi_x1][blue_mat] = cv2.GC_BGD

    # Explicit foreground cores for left man & right woman + cream sticker outline
    gc[int(0.45 * gh) : int(0.99 * gh), int(0.05 * gw) : int(0.32 * gw)] = cv2.GC_FGD
    gc[int(0.68 * gh) : int(0.99 * gh), int(0.02 * gw) : int(0.50 * gw)] = cv2.GC_FGD
    gc[int(0.42 * gh) : int(0.62 * gh), int(0.73 * gw) : int(0.94 * gw)] = cv2.GC_FGD
    gc[int(0.64 * gh) : int(0.99 * gh), int(0.62 * gw) : int(0.97 * gw)] = cv2.GC_FGD
    gc[border_clean > 0] = cv2.GC_FGD

    # Keep top safe margin strictly background even if a bright artifact touches the line
    gc[: int(0.354 * gh), :] = cv2.GC_BGD

    try:
        bgd_model = np.zeros((1, 65), dtype=np.float64)
        fgd_model = np.zeros((1, 65), dtype=np.float64)
        cv2.grabCut(small, gc, None, bgd_model, fgd_model, 5, cv2.GC_INIT_WITH_MASK)
        fg_small = ((gc == cv2.GC_FGD) | (gc == cv2.GC_PR_FGD) | (border_clean > 0)).astype(np.uint8)
    except cv2.error:
        fg_small = ((gc == cv2.GC_FGD) | (border_clean > 0)).astype(np.uint8)

    fg_small[: int(0.356 * gh), :] = 0
    fg_small = binary_fill_holes(fg_small > 0).astype(np.uint8)

    # Keep the largest 1-2 lower connected components (merged or individual left/right characters)
    n_cc, cc_labels, cc_stats, _ = cv2.connectedComponentsWithStats(fg_small, connectivity=8)
    min_cc_area = int(0.02 * gw * gh)
    kept: list[tuple[int, int]] = []
    for lbl in range(1, n_cc):
        area = int(cc_stats[lbl, cv2.CC_STAT_AREA])
        if area >= min_cc_area:
            kept.append((area, lbl))
    kept.sort(reverse=True)
    cleaned_small = np.zeros_like(fg_small)
    for _, lbl in kept[:2]:
        cleaned_small[cc_labels == lbl] = 255
    if not np.any(cleaned_small):
        cleaned_small = fg_small * 255

    # Upsample to full resolution, fill any tiny holes, dilate 3px to protect the full cream halo, feather outer edge
    mask_full = cv2.resize(cleaned_small, (W, H), interpolation=cv2.INTER_LINEAR)
    bin_full = (mask_full >= 128).astype(np.uint8)
    bin_full = binary_fill_holes(bin_full > 0).astype(np.uint8)
    bin_full[: int(0.356 * H), :] = 0

    dil_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    dilated = cv2.dilate(bin_full, dil_k, iterations=1)
    core_u8 = (dilated * 255).astype(np.uint8)
    feathered = cv2.GaussianBlur(core_u8, (5, 5), 1.1)

    # Guarantee solid 255 inside original binary character area and strict 0 above y = 0.356 * H
    out = np.maximum(feathered, (bin_full * 255).astype(np.uint8))
    out[core_u8 >= 250] = np.maximum(out[core_u8 >= 250], 228)
    out[bin_full > 0] = 255
    out[: int(0.356 * H), :] = 0
    return out

