from __future__ import annotations

import hashlib
import json
import os
import time
import zipfile
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
ARCHIVE_ROOT = "lyrics-code-studio"

SOURCE_FILENAME = "lyrics-code-studio-v2-source.zip"
FULL_FILENAME = "lyrics-code-studio-v2-full-bundle.zip"

TOP_LEVEL_FILES = [
    "lcs",
    "lcs.bat",
    "setup.sh",
    "setup.bat",
    "run_studio.sh",
    "run_studio.bat",
    "CHAY_NGAY_WINDOWS.bat",
    "CLONE_VAO_D_PROJECT_AI.bat",
    "TAI_MODEL_OFFLINE.bat",
    "KIEM_TRA_HE_THONG.bat",
    "CHAY_NGAY_MAC.command",
    "requirements.txt",
    "Dockerfile",
    "docker-compose.yml",
    ".gitignore",
    ".gitattributes",
    "README.md",
    "HUONG_DAN_CHAY_LOCAL.md",
]

EXECUTABLE_FILES = {"lcs", "setup.sh", "run_studio.sh", "CHAY_NGAY_MAC.command"}

EXCLUDED_DIRS = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    ".remotion-bundle",
    ".vite",
    ".cache",
    ".venv",
    "releases",
    "runtime",
}

EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".pyd"}

LIGHT_PROJECT_FILES = [
    "project.json",
    "meta.json",
    "verification_report.json",
    "lyrics_verified.lrc",
    "lyrics_verified.srt",
    "chorus_verified.txt",
    "beats.json",
    "aligned_segments.json",
    "render_stats.json",
]


def _sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def _sanitize_meta_bytes(meta_path: Path) -> bytes:
    """Ensure packaged meta.json stores portable relative paths."""
    data = json.loads(meta_path.read_text(encoding="utf-8"))
    if "master_audio_path" in data:
        data["master_audio_path"] = "master_audio.wav"
    if "analysis_16k_path" in data:
        data["analysis_16k_path"] = "analysis_16k.wav"
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _normalize_script_bytes(src: Path, data: bytes) -> bytes:
    suf = src.suffix.lower()
    if suf == ".bat":
        text = data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
        return text.encode("utf-8")
    if suf in {".sh", ".command"} or src.name == "lcs":
        text = data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        return text.encode("utf-8")
    return data


def _write_file_to_zip(zf: zipfile.ZipFile, src: Path, arcname: str, executable: bool = False) -> None:
    st = src.stat()
    dt = time.localtime(st.st_mtime)[:6]
    if dt[0] < 1980:
        dt = (2026, 1, 1, 0, 0, 0)
    zi = zipfile.ZipInfo(filename=arcname, date_time=dt)
    zi.compress_type = zipfile.ZIP_DEFLATED
    mode = 0o100755 if executable else 0o100644
    zi.external_attr = mode << 16
    zi.create_system = 3  # Unix permissions respected on unzip
    payload = _normalize_script_bytes(src, src.read_bytes())
    zf.writestr(zi, payload)


def _write_bytes_to_zip(zf: zipfile.ZipFile, data: bytes, arcname: str, mtime: float | None = None) -> None:
    dt = time.localtime(mtime or time.time())[:6]
    if dt[0] < 1980:
        dt = (2026, 1, 1, 0, 0, 0)
    zi = zipfile.ZipInfo(filename=arcname, date_time=dt)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = 0o100644 << 16
    zi.create_system = 3
    zf.writestr(zi, data)


def _walk_dir_into_zip(zf: zipfile.ZipFile, root: Path, base_dir: Path) -> None:
    if not base_dir.exists():
        return
    for cur_root, dirnames, filenames in os.walk(base_dir):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS)
        cur_path = Path(cur_root)
        for fname in sorted(filenames):
            if fname in {".DS_Store", "Thumbs.db", ".seek2mp4-setup.json"}:
                continue
            fpath = cur_path / fname
            if fpath.suffix.lower() in EXCLUDED_SUFFIXES:
                continue
            rel = fpath.relative_to(root).as_posix()
            arcname = f"{ARCHIVE_ROOT}/{rel}"
            is_exec = rel in EXECUTABLE_FILES or (os.access(fpath, os.X_OK) and fpath.suffix in {".sh", ".command"})
            _write_file_to_zip(zf, fpath, arcname, executable=is_exec)


