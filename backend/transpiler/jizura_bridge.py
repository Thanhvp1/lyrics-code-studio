from __future__ import annotations

import re
import unicodedata
from typing import Any

from ..pipeline.models import BeatAnalysis, LyricSegment, MediaInfo, VerifiedLyricsResult, WordTiming
from .code_transpiler import build_project_json

_LRC_TAG_RE = re.compile(r"^\[(\d+):(\d+(?:[.:]\d+)?)\]")
_META_TAG_RE = re.compile(r"^\[(ti|ar|al|by|offset):(.*)\]$", re.IGNORECASE)
_INTERLUDE_RE = re.compile(
    r"^\[\s*(?:間奏|间奏|interlude|instrumental|inst|간주)(?:\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(?:s|sec|秒|초)?)?\s*\]$",
    re.IGNORECASE,
)
_SRT_TIME_RE = re.compile(r"^\s*(?:(\d+):)?(\d+):(\d+)[.,](\d+)\s*-->\s*(?:(\d+):)?(\d+):(\d+)[.,](\d+)")


def _fmt_lrc_sec(sec: float) -> str:
    sec = max(0.0, float(sec))
    total_cs = int(round(sec * 100.0))
    cs = total_cs % 100
    s = (total_cs // 100) % 60
    m = total_cs // 6000
    return f"[{m:02d}:{s:02d}.{cs:02d}]"


def _parse_time_parts(h: str | None, m: str, s: str, frac: str) -> float:
    return (int(h) if h else 0) * 3600.0 + int(m) * 60.0 + int(s) + float("0." + frac)


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", str(text or ""))


def _wrap_focus_word(text: str, focus_word: str) -> str:
    fw = _nfc(focus_word).strip()
    if not fw or "*" in text:
        return text
    pattern = re.compile(r"(?<!\w)(" + re.escape(fw) + r")(?!\w)", re.IGNORECASE)
    return pattern.sub(r"*\1*", text, count=1)


def _snap_fps(raw_fps: Any) -> int:
    try:
        fps = int(round(float(raw_fps)))
    except (TypeError, ValueError):
        return 60
    if fps >= 50:
        return 60
    if fps >= 28:
        return 30
    return 24


def _extract_segments_for_jizura(project: dict[str, Any]) -> list[dict[str, Any]]:
    raw_segs = project.get("rawSegments")
    if isinstance(raw_segs, list) and len(raw_segs) > 0:
        out: list[dict[str, Any]] = []
        for s in raw_segs:
            txt = _nfc(s.get("text", "")).strip()
            if not txt:
                continue
            out.append(
                {
                    "start_ms": max(0, int(s.get("start_ms", 0))),
                    "end_ms": max(0, int(s.get("end_ms", 0))),
                    "text": txt,
                }
            )
        if out:
            return out

    lines = project.get("lines") or []
    out = []
    for ln in lines:
        kind = str(ln.get("kind", "statement"))
        if kind in ("declaration", "closer"):
            continue
        txt = _nfc(ln.get("lyricSource", "")).strip()
        if not txt:
            continue
        s_ms = max(0, int(ln.get("vocalStartMs", ln.get("startMs", 0))))
        e_ms = max(s_ms, int(ln.get("vocalEndMs", ln.get("endMs", s_ms + 500))))
        if kind == "statement_arg" and out:
            prev_txt = out[-1]["text"]
            if txt.lower() not in prev_txt.lower():
                out[-1]["text"] = f"{prev_txt} {txt}".strip()
            out[-1]["end_ms"] = max(out[-1]["end_ms"], e_ms)
        else:
            out.append({"start_ms": s_ms, "end_ms": e_ms, "text": txt})
    return out


def project_json_to_jizura(
    project: dict[str, Any],
    existing_jizura: dict[str, Any] | None = None,
    refresh_lyrics: bool = False,
) -> dict[str, Any]:
    """Convert a Lyrics Code Studio project.json dict into a JIZURA v0.14.1 project dict."""
    meta = project.get("meta") or {}
    beats = project.get("beats") or {}
    fx_cfg = meta.get("fxConfig") or {}
    fx_plan = project.get("fxPlan") or {}

    segments = _extract_segments_for_jizura(project)

    # Build focusWord lookup per normalized line lyric for optional *word* emphasis on fresh conversion
    focus_by_text: dict[str, str] = {}
    if existing_jizura is None or refresh_lyrics:
        line_choreo = fx_plan.get("lineChoreo") or []
        choreo_by_idx = {int(c.get("lineIndex", -1)): c for c in line_choreo if isinstance(c, dict)}
        for ln in project.get("lines") or []:
            li = int(ln.get("lineIndex", -1))
            ch = choreo_by_idx.get(li)
            fw = str((ch or {}).get("focusWord", "")).strip()
            src = _nfc(ln.get("lyricSource", "")).strip().lower()
            if fw and src:
                focus_by_text[src] = fw

    if (
        not refresh_lyrics
        and existing_jizura is not None
        and isinstance(existing_jizura.get("lyrics"), str)
        and existing_jizura["lyrics"].strip()
    ):
        lyrics_text = _nfc(existing_jizura["lyrics"])
    else:
        rows: list[str] = []
        title = _nfc(meta.get("title", "")).strip()
        artist = _nfc(meta.get("artist", "")).strip()
        if title:
            rows.append(f"[ti:{title}]")
        if artist:
            rows.append(f"[ar:{artist}]")
        for i, seg in enumerate(segments):
            s_sec = seg["start_ms"] / 1000.0
            e_sec = max(s_sec, seg["end_ms"] / 1000.0)
            txt = seg["text"]
            if existing_jizura is None or refresh_lyrics:
                fw = focus_by_text.get(txt.lower(), "")
                if fw:
                    txt = _wrap_focus_word(txt, fw)
            rows.append(f"{_fmt_lrc_sec(s_sec)}{txt}")
            if i + 1 < len(segments):
                next_s_sec = segments[i + 1]["start_ms"] / 1000.0
                if (next_s_sec - e_sec) * 1000.0 >= 2200.0:
                    rows.append(f"{_fmt_lrc_sec(e_sec)}[interlude]")
        lyrics_text = "\n".join(rows)

    bpm_val = round(float(beats.get("bpm") or meta.get("bpm") or 120.0), 1)
    duration_sec = round(float(meta.get("durationMs", 12000)) / 1000.0, 3)

    if existing_jizura is not None:
        jz = dict(existing_jizura)
        jz["lyrics"] = lyrics_text
        if refresh_lyrics:
            if meta.get("title"):
                jz["title"] = _nfc(meta.get("title", ""))
            if meta.get("artist"):
                jz["artist"] = _nfc(meta.get("artist", ""))
            jz["overrides"] = {}
        if not isinstance(jz.get("timing"), dict) or refresh_lyrics:
            jz["timing"] = {
                "bpm": bpm_val,
                "offset": 0.4,
                "lineScale": 1,
                "snap": True,
                "lineTimes": {},
                "lastDur": 0,
            }
    else:
        aspect = str(meta.get("aspect", "9:16"))
        if aspect not in {"16:9", "9:16", "4:3", "3:4", "1:1", "4:5", "21:9"}:
            aspect = "9:16"
        seed_val = int(fx_cfg.get("seed") or 123456789)
        jz = {
            "title": _nfc(meta.get("title", "")),
            "artist": _nfc(meta.get("artist", "")),
            "lyrics": lyrics_text,
            "lang": "auto",
            "aspect": aspect,
            "res": 1080,
            "fps": _snap_fps(meta.get("fps", 60)),
            "style": "noir",
            "mood": "pop",
            "seed": seed_val,
            "extra": True,
            "extra2": True,
            "wa": False,
            "typo": True,
            "kinetic": True,
            "horror": False,
            "unify": True,
            "typeset": True,
            "includeAudio": True,
            "quality": "high",
            "keyBg": "off",
            "centerFree": False,
            "timing": {
                "bpm": bpm_val,
                "offset": 0.4,
                "lineScale": 1,
                "snap": True,
                "lineTimes": {},
                "lastDur": 0,
            },
        }

    prev_studio = (existing_jizura or {}).get("_studioMeta") or {}
    default_vm = prev_studio.get("visualMode") or fx_cfg.get("visualMode") or "jizura"
    if default_vm not in ("jizura", "code3d", "hybrid"):
        default_vm = "jizura"

    beats_ms_raw = beats.get("beatsMs") or beats.get("beats_ms") or []
    bass_env_raw = beats.get("bassEnvelope") or beats.get("bass_envelope") or []

    video_overlay: dict[str, Any] | None = None
    if fx_cfg.get("bgVideo") or fx_cfg.get("subjectFocusMode"):
        zone = str(fx_cfg.get("layoutZone") or "center-free-tb")
        if fx_cfg.get("subjectFocusMode") and fx_cfg.get("textBehindSubject", True):
            jz["centerFree"] = False
        elif zone == "center-free-tb":
            jz["centerFree"] = True
            jz["centerDir"] = "tb"
        elif zone == "center-free-lr":
            jz["centerFree"] = True
            jz["centerDir"] = "lr"
        else:
            jz["centerFree"] = False
        jz["keyBg"] = "off"
        opaque_layouts = ("subtitleBar", "splitScreen", "shoji", "shadowPlay", "wall", "panels")
        en_map = dict(jz.get("enabled") or {}) if isinstance(jz.get("enabled"), dict) else {}
        lay_map = dict(en_map.get("layout") or {}) if isinstance(en_map.get("layout"), dict) else {}
        for lk in opaque_layouts:
            lay_map[lk] = False
        en_map["layout"] = lay_map
        jz["enabled"] = en_map
        if str(fx_cfg.get("danceTextMode") or "") == "minimal":
            jz["extra"] = False
            jz["extra2"] = False
            jz_fx = dict(jz.get("fx") or {}) if isinstance(jz.get("fx"), dict) else {}
            jz_fx.update({"hud": "off", "chroma": 0, "trans": 0})
            jz["fx"] = jz_fx
        video_overlay = {
            "bgVideo": bool(fx_cfg.get("bgVideo", True)),
            "videoFxPreset": str(fx_cfg.get("videoFxPreset") or "neon-ktv"),
            "beatZoom": float(fx_cfg.get("beatZoom", 0.45)),
            "beatFlash": float(fx_cfg.get("beatFlash", 0.35)),
            "scrimAmount": float(fx_cfg.get("scrimAmount", 0.40)),
            "overlayGlow": float(fx_cfg.get("overlayGlow", 0.75)),
            "layoutZone": zone,
            "audioPolish": str(fx_cfg.get("audioPolish") or "live-karaoke"),
            "subjectFocusMode": bool(fx_cfg.get("subjectFocusMode", False)),
            "danceFxPreset": str(fx_cfg.get("danceFxPreset") or "idol-neon-focus"),
            "neonAura": float(fx_cfg.get("neonAura", 0.78)),
            "ghostTrail": float(fx_cfg.get("ghostTrail", 0.55)),
            "subjectSpotlight": float(fx_cfg.get("subjectSpotlight", 0.65)),
            "bgBokeh": float(fx_cfg.get("bgBokeh", 0.55)),
            "autoTrackCam": bool(fx_cfg.get("autoTrackCam", True)),
            "slowMoMode": str(fx_cfg.get("slowMoMode") or "off"),
            "textBehindSubject": bool(fx_cfg.get("textBehindSubject", str(fx_cfg.get("danceTextMode") or "") not in ("off", "karaoke-bottom"))),
            "danceCutMode": str(fx_cfg.get("danceCutMode") or "highlight"),
            "motionBlur": float(fx_cfg.get("motionBlur", 0.0)),
            "cameraPunch": float(fx_cfg.get("cameraPunch", 0.55)),
            "danceTextMode": str(fx_cfg.get("danceTextMode") or ("off" if fx_cfg.get("danceFxPreset") in ("kinetic-motion-pro", "capcut-dreamy-slowmo") and not fx_cfg.get("textBehindSubject", True) else "behind")),
            "slowMoEmphasis": float(fx_cfg.get("slowMoEmphasis", 0.0 if fx_cfg.get("danceFxPreset") in ("kinetic-motion-pro", "capcut-dreamy-slowmo") else 0.65)),
            "slowMoLetterbox": bool(fx_cfg.get("slowMoLetterbox", False)),
            "waterRipple": float(fx_cfg.get("waterRipple", 0.74 if fx_cfg.get("danceFxPreset") == "capcut-dreamy-slowmo" else 0.0)),
            "snowfall": float(fx_cfg.get("snowfall", 0.80 if fx_cfg.get("danceFxPreset") == "capcut-dreamy-slowmo" else 0.0)),
            "dreamyBloom": float(fx_cfg.get("dreamyBloom", 0.76 if fx_cfg.get("danceFxPreset") == "capcut-dreamy-slowmo" else 0.0)),
        }

    studio_meta_out: dict[str, Any] = {
        "projectId": str(project.get("projectId", "")),
        "visualMode": default_vm,
        "durationSec": duration_sec,
        "bpm": round(float(beats.get("bpm") or meta.get("bpm") or 120.0), 2),
        "beatsSec": [round(float(ms) / 1000.0, 4) for ms in beats_ms_raw],
        "energy": [round(min(1.0, max(0.0, float(v) / 100.0)), 3) for v in bass_env_raw],
        "energyRate": int(beats.get("fps") or 30),
    }
    if video_overlay is not None:
        studio_meta_out["videoOverlay"] = video_overlay
    elif isinstance(prev_studio.get("videoOverlay"), dict):
        studio_meta_out["videoOverlay"] = prev_studio["videoOverlay"]
    jz["_studioMeta"] = studio_meta_out
    return jz


def _clean_jizura_lyric_body(raw_body: str) -> str:
    body = _nfc(raw_body).split("|", 1)[0].strip()
    body = body.replace("/", " ").replace("*", "")
    body = re.sub(r"[!！]+$", "", body).strip()
    body = re.sub(r"\s+", " ", body)
    return _nfc(body)


def _parse_jizura_rows(raw_lyrics: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Parse JIZURA lyrics text (LRC / SRT / plain + interlude) keeping line indices aligned with JIZURA."""
    text = _nfc(raw_lyrics).lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    rows = text.split("\n")
    meta_tags: dict[str, str] = {}

    if any(_SRT_TIME_RE.match(r) for r in rows):
        cues: list[dict[str, Any]] = []
        cur: dict[str, Any] | None = None
        for r in rows:
            m = _SRT_TIME_RE.match(r)
            if m:
                s = _parse_time_parts(m.group(1), m.group(2), m.group(3), m.group(4))
                e = _parse_time_parts(m.group(5), m.group(6), m.group(7), m.group(8))
                cur = {"start": s, "end": max(s, e), "parts": []}
                cues.append(cur)
                continue
            if not r.strip():
                cur = None
                continue
            if cur is not None:
                cleaned = re.sub(r"<[^>]*>", "", re.sub(r"\{\\[^}]*\}", "", r)).strip()
                cleaned = cleaned.strip("♪♫ ").strip()
                if cleaned:
                    cur["parts"].append(cleaned)
        parsed: list[dict[str, Any]] = []
        cues = [c for c in cues if c["parts"]]
        cues.sort(key=lambda c: c["start"])
        for i, c in enumerate(cues):
            parsed.append(
                {
                    "text": _clean_jizura_lyric_body(" ".join(c["parts"])),
                    "lrc": c["start"],
                    "end": c["end"],
                    "interlude": False,
                    "secs": 0.0,
                }
            )
            if i + 1 < len(cues) and cues[i + 1]["start"] - c["end"] >= 1.0:
                parsed.append(
                    {
                        "text": "",
                        "lrc": c["end"],
                        "end": cues[i + 1]["start"],
                        "interlude": True,
                        "secs": max(1.0, cues[i + 1]["start"] - c["end"]),
                    }
                )
        return parsed, meta_tags

    parsed = []
    for raw_line in rows:
        s = raw_line.strip()
        if not s or s.startswith("#"):
            continue
        mm = _META_TAG_RE.match(s)
        if mm:
            meta_tags[mm.group(1).lower()] = mm.group(2).strip()
            continue

        lrc_sec: float | None = None
        rest = s
        while True:
            lm = _LRC_TAG_RE.match(rest)
            if not lm:
                break
            mins = int(lm.group(1))
            secs = float(lm.group(2).replace(":", "."))
            lrc_sec = mins * 60.0 + secs
            rest = rest[lm.end() :].strip()

        im = _INTERLUDE_RE.match(rest)
        if im:
            secs_val = float(im.group(1)) if im.group(1) else 4.0
            parsed.append(
                {
                    "text": "",
                    "lrc": lrc_sec,
                    "end": None,
                    "interlude": True,
                    "secs": max(0.5, secs_val),
                }
            )
            continue

        clean = _clean_jizura_lyric_body(rest)
        if not clean:
            continue
        parsed.append(
            {
                "text": clean,
                "lrc": lrc_sec,
                "end": None,
                "interlude": False,
                "secs": 0.0,
            }
        )
    return parsed, meta_tags


def _estimate_starts(parsed: list[dict[str, Any]], timing: dict[str, Any]) -> list[float]:
    n = len(parsed)
    if n == 0:
        return []
    raw_lt = timing.get("lineTimes") if isinstance(timing.get("lineTimes"), dict) else {}
    manual: dict[int, float] = {}
    for k, v in raw_lt.items():
        try:
            idx = int(k)
            val = float(v)
            if 0 <= idx < n and val >= 0:
                manual[idx] = val
        except (TypeError, ValueError):
            continue

    offset = max(0.0, float(timing.get("offset", 0.4) or 0.4))
    line_scale = max(0.3, min(4.0, float(timing.get("lineScale", 1.0) or 1.0)))

    starts: list[float] = [0.0] * n
    cur = offset
    for i, item in enumerate(parsed):
        if i in manual:
            t = manual[i]
        elif item["lrc"] is not None:
            t = float(item["lrc"])
        else:
            t = cur
        if i > 0 and t < starts[i - 1] + 0.05:
            t = starts[i - 1] + 0.05
        starts[i] = t
        if item["interlude"]:
            dur = float(item["secs"] or 4.0)
        else:
            dur = max(1.2, (0.8 + len(item["text"]) * 0.17) * line_scale)
        cur = t + dur
    return starts


def jizura_to_project_json(
    jizura_proj: dict[str, Any],
    existing_project: dict[str, Any] | None = None,
    project_id: str = "custom",
    lang: str | None = None,
    preset: str | None = None,
    duration_ms: int | None = None,
) -> dict[str, Any]:
    """Convert a JIZURA v0.14.1 project dict back into Lyrics Code Studio project.json."""
    existing_meta = (existing_project or {}).get("meta") or {}
    existing_beats = (existing_project or {}).get("beats") or {}
    studio_meta = jizura_proj.get("_studioMeta") or {}
    timing = jizura_proj.get("timing") or {}

    parsed, meta_tags = _parse_jizura_rows(str(jizura_proj.get("lyrics", "")))
    starts = _estimate_starts(parsed, timing)

    # Compute target duration_ms
    if duration_ms is not None and duration_ms > 0:
        total_ms = int(duration_ms)
    elif studio_meta.get("durationSec"):
        total_ms = max(2000, int(round(float(studio_meta["durationSec"]) * 1000.0)))
    elif existing_meta.get("durationMs"):
        total_ms = max(2000, int(existing_meta["durationMs"]))
    else:
        tail_est = (starts[-1] + 3.5) if starts else 12.0
        total_ms = max(4000, int(round(tail_est * 1000.0)))

    last_dur_sec = 0.0
    try:
        last_dur_sec = float(timing.get("lastDur", 0) or 0)
    except (TypeError, ValueError):
        last_dur_sec = 0.0

    # Build LyricSegment objects strictly monotonic and non-overlapping
    segments: list[LyricSegment] = []
    for i, item in enumerate(parsed):
        if item["interlude"] or not item["text"]:
            continue
        s_sec = starts[i]
        if i + 1 < len(parsed):
            next_s = starts[i + 1]
            e_sec = item.get("end") if item.get("end") is not None else max(s_sec + 0.35, next_s - 0.08)
            e_sec = min(e_sec, max(s_sec + 0.25, next_s - 0.03))
        else:
            if last_dur_sec > 0.2:
                e_sec = s_sec + last_dur_sec
            elif item.get("end") is not None:
                e_sec = float(item["end"])
            else:
                e_sec = min(total_ms / 1000.0, s_sec + max(1.6, 0.8 + len(item["text"]) * 0.14))

        s_ms = max(0, int(round(s_sec * 1000.0)))
        e_ms = max(s_ms + 250, int(round(e_sec * 1000.0)))
        if total_ms > 0:
            s_ms = min(s_ms, max(0, total_ms - 250))
            e_ms = min(max(s_ms + 200, e_ms), total_ms)

        words_raw = [w for w in item["text"].split() if w]
        words: list[WordTiming] = []
        if words_raw:
            span = max(120, e_ms - s_ms)
            total_chars = max(1, sum(len(w) for w in words_raw))
            acc = 0
            for wi, wtxt in enumerate(words_raw):
                ws = s_ms + int(round((acc / total_chars) * span))
                acc += len(wtxt)
                we = e_ms if wi == len(words_raw) - 1 else s_ms + int(round((acc / total_chars) * span))
                we = max(ws + 40, we)
                words.append(WordTiming(word=wtxt, start_ms=ws, end_ms=we))

        segments.append(
            LyricSegment(
                index=len(segments),
                start_ms=s_ms,
                end_ms=e_ms,
                text=item["text"],
                raw_asr_text=item["text"],
                words=words,
                source="jizura_edit",
                match_score=100.0,
                matched_track=_nfc(jizura_proj.get("title") or meta_tags.get("ti") or ""),
                is_english=False,
            )
        )

    # Ensure strictly non-decreasing timestamps across segments
    prev_end = 0
    for seg in segments:
        if seg.start_ms < prev_end:
            delta = prev_end - seg.start_ms
            seg.start_ms = prev_end
            seg.end_ms = max(seg.start_ms + 150, seg.end_ms + delta)
            for w in seg.words:
                w.start_ms += delta
                w.end_ms = max(w.start_ms + 30, w.end_ms + delta)
        prev_end = seg.end_ms
    if segments and segments[-1].end_ms > total_ms:
        total_ms = segments[-1].end_ms + 250

    title = _nfc(jizura_proj.get("title") or meta_tags.get("ti") or existing_meta.get("title") or project_id)
    artist = _nfc(jizura_proj.get("artist") or meta_tags.get("ar") or existing_meta.get("artist") or "")
    chosen_lang = lang or str(existing_meta.get("language") or "ts")
    chosen_preset = preset or str(existing_meta.get("preset") or "macro-3d-vscode")
    chosen_aspect = str(jizura_proj.get("aspect") or existing_meta.get("aspect") or "9:16")
    chosen_fps = _snap_fps(jizura_proj.get("fps") or existing_meta.get("fps") or 60)

    bpm = float(timing.get("bpm") or studio_meta.get("bpm") or existing_beats.get("bpm") or existing_meta.get("bpm") or 120.0)
    if bpm <= 0:
        bpm = float(existing_beats.get("bpm") or 120.0)

    ex_beats_ms = existing_beats.get("beatsMs") or existing_beats.get("beats_ms") or []
    if ex_beats_ms:
        beats_ms = [int(x) for x in ex_beats_ms]
        drop_ms = [int(x) for x in (existing_beats.get("dropMs") or existing_beats.get("drop_ms") or [])]
        b_fps = int(existing_beats.get("fps") or 30)
        bass_env = [int(x) for x in (existing_beats.get("bassEnvelope") or existing_beats.get("bass_envelope") or [])]
        mid_env = [int(x) for x in (existing_beats.get("midEnvelope") or existing_beats.get("mid_envelope") or [])]
        high_env = [int(x) for x in (existing_beats.get("highEnvelope") or existing_beats.get("high_envelope") or [])]
    else:
        period_ms = 60000.0 / max(40.0, min(260.0, bpm))
        beats_ms = [int(round(k * period_ms)) for k in range(int(total_ms / period_ms) + 2)]
        drop_ms = []
        b_fps = 30
        n_frames = max(30, int(round((total_ms / 1000.0) * b_fps)))
        bass_env = [40] * n_frames
        mid_env = [30] * n_frames
        high_env = [20] * n_frames

    beats_obj = BeatAnalysis(
        bpm=round(bpm, 2),
        beats_ms=beats_ms,
        drop_ms=drop_ms,
        fps=b_fps,
        bass_envelope=bass_env,
        mid_envelope=mid_env,
        high_envelope=high_env,
    )

    media_info = MediaInfo(
        source=str(existing_meta.get("sourceUrl") or project_id),
        is_url=bool(existing_meta.get("sourceUrl")),
        title=str(existing_meta.get("sourceTitle") or title),
        artist=artist,
        track=title,
        description="",
        hashtags=[],
        duration_ms=total_ms,
        master_audio_path="",
        analysis_16k_path="",
        audio_sha256="",
        source_url=existing_meta.get("sourceUrl"),
    )

    verified = VerifiedLyricsResult(
        language=str(jizura_proj.get("lang") or "vi"),
        segments=segments,
        identified_tracks=[{"source": "jizura", "track_name": title, "artist_name": artist, "line_count": len(segments), "has_synced": True}],
        queries_used=[],
        sources_queried=["jizura_bridge"],
        overall_confidence=float(existing_meta.get("verificationConfidence", 100.0)),
        verified_line_count=len(segments),
        total_line_count=len(segments),
        dropped_hallucinations=int(existing_meta.get("droppedHallucinations", 0)),
    )

    fx_cfg = dict(existing_meta.get("fxConfig") or {})
    fx_cfg["targetFps"] = chosen_fps
    if studio_meta.get("visualMode") in ("jizura", "code3d", "hybrid"):
        fx_cfg["visualMode"] = studio_meta["visualMode"]
    if isinstance(studio_meta.get("videoOverlay"), dict):
        vo = studio_meta["videoOverlay"]
        for k in (
            "bgVideo", "videoFxPreset", "beatZoom", "beatFlash", "scrimAmount", "overlayGlow", "layoutZone", "audioPolish",
            "subjectFocusMode", "danceFxPreset", "neonAura", "ghostTrail", "subjectSpotlight", "bgBokeh",
            "autoTrackCam", "slowMoMode", "textBehindSubject", "danceCutMode",
            "motionBlur", "cameraPunch", "danceTextMode",
            "slowMoEmphasis", "slowMoLetterbox",
            "waterRipple", "snowfall", "dreamyBloom",
        ):
            if k in vo and vo[k] is not None:
                fx_cfg[k] = vo[k]

    if existing_meta.get("hasSourceVideo"):
        media_info.has_source_video = True
        media_info.source_video_path = str(existing_meta.get("sourceVideoFile") or "source_video.mp4")

    out = build_project_json(
        project_id=str(existing_project.get("projectId") if existing_project else project_id),
        meta=media_info,
        verified=verified,
        beats=beats_obj,
        lang=chosen_lang,
        preset=chosen_preset,
        aspect=chosen_aspect,
        fps=chosen_fps,
        fx_config=fx_cfg,
    )
    return out
