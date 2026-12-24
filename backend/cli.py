from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from pathlib import Path

from .dance_fx import DANCE_CUT_MODES, DANCE_FX_PRESETS, DANCE_TEXT_MODES, SLOWMO_MODES, render_dance_subject_focus_video
from .packager import build_release_packages
from .pipeline.foley_sfx import render_project_foley
from .pipeline.orchestrator import run_analyze_pipeline
from .runtime_env import collect_doctor_report, ensure_runtime_env, find_ffmpeg, find_node
from .video_fx import AUDIO_POLISH_MODES, LAYOUT_ZONES, VIDEO_FX_PRESETS
from .versioning import (
    activate_project_version,
    allocate_next_export_path,
    backfill_all_projects,
    finalize_export_version,
    list_project_versions,
    register_external_render,
    resolve_clean_project_id,
)

ROOT_DIR = Path(__file__).resolve().parents[1]
ensure_runtime_env(ROOT_DIR)
PROJECTS_DIR = ROOT_DIR / "projects"
CACHE_DIR = ROOT_DIR / ".cache"
FRONTEND_DIR = ROOT_DIR / "frontend"
RENDER_SCRIPT = FRONTEND_DIR / "scripts" / "render.mjs"


def _add_fx_cli_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--mood", default=None, help="FX mood (auto-dynamic|emotional|glitch-cyber|pop-kinetic|hologram-scifi|minimal-clean)")
    parser.add_argument("--seed", type=int, default=None, help="Deterministic Omakase seed")
    parser.add_argument("--camera-mode", default=None, help="V3 gimbal camera mode (congabuon-gimbal|jizura-arc-crane|jizura-windup-dolly|editorial-steady|dynamic-choreo)")
    parser.add_argument("--entrance", default=None, help="V3 text entrance mode (congabuon-flow|jizura-caret-compose|jizura-rise-mask|jizura-elastic-pop|jizura-word-slam|jizura-rule-slide)")
    parser.add_argument("--lyric-stage", default=None, help="V3 JIZURA lyric stage mode (pure-macro-code|jizura-karaoke-sweep|jizura-key-split|jizura-slam-stack|jizura-neon-chrome)")
    parser.add_argument("--no-line-numbers", action="store_true", help="Hide IDE gutter line numbers")
    parser.add_argument("--no-interlude-bar", action="store_true", help="Hide interlude loading progress bar row")
    parser.add_argument("--no-reflection", action="store_true", help="Hide floor mirror reflection")
    parser.add_argument("--mascot", action="store_true", help="Enable 16-bit Pixel Mascot companion")
    parser.add_argument("--lyric-pill", action="store_true", help="Enable safe-zone Liquid Glass lyric subtitle pill")
    parser.add_argument("--sfx", action="store_true", help="Mix subtle procedural mechanical keyboard & lock foley")
    parser.add_argument("--grain", action="store_true", help="Enable optional FFmpeg film grain pass")
    parser.add_argument("--no-grain", action="store_true", help="Disable FFmpeg film grain pass")
    parser.add_argument("--renderer", choices=["auto", "seek2mp4", "remotion"], default="auto", help="Video renderer engine (default: auto -> seek2mp4 when ready)")
    parser.add_argument("--visual-mode", choices=["code3d", "jizura", "hybrid"], default="code3d", help="Visual engine mode: code3d | jizura | hybrid")
    parser.add_argument("--workers", type=int, default=None, help="Parallel worker count for seek2mp4/remotion")
    parser.add_argument("--subframes", type=int, default=None, help="Camera shutter motion blur subframes for seek2mp4 (1, 2, 4, 8)")
    parser.add_argument("--no-composite-transforms", action="store_true", help="Disable seek2mp4 transform layer promotion for strict 3D DOM re-rasterization")
    parser.add_argument("--bg-video", action="store_true", help="Composite transparent JIZURA/Code3D effects directly onto project source_video.mp4")
    parser.add_argument("--no-bg-video", action="store_true", help="Disable source video background compositing")
    parser.add_argument("--video-fx-preset", choices=list(VIDEO_FX_PRESETS), default=None, help="Footage FX color/lighting preset")
    parser.add_argument("--beat-zoom", type=float, default=None, help="Beat-reactive background zoom strength (0.0-1.0)")
    parser.add_argument("--beat-flash", type=float, default=None, help="Drop/beat bloom brightness pulse strength (0.0-1.0)")
    parser.add_argument("--scrim", type=float, default=None, help="Top/bottom lyric glass scrim opacity (0.0-1.0)")
    parser.add_argument("--overlay-glow", type=float, default=None, help="Neon accent glow/drop-shadow halo around overlay text (0.0-1.0)")
    parser.add_argument("--layout-zone", choices=list(LAYOUT_ZONES), default=None, help="Subject-safe text zone when compositing on video")
    parser.add_argument("--audio-polish", choices=list(AUDIO_POLISH_MODES), default=None, help="Audio polish chain (off|live-karaoke|studio-loudness)")
    parser.add_argument("--subject-focus", action="store_true", help="Enable 2.5D AI subject segmentation & non-occlusion dance FX")
    parser.add_argument("--no-subject-focus", action="store_true", help="Disable 2.5D subject focus mode")
    parser.add_argument("--dance-fx-preset", choices=list(DANCE_FX_PRESETS), default=None, help="2.5D dance/subject focus preset")
    parser.add_argument("--neon-aura", type=float, default=None, help="Dual-tone neon rim aura intensity (0.0-1.0)")
    parser.add_argument("--ghost-trail", type=float, default=None, help="Motion ghost trail intensity (0.0-1.0)")
    parser.add_argument("--spotlight", type=float, default=None, help="Subject tracking spotlight intensity (0.0-1.0)")
    parser.add_argument("--bg-bokeh", type=float, default=None, help="Background bokeh blur intensity (0.0-1.0)")
    parser.add_argument("--no-auto-track", action="store_true", help="Disable auto-reframe gimbal tracking main dancer")
    parser.add_argument("--slowmo", choices=list(SLOWMO_MODES), default=None, help="Slow-motion interpolation mode (off|optical-flow-60fps)")
    parser.add_argument("--text-behind-subject", action="store_true", help="Composite JIZURA kinetic text behind the dancer mask")
    parser.add_argument("--no-text-behind-subject", action="store_true", help="Composite JIZURA text in front of the subject")
    parser.add_argument("--dance-cut", choices=list(DANCE_CUT_MODES), default=None, help="Dance cut mode (highlight|full)")
    parser.add_argument("--motion-blur", type=float, default=None, help="Directional shutter motion blur intensity (0.0-1.0)")
    parser.add_argument("--camera-punch", type=float, default=None, help="Kick micro-punch, Dolly-In, and 3-DOF gimbal intensity (0.0-1.0)")
    parser.add_argument("--dance-text", choices=list(DANCE_TEXT_MODES), default=None, help="Dance text overlay mode (off|karaoke-bottom|minimal|behind)")
    parser.add_argument("--slowmo-emphasis", type=float, default=None, help="Bullet-Time slow-mo focus pull emphasis intensity (0.0-1.0)")
    parser.add_argument("--slowmo-letterbox", action="store_true", help="Enable animated 2.39:1 cinema letterbox bars during slow-motion")
    parser.add_argument("--no-slowmo-letterbox", action="store_true", help="Disable animated cinema letterbox bars during slow-motion")
    parser.add_argument("--water-ripple", type=float, default=None, help="Liquid water-wave ripple refraction intensity (0.0-1.0)")
    parser.add_argument("--snowfall", type=float, default=None, help="Velocity-coupled falling snowflakes intensity (0.0-1.0)")
    parser.add_argument("--dreamy-bloom", type=float, default=None, help="Poetic milky-peach film grade + Pro-Mist halation + sunset light-leak intensity (0.0-1.0)")
    parser.add_argument("--music-source", default=None, help="Optional music track path/URL for dance edit audio")
    parser.add_argument("--reuse-silent", type=str, default=None, help="Reuse a pre-rendered silent overlay MP4")
    parser.add_argument("--stats-json", default=None, help="Write structured render timing telemetry to JSON file")
    parser.add_argument("--tag", default=None, help="Optional version tag label for exported MP4 (e.g. draft, final, tiktok, karaoke)")
    parser.add_argument("--note", default="", help="Optional human-readable note stored in exports/manifest.json")


