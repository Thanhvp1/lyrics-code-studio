from __future__ import annotations

import json
import logging
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from unidecode import unidecode

logger = logging.getLogger(__name__)

EXPORTS_DIRNAME = "exports"
SNAPSHOTS_DIRNAME = "snapshots"
MANIFEST_FILENAME = "manifest.json"
ACTIVE_OUTPUT_FILENAME = "output.mp4"

_GENERIC_SLUGS = {"", "upload", "raw", "audio", "master-audio", "track", "song"}
_VERSION_ID_RE = re.compile(r"^v(\d+)$", re.IGNORECASE)
_DIFF_FX_KEYS = (
    "visualMode",
    "cameraMode",
    "entranceMode",
    "lyricStageMode",
    "mood",
    "subframes",
    "filmGrain",
    "typingSfx",
    "showInterludeBar",
    "showLineNumbers",
    "showReflection",
    "bgVideo",
    "videoFxPreset",
    "layoutZone",
    "beatZoom",
    "audioPolish",
    "subjectFocusMode",
    "danceFxPreset",
    "slowMoMode",
    "neonAura",
    "ghostTrail",
    "textBehindSubject",
    "danceCutMode",
    "motionBlur",
    "cameraPunch",
    "danceTextMode",
    "slowMoEmphasis",
    "slowMoLetterbox",
    "waterRipple",
    "snowfall",
    "dreamyBloom",
)


def sanitize_tag(tag: str | None, max_len: int = 28) -> str:
    """Convert arbitrary user/auto tag into a filesystem- and URL-safe ASCII slug."""
    if not tag:
        return ""
    asc = unidecode(str(tag)).lower()
    asc = re.sub(r"[^a-z0-9]+", "-", asc).strip("-")
    if len(asc) > max_len:
        asc = asc[:max_len].strip("-")
    return asc


def resolve_clean_project_id(
    title: str,
    projects_root: Path | None = None,
    explicit_id: str | None = None,
    create_new: bool = False,
) -> str:
    """Produce a readable semantic project folder ID without random -HHMMSS suffixes.

    If `create_new=True` and `projects_root / slug` already exists, appends `-p2`, `-p3`, ...
    """
    if explicit_id and str(explicit_id).strip():
        clean = unidecode(str(explicit_id).strip()).lower()
        clean = re.sub(r"[^a-z0-9]+", "-", clean).strip("-")
        return (clean[:64].strip("-") or "project")

    asc = unidecode(title or "project").lower()
    asc = re.sub(r"[^a-z0-9]+", "-", asc).strip("-")
    if asc in _GENERIC_SLUGS:
        asc = "project"
    slug = asc[:56].strip("-") or "project"

    if create_new and projects_root is not None:
        cand = slug
        counter = 2
        while (projects_root / cand).exists():
            cand = f"{slug}-p{counter}"
            counter += 1
        return cand
    return slug


def _exports_dir(project_dir: Path) -> Path:
    return project_dir / EXPORTS_DIRNAME


def _snapshots_dir(project_dir: Path) -> Path:
    return _exports_dir(project_dir) / SNAPSHOTS_DIRNAME


def _manifest_path(project_dir: Path) -> Path:
    return _exports_dir(project_dir) / MANIFEST_FILENAME


def _parse_version_num(version_id: str) -> int | None:
    m = _VERSION_ID_RE.match(str(version_id or "").strip())
    if not m:
        return None
    return int(m.group(1))


def _format_version_id(num: int) -> str:
    return f"v{int(num):02d}"


def _hardlink_or_copy(src: Path, dst: Path) -> None:
    """Create an atomic hardlink (0 extra disk bytes on NTFS/Linux) with copy fallback."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        try:
            if os.path.samefile(src, dst):
                return
        except OSError:
            pass
    tmp = dst.parent / f".{dst.name}.{os.getpid()}.tmp"
    if tmp.exists():
        tmp.unlink(missing_ok=True)
    try:
        os.link(src, tmp)
    except OSError:
        shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _sanitize_snapshot_project(project_data: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy of project_data with portable relative media filenames."""
    copy_data = json.loads(json.dumps(project_data))
    meta = copy_data.get("meta")
    if isinstance(meta, dict):
        if "audioFile" in meta and meta["audioFile"]:
            meta["audioFile"] = Path(str(meta["audioFile"])).name or "master_audio.wav"
        if "master_audio_path" in meta:
            meta["master_audio_path"] = "master_audio.wav"
        if "analysis_16k_path" in meta:
            meta["analysis_16k_path"] = "analysis_16k.wav"
    return copy_data


def _extract_spec_dict(project_data: dict[str, Any]) -> dict[str, Any]:
    meta = project_data.get("meta") or {}
    fx = meta.get("fxConfig") or {}
    visual_mode = str(fx.get("visualMode") or "code3d").lower()
    if visual_mode not in ("code3d", "jizura", "hybrid"):
        visual_mode = "code3d"
    lang = str(meta.get("language") or "ts").lower()
    fps = int(fx.get("targetFps") or meta.get("fps") or 60)
    return {
        "visualMode": visual_mode,
        "language": lang,
        "fps": fps,
        "preset": str(meta.get("preset") or "macro-3d-vscode"),
        "aspect": str(meta.get("aspect") or "9:16"),
        "cameraMode": str(fx.get("cameraMode") or "congabuon-gimbal"),
        "entranceMode": str(fx.get("entranceMode") or "congabuon-flow"),
        "lyricStageMode": str(fx.get("lyricStageMode") or "pure-macro-code"),
        "mood": str(fx.get("mood") or "auto-dynamic"),
        "subframes": int(fx.get("subframes") or 1),
        "filmGrain": bool(fx.get("filmGrain", False)),
        "typingSfx": bool(fx.get("typingSfx", False)),
        "showInterludeBar": bool(fx.get("showInterludeBar", True)),
        "showLineNumbers": bool(fx.get("showLineNumbers", True)),
        "showReflection": bool(fx.get("showReflection", True)),
        "bgVideo": bool(fx.get("bgVideo", False)),
        "videoFxPreset": str(fx.get("videoFxPreset") or "neon-ktv"),
        "layoutZone": str(fx.get("layoutZone") or "center-free-tb"),
        "beatZoom": round(float(fx.get("beatZoom", 0.45) if fx.get("beatZoom") is not None else 0.45), 2),
        "audioPolish": str(fx.get("audioPolish") or "off"),
        "subjectFocusMode": bool(fx.get("subjectFocusMode", False)),
        "danceFxPreset": str(fx.get("danceFxPreset") or "idol-neon-focus"),
        "slowMoMode": str(fx.get("slowMoMode") or "off"),
        "neonAura": round(float(fx.get("neonAura", 0.78) if fx.get("neonAura") is not None else 0.78), 2),
        "ghostTrail": round(float(fx.get("ghostTrail", 0.55) if fx.get("ghostTrail") is not None else 0.55), 2),
        "textBehindSubject": bool(fx.get("textBehindSubject", True)),
        "danceCutMode": str(fx.get("danceCutMode") or "highlight"),
        "motionBlur": round(float(fx.get("motionBlur", 0.0) if fx.get("motionBlur") is not None else 0.0), 2),
        "cameraPunch": round(float(fx.get("cameraPunch", 0.55) if fx.get("cameraPunch") is not None else 0.55), 2),
        "danceTextMode": str(fx.get("danceTextMode") or ("off" if fx.get("danceFxPreset") in ("kinetic-motion-pro", "capcut-dreamy-slowmo") and not fx.get("textBehindSubject", True) else "behind")),
        "slowMoEmphasis": round(float(fx.get("slowMoEmphasis", 0.0) if fx.get("slowMoEmphasis") is not None else 0.0), 2),
        "slowMoLetterbox": bool(fx.get("slowMoLetterbox", False)),
        "waterRipple": round(float(fx.get("waterRipple", 0.0) if fx.get("waterRipple") is not None else 0.0), 2),
        "snowfall": round(float(fx.get("snowfall", 0.0) if fx.get("snowfall") is not None else 0.0), 2),
        "dreamyBloom": round(float(fx.get("dreamyBloom", 0.0) if fx.get("dreamyBloom") is not None else 0.0), 2),
    }