def _add_projects_to_zip(zf: zipfile.ZipFile, root: Path, include_media: bool) -> list[str]:
    projects_dir = root / "projects"
    if not projects_dir.exists():
        return []
    bench_file = projects_dir / "seek2mp4_benchmark_report.json"
    if bench_file.is_file():
        _write_file_to_zip(zf, bench_file, f"{ARCHIVE_ROOT}/projects/seek2mp4_benchmark_report.json")
    included_ids: list[str] = []
    for pdir in sorted(p for p in projects_dir.iterdir() if p.is_dir() and (p / "project.json").exists()):
        included_ids.append(pdir.name)
        rel_proj = pdir.relative_to(root).as_posix()
        for fname in LIGHT_PROJECT_FILES:
            fpath = pdir / fname
            if not fpath.exists():
                continue
            arcname = f"{ARCHIVE_ROOT}/{rel_proj}/{fname}"
            if fname == "meta.json":
                _write_bytes_to_zip(zf, _sanitize_meta_bytes(fpath), arcname, mtime=fpath.stat().st_mtime)
            else:
                _write_file_to_zip(zf, fpath, arcname)

        if include_media:
            for media_name in ("output.mp4", "master_audio.wav"):
                mpath = pdir / media_name
                if mpath.exists():
                    arcname = f"{ARCHIVE_ROOT}/{rel_proj}/{media_name}"
                    _write_file_to_zip(zf, mpath, arcname)
            src_sub = pdir / "source"
            if src_sub.exists():
                for spath in sorted(src_sub.iterdir()):
                    if spath.is_file() and spath.name not in {".DS_Store", "Thumbs.db"}:
                        arcname = f"{ARCHIVE_ROOT}/{rel_proj}/source/{spath.name}"
                        _write_file_to_zip(zf, spath, arcname)
    return included_ids


def _build_single_zip(root: Path, out_zip: Path, include_media: bool) -> tuple[dict[str, Any], list[str]]:
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = out_zip.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp_zip, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for fname in TOP_LEVEL_FILES:
            fpath = root / fname
            if fpath.exists():
                _write_file_to_zip(
                    zf,
                    fpath,
                    f"{ARCHIVE_ROOT}/{fname}",
                    executable=fname in EXECUTABLE_FILES,
                )

        for subdir in ("backend", "frontend", "tests"):
            _walk_dir_into_zip(zf, root, root / subdir)

        project_ids = _add_projects_to_zip(zf, root, include_media=include_media)

    tmp_zip.replace(out_zip)
    size_bytes = out_zip.stat().st_size
    info = {
        "kind": "full" if include_media else "source",
        "filename": out_zip.name,
        "path": str(out_zip),
        "sizeBytes": size_bytes,
        "sizeMB": round(size_bytes / (1024 * 1024), 2),
        "sha256": _sha256_file(out_zip),
        "downloadUrl": f"/api/download/{'full' if include_media else 'source'}",
    }
    return info, project_ids


def build_release_packages(root: Path = ROOT_DIR, out_dir: Path | None = None) -> dict[str, Any]:
    """Create portable source and full-bundle zip archives and write manifest.json."""
    target_dir = out_dir or (root / "releases")
    target_dir.mkdir(parents=True, exist_ok=True)

    source_info, project_ids = _build_single_zip(root, target_dir / SOURCE_FILENAME, include_media=False)
    full_info, _ = _build_single_zip(root, target_dir / FULL_FILENAME, include_media=True)

    manifest = {
        "name": "Lyrics Code Studio V3",
        "version": "3.0.0",
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "projectsCount": len(project_ids),
        "projectIds": project_ids,
        "packages": {
            "source": {k: v for k, v in source_info.items() if k != "path"},
            "full": {k: v for k, v in full_info.items() if k != "path"},
        },
    }
    (target_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest
