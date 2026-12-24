from __future__ import annotations

import re
import unicodedata
from typing import Any

DEFAULT_FX_CONFIG: dict[str, Any] = {
    "mood": "auto-dynamic",        # auto-dynamic | emotional | glitch-cyber | pop-kinetic | hologram-scifi | minimal-clean
    "seed": 20261222,
    "cameraMotion": 0.78,
    "backdropIntensity": 0.30,
    "chromaGhost": 0.0,
    "glitchAmount": 0.0,
    "particles": 0.25,
    "hudMode": "off",              # off | safe-minimal | full-telemetry
    "lyricPill": False,
    "mascot": False,
    "glyphScramble": False,
    "koma": 0,
    "filmGrain": False,
    "typingSfx": False,
    # V3 Cinema Gimbal & Clean JIZURA Lyric Controls
    "cameraMode": "congabuon-gimbal",
    "entranceMode": "congabuon-flow",
    "lyricStageMode": "pure-macro-code",
    "showLineNumbers": True,
    "showInterludeBar": True,
    "showReflection": True,
    "targetFps": 60,
    # Real-footage video overlay / Footage FX defaults
    "bgVideo": False,
    "videoFxPreset": "neon-ktv",
    "beatZoom": 0.45,
    "beatFlash": 0.35,
    "scrimAmount": 0.40,
    "overlayGlow": 0.75,
    "layoutZone": "center-free-tb",
    "audioPolish": "off",
    # V4.5 2.5D Dance / Subject Focus FX defaults
    "subjectFocusMode": False,
    "danceFxPreset": "idol-neon-focus",
    "neonAura": 0.78,
    "ghostTrail": 0.55,
    "subjectSpotlight": 0.65,
    "bgBokeh": 0.55,
    "autoTrackCam": True,
    "slowMoMode": "off",
    "textBehindSubject": True,
    "danceCutMode": "highlight",
    "motionBlur": 0.0,
    "cameraPunch": 0.55,
    "danceTextMode": "behind",
    "slowMoEmphasis": 0.75,
    "slowMoLetterbox": False,
    "waterRipple": 0.0,
    "snowfall": 0.0,
    "dreamyBloom": 0.0,
}

