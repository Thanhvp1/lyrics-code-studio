from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
_MIN_SEEK2MP4_NODE = (22, 12)
_DLL_DIR_HANDLES: list[Any] = []
_DLL_DIR_PATHS: set[str] = set()


def _register_windows_cuda_dlls(root_dir: Path = ROOT_DIR) -> list[str]:
    """Ensure PyTorch/NVIDIA CUDA DLL folders are on PATH and registered with Windows loader for CTranslate2."""
    candidate_roots = [
        Path(sys.executable).resolve().parent.parent / "Lib" / "site-packages",
        root_dir / ".venv" / "Lib" / "site-packages",
        root_dir / "runtime" / "python" / "Lib" / "site-packages",
    ]
    found_dirs: list[str] = []
    seen: set[Path] = set()
    for sp in candidate_roots:
        if not sp.is_dir():
            continue
        dll_candidates = [sp / "torch" / "lib"]
        nvidia_root = sp / "nvidia"
        if nvidia_root.is_dir():
            dll_candidates.extend(sorted(nvidia_root.glob("*/bin")))
        for d in dll_candidates:
            if not d.is_dir():
                continue
            resolved = d.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            _prepend_path(resolved)
            d_str = str(resolved)
            found_dirs.append(d_str)
            if os.name == "nt" and hasattr(os, "add_dll_directory") and d_str not in _DLL_DIR_PATHS:
                try:
                    _DLL_DIR_HANDLES.append(os.add_dll_directory(d_str))
                    _DLL_DIR_PATHS.add(d_str)
                except OSError:
                    pass
    return found_dirs


def _exe(name: str) -> str:
    return f"{name}.exe" if os.name == "nt" else name


def _prepend_path(dir_path: Path) -> None:
    if not dir_path.is_dir():
        return
    p_str = str(dir_path.resolve())
    cur = os.environ.get("PATH", "")
    parts = cur.split(os.pathsep) if cur else []
    if p_str not in parts:
        os.environ["PATH"] = os.pathsep.join([p_str, *parts]) if parts else p_str


def _find_in_candidates(candidates: list[Path], fallback_cmd: str) -> str | None:
    for cand in candidates:
        if cand.is_file():
            return str(cand.resolve())
    found = shutil.which(fallback_cmd)
    return str(Path(found).resolve()) if found else None


def find_ffmpeg(root_dir: Path = ROOT_DIR) -> str | None:
    return _find_in_candidates(
        [
            root_dir / "runtime" / "ffmpeg" / _exe("ffmpeg"),
            root_dir / "runtime" / "ffmpeg" / "bin" / _exe("ffmpeg"),
            root_dir / "runtime" / "ffmpeg" / "ffmpeg",
            root_dir / "runtime" / "ffmpeg" / "bin" / "ffmpeg",
        ],
        "ffmpeg",
    )


def find_ffprobe(root_dir: Path = ROOT_DIR) -> str | None:
    return _find_in_candidates(
        [
            root_dir / "runtime" / "ffmpeg" / _exe("ffprobe"),
            root_dir / "runtime" / "ffmpeg" / "bin" / _exe("ffprobe"),
            root_dir / "runtime" / "ffmpeg" / "ffprobe",
            root_dir / "runtime" / "ffmpeg" / "bin" / "ffprobe",
        ],
        "ffprobe",
    )


def find_node(root_dir: Path = ROOT_DIR) -> str | None:
    return _find_in_candidates(
        [
            root_dir / "runtime" / "node" / _exe("node"),
            root_dir / "runtime" / "node" / "bin" / _exe("node"),
            root_dir / "runtime" / "node" / "node",
            root_dir / "runtime" / "node" / "bin" / "node",
        ],
        "node",
    )


def find_ytdlp(root_dir: Path = ROOT_DIR) -> str | None:
    return _find_in_candidates(
        [
            root_dir / "runtime" / "ffmpeg" / _exe("yt-dlp"),
            root_dir / ".venv" / "Scripts" / "yt-dlp.exe",
            root_dir / ".venv" / "bin" / "yt-dlp",
            root_dir / "runtime" / "python" / "Scripts" / "yt-dlp.exe",
        ],
        "yt-dlp",
    )


