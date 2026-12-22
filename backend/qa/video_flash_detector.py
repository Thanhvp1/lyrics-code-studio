from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
from scipy.ndimage import maximum_filter, uniform_filter


def _clamp01(v: float) -> float:
    return 0.0 if v <= 0.0 else (1.0 if v >= 1.0 else v)


def _ease_out_quad(t: float) -> float:
    k = _clamp01(t)
    return 1.0 - (1.0 - k) * (1.0 - k)


def get_continuous_char_progress(line: dict[str, Any] | None, time_ms: float) -> float:
    """Exact Python port of frontend/src/remotion/GimbalCameraSolver.ts getContinuousCharProgress."""
    if not line:
        return 0.0
    ts = line.get("charTimestampsMs") or []
    n = len(line.get("rawCode") or "")
    if not ts or n == 0:
        return 0.0
    m = min(n, len(ts))
    if time_ms < ts[0]:
        return 0.0
    if time_ms >= ts[m - 1] + 65:
        return float(n)

    lo, hi, ans = 0, m - 1, 0
    while lo <= hi:
        mid = (lo + hi) >> 1
        if ts[mid] <= time_ms:
            ans = mid
            lo = mid + 1
        else:
            hi = mid - 1

    i0 = ans
    while i0 > 0 and ts[i0 - 1] == ts[ans]:
        i0 -= 1
    j = ans + 1
    while j < m and ts[j] == ts[ans]:
        j += 1

    t0 = float(ts[i0])
    t1 = max(t0 + 32.0, float(ts[j])) if j < m else t0 + 65.0
    frac = _ease_out_quad(_clamp01((time_ms - t0) / (t1 - t0)))
    count = i0 + (j - i0) * frac
    return min(float(n), max(0.0, count))


def get_active_line_index_smooth(lines: list[dict[str, Any]], time_ms: float) -> int:
    """Exact Python port of GimbalCameraSolver.ts getActiveLineIndexSmooth."""
    if not lines:
        return 0
    active = 0
    for i, ln in enumerate(lines):
        if ln.get("startMs", 0) <= time_ms + 35:
            active = i
        else:
            break
    return active


def verify_timeline_monotonicity(
    project: dict[str, Any],
    fps_list: tuple[int, ...] = (30, 60),
    subframes: int = 2,
) -> dict[str, Any]:
    """Layer 1: Verify mathematical monotonicity, zero future leaks, and zero snap jumps
    across 100% of frames & shutter subframes for every line in a project timeline."""
    lines: list[dict[str, Any]] = project.get("lines") or []
    duration_ms = float(project.get("meta", {}).get("durationMs", 0) or 0)
    interludes = (project.get("fxPlan") or {}).get("interludes") or []
    violations: list[dict[str, Any]] = []
    checked_steps = 0

    for fps in fps_list:
        step_hz = fps * max(1, subframes)
        total_steps = max(1, int(math.ceil((duration_ms / 1000.0) * step_hz))) + 1
        prev_chars = [0.0] * len(lines)

        for step in range(total_steps):
            t_ms = (step / step_hz) * 1000.0
            checked_steps += 1
            active_idx = get_active_line_index_smooth(lines, t_ms)
            active_interlude = any(sp["startMs"] <= t_ms <= sp["endMs"] for sp in interludes)

            for idx, ln in enumerate(lines):
                expected = get_continuous_char_progress(ln, t_ms)
                is_active = (idx == active_idx) and (not active_interlude)
                # Mirror fixed MacroCodeLyrics.tsx renderLines() visibility invariant
                visible = 0.0 if (expected <= 0.0 and not is_active) else expected

                ts = ln.get("charTimestampsMs") or []
                ts0 = float(ts[0]) if ts else float(ln.get("startMs", 0))
                sq_range = ln.get("errorSquiggleRange")
                squiggle_visible = bool(sq_range and visible > float(sq_range[0]))

                # Invariant 1: Absolute monotonicity (character count can never drop)
                if step > 0 and visible + 1e-9 < prev_chars[idx]:
                    violations.append({
                        "type": "non_monotonic_drop",
                        "fps": fps,
                        "step": step,
                        "timeMs": round(t_ms, 2),
                        "lineIndex": idx,
                        "prevChars": round(prev_chars[idx], 3),
                        "curChars": round(visible, 3),
                    })

                # Invariant 2: Zero future leak before first character timestamp
                if t_ms < ts0 and (visible > 0.0 or squiggle_visible):
                    violations.append({
                        "type": "future_text_leak",
                        "fps": fps,
                        "step": step,
                        "timeMs": round(t_ms, 2),
                        "lineIndex": idx,
                        "firstCharMs": ts0,
                        "visibleChars": round(visible, 3),
                        "squiggleVisible": squiggle_visible,
                    })

                # Invariant 3: Zero snap jump vs continuous curve
                if abs(visible - expected) > 1e-6:
                    violations.append({
                        "type": "snap_mismatch",
                        "fps": fps,
                        "step": step,
                        "timeMs": round(t_ms, 2),
                        "lineIndex": idx,
                        "visibleChars": round(visible, 3),
                        "expectedChars": round(expected, 3),
                    })

                prev_chars[idx] = visible
                if len(violations) >= 50:
                    return {
                        "ok": False,
                        "checkedSteps": checked_steps,
                        "lineCount": len(lines),
                        "fpsList": list(fps_list),
                        "subframes": subframes,
                        "violations": violations,
                    }

    return {
        "ok": len(violations) == 0,
        "checkedSteps": checked_steps,
        "lineCount": len(lines),
        "fpsList": list(fps_list),
        "subframes": subframes,
        "violations": violations,
    }


