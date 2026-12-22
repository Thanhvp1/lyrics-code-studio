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

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import os
from .packager import FULL_FILENAME, SOURCE_FILENAME, build_release_packages
from .pipeline.foley_sfx import render_project_foley
from .pipeline.models import BeatAnalysis, LyricSegment, MediaInfo, VerifiedLyricsResult, WordTiming
from .pipeline.orchestrator import run_analyze_pipeline, slugify_project_id
from .runtime_env import (
    collect_doctor_report,
    ensure_runtime_env,
    find_node,
    resolve_seek2mp4_state_candidates,
)
from .transpiler.code_transpiler import build_project_json, tokenize_code_line
from .transpiler.fx_director import MOOD_PRESETS, build_fx_plan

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

app = FastAPI(title="Lyrics Code Studio API", version="3.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

JOBS: dict[str, dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()
SELECTION_FILE = PROJECTS_DIR / "active_director_selection.json"


def _set_job(job_id: str, **kwargs: Any) -> None:
    with JOBS_LOCK:
        JOBS.setdefault(job_id, {}).update(kwargs)


def _get_job(job_id: str) -> dict[str, Any] | None:
    with JOBS_LOCK:
        j = JOBS.get(job_id)
        return dict(j) if j else None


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
        "version": "3.0.0",
        "defaultRenderer": rs["defaultRenderer"],
        "seek2mp4Ready": rs["seek2mp4"]["ready"],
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
                }
            )
        except Exception:
            continue
    return items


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


@app.get("/api/projects/{project_id}")
def get_project(project_id: str) -> dict[str, Any]:
    pdir = _safe_project_dir(project_id)
    pj = pdir / "project.json"
    if not pj.exists():
        raise HTTPException(status_code=404, detail="project.json missing")
    project = json.loads(pj.read_text(encoding="utf-8"))
    report = {}
    rp = pdir / "verification_report.json"
    if rp.exists():
        report = json.loads(rp.read_text(encoding="utf-8"))
    return {
        "project": project,
        "report": report,
        "audioUrl": f"/api/projects/{project_id}/audio" if _has_source_audio(pdir) else None,
        "videoUrl": f"/api/projects/{project_id}/video" if (pdir / "output.mp4").exists() else None,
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


@app.api_route("/api/projects/{project_id}/video", methods=["GET", "HEAD"])
def get_project_video(project_id: str) -> FileResponse:
    pdir = _safe_project_dir(project_id)
    mp4 = pdir / "output.mp4"
    if not mp4.exists():
        raise HTTPException(status_code=404, detail="Rendered video not found")
    return FileResponse(str(mp4), media_type="video/mp4", filename=f"{project_id}.mp4")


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


@app.post("/api/projects/analyze")
async def analyze_endpoint(
    url: str = Form(default=""),
    lang: str = Form(default="ts"),
    preset: str = Form(default="macro-3d-vscode"),
    aspect: str = Form(default="9:16"),
    fps: int = Form(default=60),
    trim_start: float = Form(default=0.0),
    trim_duration: float = Form(default=0.0),
    manual_lyrics: str = Form(default=""),
    skip_separation: bool = Form(default=False),
    file: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    job_id = uuid.uuid4().hex[:10]
    tmp_dir = CACHE_DIR / "uploads" / job_id
    tmp_dir.mkdir(parents=True, exist_ok=True)

    source_str = url.strip()
    if file is not None and file.filename:
        dest = tmp_dir / file.filename
        content = await file.read()
        dest.write_bytes(content)
        source_str = str(dest)

    if not source_str:
        raise HTTPException(status_code=400, detail="Provide either a music URL or upload an audio/video file")

    manual_path: Path | None = None
    if manual_lyrics.strip():
        manual_path = tmp_dir / "manual_lyrics.txt"
        manual_path.write_text(manual_lyrics.strip(), encoding="utf-8")

    pid = slugify_project_id(Path(source_str).stem if file else "track")
    _set_job(job_id, job_id=job_id, type="analyze", status="running", stage="queued", progress=2, message="Starting analysis...", project_id=pid, error=None)

    def worker() -> None:
        try:
            def on_prog(stage: str, pct: int, msg: str) -> None:
                _set_job(job_id, stage=stage, progress=pct, message=msg)

            proj = run_analyze_pipeline(
                source=source_str,
                projects_root=PROJECTS_DIR,
                cache_dir=CACHE_DIR,
                project_id=pid,
                lang=lang,
                preset=preset,
                aspect=aspect,
                fps=fps,
                manual_lyrics_path=manual_path,
                skip_separation=skip_separation,
                trim_start_sec=max(0.0, float(trim_start or 0.0)),
                trim_duration_sec=float(trim_duration) if trim_duration and float(trim_duration) > 0 else None,
                on_progress=on_prog,
            )
            _set_job(
                job_id,
                status="done",
                stage="done",
                progress=100,
                message=f"Completed: {proj['meta']['title']}",
                project_id=pid,
            )
        except Exception as exc:
            logger.exception("Analyze job %s failed", job_id)
            _set_job(job_id, status="error", stage="error", error=str(exc), message=str(exc))

    threading.Thread(target=worker, daemon=True).start()
    return {"job_id": job_id, "project_id": pid}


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


@app.post("/api/projects/{project_id}/render")
def render_endpoint(project_id: str, body: RenderBody) -> dict[str, Any]:
    pdir = _safe_project_dir(project_id)
    job_id = uuid.uuid4().hex[:10]
    out_mp4 = pdir / "output.mp4"
    engine_label = (body.renderer or _get_renderer_status()["defaultRenderer"]).upper()
    _set_job(job_id, job_id=job_id, type="render", status="running", stage="bundling", progress=5, message=f"Starting {engine_label} render...", project_id=project_id, error=None)

    def worker() -> None:
        try:
            pj = pdir / "project.json"
            proj_data = json.loads(pj.read_text(encoding="utf-8"))
            meta = proj_data.setdefault("meta", {})
            fx_cfg = dict(meta.get("fxConfig") or {})

            # Persist explicit V3/SEEK2MP4 choices into project.json before rendering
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
            ):
                val = getattr(body, field)
                if val is not None:
                    fx_cfg[field] = val
                    dirty = True
            if dirty:
                meta["fxConfig"] = fx_cfg
                if isinstance(proj_data.get("fxPlan"), dict):
                    proj_data["fxPlan"]["config"] = fx_cfg
                pj.write_text(json.dumps(proj_data, ensure_ascii=False, indent=2), encoding="utf-8")

            want_sfx = body.typingSfx if body.typingSfx is not None else bool(fx_cfg.get("typingSfx"))
            want_grain = body.filmGrain if body.filmGrain is not None else bool(fx_cfg.get("filmGrain", False))
            chosen_renderer = body.renderer or str(fx_cfg.get("renderer") or "auto")
            chosen_workers = int(body.workers or 4)
            chosen_subframes = int(body.subframes or fx_cfg.get("subframes") or 1)

            node_bin = find_node(ROOT_DIR) or "node"
            cmd = [
                node_bin, str(RENDER_SCRIPT), "video",
                "--project", str(pdir),
                "--out", str(out_mp4),
                "--renderer", chosen_renderer,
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
            assert proc.stdout is not None
            tail_lines: list[str] = []
            render_stats: dict[str, Any] | None = None
            for line in proc.stdout:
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
                        _set_job(job_id, stage="rendering", progress=min(92, max(10, int(10 + pct * 0.8))), message=f"[{active_tag}] Rendering frames ({pct}%)...")
                    except ValueError:
                        pass
                elif "[FFmpeg]" in line:
                    _set_job(job_id, stage="muxing", progress=95, message="Muxing studio audio (AAC 48kHz)...")

            ret = proc.wait()
            if ret != 0 or not out_mp4.exists():
                raise RuntimeError("Render failed: " + " | ".join(tail_lines[-4:]))

            if render_stats:
                total_s = float(render_stats.get("totalWallMs", 0)) / 1000.0
                fps_eff = render_stats.get("effectiveRenderFps", 0)
                eng = str(render_stats.get("engine", chosen_renderer)).upper()
                done_msg = f"MP4 render complete via {eng} in {total_s:.1f}s ({fps_eff} fps)!"
            else:
                done_msg = "MP4 render complete!"

            _set_job(
                job_id,
                status="done",
                stage="done",
                progress=100,
                message=done_msg,
                video_url=f"/api/projects/{project_id}/video",
                render_stats=render_stats,
            )
        except Exception as exc:
            logger.exception("Render job %s failed", job_id)
            _set_job(job_id, status="error", stage="error", error=str(exc), message=str(exc))

    threading.Thread(target=worker, daemon=True).start()
    return {"job_id": job_id, "project_id": project_id}


# Serve built Vite SPA at /
if DIST_DIR.exists():
    app.mount("/", StaticFiles(directory=str(DIST_DIR), html=True), name="static")
else:
    @app.get("/")
    def fallback_root() -> JSONResponse:
        return JSONResponse({"message": "Frontend not built yet. Run `npm run build` in frontend/."})
