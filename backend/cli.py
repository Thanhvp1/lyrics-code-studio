from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from pathlib import Path

from .packager import build_release_packages
from .pipeline.foley_sfx import render_project_foley
from .pipeline.orchestrator import run_analyze_pipeline
from .runtime_env import collect_doctor_report, ensure_runtime_env, find_node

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
    parser.add_argument("--stats-json", default=None, help="Write structured render timing telemetry to JSON file")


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


def _run_render(args: argparse.Namespace, project_dir: Path, out_mp4: Path) -> None:
    node_bin = find_node(ROOT_DIR) or "node"
    cmd = [node_bin, str(RENDER_SCRIPT), "video", "--project", str(project_dir), "--out", str(out_mp4)]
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
    subprocess.run(cmd, cwd=str(FRONTEND_DIR), check=True)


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


if __name__ == "__main__":
    main()