def ensure_runtime_env(root_dir: Path = ROOT_DIR) -> dict[str, str]:
    """Configure UTF-8 stdio, portable runtime/ tool paths, and offline model caches."""
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")

    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass

    for rel in (
        Path("runtime") / "ffmpeg",
        Path("runtime") / "ffmpeg" / "bin",
        Path("runtime") / "node",
        Path("runtime") / "node" / "bin",
        Path(".venv") / "Scripts",
        Path(".venv") / "bin",
    ):
        _prepend_path(root_dir / rel)

    resolved: dict[str, str] = {}
    ffmpeg_bin = find_ffmpeg(root_dir)
    ffprobe_bin = find_ffprobe(root_dir)
    node_bin = find_node(root_dir)
    if ffmpeg_bin:
        os.environ.setdefault("LCS_FFMPEG_BIN", ffmpeg_bin)
        resolved["ffmpeg"] = ffmpeg_bin
    if ffprobe_bin:
        os.environ.setdefault("LCS_FFPROBE_BIN", ffprobe_bin)
        resolved["ffprobe"] = ffprobe_bin
    if node_bin:
        resolved["node"] = node_bin

    cuda_dll_dirs = _register_windows_cuda_dlls(root_dir)
    if cuda_dll_dirs:
        resolved["cuda_dll_dir"] = cuda_dll_dirs[0]

    models_root = root_dir / "runtime" / "models"
    if models_root.is_dir():
        hf_dir = models_root / "huggingface"
        torch_dir = models_root / "torch"
        if hf_dir.is_dir() and any(hf_dir.iterdir()):
            os.environ.setdefault("HF_HOME", str(hf_dir.resolve()))
            resolved["hf_home"] = os.environ["HF_HOME"]
        if torch_dir.is_dir() and any(torch_dir.iterdir()):
            os.environ.setdefault("TORCH_HOME", str(torch_dir.resolve()))
            resolved["torch_home"] = os.environ["TORCH_HOME"]

    return resolved