def _count_line_diffs(prev_lines: list[dict[str, Any]], cur_lines: list[dict[str, Any]]) -> int:
    def sig(ln: dict[str, Any]) -> tuple[Any, ...]:
        return (
            ln.get("rawCode", ""),
            ln.get("lyricSource", ""),
            int(ln.get("startMs", 0) or 0),
            int(ln.get("endMs", 0) or 0),
            ln.get("kind", ""),
        )

    prev_map = [sig(x) for x in prev_lines]
    cur_map = [sig(x) for x in cur_lines]
    common = min(len(prev_map), len(cur_map))
    diffs = abs(len(prev_map) - len(cur_map))
    for i in range(common):
        if prev_map[i] != cur_map[i]:
            diffs += 1
    return diffs


def compute_project_diff_summary(
    prev_proj: dict[str, Any] | None,
    cur_proj: dict[str, Any],
) -> tuple[str, str]:
    """Compare two project snapshots and return `(auto_tag, vietnamese_diff_summary)`."""
    if prev_proj is None:
        return "initial", "Phiên bản xuất đầu tiên (v01)"

    p_spec = _extract_spec_dict(prev_proj)
    c_spec = _extract_spec_dict(cur_proj)

    changes: list[str] = []
    tags: list[str] = []

    if p_spec["visualMode"] != c_spec["visualMode"]:
        changes.append(f"Chế độ: {p_spec['visualMode']} → {c_spec['visualMode']}")
        tags.append(c_spec["visualMode"])
    if p_spec["language"] != c_spec["language"]:
        changes.append(f"Ngôn ngữ: {p_spec['language']} → {c_spec['language']}")
        tags.append(c_spec["language"])
    if p_spec["fps"] != c_spec["fps"]:
        changes.append(f"FPS: {p_spec['fps']} → {c_spec['fps']}")
        tags.append(f"{c_spec['fps']}fps")
    if p_spec["aspect"] != c_spec["aspect"]:
        changes.append(f"Tỷ lệ: {p_spec['aspect']} → {c_spec['aspect']}")
        tags.append(c_spec["aspect"].replace(":", "x"))
    if p_spec["preset"] != c_spec["preset"]:
        changes.append(f"Preset: {p_spec['preset']} → {c_spec['preset']}")
        tags.append(c_spec["preset"])

    for key in _DIFF_FX_KEYS:
        if key == "visualMode":
            continue
        if p_spec.get(key) != c_spec.get(key):
            changes.append(f"Đổi {key}: {p_spec.get(key)} → {c_spec.get(key)}")
            if key == "lyricStageMode":
                tags.append(str(c_spec[key]).replace("jizura-", ""))
            elif key == "cameraMode":
                tags.append(str(c_spec[key]).replace("jizura-", ""))
            elif key == "entranceMode":
                tags.append(str(c_spec[key]).replace("jizura-", ""))
            elif key == "mood":
                tags.append(str(c_spec[key]))
            elif key == "subframes":
                tags.append(f"blur{c_spec[key]}x")
            elif key == "bgVideo":
                tags.append("bgvid" if c_spec[key] else "nobg")
            elif key == "videoFxPreset":
                tags.append(str(c_spec[key]))
            elif key == "layoutZone":
                tags.append(str(c_spec[key]))
            elif key == "audioPolish":
                tags.append(str(c_spec[key]))
            elif key == "subjectFocusMode":
                tags.append("focus25d" if c_spec[key] else "overlay")
            elif key == "danceFxPreset":
                tags.append(str(c_spec[key]))
            elif key == "slowMoMode":
                tags.append("slowmo" if c_spec[key] != "off" else "normal-spd")
            elif key == "danceCutMode":
                tags.append(str(c_spec[key]))
            elif key == "danceTextMode":
                tags.append(f"txt-{c_spec[key]}")
            elif key == "motionBlur":
                tags.append("mblur")
            elif key == "cameraPunch":
                tags.append("cam-punch")
            elif key == "slowMoEmphasis":
                tags.append("slowmo-focus")
            elif key == "slowMoLetterbox":
                tags.append("letterbox" if c_spec[key] else "no-letterbox")
            elif key == "waterRipple":
                tags.append("water-ripple")
            elif key == "snowfall":
                tags.append("snowfall")
            elif key == "dreamyBloom":
                tags.append("dreamy-bloom")

    line_diffs = _count_line_diffs(prev_proj.get("lines") or [], cur_proj.get("lines") or [])
    if line_diffs > 0:
        changes.append(f"Chỉnh sửa {line_diffs} dòng lyrics/code")
        tags.append(f"edit-{line_diffs}lines")

    if not changes:
        return "rerender", "Xuất lại cùng cấu hình"

    auto_tag = sanitize_tag(tags[0] if tags else "update") or "update"
    summary = " · ".join(changes[:3])
    if len(changes) > 3:
        summary += f" (+{len(changes) - 3} thay đổi khác)"
    return auto_tag, summary


def build_export_filename(
    project_id: str,
    version_num: int,
    project_data: dict[str, Any],
    tag: str = "",
    ts_str: str | None = None,
) -> str:
    spec = _extract_spec_dict(project_data)
    if spec.get("subjectFocusMode"):
        fx_slug = sanitize_tag(spec.get("danceFxPreset") or "idol-neon-focus", max_len=24)
        mode_part = f"dance-{fx_slug}-{spec['fps']}fps"
    elif spec.get("bgVideo"):
        fx_slug = sanitize_tag(spec.get("videoFxPreset") or "fx", max_len=14)
        mode_part = f"{spec['visualMode']}-bgvid-{fx_slug}-{spec['fps']}fps"
    elif spec["visualMode"] == "jizura":
        mode_part = f"{spec['visualMode']}-{spec['fps']}fps"
    else:
        mode_part = f"{spec['visualMode']}-{spec['language']}-{spec['fps']}fps"
    clean_tag = sanitize_tag(tag)
    stamp = ts_str or datetime.now().strftime("%Y%m%d-%H%M")
    parts = [project_id, _format_version_id(version_num), mode_part]
    if clean_tag:
        parts.append(clean_tag)
    parts.append(stamp)
    return "__".join(parts) + ".mp4"


def _empty_manifest(project_id: str) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "projectId": project_id,
        "activeVersion": None,
        "latestVersion": None,
        "versions": [],
    }


def _read_manifest(project_dir: Path) -> dict[str, Any] | None:
    mp = _manifest_path(project_dir)
    if not mp.is_file():
        return None
    try:
        data = json.loads(mp.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("versions"), list):
            return data
    except Exception as exc:
        logger.warning("Failed to parse %s: %s", mp, exc)
    return None


def _load_snapshot(project_dir: Path, entry: dict[str, Any] | None) -> dict[str, Any] | None:
    if not entry:
        return None
    rel = entry.get("snapshotPath")
    if not rel:
        return None
    sp = project_dir / str(rel)
    if not sp.is_file():
        return None
    try:
        return json.loads(sp.read_text(encoding="utf-8"))
    except Exception:
        return None


def _read_project_json(project_dir: Path) -> dict[str, Any]:
    pj = project_dir / "project.json"
    if not pj.is_file():
        return {"projectId": project_dir.name, "meta": {"title": project_dir.name, "language": "ts", "fps": 60}, "lines": []}
    return json.loads(pj.read_text(encoding="utf-8"))


def _build_entry(
    project_id: str,
    version_num: int,
    version_mp4: Path,
    snapshot_rel: str,
    project_data: dict[str, Any],
    tag: str,
    note: str,
    diff_summary: str,
    created_at_iso: str,
    render_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    spec = _extract_spec_dict(project_data)
    size_bytes = version_mp4.stat().st_size if version_mp4.exists() else 0
    return {
        "versionId": _format_version_id(version_num),
        "versionNumber": int(version_num),
        "filename": version_mp4.name,
        "relPath": f"{EXPORTS_DIRNAME}/{version_mp4.name}",
        "snapshotPath": snapshot_rel,
        "createdAt": created_at_iso,
        "tag": sanitize_tag(tag),
        "note": (note or "").strip(),
        "diffSummary": (diff_summary or "").strip(),
        "sizeBytes": int(size_bytes),
        "sizeMB": round(size_bytes / (1024 * 1024), 2),
        "durationMs": int((project_data.get("meta") or {}).get("durationMs") or 0),
        "visualMode": spec["visualMode"],
        "language": spec["language"],
        "fps": spec["fps"],
        "preset": spec["preset"],
        "aspect": spec["aspect"],
        "cameraMode": spec["cameraMode"],
        "entranceMode": spec["entranceMode"],
        "lyricStageMode": spec["lyricStageMode"],
        "mood": spec["mood"],
        "renderEngine": str((render_stats or {}).get("engine") or ""),
        "renderWallMs": int(round(float((render_stats or {}).get("totalWallMs") or 0))) if render_stats else None,
        "projectId": project_id,
    }


def _recompute_manifest_pointers(manifest: dict[str, Any], preferred_active: str | None = None) -> dict[str, Any]:
    versions = sorted(manifest.get("versions") or [], key=lambda v: int(v.get("versionNumber", 0)))
    manifest["versions"] = versions
    if not versions:
        manifest["latestVersion"] = None
        manifest["activeVersion"] = None
        return manifest
    manifest["latestVersion"] = versions[-1]["versionId"]
    ids = {v["versionId"] for v in versions}
    if preferred_active and preferred_active in ids:
        manifest["activeVersion"] = preferred_active
    elif manifest.get("activeVersion") not in ids:
        manifest["activeVersion"] = versions[-1]["versionId"]
    return manifest


def ensure_legacy_v01_registered(project_dir: Path) -> dict[str, Any]:
    """If `output.mp4` exists without an exports manifest, register it as `v01` via hardlink."""
    project_dir = Path(project_dir)
    project_id = project_dir.name
    existing = _read_manifest(project_dir)
    if existing is not None:
        return existing

    out_mp4 = project_dir / ACTIVE_OUTPUT_FILENAME
    if not out_mp4.is_file():
        return _empty_manifest(project_id)

    proj_data = _read_project_json(project_dir)
    project_id = str(proj_data.get("projectId") or project_id)
    mtime_dt = datetime.fromtimestamp(out_mp4.stat().st_mtime).astimezone()
    ts_str = mtime_dt.strftime("%Y%m%d-%H%M")
    fname = build_export_filename(project_id, 1, proj_data, tag="", ts_str=ts_str)
    ver_mp4 = _exports_dir(project_dir) / fname
    _hardlink_or_copy(out_mp4, ver_mp4)

    snap_rel = f"{EXPORTS_DIRNAME}/{SNAPSHOTS_DIRNAME}/v01_project.json"
    _write_json_atomic(project_dir / snap_rel, _sanitize_snapshot_project(proj_data))

    entry = _build_entry(
        project_id=project_id,
        version_num=1,
        version_mp4=ver_mp4,
        snapshot_rel=snap_rel,
        project_data=proj_data,
        tag="",
        note="Phiên bản gốc đã xuất trước khi bật quản lý phiên bản",
        diff_summary="Phiên bản xuất đầu tiên (v01)",
        created_at_iso=mtime_dt.isoformat(timespec="seconds"),
    )
    manifest = {
        "schemaVersion": 1,
        "projectId": project_id,
        "activeVersion": "v01",
        "latestVersion": "v01",
        "versions": [entry],
    }
    _write_json_atomic(_manifest_path(project_dir), manifest)
    return manifest


def allocate_next_export_path(
    project_dir: Path,
    project_data: dict[str, Any],
    tag: str | None = None,
    now: datetime | None = None,
) -> tuple[str, int, Path, str, str]:
    """Allocate `(version_id, version_num, version_mp4_path, resolved_tag, auto_note)` for the next render."""
    project_dir = Path(project_dir)
    manifest = ensure_legacy_v01_registered(project_dir)
    versions = manifest.get("versions") or []
    next_num = max((int(v.get("versionNumber", 0)) for v in versions), default=0) + 1
    prev_entry = versions[-1] if versions else None
    prev_proj = _load_snapshot(project_dir, prev_entry)

    auto_tag, auto_note = compute_project_diff_summary(prev_proj, project_data)
    user_tag = sanitize_tag(tag)
    if user_tag:
        resolved_tag = user_tag
    elif next_num == 1 and auto_tag == "initial":
        resolved_tag = ""
    else:
        resolved_tag = auto_tag

    dt = now or datetime.now().astimezone()
    pid = str(project_data.get("projectId") or manifest.get("projectId") or project_dir.name)
    fname = build_export_filename(pid, next_num, project_data, tag=resolved_tag, ts_str=dt.strftime("%Y%m%d-%H%M"))
    ver_mp4 = _exports_dir(project_dir) / fname
    ver_mp4.parent.mkdir(parents=True, exist_ok=True)
    return _format_version_id(next_num), next_num, ver_mp4, resolved_tag, auto_note


def finalize_export_version(
    project_dir: Path,
    version_mp4: Path,
    project_data: dict[str, Any],
    version_num: int | None = None,
    tag: str | None = None,
    note: str = "",
    diff_summary: str = "",
    render_stats: dict[str, Any] | None = None,
    make_active: bool = True,
) -> dict[str, Any]:
    """Record a completed render file in `exports/manifest.json` + snapshot and update `output.mp4`."""
    project_dir = Path(project_dir)
    version_mp4 = Path(version_mp4)
    if not version_mp4.is_file():
        raise FileNotFoundError(f"Exported video not found: {version_mp4}")

    manifest = ensure_legacy_v01_registered(project_dir)
    versions = list(manifest.get("versions") or [])
    if version_num is None:
        version_num = max((int(v.get("versionNumber", 0)) for v in versions), default=0) + 1
    vid = _format_version_id(version_num)

    prev_entry = versions[-1] if versions else None
    if not diff_summary:
        prev_proj = _load_snapshot(project_dir, prev_entry)
        auto_tag, auto_note = compute_project_diff_summary(prev_proj, project_data)
        diff_summary = auto_note
        if not tag and not (version_num == 1 and auto_tag == "initial"):
            tag = auto_tag

    snap_rel = f"{EXPORTS_DIRNAME}/{SNAPSHOTS_DIRNAME}/{vid}_project.json"
    _write_json_atomic(project_dir / snap_rel, _sanitize_snapshot_project(project_data))

    pid = str(project_data.get("projectId") or manifest.get("projectId") or project_dir.name)
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    entry = _build_entry(
        project_id=pid,
        version_num=version_num,
        version_mp4=version_mp4,
        snapshot_rel=snap_rel,
        project_data=project_data,
        tag=tag or "",
        note=note,
        diff_summary=diff_summary,
        created_at_iso=now_iso,
        render_stats=render_stats,
    )

    versions = [v for v in versions if v.get("versionId") != vid]
    versions.append(entry)
    manifest["projectId"] = pid
    manifest["versions"] = versions
    _recompute_manifest_pointers(manifest, preferred_active=vid if make_active else manifest.get("activeVersion"))

    if make_active:
        _hardlink_or_copy(version_mp4, project_dir / ACTIVE_OUTPUT_FILENAME)

    _write_json_atomic(_manifest_path(project_dir), manifest)
    return entry


def register_external_render(
    project_dir: Path,
    source_mp4: Path,
    project_data: dict[str, Any] | None = None,
    tag: str | None = None,
    note: str = "",
    render_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Register an externally produced MP4 (e.g., 2-half FFmpeg concat) as the next version."""
    project_dir = Path(project_dir)
    source_mp4 = Path(source_mp4)
    if not source_mp4.is_file():
        raise FileNotFoundError(f"Source MP4 not found: {source_mp4}")
    proj = project_data if project_data is not None else _read_project_json(project_dir)
    _vid, vnum, ver_mp4, resolved_tag, auto_note = allocate_next_export_path(project_dir, proj, tag=tag)
    _hardlink_or_copy(source_mp4, ver_mp4)
    return finalize_export_version(
        project_dir=project_dir,
        version_mp4=ver_mp4,
        project_data=proj,
        version_num=vnum,
        tag=resolved_tag,
        note=note,
        diff_summary=auto_note,
        render_stats=render_stats,
        make_active=True,
    )


def list_project_versions(project_dir: Path) -> dict[str, Any]:
    """Return manifest summary enriched with `existsOnDisk` and `isActive` flags (newest first)."""
    project_dir = Path(project_dir)
    manifest = _read_manifest(project_dir)
    if manifest is None:
        manifest = ensure_legacy_v01_registered(project_dir)
    manifest = _recompute_manifest_pointers(manifest)
    active_vid = manifest.get("activeVersion")
    enriched: list[dict[str, Any]] = []
    for raw in sorted(manifest.get("versions") or [], key=lambda v: int(v.get("versionNumber", 0)), reverse=True):
        item = dict(raw)
        rel = str(item.get("relPath") or "")
        mp4_path = project_dir / rel if rel else project_dir / ACTIVE_OUTPUT_FILENAME
        item["existsOnDisk"] = mp4_path.is_file()
        item["isActive"] = item.get("versionId") == active_vid
        enriched.append(item)

    active_entry = next((v for v in enriched if v["isActive"]), None)
    return {
        "projectId": manifest.get("projectId") or project_dir.name,
        "activeVersion": active_vid,
        "latestVersion": manifest.get("latestVersion"),
        "versionCount": len(enriched),
        "activeExportFilename": active_entry.get("filename") if active_entry else None,
        "versions": enriched,
    }


def resolve_version_entry(project_dir: Path, version_id: str) -> tuple[dict[str, Any], Path]:
    info = list_project_versions(project_dir)
    vnum = _parse_version_num(version_id)
    target_vid = _format_version_id(vnum) if vnum is not None else str(version_id).strip().lower()
    for item in info["versions"]:
        if str(item.get("versionId", "")).lower() == target_vid:
            mp4_path = (Path(project_dir) / str(item.get("relPath", ""))).resolve()
            if Path(project_dir).resolve() not in mp4_path.parents:
                raise ValueError("Invalid version media path")
            return item, mp4_path
    raise KeyError(f"Version not found: {version_id}")


def activate_project_version(
    project_dir: Path,
    version_id: str,
    restore_project_json: bool = False,
) -> dict[str, Any]:
    """Point `output.mp4` to a historical version and optionally restore its `project.json` snapshot."""
    project_dir = Path(project_dir)
    manifest = ensure_legacy_v01_registered(project_dir)
    entry, mp4_path = resolve_version_entry(project_dir, version_id)
    if not mp4_path.is_file():
        raise FileNotFoundError(f"Version video file missing on disk: {mp4_path.name}")

    _hardlink_or_copy(mp4_path, project_dir / ACTIVE_OUTPUT_FILENAME)
    _recompute_manifest_pointers(manifest, preferred_active=entry["versionId"])
    _write_json_atomic(_manifest_path(project_dir), manifest)

    restored = False
    if restore_project_json:
        snap = _load_snapshot(project_dir, entry)
        if snap is not None:
            _write_json_atomic(project_dir / "project.json", snap)
            restored = True

    return {
        "ok": True,
        "projectId": manifest["projectId"],
        "activeVersion": entry["versionId"],
        "filename": entry["filename"],
        "restoredConfig": restored,
        **list_project_versions(project_dir),
    }


def delete_project_version(project_dir: Path, version_id: str) -> dict[str, Any]:
    """Delete a historical export version while safeguarding the final remaining version."""
    project_dir = Path(project_dir)
    manifest = ensure_legacy_v01_registered(project_dir)
    versions = list(manifest.get("versions") or [])
    if len(versions) <= 1:
        raise ValueError("Không thể xóa phiên bản duy nhất còn lại của dự án.")

    entry, mp4_path = resolve_version_entry(project_dir, version_id)
    target_vid = entry["versionId"]
    was_active = manifest.get("activeVersion") == target_vid

    remaining = [v for v in versions if v.get("versionId") != target_vid]
    manifest["versions"] = remaining
    _recompute_manifest_pointers(manifest, preferred_active=None if was_active else manifest.get("activeVersion"))

    if mp4_path.is_file():
        mp4_path.unlink(missing_ok=True)
    snap_rel = entry.get("snapshotPath")
    if snap_rel:
        sp = (project_dir / str(snap_rel)).resolve()
        if project_dir.resolve() in sp.parents and sp.is_file():
            sp.unlink(missing_ok=True)

    if was_active and manifest.get("activeVersion"):
        new_active_entry, new_active_mp4 = resolve_version_entry_from_manifest(project_dir, manifest, manifest["activeVersion"])
        if new_active_mp4.is_file():
            _hardlink_or_copy(new_active_mp4, project_dir / ACTIVE_OUTPUT_FILENAME)
        logger.info("Deleted active %s; promoted %s (%s)", target_vid, new_active_entry["versionId"], new_active_entry["filename"])

    _write_json_atomic(_manifest_path(project_dir), manifest)
    return {
        "ok": True,
        "deletedVersion": target_vid,
        **list_project_versions(project_dir),
    }


def resolve_version_entry_from_manifest(
    project_dir: Path,
    manifest: dict[str, Any],
    version_id: str,
) -> tuple[dict[str, Any], Path]:
    for item in manifest.get("versions") or []:
        if item.get("versionId") == version_id:
            return item, (project_dir / str(item.get("relPath") or "")).resolve()
    raise KeyError(version_id)


def backfill_all_projects(projects_root: Path) -> list[dict[str, Any]]:
    """Register `v01` manifests and hardlinks for all existing projects containing `output.mp4`."""
    results: list[dict[str, Any]] = []
    projects_root = Path(projects_root)
    if not projects_root.is_dir():
        return results
    for pdir in sorted(p for p in projects_root.iterdir() if p.is_dir()):
        if not (pdir / "output.mp4").is_file() or not (pdir / "project.json").is_file():
            continue
        had_manifest = _manifest_path(pdir).is_file()
        manifest = ensure_legacy_v01_registered(pdir)
        active = manifest.get("activeVersion")
        vers = manifest.get("versions") or []
        results.append(
            {
                "projectId": pdir.name,
                "status": "existing" if had_manifest else "registered_v01",
                "activeVersion": active,
                "versionCount": len(vers),
                "filename": vers[-1]["filename"] if vers else None,
            }
        )
    return results
