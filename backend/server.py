from __future__ import annotations

import json
import logging
import random
import shutil
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Any

import os
import struct
import tempfile
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import os
from .packager import FULL_FILENAME, SOURCE_FILENAME, build_release_packages
from .pipeline.foley_sfx import render_project_foley
from .pipeline.models import BeatAnalysis, LyricSegment, MediaInfo, VerifiedLyricsResult, WordTiming
from .pipeline.orchestrator import slugify_project_id
from .runtime_env import (
    collect_doctor_report,
    ensure_runtime_env,
    find_node,
    resolve_seek2mp4_state_candidates,
)
from .transpiler.code_transpiler import build_project_json, tokenize_code_line
from .transpiler.fx_director import MOOD_PRESETS, build_fx_plan
from .transpiler.jizura_bridge import jizura_to_project_json, project_json_to_jizura
from .versioning import (
    activate_project_version,
    allocate_next_export_path,
    delete_project_version,
    finalize_export_version,
    list_project_versions,
    resolve_clean_project_id,
    resolve_version_entry,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("lcs.server")

ROOT_DIR = Path(__file__).resolve().parents[1]
ensure_runtime_env(ROOT_DIR)
PROJECTS_DIR = ROOT_DIR / "projects"
CACHE_DIR = ROOT_DIR / ".cache"
RELEASES_DIR = ROOT_DIR / "releases"
FRONTEND_DIR = ROOT_DIR / "frontend"
DIST_DIR = FRONTEND_DIR / "dist"
RENDER_SCRIPT = FRONTEND_DIR / "scripts" / "render.mjs"

PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DIR.mkdir(parents=True, exist_ok=True)
RELEASES_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Lyrics Code Studio × JIZURA Unified API", version="4.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

JOBS: dict[str, dict[str, Any]] = {}
JOB_CANCEL_EVENTS: dict[str, threading.Event] = {}
JOB_PROCS: dict[str, subprocess.Popen[str]] = {}
JOBS_LOCK = threading.Lock()
SELECTION_FILE = PROJECTS_DIR / "active_director_selection.json"


def _set_job(job_id: str, **kwargs: Any) -> None:
    with JOBS_LOCK:
        JOBS.setdefault(job_id, {}).update(kwargs)


def _get_job(job_id: str) -> dict[str, Any] | None:
    with JOBS_LOCK:
        j = JOBS.get(job_id)
        return dict(j) if j else None


def _is_job_cancelled(job_id: str) -> bool:
    with JOBS_LOCK:
        ev = JOB_CANCEL_EVENTS.get(job_id)
    return bool(ev and ev.is_set())


def _safe_project_dir(project_id: str) -> Path:
    if not project_id or "/" in project_id or "\\" in project_id or ".." in project_id:
        raise HTTPException(status_code=400, detail="Invalid project_id")
    p = (PROJECTS_DIR / project_id).resolve()
    if PROJECTS_DIR.resolve() not in p.parents or not p.exists():
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _get_renderer_status() -> dict[str, Any]:
    pkg_json = FRONTEND_DIR / "node_modules" / "seek2mp4" / "package.json"
    installed = pkg_json.exists()
    version = None
    if installed:
        try:
            version = json.loads(pkg_json.read_text(encoding="utf-8")).get("version")
        except Exception:
            version = None

    candidates = resolve_seek2mp4_state_candidates(FRONTEND_DIR)
    setup_data: dict[str, Any] | None = None
    state_path: str | None = None
    for cand in candidates:
        if cand.exists():
            try:
                parsed = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(parsed, dict) and parsed.get("packageVersion") == version:
                    setup_data = parsed
                    state_path = str(cand)
                    break
            except Exception:
                continue

    ready = bool(installed and setup_data)
    return {
        "defaultRenderer": "seek2mp4" if ready else "remotion",
        "seek2mp4": {
            "installed": installed,
            "ready": ready,
            "version": version,
            "statePath": state_path,
            "setup": setup_data,
        },
        "remotion": {
            "installed": (FRONTEND_DIR / "node_modules" / "@remotion" / "renderer" / "package.json").exists(),
            "ready": True,
        },
    }


@app.get("/api/health")
def health() -> dict[str, Any]:
    rs = _get_renderer_status()
    return {
        "status": "ok",
        "version": "4.0.0",
        "defaultRenderer": rs["defaultRenderer"],
        "seek2mp4Ready": rs["seek2mp4"]["ready"],
        "jizuraIntegrated": (DIST_DIR / "index.html").exists(),
        "projects_count": len([p for p in PROJECTS_DIR.iterdir() if p.is_dir() and (p / "project.json").exists()]),
    }


@app.get("/api/renderer/status")
def renderer_status() -> dict[str, Any]:
    return _get_renderer_status()


@app.get("/api/system/doctor")
def system_doctor() -> dict[str, Any]:
    return collect_doctor_report(ROOT_DIR)


@app.get("/api/director/selection")
def get_director_selection() -> dict[str, Any]:
    if SELECTION_FILE.exists():
        try:
            return json.loads(SELECTION_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


@app.post("/api/director/selection")
def save_director_selection(payload: dict[str, Any]) -> dict[str, Any]:
    SELECTION_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "selection": payload}


@app.get("/api/jobs/{job_id}")
def get_job_status(job_id: str) -> dict[str, Any]:
    job = _get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict[str, Any]:
    job = _get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    with JOBS_LOCK:
        ev = JOB_CANCEL_EVENTS.setdefault(job_id, threading.Event())
        ev.set()
        proc = JOB_PROCS.get(job_id)
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    if job.get("status") == "running":
        _set_job(job_id, status="cancelled", stage="cancelled", message="Đã hủy tác vụ theo yêu cầu người dùng.")
    return {"ok": True, "job_id": job_id}


@app.get("/api/projects")
def list_projects() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for p in sorted(PROJECTS_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        pj = p / "project.json"
        if not pj.exists():
            continue
        try:
            data = json.loads(pj.read_text(encoding="utf-8"))
            meta = data.get("meta", {})
            vinfo = list_project_versions(p) if (p / "output.mp4").exists() or (p / "exports" / "manifest.json").exists() else {
                "versionCount": 0,
                "activeVersion": None,
                "latestVersion": None,
                "activeExportFilename": None,
            }
            items.append(
                {
                    "projectId": data.get("projectId", p.name),
                    "title": meta.get("title", p.name),
                    "artist": meta.get("artist", ""),
                    "language": meta.get("language", "ts"),
                    "preset": meta.get("preset", "macro-3d-vscode"),
                    "durationMs": meta.get("durationMs", 0),
                    "bpm": meta.get("bpm", 0),
                    "confidence": meta.get("verificationConfidence", 0),
                    "lineCount": len(data.get("lines", [])),
                    "hasVideo": (p / "output.mp4").exists(),
                    "versionCount": vinfo["versionCount"],
                    "activeVersion": vinfo["activeVersion"],
                    "latestVersion": vinfo["latestVersion"],
                    "activeExportFilename": vinfo["activeExportFilename"],
                    "hasSourceVideo": _resolve_source_video(p) is not None,
                }
            )
        except Exception:
            continue
    return items


def _resolve_source_video(pdir: Path) -> Path | None:
    vid = pdir / "source_video.mp4"
    if vid.is_file() and vid.stat().st_size > 1024:
        return vid
    src_vid = pdir / "source" / "raw.mp4"
    if src_vid.is_file() and src_vid.stat().st_size > 1024:
        return src_vid
    return None


def _has_source_audio(pdir: Path) -> bool:
    if (pdir / "master_audio.wav").exists():
        return True
    src_dir = pdir / "source"
    if not src_dir.is_dir():
        return False
    return any(
        p.is_file() and p.name.startswith("raw.") and p.suffix.lower() in {".mp3", ".m4a", ".wav", ".mp4", ".webm", ".opus", ".ogg"}
        for p in src_dir.iterdir()
    )


def _ensure_master_audio(pdir: Path) -> Path:
    wav = pdir / "master_audio.wav"
    if wav.exists():
        return wav
    src_dir = pdir / "source"
    if not src_dir.is_dir():
        return wav
    candidates = sorted(
        (
            p
            for p in src_dir.iterdir()
            if p.is_file() and p.name.startswith("raw.") and p.suffix.lower() in {".mp3", ".m4a", ".wav", ".mp4", ".webm", ".opus", ".ogg"}
        ),
        key=lambda p: p.stat().st_size,
        reverse=True,
    )
    if not candidates:
        return wav
    from .runtime_env import find_ffmpeg

    ffmpeg_bin = find_ffmpeg(ROOT_DIR) or "ffmpeg"
    tmp_wav = pdir / ".master_audio.tmp.wav"
    res = subprocess.run(
        [
            ffmpeg_bin, "-y", "-i", str(candidates[0]),
            "-vn", "-acodec", "pcm_s16le", "-ar", "48000", "-ac", "2",
            str(tmp_wav),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode == 0 and tmp_wav.exists():
        tmp_wav.replace(wav)
    elif tmp_wav.exists():
        tmp_wav.unlink(missing_ok=True)
    return wav


def _ensure_jizura_project(pdir: Path, project: dict[str, Any], refresh_lyrics: bool = False) -> dict[str, Any]:
    jp_path = pdir / "jizura_project.json"
    existing: dict[str, Any] | None = None
    if jp_path.exists():
        try:
            existing = json.loads(jp_path.read_text(encoding="utf-8"))
        except Exception:
            existing = None
    jz = project_json_to_jizura(project, existing_jizura=existing, refresh_lyrics=refresh_lyrics)
    if existing is None or refresh_lyrics or existing != jz:
        jp_path.write_text(json.dumps(jz, ensure_ascii=False, indent=2), encoding="utf-8")
    return jz


_PREVIEW_AUDIO_MIMES: dict[str, str] = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
}


def _resolve_preview_audio(pdir: Path) -> tuple[Path, str]:
    """Return lightweight compressed preview audio (~3-6 MB) for instant UI switching while preserving 48kHz WAV for renders."""
    is_trimmed = False
    mp = pdir / "meta.json"
    if mp.exists():
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
            t_start = float(m.get("trim_start_sec", 0.0) or 0.0)
            t_dur = m.get("trim_duration_sec")
            is_trimmed = t_start > 0.01 or (t_dur is not None and float(t_dur) > 0.01)
        except Exception:
            is_trimmed = False

    if not is_trimmed:
        src_dir = pdir / "source"
        if src_dir.is_dir():
            for ext in (".mp3", ".m4a", ".ogg", ".opus", ".aac"):
                cand = src_dir / f"raw{ext}"
                if cand.is_file() and cand.stat().st_size > 1024:
                    return cand, _PREVIEW_AUDIO_MIMES[ext]

    cached_mp3 = pdir / "preview_audio.mp3"
    wav = _ensure_master_audio(pdir)
    if cached_mp3.is_file() and cached_mp3.stat().st_size > 1024:
        if not wav.exists() or cached_mp3.stat().st_mtime >= wav.stat().st_mtime:
            return cached_mp3, "audio/mpeg"

    if wav.exists() and wav.stat().st_size > 12 * 1024 * 1024:
        from .runtime_env import find_ffmpeg

        ffmpeg_bin = find_ffmpeg(ROOT_DIR) or "ffmpeg"
        tmp_mp3 = pdir / ".preview_audio.tmp.mp3"
        res = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                str(wav),
                "-vn",
                "-acodec",
                "libmp3lame",
                "-b:a",
                "160k",
                "-ar",
                "44100",
                "-ac",
                "2",
                str(tmp_mp3),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if res.returncode == 0 and tmp_mp3.is_file() and tmp_mp3.stat().st_size > 1024:
            tmp_mp3.replace(cached_mp3)
            return cached_mp3, "audio/mpeg"

    return wav, "audio/wav"


def _enrich_versions_payload(project_id: str, pdir: Path) -> dict[str, Any]:
    vinfo = list_project_versions(pdir)
    enriched = []
    for item in vinfo["versions"]:
        row = dict(item)
        row["videoUrl"] = f"/api/projects/{project_id}/versions/{item['versionId']}/video"
        enriched.append(row)
    vinfo["versions"] = enriched
    return vinfo


@app.get("/api/projects/{project_id}")
def get_project(project_id: str) -> dict[str, Any]:
    pdir = _safe_project_dir(project_id)
    pj = pdir / "project.json"
    if not pj.exists():
        raise HTTPException(status_code=404, detail="project.json missing")
    project = json.loads(pj.read_text(encoding="utf-8"))
    jizura_project = _ensure_jizura_project(pdir, project)
    report = {}
    rp = pdir / "verification_report.json"
    if rp.exists():
        report = json.loads(rp.read_text(encoding="utf-8"))
    has_audio = _has_source_audio(pdir)
    src_vid = _resolve_source_video(pdir)
    backdrop_rel = str((project.get("meta") or {}).get("backdropFile") or "").strip()
    backdrop_path = None
    for cand in ([pdir / backdrop_rel] if backdrop_rel else []) + [pdir / "backdrop_art.jpg", pdir / "backdrop_art.png"]:
        if cand.is_file():
            backdrop_path = cand
            break
    vinfo = _enrich_versions_payload(project_id, pdir)
    return {
        "project": project,
        "jizuraProject": jizura_project,
        "report": report,
        "audioUrl": f"/api/projects/{project_id}/audio" if has_audio else None,
        "previewAudioUrl": f"/api/projects/{project_id}/preview-audio" if has_audio else None,
        "videoUrl": f"/api/projects/{project_id}/video" if (pdir / "output.mp4").exists() else None,
        "hasSourceVideo": src_vid is not None,
        "sourceVideoUrl": f"/api/projects/{project_id}/source-video" if src_vid is not None else None,
        "backdropUrl": f"/api/projects/{project_id}/backdrop" if backdrop_path is not None else None,
        "activeVersion": vinfo["activeVersion"],
        "latestVersion": vinfo["latestVersion"],
        "activeExportFilename": vinfo["activeExportFilename"],
        "versions": vinfo["versions"],
    }


_FAVICON_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
    "<defs><linearGradient id='g' x1='0' y1='0' x2='1' y2='1'>"
    "<stop offset='0' stop-color='#c099ff'/>"
    "<stop offset='0.6' stop-color='#ff7ec9'/>"
    "<stop offset='1' stop-color='#7dcfff'/>"
    "</linearGradient></defs>"
    "<rect width='32' height='32' rx='8' fill='url(#g)'/>"
    "<text x='16' y='21' font-family='monospace' font-size='16' font-weight='800' "
    "text-anchor='middle' fill='#05070e'>{}</text></svg>"
)


@app.api_route("/favicon.ico", methods=["GET", "HEAD"])
def get_favicon() -> Response:
    return Response(content=_FAVICON_SVG, media_type="image/svg+xml")


@app.api_route("/api/projects/{project_id}/audio", methods=["GET", "HEAD"])
def get_project_audio(project_id: str) -> FileResponse:
    pdir = _safe_project_dir(project_id)
    wav = _ensure_master_audio(pdir)
    if not wav.exists():
        raise HTTPException(status_code=404, detail="Audio not found")
    return FileResponse(str(wav), media_type="audio/wav")


@app.api_route("/api/projects/{project_id}/preview-audio", methods=["GET", "HEAD"])
def get_project_preview_audio(project_id: str) -> FileResponse:
    pdir = _safe_project_dir(project_id)
    audio_path, mime = _resolve_preview_audio(pdir)
    if not audio_path.exists():
        raise HTTPException(status_code=404, detail="Audio not found")
    return FileResponse(str(audio_path), media_type=mime)


@app.api_route("/api/projects/{project_id}/source-video", methods=["GET", "HEAD"])
def get_project_source_video(project_id: str) -> FileResponse:
    pdir = _safe_project_dir(project_id)
    vid = _resolve_source_video(pdir)
    if vid is None or not vid.exists():
        raise HTTPException(status_code=404, detail="Source video not found")
    return FileResponse(str(vid), media_type="video/mp4")


@app.api_route("/api/projects/{project_id}/backdrop", methods=["GET", "HEAD"])
def get_project_backdrop(project_id: str) -> FileResponse:
    pdir = _safe_project_dir(project_id)
    pj = pdir / "project.json"
    cands: list[Path] = []
    if pj.is_file():
        try:
            meta = json.loads(pj.read_text(encoding="utf-8")).get("meta") or {}
            rel = str(meta.get("backdropFile") or "").strip()
            if rel:
                cands.append((pdir / rel).resolve())
        except Exception:
            pass
    cands += [(pdir / "backdrop_art.jpg").resolve(), (pdir / "backdrop_art.png").resolve()]
    for cand in cands:
        if cand.parent == pdir.resolve() and cand.is_file():
            mime = "image/png" if cand.suffix.lower() == ".png" else "image/jpeg"
            return FileResponse(str(cand), media_type=mime)
    raise HTTPException(status_code=404, detail="Backdrop image not found")


@app.api_route("/api/projects/{project_id}/video", methods=["GET", "HEAD"])
def get_project_video(project_id: str) -> FileResponse:
    pdir = _safe_project_dir(project_id)
    mp4 = pdir / "output.mp4"
    if not mp4.exists():
        raise HTTPException(status_code=404, detail="Rendered video not found")
    vinfo = list_project_versions(pdir)
    dl_name = vinfo.get("activeExportFilename") or f"{project_id}.mp4"
    return FileResponse(str(mp4), media_type="video/mp4", filename=dl_name)


@app.get("/api/projects/{project_id}/versions")
def get_project_versions_endpoint(project_id: str) -> dict[str, Any]:
    pdir = _safe_project_dir(project_id)
    return _enrich_versions_payload(project_id, pdir)


@app.api_route("/api/projects/{project_id}/versions/{version_id}/video", methods=["GET", "HEAD"])
def get_project_version_video(project_id: str, version_id: str) -> FileResponse:
    pdir = _safe_project_dir(project_id)
    try:
        entry, mp4_path = resolve_version_entry(pdir, version_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Version not found: {version_id}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not mp4_path.is_file():
        raise HTTPException(status_code=404, detail=f"Video file missing for version {version_id}")
    return FileResponse(str(mp4_path), media_type="video/mp4", filename=str(entry["filename"]))


class ActivateVersionBody(BaseModel):
    restoreConfig: bool = False


@app.post("/api/projects/{project_id}/versions/{version_id}/activate")
def activate_project_version_endpoint(project_id: str, version_id: str, body: ActivateVersionBody | None = None) -> dict[str, Any]:
    pdir = _safe_project_dir(project_id)
    restore = bool(body.restoreConfig) if body else False
    try:
        res = activate_project_version(pdir, version_id, restore_project_json=restore)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Version not found: {version_id}")
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    enriched = _enrich_versions_payload(project_id, pdir)
    res["versions"] = enriched["versions"]
    res["activeExportFilename"] = enriched["activeExportFilename"]
    return res


@app.delete("/api/projects/{project_id}/versions/{version_id}")
def delete_project_version_endpoint(project_id: str, version_id: str) -> dict[str, Any]:
    pdir = _safe_project_dir(project_id)
    try:
        res = delete_project_version(pdir, version_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Version not found: {version_id}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    enriched = _enrich_versions_payload(project_id, pdir)
    res["versions"] = enriched["versions"]
    res["activeExportFilename"] = enriched["activeExportFilename"]
    return res


def _package_entry(kind: str) -> tuple[str, Path]:
    if kind == "source":
        return SOURCE_FILENAME, RELEASES_DIR / SOURCE_FILENAME
    if kind in ("full", "laptop"):
        return FULL_FILENAME, RELEASES_DIR / FULL_FILENAME
    raise HTTPException(status_code=404, detail="Unknown package kind (use 'source', 'full', or 'laptop')")


@app.get("/api/packages")
def list_packages() -> dict[str, Any]:
    manifest_path = RELEASES_DIR / "manifest.json"
    if manifest_path.exists():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            if all((RELEASES_DIR / fn).exists() for fn in (SOURCE_FILENAME, FULL_FILENAME)):
                return data
        except Exception:
            pass
    # Build dynamically if missing
    return build_release_packages(root=ROOT_DIR, out_dir=RELEASES_DIR)


@app.api_route("/api/download/{bundle_kind}", methods=["GET", "HEAD"])
def download_package(bundle_kind: str) -> FileResponse:
    filename, zpath = _package_entry(bundle_kind)
    if not zpath.exists():
        raise HTTPException(status_code=404, detail=f"Package not built yet: {filename}. Run `./lcs package`.")
    return FileResponse(str(zpath), media_type="application/zip", filename=filename)


@app.put("/api/projects/{project_id}")
def update_project(project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    pdir = _safe_project_dir(project_id)
    pj = pdir / "project.json"
    lang = payload.get("meta", {}).get("language", "ts")
    # Re-tokenize edited lines so syntax highlighting stays exact
    for ln in payload.get("lines", []):
        raw = str(ln.get("rawCode", ""))
        kind = str(ln.get("kind", "statement"))
        ln["tokens"] = tokenize_code_line(raw, lang=lang, kind=kind)
        if ln.get("charTimestampsMs") and len(ln["charTimestampsMs"]) != len(raw):
            old_ts = ln["charTimestampsMs"]
            s0 = int(old_ts[0])
            s1 = int(old_ts[-1]) if len(old_ts) > 1 else s0 + max(150, len(raw) * 35)
            ln["charTimestampsMs"] = [
                int(round(s0 + (i / max(1, len(raw))) * max(60, s1 - s0))) for i in range(len(raw))
            ]
    pj.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "project": payload}


class RetranspileBody(BaseModel):
    lang: str = "ts"
    preset: str = "macro-3d-vscode"
    aspect: str = "9:16"


@app.post("/api/projects/{project_id}/retranspile")
def retranspile_project(project_id: str, body: RetranspileBody) -> dict[str, Any]:
    pdir = _safe_project_dir(project_id)
    pj = pdir / "project.json"
    rp = pdir / "verification_report.json"
    mp = pdir / "meta.json"
    if not (pj.exists() and rp.exists() and mp.exists()):
        raise HTTPException(status_code=400, detail="Missing pipeline metadata required for retranspile")

    cur = json.loads(pj.read_text(encoding="utf-8"))
    meta_dict = json.loads(mp.read_text(encoding="utf-8"))
    report_dict = json.loads(rp.read_text(encoding="utf-8"))

    meta_dict["master_audio_path"] = str(pdir / "master_audio.wav")
    meta_dict["analysis_16k_path"] = str(pdir / "analysis_16k.wav")
    allowed_fields = set(MediaInfo.__dataclass_fields__.keys())
    clean_meta = {k: v for k, v in meta_dict.items() if k in allowed_fields}
    media_info = MediaInfo(**clean_meta)
    segments: list[LyricSegment] = []
    for s in report_dict.get("lines", []):
        words = [WordTiming(**w) for w in s.get("words", [])]
        segments.append(
            LyricSegment(
                index=s["index"],
                start_ms=s["start_ms"],
                end_ms=s["end_ms"],
                text=s["text"],
                raw_asr_text=s.get("raw_asr_text", s["text"]),
                words=words,
                source=s.get("source", "asr"),
                match_score=s.get("match_score", 0.0),
                matched_track=s.get("matched_track", ""),
                is_english=s.get("is_english", False),
            )
        )
    verified = VerifiedLyricsResult(
        language=report_dict.get("language", "vi"),
        segments=segments,
        identified_tracks=report_dict.get("identified_tracks", []),
        queries_used=report_dict.get("queries_used", []),
        sources_queried=report_dict.get("sources_queried", []),
        overall_confidence=report_dict.get("overall_confidence", 0.0),
        verified_line_count=report_dict.get("verified_line_count", 0),
        total_line_count=report_dict.get("total_line_count", len(segments)),
        dropped_hallucinations=report_dict.get("dropped_hallucinations", 0),
    )
    b = cur.get("beats", {})
    beats = BeatAnalysis(
        bpm=float(b.get("bpm", 120.0)),
        beats_ms=b.get("beatsMs", []),
        drop_ms=b.get("dropMs", []),
        fps=int(b.get("fps", 30)),
        bass_envelope=b.get("bassEnvelope", []),
        mid_envelope=b.get("midEnvelope", []),
        high_envelope=b.get("highEnvelope", []),
    )
    updated = build_project_json(
        project_id=project_id,
        meta=media_info,
        verified=verified,
        beats=beats,
        lang=body.lang,
        preset=body.preset,
        aspect=body.aspect,
        fps=int(cur.get("meta", {}).get("fps", 30)),
        fx_config=cur.get("meta", {}).get("fxConfig"),
    )
    pj.write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "project": updated}


class TranspilePreviewBody(BaseModel):
    jizuraProject: dict[str, Any]
    existingProject: dict[str, Any] | None = None
    projectId: str | None = None
    lang: str | None = None
    preset: str | None = None


@app.post("/api/transpile-preview")
def transpile_preview(body: TranspilePreviewBody) -> dict[str, Any]:
    existing = body.existingProject
    resolved_pid = str(body.projectId or (existing or {}).get("projectId") or "preview")
    if existing is None and body.projectId:
        try:
            pdir = _safe_project_dir(body.projectId)
            pj = pdir / "project.json"
            if pj.exists():
                existing = json.loads(pj.read_text(encoding="utf-8"))
        except HTTPException:
            existing = None
    proj = jizura_to_project_json(
        body.jizuraProject,
        existing_project=existing,
        project_id=resolved_pid,
        lang=body.lang,
        preset=body.preset,
    )
    return {"ok": True, "project": proj}


class SaveJizuraBody(BaseModel):
    jizuraProject: dict[str, Any]
    lang: str | None = None
    preset: str | None = None


@app.put("/api/projects/{project_id}/jizura")
def update_project_jizura(project_id: str, body: SaveJizuraBody) -> dict[str, Any]:
    pdir = _safe_project_dir(project_id)
    pj = pdir / "project.json"
    jp = pdir / "jizura_project.json"
    existing = json.loads(pj.read_text(encoding="utf-8")) if pj.exists() else None
    updated_proj = jizura_to_project_json(
        body.jizuraProject,
        existing_project=existing,
        project_id=project_id,
        lang=body.lang,
        preset=body.preset,
    )
    pj.write_text(json.dumps(updated_proj, ensure_ascii=False, indent=2), encoding="utf-8")
    jz_final = project_json_to_jizura(updated_proj, existing_jizura=body.jizuraProject)
    jp.write_text(json.dumps(jz_final, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "project": updated_proj, "jizuraProject": jz_final}


@app.post("/api/projects/from-jizura")
async def create_project_from_jizura(
    jizura_json: str = Form(...),
    lang: str = Form(default="ts"),
    preset: str = Form(default="macro-3d-vscode"),
    file: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    try:
        jz_data = json.loads(jizura_json)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid jizura_json: {exc}")

    title_seed = str(jz_data.get("title") or (Path(file.filename).stem if file and file.filename else "jizura"))
    pid = resolve_clean_project_id(title_seed, projects_root=PROJECTS_DIR, create_new=True)

    pdir = PROJECTS_DIR / pid
    pdir.mkdir(parents=True, exist_ok=True)
    duration_ms: int | None = None

    if file is not None and file.filename:
        src_dir = pdir / "source"
        src_dir.mkdir(parents=True, exist_ok=True)
        ext = Path(file.filename).suffix.lower() or ".mp3"
        raw_path = src_dir / f"raw{ext}"
        raw_path.write_bytes(await file.read())
        from .runtime_env import find_ffmpeg

        ffmpeg_bin = find_ffmpeg(ROOT_DIR) or "ffmpeg"
        wav_path = pdir / "master_audio.wav"
        res = subprocess.run(
            [ffmpeg_bin, "-y", "-i", str(raw_path), "-vn", "-acodec", "pcm_s16le", "-ar", "48000", "-ac", "2", str(wav_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if res.returncode == 0 and wav_path.exists():
            import wave

            try:
                with wave.open(str(wav_path), "rb") as wf:
                    duration_ms = int(round((wf.getnframes() / float(wf.getframerate() or 48000)) * 1000.0))
            except Exception:
                duration_ms = None

    proj = jizura_to_project_json(
        jz_data,
        existing_project=None,
        project_id=pid,
        lang=lang,
        preset=preset,
        duration_ms=duration_ms,
    )
    jz_final = project_json_to_jizura(proj, existing_jizura=jz_data)
    (pdir / "project.json").write_text(json.dumps(proj, ensure_ascii=False, indent=2), encoding="utf-8")
    (pdir / "jizura_project.json").write_text(json.dumps(jz_final, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "projectId": pid, "project": proj, "jizuraProject": jz_final}


# AI audio/lyrics preparation is handled directly via Antigravity Agent (`python -m backend.cli analyze`).
# The Web Studio API stays lightweight, serving pure visual editing, project sync, and SEEK2MP4 NVENC rendering.


class OmakaseBody(BaseModel):
    mood: str | None = None
    seed: int | None = None
    fxConfig: dict[str, Any] | None = None


@app.post("/api/projects/{project_id}/omakase")
def omakase_endpoint(project_id: str, body: OmakaseBody) -> dict[str, Any]:
    pdir = _safe_project_dir(project_id)
    pj = pdir / "project.json"
    if not pj.exists():
        raise HTTPException(status_code=404, detail="project.json missing")
    project = json.loads(pj.read_text(encoding="utf-8"))
    cur_cfg = dict(project.get("meta", {}).get("fxConfig") or {})
    if body.mood and body.mood in MOOD_PRESETS:
        if body.mood != cur_cfg.get("mood"):
            cur_cfg["mood"] = body.mood
            for k, v in MOOD_PRESETS[body.mood].items():
                if not k.endswith("Pool"):
                    cur_cfg[k] = v
    if body.fxConfig:
        cur_cfg.update(body.fxConfig)
    cur_cfg["seed"] = int(body.seed) if body.seed is not None else random.randint(100000, 999999999)

    existing_locks: dict[int, dict[str, Any]] = {}
    locked_indices = {int(ln.get("lineIndex", i)) for i, ln in enumerate(project.get("lines", [])) if ln.get("fxLock")}
    for ch in (project.get("fxPlan") or {}).get("lineChoreo", []):
        if int(ch.get("lineIndex", -1)) in locked_indices:
            existing_locks[int(ch["lineIndex"])] = ch

    fx_plan = build_fx_plan(
        project.get("lines", []),
        project.get("beats", {}),
        int(project.get("meta", {}).get("durationMs", 10000)),
        fx_config=cur_cfg,
        existing_locks=existing_locks,
    )
    project.setdefault("meta", {})["fxConfig"] = fx_plan["config"]
    project["fxPlan"] = fx_plan
    pj.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "project": project}


class RenderBody(BaseModel):
    preset: str | None = None
    fps: int | None = None
    aspect: str | None = None
    start: float = 0.0
    duration: float | None = None
    mood: str | None = None
    seed: int | None = None
    cameraMode: str | None = None
    entranceMode: str | None = None
    lyricStageMode: str | None = None
    showLineNumbers: bool | None = None
    showInterludeBar: bool | None = None
    showReflection: bool | None = None
    mascot: bool | None = None
    lyricPill: bool | None = None
    typingSfx: bool | None = None
    filmGrain: bool | None = None
    renderer: str | None = None
    subframes: int | None = None
    workers: int | None = None
    noCompositeTransforms: bool | None = None
    visualMode: str | None = None
    bgVideo: bool | None = None
    videoFxPreset: str | None = None
    beatZoom: float | None = None
    beatFlash: float | None = None
    scrimAmount: float | None = None
    overlayGlow: float | None = None
    layoutZone: str | None = None
    audioPolish: str | None = None
    subjectFocusMode: bool | None = None
    danceFxPreset: str | None = None
    neonAura: float | None = None
    ghostTrail: float | None = None
    subjectSpotlight: float | None = None
    bgBokeh: float | None = None
    autoTrackCam: bool | None = None
    slowMoMode: str | None = None
    textBehindSubject: bool | None = None
    danceCutMode: str | None = None
    motionBlur: float | None = None
    cameraPunch: float | None = None
    danceTextMode: str | None = None
    slowMoEmphasis: float | None = None
    slowMoLetterbox: bool | None = None
    waterRipple: float | None = None
    snowfall: float | None = None
    dreamyBloom: float | None = None
    versionTag: str | None = None
    versionNote: str = ""


@app.post("/api/projects/{project_id}/render")
def render_endpoint(project_id: str, body: RenderBody) -> dict[str, Any]:
    pdir = _safe_project_dir(project_id)
    job_id = uuid.uuid4().hex[:10]
    engine_label = (body.renderer or _get_renderer_status()["defaultRenderer"]).upper()
    with JOBS_LOCK:
        JOB_CANCEL_EVENTS[job_id] = threading.Event()
    _set_job(job_id, job_id=job_id, type="render", status="running", stage="bundling", progress=5, message=f"Đang khởi động trình xuất {engine_label}...", project_id=project_id, error=None)

    def worker() -> None:
        try:
            pj = pdir / "project.json"
            proj_data = json.loads(pj.read_text(encoding="utf-8"))
            meta = proj_data.setdefault("meta", {})
            fx_cfg = dict(meta.get("fxConfig") or {})

            # Persist explicit V3/SEEK2MP4/FootageFX/DanceFX choices into project.json before rendering
            dirty = False
            if body.preset:
                meta["preset"] = body.preset
                dirty = True
            if body.fps:
                meta["fps"] = int(body.fps)
                fx_cfg["targetFps"] = int(body.fps)
                dirty = True
            if body.aspect:
                meta["aspect"] = body.aspect
                dirty = True
            for field in (
                "mood",
                "seed",
                "cameraMode",
                "entranceMode",
                "lyricStageMode",
                "showLineNumbers",
                "showInterludeBar",
                "showReflection",
                "mascot",
                "lyricPill",
                "typingSfx",
                "filmGrain",
                "renderer",
                "subframes",
                "visualMode",
                "bgVideo",
                "videoFxPreset",
                "beatZoom",
                "beatFlash",
                "scrimAmount",
                "overlayGlow",
                "layoutZone",
                "audioPolish",
                "subjectFocusMode",
                "danceFxPreset",
                "neonAura",
                "ghostTrail",
                "subjectSpotlight",
                "bgBokeh",
                "autoTrackCam",
                "slowMoMode",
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
            ):
                val = getattr(body, field)
                if val is not None:
                    fx_cfg[field] = val
                    dirty = True
            if body.danceTextMode in ("off", "karaoke-bottom"):
                fx_cfg["textBehindSubject"] = False
                dirty = True
            elif body.danceTextMode in ("minimal", "behind") and body.textBehindSubject is None:
                fx_cfg["textBehindSubject"] = True
                dirty = True
            if dirty:
                meta["fxConfig"] = fx_cfg
                if isinstance(proj_data.get("fxPlan"), dict):
                    proj_data["fxPlan"]["config"] = fx_cfg
                pj.write_text(json.dumps(proj_data, ensure_ascii=False, indent=2), encoding="utf-8")

            want_sfx = body.typingSfx if body.typingSfx is not None else bool(fx_cfg.get("typingSfx"))
            want_grain = body.filmGrain if body.filmGrain is not None else bool(fx_cfg.get("filmGrain", False))
            chosen_renderer = body.renderer or str(fx_cfg.get("renderer") or "auto")
            chosen_visual_mode = body.visualMode or str(fx_cfg.get("visualMode") or "code3d")
            if chosen_visual_mode not in ("jizura", "code3d", "hybrid"):
                chosen_visual_mode = "code3d"
            chosen_workers = int(body.workers or 4)
            chosen_subframes = int(body.subframes or fx_cfg.get("subframes") or 1)

            if chosen_visual_mode in ("jizura", "hybrid"):
                _ensure_jizura_project(pdir, proj_data)

            ver_id, ver_num, ver_mp4, resolved_tag, auto_note = allocate_next_export_path(
                pdir, proj_data, tag=body.versionTag
            )

            want_subject_focus = bool(body.subjectFocusMode if body.subjectFocusMode is not None else fx_cfg.get("subjectFocusMode", False))
            src_video = _resolve_source_video(pdir)
            if want_subject_focus and src_video is not None:
                from .dance_fx import render_dance_subject_focus_video
                from .runtime_env import find_ffmpeg
                import time as _time

                t0 = _time.perf_counter()
                tmp_ov: Path | None = None
                try:
                    dance_text_mode = str(fx_cfg.get("danceTextMode") or ("off" if fx_cfg.get("danceFxPreset") in ("kinetic-motion-pro", "capcut-dreamy-slowmo") and not fx_cfg.get("textBehindSubject", True) else "behind"))
                    want_text_behind = (dance_text_mode in ("minimal", "behind")) and bool(fx_cfg.get("textBehindSubject", True))
                    if want_text_behind and (pdir / "jizura_project.json").is_file():
                        _set_job(job_id, stage="rendering", progress=10, message=f"[DanceFX · {ver_id}] Đang dựng lớp chữ JIZURA phía sau nhân vật…")
                        ov_base = Path("/dev/shm") if Path("/dev/shm").is_dir() else ver_mp4.parent
                        tmp_ov = ov_base / f".dance_srv_ov_{job_id}.mp4"
                        node_bin = find_node(ROOT_DIR) or "node"
                        ov_cmd = [
                            node_bin, str(RENDER_SCRIPT), "video",
                            "--project", str(pdir),
                            "--out", str(tmp_ov),
                            "--visual-mode", "jizura",
                            "--renderer", chosen_renderer,
                            "--workers", str(chosen_workers),
                            "--fps", str(int(meta.get("fps") or 60)),
                            "--out-width", "540",
                            "--out-height", "960",
                            "--overlay-pack",
                            "--silent-only",
                            "--scrim", "0",
                            "--overlay-glow", str(fx_cfg.get("overlayGlow", 0.85)),
                            "--layout-zone", "full-stage",
                        ]
                        subprocess.run(ov_cmd, cwd=str(FRONTEND_DIR), check=True)
                    raw_segs = meta.get("danceSegments")
                    segs = [(float(x[0]), float(x[1])) for x in raw_segs] if isinstance(raw_segs, list) and raw_segs else None
                    vel_wins = meta.get("velocityWindows") if isinstance(meta.get("velocityWindows"), list) else None
                    music_wav = pdir / str(meta.get("audioFile") or "master_audio.wav")
                    w = int(meta.get("width") or 1080)
                    h = int(meta.get("height") or 1920)
                    if str(meta.get("aspect") or "9:16") == "9:16":
                        w, h = 1080, 1920
                    stats = render_dance_subject_focus_video(
                        source_video=src_video,
                        audio_wav=music_wav,
                        output_mp4=ver_mp4,
                        width=w,
                        height=h,
                        fps=int(meta.get("fps") or 60),
                        cfg=fx_cfg,
                        beats=proj_data.get("beats"),
                        segments=segs,
                        velocity_windows=vel_wins,
                        midground_overlay_mp4=tmp_ov,
                        lyric_cues=(meta.get("karaokeCues") or proj_data.get("lines")),
                        audio_polish=str(fx_cfg.get("audioPolish") or "studio-loudness"),
                        progress_cb=lambda p, msg: _set_job(job_id, stage="rendering", progress=p, message=f"[DanceFX · {ver_id}] {msg}"),
                        ffmpeg_bin=find_ffmpeg(ROOT_DIR) or "ffmpeg",
                    )
                    stats["totalWallMs"] = int(round((_time.perf_counter() - t0) * 1000))
                    entry = finalize_export_version(
                        project_dir=pdir,
                        version_mp4=ver_mp4,
                        project_data=proj_data,
                        version_num=ver_num,
                        tag=resolved_tag,
                        note=body.versionNote or "",
                        diff_summary=auto_note,
                        render_stats=stats,
                        make_active=True,
                    )
                    _set_job(
                        job_id,
                        status="done",
                        stage="done",
                        progress=100,
                        message=f"Đã xuất xong {entry['versionId']}: {entry['filename']}",
                        videoUrl=f"/api/projects/{project_id}/video",
                        versionId=entry["versionId"],
                        exportFilename=entry["filename"],
                    )
                    return
                finally:
                    if tmp_ov is not None and tmp_ov.exists():
                        tmp_ov.unlink(missing_ok=True)

            node_bin = find_node(ROOT_DIR) or "node"
            cmd = [
                node_bin, str(RENDER_SCRIPT), "video",
                "--project", str(pdir),
                "--out", str(ver_mp4),
                "--renderer", chosen_renderer,
                "--visual-mode", chosen_visual_mode,
                "--workers", str(chosen_workers),
                "--subframes", str(chosen_subframes),
            ]
            if body.noCompositeTransforms:
                cmd += ["--no-composite-transforms"]
            if body.preset:
                cmd += ["--preset", body.preset]
            if body.fps:
                cmd += ["--fps", str(body.fps)]
            if body.aspect:
                cmd += ["--aspect", body.aspect]
            if body.start and body.start > 0:
                cmd += ["--start", str(body.start)]
            if body.duration and body.duration > 0:
                cmd += ["--duration", str(body.duration)]
            if body.mood:
                cmd += ["--mood", body.mood]
            if body.seed is not None:
                cmd += ["--seed", str(body.seed)]
            if body.cameraMode:
                cmd += ["--camera-mode", body.cameraMode]
            if body.entranceMode:
                cmd += ["--entrance", body.entranceMode]
            if body.lyricStageMode:
                cmd += ["--lyric-stage", body.lyricStageMode]
            if body.showLineNumbers is False:
                cmd += ["--no-line-numbers"]
            if body.showInterludeBar is False:
                cmd += ["--no-interlude-bar"]
            if body.showReflection is False:
                cmd += ["--no-reflection"]
            if body.mascot:
                cmd += ["--mascot"]
            if body.lyricPill:
                cmd += ["--lyric-pill"]
            if want_grain:
                cmd += ["--grain"]
            else:
                cmd += ["--no-grain"]
            if body.bgVideo is True or (body.bgVideo is None and fx_cfg.get("bgVideo") is True):
                cmd += ["--bg-video"]
            elif body.bgVideo is False:
                cmd += ["--no-bg-video"]
            if body.videoFxPreset or fx_cfg.get("videoFxPreset"):
                cmd += ["--video-fx-preset", str(body.videoFxPreset or fx_cfg.get("videoFxPreset"))]
            if body.beatZoom is not None:
                cmd += ["--beat-zoom", str(body.beatZoom)]
            if body.beatFlash is not None:
                cmd += ["--beat-flash", str(body.beatFlash)]
            if body.scrimAmount is not None:
                cmd += ["--scrim", str(body.scrimAmount)]
            if body.overlayGlow is not None:
                cmd += ["--overlay-glow", str(body.overlayGlow)]
            if body.layoutZone or fx_cfg.get("layoutZone"):
                cmd += ["--layout-zone", str(body.layoutZone or fx_cfg.get("layoutZone"))]
            if body.audioPolish or fx_cfg.get("audioPolish"):
                cmd += ["--audio-polish", str(body.audioPolish or fx_cfg.get("audioPolish"))]
            if want_sfx:
                foley_wav = pdir / "foley_mix.wav"
                render_project_foley(proj_data, foley_wav)
                cmd += ["--foley", str(foley_wav)]

            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(FRONTEND_DIR),
                env=os.environ.copy(),
            )
            with JOBS_LOCK:
                JOB_PROCS[job_id] = proc
            assert proc.stdout is not None
            tail_lines: list[str] = []
            render_stats: dict[str, Any] | None = None
            for line in proc.stdout:
                if _is_job_cancelled(job_id):
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    break
                line = line.strip()
                if not line:
                    continue
                tail_lines.append(line)
                if len(tail_lines) > 20:
                    tail_lines.pop(0)
                if line.startswith("[RENDER_STATS] "):
                    try:
                        render_stats = json.loads(line.split("[RENDER_STATS] ", 1)[1])
                    except Exception:
                        pass
                elif "Progress:" in line:
                    try:
                        pct_str = line.split("Progress:")[1].strip().rstrip("%")
                        pct = int(pct_str)
                        active_tag = "SEEK2MP4" if "[SEEK2MP4]" in line else "Remotion"
                        _set_job(job_id, stage="rendering", progress=min(92, max(10, int(10 + pct * 0.8))), message=f"[{active_tag} · {ver_id}] Đang kết xuất khung hình ({pct}%)...")
                    except ValueError:
                        pass
                elif "[FFmpeg]" in line:
                    _set_job(job_id, stage="muxing", progress=95, message=f"[{ver_id}] Đang ghép âm thanh chuẩn Studio (AAC 48kHz)...")

            ret = proc.wait()
            if _is_job_cancelled(job_id):
                if ver_mp4.exists():
                    ver_mp4.unlink(missing_ok=True)
                _set_job(job_id, status="cancelled", stage="cancelled", error=None, message="Đã hủy xuất MP4 theo yêu cầu người dùng.")
                return
            if ret != 0 or not ver_mp4.exists():
                raise RuntimeError("Render failed: " + " | ".join(tail_lines[-4:]))

            entry = finalize_export_version(
                project_dir=pdir,
                version_mp4=ver_mp4,
                project_data=proj_data,
                version_num=ver_num,
                tag=resolved_tag,
                note=str(body.versionNote or ""),
                diff_summary=auto_note,
                render_stats=render_stats,
                make_active=True,
            )

            if render_stats:
                total_s = float(render_stats.get("totalWallMs", 0)) / 1000.0
                fps_eff = render_stats.get("effectiveRenderFps", 0)
                eng = str(render_stats.get("engine", chosen_renderer)).upper()
                done_msg = f"Đã lưu {entry['versionId']} ({entry['filename']}) qua {eng} trong {total_s:.1f}s ({fps_eff} fps)!"
            else:
                done_msg = f"Đã lưu {entry['versionId']} ({entry['filename']})!"

            _set_job(
                job_id,
                status="done",
                stage="done",
                progress=100,
                message=done_msg,
                version_id=entry["versionId"],
                export_filename=entry["filename"],
                video_url=f"/api/projects/{project_id}/versions/{entry['versionId']}/video",
                render_stats=render_stats,
            )
        except Exception as exc:
            logger.exception("Render job %s failed", job_id)
            _set_job(job_id, status="error", stage="error", error=str(exc), message=str(exc))
        finally:
            with JOBS_LOCK:
                JOB_PROCS.pop(job_id, None)
                JOB_CANCEL_EVENTS.pop(job_id, None)

    threading.Thread(target=worker, daemon=True).start()
    return {"job_id": job_id, "project_id": project_id}


class MashupTrackBody(BaseModel):
    source: str
    title: str
    artist: str = ""
    lrclib_id: int | None = None
    start_sec: float | None = None
    duration_sec: float = 18.0
    anchor_lyrics: list[str] = []


class MashupBuildBody(BaseModel):
    tracks: list[MashupTrackBody]
    project_id: str | None = None
    title: str = "Mashup Lyrics Code"
    artist: str = "Lyrics Code Studio V4.1"
    target_bpm: float = 132.0
    crossfade_beats: float = 4.0
    lang: str = "ts"
    preset: str = "macro-3d-vscode"
    aspect: str = "9:16"
    fps: int = 60
    visual_mode: str = "code3d"
    whisper_model: str = "large-v3-turbo"
    voice_mode: str = "unified_svc"
    voice_profile: str = "male_warm"
    reference_voice: str | None = None
    key_mode: str = "single_tonic"


@app.post("/api/projects/mashup")
def create_mashup_endpoint(body: MashupBuildBody) -> dict[str, Any]:
    if len(body.tracks) < 2:
        raise HTTPException(status_code=400, detail="Cần ít nhất 2 bài hát để tạo mashup.")
    pid = resolve_clean_project_id(
        body.title or "mashup",
        projects_root=PROJECTS_DIR,
        explicit_id=body.project_id,
        create_new=(body.project_id is None),
    )
    job_id = uuid.uuid4().hex[:10]
    with JOBS_LOCK:
        JOB_CANCEL_EVENTS[job_id] = threading.Event()
    _set_job(
        job_id,
        job_id=job_id,
        type="mashup",
        status="running",
        stage="init",
        progress=2,
        message=f"Đang khởi tạo mashup {len(body.tracks)} bài hát...",
        project_id=pid,
        error=None,
    )

    def worker() -> None:
        try:
            from .pipeline.mashup_builder import MashupTrackSpec, run_mashup_pipeline

            specs = [
                MashupTrackSpec(
                    source=t.source,
                    title=t.title,
                    artist=t.artist,
                    lrclib_id=t.lrclib_id,
                    start_sec=t.start_sec,
                    duration_sec=t.duration_sec,
                    anchor_lyrics=list(t.anchor_lyrics or []),
                )
                for t in body.tracks
            ]

            def on_prog(stage: str, pct: int, msg: str) -> None:
                _set_job(job_id, stage=stage, progress=pct, message=msg)

            proj = run_mashup_pipeline(
                specs=specs,
                projects_root=PROJECTS_DIR,
                cache_dir=CACHE_DIR,
                project_id=pid,
                title=body.title,
                artist=body.artist,
                target_bpm=body.target_bpm,
                crossfade_beats=body.crossfade_beats,
                lang=body.lang,
                preset=body.preset,
                aspect=body.aspect,
                fps=body.fps,
                whisper_model_size=body.whisper_model,
                visual_mode=body.visual_mode,
                voice_mode=body.voice_mode,
                voice_profile=body.voice_profile,
                reference_voice=body.reference_voice,
                key_mode=body.key_mode,
                on_progress=on_prog,
            )
            _set_job(
                job_id,
                status="done",
                stage="done",
                progress=100,
                message=f"Hoàn tất mashup {len(specs)} bài ({proj['meta']['durationMs']/1000:.1f}s)!",
                project_id=pid,
            )
        except Exception as exc:
            logger.exception("Mashup job %s failed", job_id)
            _set_job(job_id, status="error", stage="error", error=str(exc), message=str(exc))
        finally:
            with JOBS_LOCK:
                JOB_CANCEL_EVENTS.pop(job_id, None)

    threading.Thread(target=worker, daemon=True).start()
    return {"job_id": job_id, "project_id": pid}


@app.get("/legacy-code-studio")
def legacy_code_studio() -> FileResponse:
    legacy_html = DIST_DIR / "legacy.html"
    if not legacy_html.exists():
        raise HTTPException(status_code=404, detail="legacy.html not built yet")
    return FileResponse(str(legacy_html), media_type="text/html")


# Serve built JIZURA-First Unified Studio at / (VI default, /en/, /ja/, /ko/, /id/, /zh-hant/, /zh-hans/)
if DIST_DIR.exists():
    app.mount("/", StaticFiles(directory=str(DIST_DIR), html=True), name="static")
else:
    @app.get("/")
    def fallback_root() -> JSONResponse:
        return JSONResponse({"message": "Frontend not built yet. Run `npm run build` in frontend/."})