def resolve_seek2mp4_state_candidates(frontend_dir: Path) -> list[Path]:
    """Return cross-platform seek2mp4 setup state JSON candidates matching setup.js."""
    candidates: list[Path] = []
    env_state = os.environ.get("SEEK2MP4_SETUP_STATE")
    if env_state:
        candidates.append(Path(env_state))

    pkg_dir = frontend_dir / "node_modules" / "seek2mp4"
    key: str | None = None
    if pkg_dir.exists():
        raw_key = str(pkg_dir.resolve()).lower().encode("utf-8")
        key = hashlib.sha256(raw_key).hexdigest()[:12]

    candidates.append(frontend_dir / ".seek2mp4-setup.json")
    candidates.append(pkg_dir / ".seek2mp4-setup.json")

    state_dirs: list[Path] = []
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        state_dirs.append(Path(local_app_data) / "seek2mp4")
    if os.name == "nt":
        state_dirs.append(Path.home() / "AppData" / "Local" / "seek2mp4")

    xdg_state = os.environ.get("XDG_STATE_HOME")
    if xdg_state:
        state_dirs.append(Path(xdg_state) / "seek2mp4")
    state_dirs.append(Path.home() / ".local" / "state" / "seek2mp4")

    seen_dirs: set[Path] = set()
    for sdir in state_dirs:
        if sdir in seen_dirs:
            continue
        seen_dirs.add(sdir)
        if key:
            candidates.append(sdir / f"setup-{key}.json")
        if sdir.is_dir():
            try:
                recent = sorted(sdir.glob("setup-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
                candidates.extend(recent)
            except OSError:
                continue

    dedup: list[Path] = []
    seen_files: set[str] = set()
    for cand in candidates:
        s = str(cand)
        if s not in seen_files:
            seen_files.add(s)
            dedup.append(cand)
    return dedup


def _parse_node_version(version_str: str) -> tuple[int, int, int] | None:
    m = re.search(r"v?(\d+)\.(\d+)\.(\d+)", version_str or "")
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _probe_cmd_version(cmd: list[str]) -> str | None:
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if res.returncode == 0:
            line = (res.stdout or res.stderr).strip().splitlines()
            return line[0].strip() if line else ""
    except Exception:
        pass
    return None


def _probe_ffmpeg_encoders(ffmpeg_bin: str | None) -> list[str]:
    if not ffmpeg_bin:
        return []
    try:
        res = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        txt = res.stdout or ""
        return [
            enc
            for enc in ("h264_nvenc", "h264_videotoolbox", "h264_qsv", "h264_amf", "libx264")
            if re.search(rf"\b{enc}\b", txt)
        ]
    except Exception:
        return []


def _check_dir_nonempty(p: Path) -> bool:
    return p.is_dir() and any(p.iterdir())


def collect_doctor_report(root_dir: Path = ROOT_DIR) -> dict[str, Any]:
    """Inspect local laptop environment, binaries, GPU acceleration, renderers, and model cache."""
    ensure_runtime_env(root_dir)
    frontend_dir = root_dir / "frontend"
    projects_dir = root_dir / "projects"

    node_bin = find_node(root_dir)
    node_ver_raw = _probe_cmd_version([node_bin, "--version"]) if node_bin else None
    node_tuple = _parse_node_version(node_ver_raw or "")
    node_seek_ok = bool(node_tuple and (node_tuple[0], node_tuple[1]) >= _MIN_SEEK2MP4_NODE)

    ffmpeg_bin = find_ffmpeg(root_dir)
    ffprobe_bin = find_ffprobe(root_dir)
    ffmpeg_ver = _probe_cmd_version([ffmpeg_bin, "-hide_banner", "-version"]) if ffmpeg_bin else None
    hw_encoders = _probe_ffmpeg_encoders(ffmpeg_bin)

    ytdlp_bin = find_ytdlp(root_dir)
    ytdlp_ver = _probe_cmd_version([ytdlp_bin, "--version"]) if ytdlp_bin else None

    torch_info: dict[str, Any] = {"installed": False, "version": None, "cuda": False, "mps": False, "device": "cpu"}
    try:
        import torch  # type: ignore

        cuda_ok = bool(torch.cuda.is_available())
        mps_ok = bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())
        torch_info = {
            "installed": True,
            "version": str(torch.__version__),
            "cuda": cuda_ok,
            "cudaDevice": str(torch.cuda.get_device_name(0)) if cuda_ok else None,
            "mps": mps_ok,
            "device": "cuda" if cuda_ok else ("mps" if mps_ok else "cpu"),
        }
    except Exception:
        pass

    ct2_info: dict[str, Any] = {"installed": False, "cudaDevices": 0}
    try:
        import ctranslate2  # type: ignore

        ct2_info = {
            "installed": True,
            "version": getattr(ctranslate2, "__version__", None),
            "cudaDevices": int(ctranslate2.get_cuda_device_count()),
        }
    except Exception:
        pass

    whisper_installed = False
    try:
        import faster_whisper  # type: ignore  # noqa: F401

        whisper_installed = True
    except Exception:
        pass

    # seek2mp4 status (lightweight, zero subprocess launch)
    seek_pkg = frontend_dir / "node_modules" / "seek2mp4" / "package.json"
    seek_installed = seek_pkg.exists()
    seek_version = None
    if seek_installed:
        try:
            import json

            seek_version = json.loads(seek_pkg.read_text(encoding="utf-8")).get("version")
        except Exception:
            pass
    seek_state_path = None
    for cand in resolve_seek2mp4_state_candidates(frontend_dir):
        if cand.exists():
            try:
                import json

                parsed = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(parsed, dict) and parsed.get("packageVersion") == seek_version:
                    seek_state_path = str(cand)
                    break
            except Exception:
                continue

    project_ids = []
    if projects_dir.is_dir():
        project_ids = sorted(
            p.name for p in projects_dir.iterdir() if p.is_dir() and (p / "project.json").exists()
        )

    models_dir = root_dir / "runtime" / "models"
    local_hf_ready = _check_dir_nonempty(models_dir / "huggingface")
    local_torch_ready = _check_dir_nonempty(models_dir / "torch")

    return {
        "os": platform.system(),
        "osRelease": platform.release(),
        "arch": platform.machine(),
        "cpuCount": os.cpu_count() or 1,
        "rootDir": str(root_dir),
        "python": {
            "version": platform.python_version(),
            "executable": sys.executable,
            "ok": sys.version_info >= (3, 10),
        },
        "node": {
            "path": node_bin,
            "version": node_ver_raw,
            "ok": node_tuple is not None and node_tuple[0] >= 20,
            "seek2mp4Compatible": node_seek_ok,
        },
        "ffmpeg": {
            "path": ffmpeg_bin,
            "ffprobePath": ffprobe_bin,
            "version": ffmpeg_ver,
            "encoders": hw_encoders,
            "ok": bool(ffmpeg_bin and ffprobe_bin),
        },
        "ytdlp": {
            "path": ytdlp_bin,
            "version": ytdlp_ver,
            "ok": bool(ytdlp_bin),
        },
        "ai": {
            "torch": torch_info,
            "ctranslate2": ct2_info,
            "fasterWhisperInstalled": whisper_installed,
            "offlineModelsCached": {
                "huggingface": local_hf_ready,
                "torch": local_torch_ready,
                "modelsDir": str(models_dir),
            },
        },
        "renderer": {
            "seek2mp4Installed": seek_installed,
            "seek2mp4Ready": bool(seek_installed and seek_state_path),
            "seek2mp4Version": seek_version,
            "seek2mp4StatePath": seek_state_path,
            "remotionInstalled": (frontend_dir / "node_modules" / "@remotion" / "renderer" / "package.json").exists(),
            "frontendDistBuilt": (frontend_dir / "dist" / "index.html").exists(),
            "remotionBundleReady": (frontend_dir / ".remotion-bundle" / "index.html").exists(),
        },
        "projects": {
            "count": len(project_ids),
            "ids": project_ids,
        },
    }