# Ported & adapted from 852wa/JIZURA/src/08b_omakase.js MOODS table
MOOD_PRESETS: dict[str, dict[str, Any]] = {
    "auto-dynamic": {
        "cameraMotion": 0.78,
        "backdropIntensity": 0.30,
        "chromaGhost": 0.0,
        "glitchAmount": 0.0,
        "particles": 0.25,
        "hudMode": "off",
        "mascot": False,
        "glyphScramble": False,
        "koma": 0,
        "cameraPool": ["slant-right", "slant-left", "arc-sweep", "beat-breath"],
        "backdropPool": ["aurora", "mesh", "duotone", "nebula-bokeh", "grid-rings"],
        "accentPool": ["#7dcfff", "#ff9ee3", "#c099ff", "#ffc777", "#ff4d6d"],
    },
    "emotional": {
        "cameraMotion": 0.65,
        "backdropIntensity": 0.45,
        "chromaGhost": 0.0,
        "glitchAmount": 0.0,
        "particles": 0.35,
        "hudMode": "safe-minimal",
        "mascot": False,
        "glyphScramble": False,
        "koma": 0,
        "cameraPool": ["slant-right", "arc-sweep", "beat-breath", "slant-left"],
        "backdropPool": ["aurora", "mesh", "nebula-bokeh", "duotone"],
        "accentPool": ["#ff9ee3", "#c099ff", "#7dcfff", "#ffd580"],
    },
    "glitch-cyber": {
        "cameraMotion": 0.90,
        "backdropIntensity": 0.75,
        "chromaGhost": 0.35,
        "glitchAmount": 0.35,
        "particles": 0.70,
        "hudMode": "full-telemetry",
        "mascot": False,
        "glyphScramble": False,
        "koma": 0,
        "cameraPool": ["slant-left", "slant-right", "arc-sweep", "windup-crash"],
        "backdropPool": ["grid-rings", "duotone", "nebula-bokeh"],
        "accentPool": ["#00f6ff", "#ff2e97", "#39ff14", "#ffe66d"],
    },
    "pop-kinetic": {
        "cameraMotion": 0.85,
        "backdropIntensity": 0.65,
        "chromaGhost": 0.0,
        "glitchAmount": 0.0,
        "particles": 0.60,
        "hudMode": "safe-minimal",
        "mascot": True,
        "glyphScramble": False,
        "koma": 0,
        "cameraPool": ["slant-right", "slant-left", "arc-sweep", "beat-breath"],
        "backdropPool": ["duotone", "mesh", "aurora", "nebula-bokeh"],
        "accentPool": ["#ff7ec9", "#ffd580", "#86e1fc", "#c099ff"],
    },
    "hologram-scifi": {
        "cameraMotion": 0.74,
        "backdropIntensity": 0.78,
        "chromaGhost": 0.0,
        "glitchAmount": 0.0,
        "particles": 0.55,
        "hudMode": "full-telemetry",
        "mascot": False,
        "glyphScramble": False,
        "koma": 0,
        "cameraPool": ["top-inspect", "arc-sweep", "slant-right", "beat-breath"],
        "backdropPool": ["grid-rings", "duotone"],
        "accentPool": ["#38f8ff", "#ff6b4a", "#7dcfff", "#86e1fc"],
    },
    "minimal-clean": {
        "cameraMotion": 0.45,
        "backdropIntensity": 0.0,
        "chromaGhost": 0.0,
        "glitchAmount": 0.0,
        "particles": 0.0,
        "hudMode": "off",
        "mascot": False,
        "glyphScramble": False,
        "koma": 0,
        "cameraPool": ["slant-right"],
        "backdropPool": ["mesh"],
        "accentPool": ["#7dcfff"],
    },
}

_EMOTIONAL_COMPOUNDS = [
    "nguyệt quang", "hình dung", "trái tim", "mộng mơ", "thầm thương",
    "thắm thiết", "cả đời", "lẻ loi", "thu đông", "xuân hạ",
    "gió mưa", "bủa vây", "lặng im", "đôi môi", "chở che",
    "cồn cào", "mệt nhoài", "chia ly", "chấm hết", "phải buồn",
    "níu kéo", "dứt khoát", "nôn nao", "chờ đợi", "thay thế",
    "quên đi", "không thể", "tổn thương", "cô đơn", "vỡ tan",
    "tương tư", "giáng tiên", "hồng trần", "bể dâu", "bình an",
    "believe in", "goodbye", "broken", "alone", "forever",
]

_STOPWORDS = {
    "và", "là", "của", "cho", "với", "được", "những", "này", "kia",
    "một", "các", "trong", "khi", "thì", "mà", "như", "rằng", "thể",
    "đi", "ra", "vào", "lên", "xuống", "anh", "em", "ta", "ai", "ơi",
}


def _hash_u32(seed: int, a: int, b: int = 0) -> float:
    """Deterministic integer hash returning float in [0, 1)."""
    x = (int(seed) * 374761393 + int(a) * 668265263 + int(b) * 144665) & 0xFFFFFFFF
    x = ((x ^ (x >> 13)) * 1274126177) & 0xFFFFFFFF
    x = (x ^ (x >> 16)) & 0xFFFFFFFF
    return x / 4294967296.0


def _normalize_key(text: str) -> str:
    s = unicodedata.normalize("NFC", (text or "").strip().lower())
    s = re.sub(r"[^\w\sÀ-ỹ]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def extract_focus_word(lyric: str) -> str:
    """Extract an uppercase 1-2 word emotional focus keyword for JIZURA giant backdrop watermark."""
    nfc = unicodedata.normalize("NFC", (lyric or "").strip())
    if not nfc:
        return ""
    low = nfc.lower()
    for comp in _EMOTIONAL_COMPOUNDS:
        if comp in low:
            return comp.upper()
    cleaned = re.sub(r"[^\w\sÀ-ỹ]", " ", nfc)
    words = [w for w in cleaned.split() if w]
    if not words:
        return ""
    meaningful = [w for w in words if w.lower() not in _STOPWORDS and len(w) >= 2]
    chosen = meaningful[-2:] if len(meaningful) >= 2 else (meaningful or words[-2:])
    return " ".join(chosen).upper()


def _mean_energy(env: list[int] | list[float], fps: int, start_ms: int, end_ms: int) -> float:
    if not env:
        return 0.5
    safe_fps = max(1, int(fps or 30))
    f0 = max(0, min(len(env) - 1, int(round((start_ms / 1000.0) * safe_fps))))
    f1 = max(f0 + 1, min(len(env), int(round((end_ms / 1000.0) * safe_fps)) + 1))
    seg = env[f0:f1]
    return float(sum(seg) / len(seg)) / 100.0


def resolve_fx_config(fx_config: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = dict(DEFAULT_FX_CONFIG)
    raw = fx_config or {}
    mood = str(raw.get("mood") or cfg["mood"])
    if mood not in MOOD_PRESETS:
        mood = "auto-dynamic"
    preset_defaults = MOOD_PRESETS[mood]
    for key in (
        "cameraMotion", "backdropIntensity", "chromaGhost", "glitchAmount",
        "particles", "hudMode", "mascot", "glyphScramble", "koma",
    ):
        cfg[key] = preset_defaults[key]
    cfg["mood"] = mood
    if raw.get("danceFxPreset") in ("kinetic-motion-pro", "capcut-dreamy-slowmo") or any(
        k in raw for k in ("danceTextMode", "slowMoEmphasis", "slowMoLetterbox", "waterRipple", "snowfall", "dreamyBloom")
    ):
        from ..dance_fx import normalize_dance_fx
        cfg.update(normalize_dance_fx(raw))
    for k, v in raw.items():
        if k in DEFAULT_FX_CONFIG and v is not None:
            cfg[k] = v
    if raw.get("danceTextMode") in ("off", "karaoke-bottom") and "textBehindSubject" not in raw:
        cfg["textBehindSubject"] = False
    cfg["seed"] = int(cfg.get("seed", DEFAULT_FX_CONFIG["seed"]))
    for num_key in ("cameraMotion", "backdropIntensity", "chromaGhost", "glitchAmount", "particles"):
        cfg[num_key] = round(max(0.0, min(1.0, float(cfg[num_key]))), 3)
    return cfg


def build_fx_plan(
    lines: list[dict[str, Any]],
    beats: dict[str, Any] | None,
    duration_ms: int,
    fx_config: dict[str, Any] | None = None,
    existing_locks: dict[int, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build deterministic multi-layer FX choreography inspired by JIZURA Omakase & 統一感 (Unify)."""
    cfg = resolve_fx_config(fx_config)
    mood = cfg["mood"]
    seed = int(cfg["seed"])
    preset = MOOD_PRESETS[mood]
    cam_pool: list[str] = preset["cameraPool"]
    bg_pool: list[str] = preset["backdropPool"]
    accent_pool: list[str] = preset["accentPool"]

    beats_dict = beats or {}
    bass_env = beats_dict.get("bassEnvelope") or []
    mid_env = beats_dict.get("midEnvelope") or []
    env_fps = int(beats_dict.get("fps") or 30)
    drop_ms_list = [int(x) for x in (beats_dict.get("dropMs") or [])]

    energies: list[float] = []
    for ln in lines:
        s_ms = int(ln.get("startMs", 0))
        e_ms = max(s_ms + 80, int(ln.get("endMs", s_ms + 500)))
        energies.append(0.65 * _mean_energy(bass_env, env_fps, s_ms, e_ms) + 0.35 * _mean_energy(mid_env, env_fps, s_ms, e_ms))
    sorted_e = sorted(energies) if energies else [0.5]
    high_thresh = sorted_e[min(len(sorted_e) - 1, int(len(sorted_e) * 0.72))]

    # 統一感 (Unify) cache: identical lyric lines reuse the exact same rig/backdrop/accent
    unify_cache: dict[str, tuple[str, str, str]] = {}
    locks = existing_locks or {}
    line_choreo: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    interludes: list[dict[str, Any]] = []

    narrative_count = 0
    current_bg = bg_pool[int(_hash_u32(seed, 1, 7) * len(bg_pool)) % len(bg_pool)]
    last_cam = ""

    for idx, ln in enumerate(lines):
        line_index = int(ln.get("lineIndex", idx))
        kind = str(ln.get("kind", "statement"))
        lyric = unicodedata.normalize("NFC", str(ln.get("lyricSource") or ""))
        s_ms = int(ln.get("startMs", 0))
        e_ms = max(s_ms + 60, int(ln.get("endMs", s_ms + 300)))
        energy = energies[idx] if idx < len(energies) else 0.5

        if line_index in locks:
            line_choreo.append(dict(locks[line_index]))
            continue

        # Classify dramatic role
        if kind in ("declaration", "closer"):
            role = "outro" if idx > len(lines) // 2 and kind == "closer" else "intro"
        elif kind == "error" or bool(ln.get("errorSquiggleRange")) or lyric.strip().endswith("!"):
            role = "kime"
        elif kind == "control":
            role = "branch"
        elif energy >= max(0.55, high_thresh) and kind not in ("statement_arg",):
            role = "accent"
        else:
            role = "narrative"

        norm_key = _normalize_key(lyric)
        is_repeated = bool(norm_key and norm_key in unify_cache and kind not in ("declaration", "closer"))

        if mood == "minimal-clean":
            cam_rig = "slant-right"
            bg_mode = "mesh"
            accent = "#7dcfff"
        elif is_repeated:
            cam_rig, bg_mode, accent = unify_cache[norm_key]
        else:
            # Switch backdrop smoothly per phrase or major dramatic cue
            if role in ("branch", "kime") or narrative_count % 3 == 0:
                bg_idx = int(_hash_u32(seed, line_index, 19) * len(bg_pool)) % len(bg_pool)
                cand_bg = bg_pool[bg_idx]
                if cand_bg == current_bg and len(bg_pool) > 1:
                    cand_bg = bg_pool[(bg_idx + 1) % len(bg_pool)]
                current_bg = cand_bg
            bg_mode = current_bg

            if role == "kime":
                cam_rig = "windup-crash"
            elif role == "branch":
                cam_rig = "top-inspect"
            elif role in ("intro", "outro"):
                cam_rig = "beat-breath"
            else:
                # Alternate directions across consecutive narrative/accent lines
                alt_pool = [c for c in cam_pool if c not in ("windup-crash", "top-inspect")] or cam_pool
                base_idx = (narrative_count + int(_hash_u32(seed, 3, 11) * len(alt_pool))) % len(alt_pool)
                cam_rig = alt_pool[base_idx]
                if cam_rig == last_cam and len(alt_pool) > 1:
                    cam_rig = alt_pool[(base_idx + 1) % len(alt_pool)]

            acc_idx = int(_hash_u32(seed, line_index, 41) * len(accent_pool)) % len(accent_pool)
            accent = "#ff4d6d" if role == "kime" else accent_pool[acc_idx]
            if norm_key and kind not in ("declaration", "closer"):
                unify_cache[norm_key] = (cam_rig, bg_mode, accent)

        if role in ("narrative", "accent"):
            narrative_count += 1
        last_cam = cam_rig

        focus_word = "" if kind in ("declaration", "closer") else extract_focus_word(lyric)
        decor_opts = ["brackets", "rings", "waveform", "sparks"]
        decor_style = "none" if mood == "minimal-clean" else decor_opts[int(_hash_u32(seed, line_index, 61) * len(decor_opts)) % len(decor_opts)]

        line_choreo.append({
            "lineIndex": line_index,
            "role": role,
            "cameraRig": cam_rig,
            "backdropMode": bg_mode,
            "accentColor": accent,
            "focusWord": focus_word,
            "decorStyle": decor_style,
            "energy": round(energy, 3),
        })

        # Timed FX events
        if mood != "minimal-clean":
            if role == "kime":
                events.append({"timeMs": s_ms, "durationMs": max(450, e_ms - s_ms), "type": "targetLock", "amp": 1.0, "lineIndex": line_index})
                events.append({"timeMs": s_ms, "durationMs": 460, "type": "chromaSpike", "amp": max(0.5, cfg["chromaGhost"]), "lineIndex": line_index})
                events.append({"timeMs": s_ms, "durationMs": 220, "type": "bloomFlash", "amp": 0.78, "lineIndex": line_index})
                events.append({"timeMs": min(duration_ms, s_ms + 60), "durationMs": 300, "type": "anamorphicFlare", "amp": 0.9, "lineIndex": line_index})
                if cfg["glitchAmount"] >= 0.2:
                    events.append({"timeMs": s_ms, "durationMs": 145, "type": "sliceGlitch", "amp": cfg["glitchAmount"], "lineIndex": line_index})
            elif role == "branch":
                events.append({"timeMs": s_ms, "durationMs": 280, "type": "chromaSpike", "amp": cfg["chromaGhost"] * 0.5, "lineIndex": line_index})
                events.append({"timeMs": s_ms, "durationMs": 200, "type": "anamorphicFlare", "amp": 0.45, "lineIndex": line_index})
            elif role == "accent" and cfg["chromaGhost"] >= 0.3:
                events.append({"timeMs": s_ms, "durationMs": 260, "type": "chromaSpike", "amp": cfg["chromaGhost"] * 0.55, "lineIndex": line_index})

            if kind not in ("closer", "declaration") and e_ms < duration_ms:
                events.append({"timeMs": e_ms, "durationMs": 620, "type": "impactRing", "amp": 1.0 if role == "kime" else 0.72, "lineIndex": line_index})

    # Detect empty instrumental gaps >= 1150ms across intro, between any lines, and outro
    if lines and int(lines[0].get("startMs", 0)) >= 1300:
        interludes.append({
            "startMs": 120,
            "endMs": int(lines[0].get("startMs", 0)) - 110,
            "label": "LOADING",
        })
    for i in range(1, len(lines)):
        prev_end = int(lines[i - 1].get("endMs", 0))
        cur_start = int(lines[i].get("startMs", 0))
        if cur_start - prev_end >= 1150:
            interludes.append({
                "startMs": prev_end + 90,
                "endMs": cur_start - 90,
                "label": "LOADING",
            })
    if lines and duration_ms - int(lines[-1].get("endMs", 0)) >= 1500:
        interludes.append({
            "startMs": int(lines[-1].get("endMs", 0)) + 120,
            "endMs": duration_ms - 200,
            "label": "LOADING",
        })

    # Beat drop impact events
    if mood != "minimal-clean":
        for d_ms in drop_ms_list:
            if 0 <= d_ms <= duration_ms:
                events.append({"timeMs": d_ms, "durationMs": 260, "type": "bloomFlash", "amp": 0.95})
                if cfg["glitchAmount"] >= 0.15:
                    events.append({"timeMs": d_ms, "durationMs": 170, "type": "sliceGlitch", "amp": min(1.0, cfg["glitchAmount"] * 1.15)})
                events.append({"timeMs": d_ms, "durationMs": 760, "type": "impactRing", "amp": 1.0})

    events.sort(key=lambda ev: int(ev["timeMs"]))
    return {
        "config": cfg,
        "lineChoreo": line_choreo,
        "events": events,
        "interludes": interludes,
    }