def _append_fx_flags(cmd: list[str], args: argparse.Namespace, project_dir: Path) -> None:
    if getattr(args, "mood", None):
        cmd += ["--mood", str(args.mood)]
    if getattr(args, "seed", None) is not None:
        cmd += ["--seed", str(args.seed)]
    if getattr(args, "camera_mode", None):
        cmd += ["--camera-mode", str(args.camera_mode)]
    if getattr(args, "entrance", None):
        cmd += ["--entrance", str(args.entrance)]
    if getattr(args, "lyric_stage", None):
        cmd += ["--lyric-stage", str(args.lyric_stage)]
    if getattr(args, "no_line_numbers", False):
        cmd += ["--no-line-numbers"]
    if getattr(args, "no_interlude_bar", False):
        cmd += ["--no-interlude-bar"]
    if getattr(args, "no_reflection", False):
        cmd += ["--no-reflection"]
    if getattr(args, "mascot", False):
        cmd += ["--mascot"]
    if getattr(args, "lyric_pill", False):
        cmd += ["--lyric-pill"]
    if getattr(args, "grain", False):
        cmd += ["--grain"]
    if getattr(args, "no_grain", False):
        cmd += ["--no-grain"]
    if getattr(args, "renderer", None):
        cmd += ["--renderer", str(args.renderer)]
    if getattr(args, "visual_mode", None):
        cmd += ["--visual-mode", str(args.visual_mode)]
    if getattr(args, "workers", None) is not None:
        cmd += ["--workers", str(args.workers)]
    if getattr(args, "subframes", None) is not None:
        cmd += ["--subframes", str(args.subframes)]
    if getattr(args, "no_composite_transforms", False):
        cmd += ["--no-composite-transforms"]
    if getattr(args, "bg_video", False):
        cmd += ["--bg-video"]
    if getattr(args, "no_bg_video", False):
        cmd += ["--no-bg-video"]
    if getattr(args, "video_fx_preset", None):
        cmd += ["--video-fx-preset", str(args.video_fx_preset)]
    if getattr(args, "beat_zoom", None) is not None:
        cmd += ["--beat-zoom", str(args.beat_zoom)]
    if getattr(args, "beat_flash", None) is not None:
        cmd += ["--beat-flash", str(args.beat_flash)]
    if getattr(args, "scrim", None) is not None:
        cmd += ["--scrim", str(args.scrim)]
    if getattr(args, "overlay_glow", None) is not None:
        cmd += ["--overlay-glow", str(args.overlay_glow)]
    if getattr(args, "layout_zone", None):
        cmd += ["--layout-zone", str(args.layout_zone)]
    if getattr(args, "audio_polish", None):
        cmd += ["--audio-polish", str(args.audio_polish)]
    if getattr(args, "reuse_silent", None):
        cmd += ["--reuse-silent", str(args.reuse_silent)]
    if getattr(args, "stats_json", None):
        cmd += ["--stats-json", str(Path(args.stats_json).resolve())]
    proj_path = project_dir / "project.json"
    want_sfx = bool(getattr(args, "sfx", False))
    if proj_path.exists():
        proj_data = json.loads(proj_path.read_text(encoding="utf-8"))
        if not want_sfx and proj_data.get("meta", {}).get("fxConfig", {}).get("typingSfx"):
            want_sfx = True
        if want_sfx:
            foley_wav = project_dir / "foley_mix.wav"
            render_project_foley(proj_data, foley_wav)
            cmd += ["--foley", str(foley_wav)]