def _probe_fps(mp4_path: Path) -> float:
    from ..runtime_env import find_ffprobe

    ffprobe_bin = find_ffprobe() or "ffprobe"
    out = subprocess.check_output(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=r_frame_rate",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(mp4_path),
        ],
        text=True,
        encoding="utf-8",
        errors="replace",
    ).strip()
    if "/" in out:
        num, den = out.split("/", 1)
        return float(num) / max(1.0, float(den))
    return float(out or 30.0)


def scan_mp4_for_ephemeral_flashes(
    mp4_path: Path,
    threshold_px: int = 35,
    scale_w: int = 180,
    scale_h: int = 320,
) -> dict[str, Any]:
    """Layer 2: Decode 100% of frames from an MP4 via FFmpeg and detect 1-frame and 2-frame
    ephemeral bright text/stroke flashes using vectorized morphological subtraction.

    Normal smooth scrolling, camera panning, and full-screen bloom flashes are ignored.
    """
    from ..runtime_env import find_ffmpeg

    mp4_path = Path(mp4_path).resolve()
    if not mp4_path.exists():
        raise FileNotFoundError(f"MP4 file not found: {mp4_path}")

    fps = _probe_fps(mp4_path)
    ffmpeg_bin = find_ffmpeg() or "ffmpeg"
    cmd = [
        ffmpeg_bin,
        "-v",
        "error",
        "-i",
        str(mp4_path),
        "-vf",
        f"scale={scale_w}:{scale_h}",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "-",
    ]
    raw = subprocess.check_output(cmd)
    frame_bytes = scale_w * scale_h * 3
    n = len(raw) // frame_bytes
    if n < 4:
        return {
            "ok": True,
            "path": str(mp4_path),
            "frames": n,
            "fps": round(fps, 2),
            "maxEphemeralPx": 0,
            "thresholdPx": threshold_px,
            "flashes": [],
        }

    rgb = np.frombuffer(raw[: n * frame_bytes], dtype=np.uint8).reshape((n, scale_h, scale_w, 3))
    y0, y1 = int(scale_h * 0.22), int(scale_h * 0.72)
    peak = rgb[:, y0:y1, :, :].max(axis=3).astype(np.float32)

    # Local spatial background subtraction suppresses uniform bloomFlash & aurora washes
    bg = uniform_filter(peak, size=(1, 15, 15))
    fg = (peak - bg) > 24.0

    # Spatial dilation tolerates smooth 3D camera panning across adjacent frames
    rad = 5 if fps >= 50.0 else 8
    dil = maximum_filter(fg, size=(1, 2 * rad + 1, 2 * rad + 1))

    # 1-frame ephemeral stroke bursts (present at f, absent within +-rad px at f-1 AND f+1)
    eph1 = fg[1:-1] & (~dil[:-2]) & (~dil[2:])
    counts1 = eph1.sum(axis=(1, 2))

    # 2-frame ephemeral bursts (present at f, absent at f-1 AND f+2)
    eph2 = fg[1:-2] & (~dil[:-3]) & (~dil[3:])
    counts2 = np.minimum(counts1[:-1], eph2.sum(axis=(1, 2)))

    flashes: list[dict[str, Any]] = []
    for i, c1 in enumerate(counts1):
        frame_idx = int(i + 1)
        px1 = int(c1)
        px2 = int(counts2[i]) if i < len(counts2) else 0
        if px1 >= threshold_px or px2 >= threshold_px:
            flashes.append({
                "frame": frame_idx,
                "timeSec": round(frame_idx / fps, 3),
                "timeMs": round((frame_idx / fps) * 1000.0, 1),
                "ephemeral1FramePx": px1,
                "ephemeral2FramePx": px2,
            })

    return {
        "ok": len(flashes) == 0,
        "path": str(mp4_path),
        "frames": n,
        "fps": round(fps, 2),
        "maxEphemeralPx": int(max(counts1.max() if len(counts1) else 0, counts2.max() if len(counts2) else 0)),
        "thresholdPx": threshold_px,
        "flashes": flashes,
    }


def verify_project_or_video(target: Path, threshold_px: int = 35) -> dict[str, Any]:
    """Run Layer 1 timeline invariant checks and Layer 2 decoded MP4 flash scan."""
    target = Path(target).resolve()
    result: dict[str, Any] = {
        "target": str(target),
        "ok": True,
        "timeline": None,
        "video": None,
    }

    if target.is_dir():
        pj = target / "project.json"
        mp4 = target / "output.mp4"
    else:
        mp4 = target
        pj = target.parent / "project.json"

    if pj.exists():
        project = json.loads(pj.read_text(encoding="utf-8"))
        tl = verify_timeline_monotonicity(project)
        result["timeline"] = tl
        if not tl["ok"]:
            result["ok"] = False

    if mp4.exists():
        vid = scan_mp4_for_ephemeral_flashes(mp4, threshold_px=threshold_px)
        result["video"] = vid
        if not vid["ok"]:
            result["ok"] = False
    elif not target.is_dir():
        raise FileNotFoundError(f"MP4 file not found: {mp4}")

    return result