def _build_effective_project_snapshot(project_dir: Path, args: argparse.Namespace) -> dict:
    proj_path = project_dir / "project.json"
    if not proj_path.exists():
        return {"projectId": project_dir.name, "meta": {"title": project_dir.name, "language": "ts", "fps": 60}, "lines": []}
    proj_data = json.loads(proj_path.read_text(encoding="utf-8"))
    meta = proj_data.setdefault("meta", {})
    fx_cfg = dict(meta.get("fxConfig") or {})
    if getattr(args, "preset", None):
        meta["preset"] = str(args.preset)
    if getattr(args, "fps", None):
        meta["fps"] = int(args.fps)
        fx_cfg["targetFps"] = int(args.fps)
    if getattr(args, "aspect", None):
        meta["aspect"] = str(args.aspect)
    if getattr(args, "visual_mode", None):
        fx_cfg["visualMode"] = str(args.visual_mode)
    if getattr(args, "mood", None):
        fx_cfg["mood"] = str(args.mood)
    if getattr(args, "seed", None) is not None:
        fx_cfg["seed"] = int(args.seed)
    if getattr(args, "camera_mode", None):
        fx_cfg["cameraMode"] = str(args.camera_mode)
    if getattr(args, "entrance", None):
        fx_cfg["entranceMode"] = str(args.entrance)
    if getattr(args, "lyric_stage", None):
        fx_cfg["lyricStageMode"] = str(args.lyric_stage)
    if getattr(args, "subframes", None) is not None:
        fx_cfg["subframes"] = int(args.subframes)
    if getattr(args, "no_line_numbers", False):
        fx_cfg["showLineNumbers"] = False
    if getattr(args, "no_interlude_bar", False):
        fx_cfg["showInterludeBar"] = False
    if getattr(args, "no_reflection", False):
        fx_cfg["showReflection"] = False
    if getattr(args, "mascot", False):
        fx_cfg["mascot"] = True
    if getattr(args, "lyric_pill", False):
        fx_cfg["lyricPill"] = True
    if getattr(args, "sfx", False):
        fx_cfg["typingSfx"] = True
    if getattr(args, "grain", False):
        fx_cfg["filmGrain"] = True
    if getattr(args, "no_grain", False):
        fx_cfg["filmGrain"] = False
    if getattr(args, "bg_video", False):
        fx_cfg["bgVideo"] = True
    if getattr(args, "no_bg_video", False):
        fx_cfg["bgVideo"] = False
    if getattr(args, "video_fx_preset", None):
        fx_cfg["videoFxPreset"] = str(args.video_fx_preset)
    if getattr(args, "beat_zoom", None) is not None:
        fx_cfg["beatZoom"] = float(args.beat_zoom)
    if getattr(args, "beat_flash", None) is not None:
        fx_cfg["beatFlash"] = float(args.beat_flash)
    if getattr(args, "scrim", None) is not None:
        fx_cfg["scrimAmount"] = float(args.scrim)
    if getattr(args, "overlay_glow", None) is not None:
        fx_cfg["overlayGlow"] = float(args.overlay_glow)
    if getattr(args, "layout_zone", None):
        fx_cfg["layoutZone"] = str(args.layout_zone)
    if getattr(args, "audio_polish", None):
        fx_cfg["audioPolish"] = str(args.audio_polish)
    if getattr(args, "subject_focus", False):
        fx_cfg["subjectFocusMode"] = True
    if getattr(args, "no_subject_focus", False):
        fx_cfg["subjectFocusMode"] = False
    if getattr(args, "dance_fx_preset", None):
        fx_cfg["danceFxPreset"] = str(args.dance_fx_preset)
    if getattr(args, "neon_aura", None) is not None:
        fx_cfg["neonAura"] = float(args.neon_aura)
    if getattr(args, "ghost_trail", None) is not None:
        fx_cfg["ghostTrail"] = float(args.ghost_trail)
    if getattr(args, "spotlight", None) is not None:
        fx_cfg["subjectSpotlight"] = float(args.spotlight)
    if getattr(args, "bg_bokeh", None) is not None:
        fx_cfg["bgBokeh"] = float(args.bg_bokeh)
    if getattr(args, "no_auto_track", False):
        fx_cfg["autoTrackCam"] = False
    if getattr(args, "slowmo", None):
        fx_cfg["slowMoMode"] = str(args.slowmo)
    if getattr(args, "text_behind_subject", False):
        fx_cfg["textBehindSubject"] = True
    if getattr(args, "no_text_behind_subject", False):
        fx_cfg["textBehindSubject"] = False
    if getattr(args, "dance_cut", None):
        fx_cfg["danceCutMode"] = str(args.dance_cut)
    if getattr(args, "motion_blur", None) is not None:
        fx_cfg["motionBlur"] = float(args.motion_blur)
    if getattr(args, "camera_punch", None) is not None:
        fx_cfg["cameraPunch"] = float(args.camera_punch)
    if getattr(args, "dance_text", None):
        tm = str(args.dance_text)
        fx_cfg["danceTextMode"] = tm
        if tm in ("off", "karaoke-bottom"):
            fx_cfg["textBehindSubject"] = False
        elif not getattr(args, "no_text_behind_subject", False):
            fx_cfg["textBehindSubject"] = True
    if getattr(args, "slowmo_emphasis", None) is not None:
        fx_cfg["slowMoEmphasis"] = float(args.slowmo_emphasis)
    if getattr(args, "slowmo_letterbox", False):
        fx_cfg["slowMoLetterbox"] = True
    if getattr(args, "no_slowmo_letterbox", False):
        fx_cfg["slowMoLetterbox"] = False
    if getattr(args, "water_ripple", None) is not None:
        fx_cfg["waterRipple"] = float(args.water_ripple)
    if getattr(args, "snowfall", None) is not None:
        fx_cfg["snowfall"] = float(args.snowfall)
    if getattr(args, "dreamy_bloom", None) is not None:
        fx_cfg["dreamyBloom"] = float(args.dreamy_bloom)
    meta["fxConfig"] = fx_cfg
    return proj_data


def _run_render(args: argparse.Namespace, project_dir: Path, out_mp4: Path) -> Path:
    import os as _os
    import tempfile
    import time as _time

    is_project_default = out_mp4.resolve() == (project_dir / "output.mp4").resolve()
    node_bin = find_node(ROOT_DIR) or "node"
    render_target = out_mp4
    version_ctx: tuple[int, str, str, dict] | None = None
    tmp_stats_path: Path | None = None
    eff_proj = _build_effective_project_snapshot(project_dir, args)

    if is_project_default:
        _vid, vnum, ver_mp4, resolved_tag, auto_note = allocate_next_export_path(
            project_dir, eff_proj, tag=getattr(args, "tag", None)
        )
        render_target = ver_mp4
        version_ctx = (vnum, resolved_tag, auto_note, eff_proj)
        if not getattr(args, "stats_json", None):
            fd, sp = tempfile.mkstemp(prefix="lcs_stats_", suffix=".json")
            _os.close(fd)
            tmp_stats_path = Path(sp)

    eff_meta = eff_proj.get("meta") or {}
    eff_fx = eff_meta.get("fxConfig") or {}
    src_video = project_dir / str(eff_meta.get("sourceVideoFile") or "source_video.mp4")

    if eff_fx.get("subjectFocusMode") and src_video.is_file():
        t0 = _time.perf_counter()
        tmp_ov_path: Path | None = None
        try:
            dance_text_mode = str(eff_fx.get("danceTextMode") or ("off" if eff_fx.get("danceFxPreset") in ("kinetic-motion-pro", "capcut-dreamy-slowmo") and not eff_fx.get("textBehindSubject", True) else "behind"))
            want_overlay = (dance_text_mode in ("minimal", "behind")) and bool(eff_fx.get("textBehindSubject", True))
            reuse_silent = getattr(args, "reuse_silent", None)
            if not want_overlay:
                ov_mp4: Path | None = None
                print(f"[DanceFX] Clean mode (danceTextMode={dance_text_mode}): skipping JIZURA Stage 1 overlay")
            elif reuse_silent and Path(reuse_silent).is_file():
                ov_mp4 = Path(reuse_silent).resolve()
            elif (project_dir / "jizura_project.json").is_file():
                ov_base = Path("/dev/shm") if Path("/dev/shm").is_dir() else render_target.parent
                tmp_ov_path = ov_base / f".dance_midground_{_os.getpid()}.mp4"
                ov_cmd = [
                    node_bin, str(RENDER_SCRIPT), "video",
                    "--project", str(project_dir),
                    "--out", str(tmp_ov_path),
                    "--visual-mode", "jizura",
                    "--renderer", str(getattr(args, "renderer", None) or "seek2mp4"),
                    "--workers", str(getattr(args, "workers", None) or 4),
                    "--fps", str(int(eff_meta.get("fps") or 60)),
                    "--out-width", "540",
                    "--out-height", "960",
                    "--overlay-pack",
                    "--silent-only",
                    "--scrim", "0",
                    "--overlay-glow", str(eff_fx.get("overlayGlow", 0.85)),
                    "--layout-zone", "full-stage",
                ]
                print(f"[DanceFX] Rendering fast half-res JIZURA behind-subject RGBA overlay -> {tmp_ov_path}")
                subprocess.run(ov_cmd, cwd=str(FRONTEND_DIR), check=True)
                ov_mp4 = tmp_ov_path
            else:
                ov_mp4 = None

            music_wav = Path(args.music_source).resolve() if getattr(args, "music_source", None) else (project_dir / str(eff_meta.get("audioFile") or "master_audio.wav"))
            raw_segs = eff_meta.get("danceSegments")
            segs = [(float(x[0]), float(x[1])) for x in raw_segs] if isinstance(raw_segs, list) and raw_segs else None
            vel_wins = eff_meta.get("velocityWindows") if isinstance(eff_meta.get("velocityWindows"), list) else None
            ffmpeg_bin = find_ffmpeg(ROOT_DIR) or "ffmpeg"
            w = int(eff_meta.get("width") or 1080)
            h = int(eff_meta.get("height") or 1920)
            fps = int(eff_meta.get("fps") or 60)
            if str(eff_meta.get("aspect") or "9:16") == "9:16":
                w, h = 1080, 1920
            stats = render_dance_subject_focus_video(
                source_video=src_video,
                audio_wav=music_wav,
                output_mp4=render_target,
                width=w,
                height=h,
                fps=fps,
                cfg=eff_fx,
                beats=eff_proj.get("beats"),
                segments=segs,
                velocity_windows=vel_wins,
                midground_overlay_mp4=ov_mp4,
                lyric_cues=(eff_meta.get("karaokeCues") or eff_proj.get("lines")),
                audio_polish=str(eff_fx.get("audioPolish") or "studio-loudness"),
                ffmpeg_bin=ffmpeg_bin,
            )
            stats["totalWallMs"] = int(round((_time.perf_counter() - t0) * 1000))
            if version_ctx is not None:
                vnum, resolved_tag, auto_note, snap_proj = version_ctx
                entry = finalize_export_version(
                    project_dir=project_dir,
                    version_mp4=render_target,
                    project_data=snap_proj,
                    version_num=vnum,
                    tag=resolved_tag,
                    note=str(getattr(args, "note", "") or ""),
                    diff_summary=auto_note,
                    render_stats=stats,
                    make_active=True,
                )
                print(f"[Version] Saved {entry['versionId']}: {entry['filename']} -> active output.mp4")
                return render_target
            return render_target
        finally:
            if tmp_ov_path is not None and tmp_ov_path.exists():
                tmp_ov_path.unlink(missing_ok=True)
            if tmp_stats_path is not None and tmp_stats_path.exists():
                tmp_stats_path.unlink(missing_ok=True)

    cmd = [node_bin, str(RENDER_SCRIPT), "video", "--project", str(project_dir), "--out", str(render_target)]
    if getattr(args, "preset", None):
        cmd += ["--preset", args.preset]
    if getattr(args, "fps", None):
        cmd += ["--fps", str(args.fps)]
    if getattr(args, "aspect", None):
        cmd += ["--aspect", args.aspect]
    if getattr(args, "start", None):
        cmd += ["--start", str(args.start)]
    if getattr(args, "duration", None):
        cmd += ["--duration", str(args.duration)]
    if getattr(args, "concurrency", None):
        cmd += ["--concurrency", str(args.concurrency)]
    if getattr(args, "rebuild", False):
        cmd += ["--rebuild"]
    _append_fx_flags(cmd, args, project_dir)
    if tmp_stats_path is not None:
        cmd += ["--stats-json", str(tmp_stats_path)]

    try:
        subprocess.run(cmd, cwd=str(FRONTEND_DIR), check=True)
        render_stats = None
        stats_file = Path(args.stats_json).resolve() if getattr(args, "stats_json", None) else tmp_stats_path
        if stats_file and stats_file.is_file():
            try:
                render_stats = json.loads(stats_file.read_text(encoding="utf-8"))
            except Exception:
                render_stats = None
        if version_ctx is not None:
            vnum, resolved_tag, auto_note, eff_proj = version_ctx
            entry = finalize_export_version(
                project_dir=project_dir,
                version_mp4=render_target,
                project_data=eff_proj,
                version_num=vnum,
                tag=resolved_tag,
                note=str(getattr(args, "note", "") or ""),
                diff_summary=auto_note,
                render_stats=render_stats,
                make_active=True,
            )
            print(f"[Version] Saved {entry['versionId']}: {entry['filename']} -> active output.mp4")
            return render_target
        return out_mp4
    finally:
        if tmp_stats_path is not None and tmp_stats_path.exists():
            tmp_stats_path.unlink(missing_ok=True)



def main() -> None:
    ensure_runtime_env(ROOT_DIR)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(prog="lcs", description="Lyrics Code Studio CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    # analyze
    p_ana = sub.add_parser("analyze", help="Download/ingest audio, separate vocals, verify lyrics, align & transpile")
    p_ana.add_argument("source", help="URL (TikTok/YouTube/SoundCloud/etc.) or local audio/video file")
    p_ana.add_argument("--project-id", default=None)
    p_ana.add_argument("--lang", choices=["ts", "py"], default="ts")
    p_ana.add_argument("--preset", default="macro-3d-vscode")
    p_ana.add_argument("--aspect", choices=["9:16", "16:9", "1:1"], default="9:16")
    p_ana.add_argument("--fps", type=int, default=30)
    p_ana.add_argument("--lyrics-file", default=None)
    p_ana.add_argument("--whisper-model", default="large-v3-turbo")
    p_ana.add_argument("--language", default=None, help="Force ASR language hint (vi/en)")
    p_ana.add_argument("--fast-no-sep", action="store_true", help="Skip Demucs vocal isolation")
    p_ana.add_argument("--no-stable-ts", action="store_true", help="Skip stable-ts refinement")
    p_ana.add_argument("--trim-start", type=float, default=0.0, help="Trim start offset in seconds before analysis")
    p_ana.add_argument("--trim-duration", type=float, default=None, help="Trim clip duration in seconds before analysis")

    # render
    p_ren = sub.add_parser("render", help="Render final MP4 video with muxed master audio from a project directory")
    p_ren.add_argument("project_dir")
    p_ren.add_argument("--preset", default=None)
    p_ren.add_argument("--fps", type=int, default=None)
    p_ren.add_argument("--aspect", choices=["9:16", "16:9", "1:1"], default=None)
    p_ren.add_argument("--start", type=float, default=0.0)
    p_ren.add_argument("--duration", type=float, default=None)
    p_ren.add_argument("--concurrency", type=int, default=4)
    p_ren.add_argument("--rebuild", action="store_true")
    p_ren.add_argument("--out", default=None)
    _add_fx_cli_args(p_ren)

    # still
    p_st = sub.add_parser("still", help="Render a single PNG inspection frame")
    p_st.add_argument("project_dir")
    p_st.add_argument("--time", type=float, default=2.0)
    p_st.add_argument("--preset", default=None)
    p_st.add_argument("--rebuild", action="store_true")
    p_st.add_argument("--out", default=None)
    _add_fx_cli_args(p_st)

    # build (analyze + render end-to-end)
    p_bld = sub.add_parser("build", help="End-to-end: URL/file -> analyze -> verify -> align -> render MP4")
    p_bld.add_argument("source")
    p_bld.add_argument("--project-id", default=None)
    p_bld.add_argument("--lang", choices=["ts", "py"], default="ts")
    p_bld.add_argument("--preset", default="macro-3d-vscode")
    p_bld.add_argument("--aspect", choices=["9:16", "16:9", "1:1"], default="9:16")
    p_bld.add_argument("--fps", type=int, default=30)
    p_bld.add_argument("--lyrics-file", default=None)
    p_bld.add_argument("--whisper-model", default="large-v3-turbo")
    p_bld.add_argument("--language", default=None)
    p_bld.add_argument("--fast-no-sep", action="store_true")
    p_bld.add_argument("--no-stable-ts", action="store_true")
    p_bld.add_argument("--trim-start", type=float, default=0.0)
    p_bld.add_argument("--trim-duration", type=float, default=None)
    p_bld.add_argument("--start", type=float, default=0.0)
    p_bld.add_argument("--duration", type=float, default=None)
    p_bld.add_argument("--concurrency", type=int, default=4)
    p_bld.add_argument("--rebuild", action="store_true")
    p_bld.add_argument("--out", default=None)
    _add_fx_cli_args(p_bld)

    # studio
    p_srv = sub.add_parser("studio", help="Start the Lyrics Code Studio Web UI & API server")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=6868)
    p_srv.add_argument("--auto-port", action="store_true", help="Automatically select next free port if busy")
    p_srv.add_argument("--open-browser", action="store_true", help="Automatically open the Web Studio URL in default browser")

    # doctor
    p_doc = sub.add_parser("doctor", help="Inspect local Python, Node.js, FFmpeg, GPU, SEEK2MP4, and AI model status")
    p_doc.add_argument("--json", action="store_true", help="Print full JSON diagnostic report")

    # preload-models
    p_pre = sub.add_parser("preload-models", help="Download and cache HTDemucs & faster-whisper weights into runtime/models for offline use")
    p_pre.add_argument("--whisper-model", default="large-v3-turbo", help="faster-whisper model size to pre-download")

    # package
    p_pkg = sub.add_parser("package", help="Build portable source and full-bundle .zip release archives")
    p_pkg.add_argument("--out-dir", default="releases", help="Output directory for zip archives and manifest.json")

    # verify-video
    p_ver = sub.add_parser("verify-video", help="Run 2-layer anti-flash QA verification (timeline monotonicity + decoded MP4 pixel scan)")
    p_ver.add_argument("target", help="Project directory or MP4 file path")
    p_ver.add_argument("--threshold", type=int, default=35, help="Ephemeral bright stroke pixel threshold (default: 35)")
    p_ver.add_argument("--json", action="store_true", help="Print full JSON report")

    # mashup
    p_msh = sub.add_parser("mashup", help="Build a seamless multi-song DSP mashup audio + synced lyrics project (and optionally render MP4)")
    p_msh.add_argument("--spec-json", default=None, help="Path to mashup_spec.json defining tracks and options")
    p_msh.add_argument("--track", action="append", default=[], help="Track spec: source|Title|Artist|start_sec|duration_sec|lrclib_id")
    p_msh.add_argument("--project-id", default=None)
    p_msh.add_argument("--title", default=None)
    p_msh.add_argument("--artist", default=None)
    p_msh.add_argument("--target-bpm", type=float, default=None)
    p_msh.add_argument("--crossfade-beats", type=float, default=None)
    p_msh.add_argument("--lang", choices=["ts", "py"], default=None)
    p_msh.add_argument("--preset", default=None)
    p_msh.add_argument("--aspect", choices=["9:16", "16:9", "1:1"], default=None)
    p_msh.add_argument("--fps", type=int, default=None)
    p_msh.add_argument("--whisper-model", default="large-v3-turbo")
    p_msh.add_argument("--voice-mode", choices=["unified_svc", "dsp_match", "original"], default=None, help="Vocal unification mode (default: unified_svc)")
    p_msh.add_argument("--voice-profile", choices=["male_warm", "female_emotional", "tenor_ballad", "custom"], default=None, help="Target unified singer profile")
    p_msh.add_argument("--reference-voice", default=None, help="Optional path to a custom clean reference vocal WAV/MP3")
    p_msh.add_argument("--key-mode", choices=["single_tonic", "camelot_chain"], default=None, help="Harmonic key unification mode (default: single_tonic)")
    p_msh.add_argument("--render", action="store_true", help="Render final MP4 right after mashup audio & lyrics alignment")
    p_msh.add_argument("--out", default=None)
    p_msh.add_argument("--rebuild", action="store_true")
    p_msh.add_argument("--concurrency", type=int, default=4)
    _add_fx_cli_args(p_msh)

    # versions
    p_ver_cmd = sub.add_parser("versions", help="Manage versioned MP4 exports (v01, v02, v03...) for projects")
    ver_sub = p_ver_cmd.add_subparsers(dest="versions_action", required=True)

    p_vl = ver_sub.add_parser("list", help="List exported video versions for one or all projects")
    p_vl.add_argument("project_id", nargs="?", default=None, help="Optional project ID or path")
    p_vl.add_argument("--json", action="store_true", help="Print JSON output")

    p_va = ver_sub.add_parser("activate", help="Point output.mp4 to an earlier exported version")
    p_va.add_argument("project_id", help="Project ID or directory")
    p_va.add_argument("version_id", help="Version ID (e.g. v01, v02)")
    p_va.add_argument("--restore-config", action="store_true", help="Also restore project.json from that version snapshot")

    p_vr = ver_sub.add_parser("register", help="Register an externally rendered MP4 (e.g. concat output) as the next version")
    p_vr.add_argument("project_id", help="Project ID or directory")
    p_vr.add_argument("mp4_path", help="Path to rendered MP4 file")
    p_vr.add_argument("--tag", default=None, help="Optional tag label")
    p_vr.add_argument("--note", default="", help="Optional note")

    ver_sub.add_parser("backfill", help="Register existing output.mp4 files across all projects as v01")

    args = parser.parse_args()

    if args.command == "analyze":
        proj = run_analyze_pipeline(
            source=args.source,
            projects_root=PROJECTS_DIR,
            cache_dir=CACHE_DIR,
            project_id=args.project_id,
            lang=args.lang,
            preset=args.preset,
            aspect=args.aspect,
            fps=args.fps,
            manual_lyrics_path=Path(args.lyrics_file) if args.lyrics_file else None,
            whisper_model_size=args.whisper_model,
            language_hint=args.language,
            skip_separation=args.fast_no_sep,
            use_stable_ts=not args.no_stable_ts,
            trim_start_sec=args.trim_start,
            trim_duration_sec=args.trim_duration,
        )
        pdir = PROJECTS_DIR / proj["projectId"]
        print(f"\n=== ANALYSIS COMPLETE ===")
        print(f"Project Dir : {pdir}")
        print(f"Title       : {proj['meta']['title']} - {proj['meta']['artist']}")
        print(f"Verified    : {proj['meta']['verifiedLineCount']}/{proj['meta']['totalLineCount']} lines ({proj['meta']['verificationConfidence']}%)")
        print(f"BPM / Lines : {proj['meta']['bpm']} BPM | {len(proj['lines'])} code lines")
        return

    if args.command == "render":
        pdir = Path(args.project_dir).resolve()
        out_mp4 = Path(args.out).resolve() if args.out else pdir / "output.mp4"
        _run_render(args, pdir, out_mp4)
        print(f"Rendered MP4: {out_mp4}")
        return

    if args.command == "still":
        pdir = Path(args.project_dir).resolve()
        out_png = Path(args.out).resolve() if args.out else pdir / f"still_{args.time:.1f}s.png"
        node_bin = find_node(ROOT_DIR) or "node"
        cmd = [node_bin, str(RENDER_SCRIPT), "still", "--project", str(pdir), "--time", str(args.time), "--out", str(out_png)]
        if args.preset:
            cmd += ["--preset", args.preset]
        if args.rebuild:
            cmd += ["--rebuild"]
        _append_fx_flags(cmd, args, pdir)
        subprocess.run(cmd, cwd=str(FRONTEND_DIR), check=True)
        print(f"Rendered Still: {out_png}")
        return

    if args.command == "build":
        proj = run_analyze_pipeline(
            source=args.source,
            projects_root=PROJECTS_DIR,
            cache_dir=CACHE_DIR,
            project_id=args.project_id,
            lang=args.lang,
            preset=args.preset,
            aspect=args.aspect,
            fps=args.fps,
            manual_lyrics_path=Path(args.lyrics_file) if args.lyrics_file else None,
            whisper_model_size=args.whisper_model,
            language_hint=args.language,
            skip_separation=args.fast_no_sep,
            use_stable_ts=not args.no_stable_ts,
            trim_start_sec=args.trim_start,
            trim_duration_sec=args.trim_duration,
        )
        pdir = PROJECTS_DIR / proj["projectId"]
        out_mp4 = Path(args.out).resolve() if args.out else pdir / "output.mp4"
        _run_render(args, pdir, out_mp4)
        print(f"\n=== BUILD COMPLETE ===")
        print(f"Project Dir : {pdir}")
        print(f"Video MP4   : {out_mp4}")
        print(f"Verified    : {proj['meta']['verifiedLineCount']}/{proj['meta']['totalLineCount']} lines ({proj['meta']['verificationConfidence']}%)")
        return

    if args.command == "studio":
        import socket
        import threading
        import time
        import webbrowser
        import uvicorn

        chosen_port = int(args.port)
        if args.auto_port:
            bind_host = "127.0.0.1" if args.host in ("0.0.0.0", "") else args.host
            for cand in range(chosen_port, chosen_port + 50):
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    try:
                        s.bind((bind_host, cand))
                        chosen_port = cand
                        break
                    except OSError:
                        continue

        browser_host = "127.0.0.1" if args.host in ("0.0.0.0", "") else args.host
        studio_url = f"http://{browser_host}:{chosen_port}"
        print(f"\n=== Lyrics Code Studio V3 running at {studio_url} ===")
        if args.open_browser:
            def _open_later() -> None:
                time.sleep(1.2)
                try:
                    webbrowser.open(studio_url)
                except Exception:
                    pass
            threading.Thread(target=_open_later, daemon=True).start()

        uvicorn.run("backend.server:app", host=args.host, port=chosen_port, reload=False)
        return

    if args.command == "doctor":
        rep = collect_doctor_report(ROOT_DIR)
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
            return
        print(f"\n=== LYRICS CODE STUDIO V3 — SYSTEM DOCTOR ===")
        print(f"  OS / CPU    : {rep['os']} {rep['osRelease']} ({rep['arch']}, {rep['cpuCount']} cores)")
        print(f"  Python      : {'OK' if rep['python']['ok'] else 'FAIL'} — {rep['python']['version']} ({rep['python']['executable']})")
        node = rep["node"]
        print(f"  Node.js     : {'OK' if node['ok'] else 'MISSING'} — {node['version'] or 'not found'} (seek2mp4>=22.12: {node['seek2mp4Compatible']})")
        ff = rep["ffmpeg"]
        print(f"  FFmpeg      : {'OK' if ff['ok'] else 'MISSING'} — {ff['version'] or 'not found'}")
        if ff["encoders"]:
            print(f"  H.264 Enc   : {', '.join(ff['encoders'])}")
        yt = rep["ytdlp"]
        print(f"  yt-dlp      : {'OK' if yt['ok'] else 'MISSING'} — {yt['version'] or 'not found'}")
        t = rep["ai"]["torch"]
        ct2 = rep["ai"]["ctranslate2"]
        print(f"  PyTorch/AI  : torch={t['version'] or 'missing'} (device={t['device']}) | ct2_cuda={ct2['cudaDevices']} | whisper={rep['ai']['fasterWhisperInstalled']}")
        ren = rep["renderer"]
        print(f"  SEEK2MP4    : installed={ren['seek2mp4Installed']} ready={ren['seek2mp4Ready']} ver={ren['seek2mp4Version']}")
        print(f"  Web UI/Bdl  : dist={ren['frontendDistBuilt']} | remotionBundle={ren['remotionBundleReady']}")
        om = rep["ai"]["offlineModelsCached"]
        print(f"  Offline AI  : hf={om['huggingface']} | torch={om['torch']} ({om['modelsDir']})")
        print(f"  Projects    : {rep['projects']['count']} ({', '.join(rep['projects']['ids'])})")
        return

    if args.command == "preload-models":
        import os

        models_dir = ROOT_DIR / "runtime" / "models"
        hf_dir = models_dir / "huggingface"
        torch_dir = models_dir / "torch"
        hf_dir.mkdir(parents=True, exist_ok=True)
        torch_dir.mkdir(parents=True, exist_ok=True)
        os.environ["HF_HOME"] = str(hf_dir.resolve())
        os.environ["TORCH_HOME"] = str(torch_dir.resolve())
        print(f"Downloading offline AI models into {models_dir} ...")

        print("[1/2] Caching Demucs htdemucs weights...")
        from demucs.pretrained import get_model
        get_model("htdemucs")

        print(f"[2/2] Caching faster-whisper '{args.whisper_model}' (int8)...")
        from faster_whisper import WhisperModel
        WhisperModel(args.whisper_model, device="cpu", compute_type="int8")

        print("\n=== OFFLINE MODELS READY ===")
        print(f"  TORCH_HOME : {torch_dir}")
        print(f"  HF_HOME    : {hf_dir}")
        return

    if args.command == "package":
        out_dir = Path(args.out_dir)
        if not out_dir.is_absolute():
            out_dir = ROOT_DIR / out_dir
        manifest = build_release_packages(root=ROOT_DIR, out_dir=out_dir)
        print(f"\n=== PACKAGING COMPLETE ({out_dir}) ===")
        for key, info in manifest["packages"].items():
            print(f"  [{key:6s}] {info['filename']} — {info['sizeMB']:.2f} MB ({info['sizeBytes']} bytes)")
            print(f"           SHA256: {info['sha256']}")
        print(f"  Manifest: {out_dir / 'manifest.json'}")
        return

    if args.command == "verify-video":
        from .qa.video_flash_detector import verify_project_or_video

        res = verify_project_or_video(Path(args.target), threshold_px=args.threshold)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(f"\n=== ANTI-FLASH QA REPORT: {res['target']} ===")
            tl = res.get("timeline")
            if tl:
                print(
                    f"  [Layer 1 Timeline] ok={tl['ok']} | steps={tl['checkedSteps']} | "
                    f"lines={tl['lineCount']} | violations={len(tl['violations'])}"
                )
            vid = res.get("video")
            if vid:
                print(
                    f"  [Layer 2 MP4 Scan] ok={vid['ok']} | frames={vid['frames']} @ {vid['fps']}fps | "
                    f"maxEphemeralPx={vid['maxEphemeralPx']} (thresh={vid['thresholdPx']}) | "
                    f"flashes={len(vid['flashes'])}"
                )
                for fl in vid["flashes"][:20]:
                    print(
                        f"    - FLASH frame={fl['frame']:4d} (t={fl['timeSec']:6.3f}s) | "
                        f"eph1={fl['ephemeral1FramePx']}px eph2={fl['ephemeral2FramePx']}px"
                    )
            print(f"  VERDICT: {'PASS (0 flashes)' if res['ok'] else 'FAIL (flashes detected)'}")
        if not res["ok"]:
            sys.exit(1)
        return

    if args.command == "mashup":
        from .pipeline.mashup_builder import MashupTrackSpec, run_mashup_pipeline

        cfg: dict[str, object] = {}
        if args.spec_json:
            cfg = json.loads(Path(args.spec_json).read_text(encoding="utf-8"))

        raw_tracks = list(cfg.get("tracks") or []) if isinstance(cfg.get("tracks"), list) else []
        for entry in args.track or []:
            parts = [p.strip() for p in str(entry).split("|")]
            if len(parts) < 2:
                raise SystemExit(f"Invalid --track format (expected source|Title|Artist|start_sec|duration_sec|lrclib_id): {entry}")
            raw_tracks.append(
                {
                    "source": parts[0],
                    "title": parts[1],
                    "artist": parts[2] if len(parts) > 2 else "",
                    "start_sec": float(parts[3]) if len(parts) > 3 and parts[3] else None,
                    "duration_sec": float(parts[4]) if len(parts) > 4 and parts[4] else 18.0,
                    "lrclib_id": int(parts[5]) if len(parts) > 5 and parts[5] else None,
                }
            )

        specs = [
            MashupTrackSpec(
                source=str(t["source"]),
                title=str(t["title"]),
                artist=str(t.get("artist") or ""),
                lrclib_id=int(t["lrclib_id"]) if t.get("lrclib_id") is not None else None,
                start_sec=float(t["start_sec"]) if t.get("start_sec") is not None else None,
                duration_sec=float(t.get("duration_sec") or 18.0),
                anchor_lyrics=list(t.get("anchor_lyrics") or []),
            )
            for t in raw_tracks
        ]
        title = str(args.title or cfg.get("title") or "Mashup Lyrics Code")
        explicit_pid = args.project_id or cfg.get("project_id")
        pid = resolve_clean_project_id(
            title,
            projects_root=PROJECTS_DIR,
            explicit_id=str(explicit_pid) if explicit_pid else None,
            create_new=not bool(explicit_pid),
        )
        artist = str(args.artist or cfg.get("artist") or "Lyrics Code Studio V4.1")
        target_bpm = float(args.target_bpm if args.target_bpm is not None else (cfg.get("target_bpm") or 132.0))
        xfade_beats = float(args.crossfade_beats if args.crossfade_beats is not None else (cfg.get("crossfade_beats") or 4.0))
        lang = str(args.lang or cfg.get("lang") or "ts")
        preset = str(args.preset or cfg.get("preset") or "macro-3d-vscode")
        aspect = str(args.aspect or cfg.get("aspect") or "9:16")
        fps = int(args.fps if args.fps is not None else (cfg.get("fps") or 60))
        visual_mode = str(args.visual_mode or cfg.get("visual_mode") or "code3d")
        voice_mode = str(args.voice_mode or cfg.get("voice_mode") or "unified_svc")
        voice_profile = str(args.voice_profile or cfg.get("voice_profile") or "male_warm")
        reference_voice = str(args.reference_voice or cfg.get("reference_voice") or "") or None
        key_mode = str(args.key_mode or cfg.get("key_mode") or "single_tonic")

        proj = run_mashup_pipeline(
            specs=specs,
            projects_root=PROJECTS_DIR,
            cache_dir=CACHE_DIR,
            project_id=pid,
            title=title,
            artist=artist,
            target_bpm=target_bpm,
            crossfade_beats=xfade_beats,
            lang=lang,
            preset=preset,
            aspect=aspect,
            fps=fps,
            whisper_model_size=args.whisper_model,
            visual_mode=visual_mode,
            voice_mode=voice_mode,
            voice_profile=voice_profile,
            reference_voice=reference_voice,
            key_mode=key_mode,
        )
        pdir = PROJECTS_DIR / proj["projectId"]
        rep = json.loads((pdir / "mashup_report.json").read_text(encoding="utf-8"))
        print(f"\n=== MASHUP COMPLETE ===")
        print(f"Project Dir : {pdir}")
        print(f"Duration    : {rep['durationSec']}s | {rep['integratedLufs']} LUFS | peak={rep['peakDbtp']} dBTP")
        print(f"Verified    : {rep['verifiedLines']}/{rep['totalLines']} lines")
        if args.render:
            out_mp4 = Path(args.out).resolve() if args.out else pdir / "output.mp4"
            args.preset = preset
            args.fps = fps
            args.aspect = aspect
            args.start = 0.0
            args.duration = None
            args.visual_mode = visual_mode
            rendered = _run_render(args, pdir, out_mp4)
            print(f"Rendered MP4: {rendered}")
        return

    if args.command == "versions":
        def _resolve_proj_dir(raw_id: str) -> Path:
            cand = Path(raw_id)
            if cand.is_dir():
                return cand.resolve()
            return (PROJECTS_DIR / raw_id).resolve()

        if args.versions_action == "backfill":
            rows = backfill_all_projects(PROJECTS_DIR)
            print(f"\n=== VERSION BACKFILL ({len(rows)} projects) ===")
            for r in rows:
                print(f"  [{r['status']:14s}] {r['projectId']} -> {r['activeVersion']} | {r['filename']}")
            return

        if args.versions_action == "list":
            targets = [_resolve_proj_dir(args.project_id)] if args.project_id else sorted(
                p for p in PROJECTS_DIR.iterdir() if p.is_dir() and (p / "project.json").exists()
            )
            payload = [list_project_versions(t) for t in targets]
            if args.json:
                print(json.dumps(payload[0] if args.project_id else payload, ensure_ascii=False, indent=2))
                return
            for info in payload:
                print(f"\n=== {info['projectId']} ({info['versionCount']} version(s), active={info['activeVersion']}) ===")
                if not info["versions"]:
                    print("  (Chưa có video xuất nào)")
                for v in info["versions"]:
                    mark = "*ACTIVE*" if v["isActive"] else "        "
                    desc = v.get("note") or v.get("diffSummary") or ""
                    print(f"  {mark} {v['versionId']} | {v['sizeMB']:6.2f} MB | {v['createdAt']} | {v['filename']}")
                    if desc:
                        print(f"           -> {desc}")
            return

        if args.versions_action == "activate":
            pdir = _resolve_proj_dir(args.project_id)
            res = activate_project_version(pdir, args.version_id, restore_project_json=bool(args.restore_config))
            print(f"Activated {res['activeVersion']} ({res['filename']}) for {res['projectId']} | restoredConfig={res['restoredConfig']}")
            return

        if args.versions_action == "register":
            pdir = _resolve_proj_dir(args.project_id)
            mp4_src = Path(args.mp4_path).resolve()
            entry = register_external_render(pdir, mp4_src, tag=args.tag, note=args.note)
            print(f"Registered {entry['versionId']}: {entry['filename']} ({entry['sizeMB']:.2f} MB) -> active output.mp4")
            return


if __name__ == "__main__":
    main()
