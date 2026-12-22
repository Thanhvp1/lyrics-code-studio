from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..runtime_env import ensure_runtime_env, find_ffmpeg, find_ffprobe, find_ytdlp
from .models import MediaInfo


def _parse_ytdlp_json(stdout: str) -> dict[str, Any]:
    """Inherited from averygan/reclip: handle extractors emitting multiple JSON lines."""
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        return json.loads(line)
    raise ValueError("yt-dlp returned no JSON metadata")


def _sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def _probe_duration_ms(path: Path) -> int:
    ffprobe_bin = find_ffprobe() or "ffprobe"
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    return int(round(float(res.stdout.strip()) * 1000))


def _extract_hashtags(text: str) -> list[str]:
    if not text:
        return []
    raw_tags = re.findall(r"#([0-9A-Za-zÀ-ỹ_]+)", text)
    seen: set[str] = set()
    out: list[str] = []
    for tag in raw_tags:
        low = tag.lower()
        if low not in seen:
            seen.add(low)
            out.append(tag)
    return out


def _read_subtitle_files(sub_dir: Path) -> list[str]:
    lines: list[str] = []
    for p in sorted(sub_dir.glob("*.vtt")) + sorted(sub_dir.glob("*.srt")):
        try:
            content = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for ln in content.splitlines():
            s = ln.strip()
            if (
                not s
                or s.startswith("WEBVTT")
                or s.startswith("Kind:")
                or s.startswith("Language:")
                or "-->" in s
                or s.isdigit()
            ):
                continue
            s = re.sub(r"<[^>]+>", "", s).strip()
            if s and (not lines or lines[-1] != s):
                lines.append(s)
    return lines


def _extract_wav(
    input_media: Path,
    out_wav: Path,
    sample_rate: int,
    channels: int,
    trim_start_sec: float = 0.0,
    trim_duration_sec: float | None = None,
) -> None:
    ffmpeg_bin = find_ffmpeg() or "ffmpeg"
    cmd = [ffmpeg_bin, "-y"]
    if trim_start_sec and trim_start_sec > 0:
        cmd += ["-ss", f"{trim_start_sec:.3f}"]
    cmd += ["-i", str(input_media)]
    if trim_duration_sec is not None and trim_duration_sec > 0:
        cmd += ["-t", f"{trim_duration_sec:.3f}"]
    af_filters: list[str] = []
    if (trim_start_sec and trim_start_sec > 0) or (trim_duration_sec is not None and trim_duration_sec > 0):
        af_filters.append("afade=t=in:st=0:d=0.18")
        if trim_duration_sec is not None and trim_duration_sec > 2.0:
            af_filters.append(f"afade=t=out:st={trim_duration_sec - 0.45:.3f}:d=0.45")
    if af_filters:
        cmd += ["-af", ",".join(af_filters)]
    cmd += [
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        str(sample_rate),
        "-ac",
        str(channels),
        str(out_wav),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg WAV extraction failed: {res.stderr[-800:]}")


def _ytdlp_bin() -> str:
    return find_ytdlp() or "yt-dlp"


_GENERIC_SOUND_MARKERS = ("âm thanh gốc", "original sound", "nhạc nền")


def clean_generic_metadata(track: str, artist: str, title: str) -> tuple[str, str]:
    """Strip generic TikTok sound labels so they don't pollute lyric search queries."""
    t_out = (track or "").strip()
    a_out = (artist or "").strip()
    low_track = t_out.lower()
    if any(g in low_track for g in _GENERIC_SOUND_MARKERS):
        t_out = ""
        a_out = ""
    if not t_out and title:
        low_title = title.lower()
        if not any(g in low_title for g in _GENERIC_SOUND_MARKERS):
            t_out = title.strip()
    return t_out, a_out


def ingest_media(
    source: str,
    project_dir: Path,
    trim_start_sec: float = 0.0,
    trim_duration_sec: float | None = None,
) -> MediaInfo:
    """Download media from URL (via yt-dlp, adapted from reclip) or load local file,
    optionally trim to a section, then normalize to 48kHz stereo master_audio.wav and 16kHz mono analysis_16k.wav.
    """
    project_dir.mkdir(parents=True, exist_ok=True)
    src_dir = project_dir / "source"
    src_dir.mkdir(parents=True, exist_ok=True)

    master_wav = project_dir / "master_audio.wav"
    analysis_16k = project_dir / "analysis_16k.wav"
    meta_path = project_dir / "meta.json"

    # Reuse cached ingested audio if source AND trim bounds match
    if master_wav.exists() and analysis_16k.exists() and meta_path.exists():
        try:
            existing = json.loads(meta_path.read_text(encoding="utf-8"))
            cached_start = float(existing.get("trim_start_sec", 0.0) or 0.0)
            cached_dur = existing.get("trim_duration_sec")
            if (
                existing.get("source") == source
                and abs(cached_start - float(trim_start_sec or 0.0)) < 0.01
                and (
                    (cached_dur is None and trim_duration_sec is None)
                    or (cached_dur is not None and trim_duration_sec is not None and abs(float(cached_dur) - float(trim_duration_sec)) < 0.01)
                )
            ):
                t_clean, a_clean = clean_generic_metadata(
                    str(existing.get("track") or ""),
                    str(existing.get("artist") or ""),
                    str(existing.get("title") or ""),
                )
                existing["track"] = t_clean
                existing["artist"] = a_clean
                existing["master_audio_path"] = str(master_wav)
                existing["analysis_16k_path"] = str(analysis_16k)
                existing.pop("trim_start_sec", None)
                existing.pop("trim_duration_sec", None)
                return MediaInfo(**existing)
        except Exception:
            pass

    is_url = source.startswith(("http://", "https://", "ytsearch", "scsearch"))
    title = ""
    artist = ""
    track = ""
    description = ""
    uploader = ""
    source_url: str | None = source if is_url else None
    raw_media_path: Path | None = None
    embedded_subs: list[str] = []

    if is_url:
        ensure_runtime_env()
        ytdlp = _ytdlp_bin()
        ffmpeg_bin = find_ffmpeg()
        ff_loc_args = ["--ffmpeg-location", str(Path(ffmpeg_bin).parent)] if ffmpeg_bin and Path(ffmpeg_bin).exists() else []
        # Reuse already downloaded raw media if same source exists
        existing_raw = [
            p
            for p in src_dir.iterdir()
            if p.is_file()
            and p.name.startswith("raw.")
            and p.suffix.lower() not in {".vtt", ".srt", ".json", ".part", ".ytdl"}
        ]
        info_file = src_dir / "ytdlp_info.json"
        if existing_raw and info_file.exists():
            info = json.loads(info_file.read_text(encoding="utf-8"))
            if info.get("_lcs_source") == source:
                raw_media_path = sorted(existing_raw, key=lambda p: p.stat().st_size, reverse=True)[0]
                embedded_subs = _read_subtitle_files(src_dir)
                title = str(info.get("title") or "").strip()
                track = str(info.get("track") or "").strip()
                artist = str(info.get("artist") or info.get("creator") or "").strip()
                description = str(info.get("description") or "").strip()
                uploader = str(info.get("uploader") or info.get("channel") or "").strip()
                source_url = str(info.get("webpage_url") or source)

        if raw_media_path is None:
            info_cmd = [ytdlp, *ff_loc_args, "--js-runtimes", "node", "--no-playlist", "-j", "--skip-download", source]
            info_res = subprocess.run(info_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
            if info_res.returncode != 0:
                raise RuntimeError(f"yt-dlp metadata fetch failed: {info_res.stderr.strip()[-500:]}")
            info = _parse_ytdlp_json(info_res.stdout)
            info["_lcs_source"] = source

            title = str(info.get("title") or "").strip()
            track = str(info.get("track") or "").strip()
            artist = str(info.get("artist") or info.get("creator") or "").strip()
            description = str(info.get("description") or "").strip()
            uploader = str(info.get("uploader") or info.get("channel") or "").strip()
            source_url = str(info.get("webpage_url") or source)

            # Download best audio + optional subtitles
            out_tmpl = str(src_dir / "raw.%(ext)s")
            dl_cmd = [
                ytdlp,
                *ff_loc_args,
                "--js-runtimes",
                "node",
                "--no-playlist",
                "-f",
                "bestaudio/best",
                "--write-subs",
                "--write-auto-subs",
                "--sub-langs",
                "vi.*,en.*",
                "--sub-format",
                "vtt/srt/best",
                "-o",
                out_tmpl,
                source,
            ]
            dl_res = subprocess.run(dl_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
            if dl_res.returncode != 0:
                # Retry without subtitle flags (some TikTok/SoundCloud items fail when subtitles requested)
                dl_cmd_simple = [
                    ytdlp,
                    *ff_loc_args,
                    "--js-runtimes",
                    "node",
                    "--no-playlist",
                    "-f",
                    "bestaudio/best",
                    "-o",
                    out_tmpl,
                    source,
                ]
                dl_res = subprocess.run(dl_cmd_simple, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
                if dl_res.returncode != 0:
                    raise RuntimeError(f"yt-dlp download failed: {dl_res.stderr.strip()[-600:]}")

            candidates = [
                p
                for p in src_dir.iterdir()
                if p.is_file()
                and p.name.startswith("raw.")
                and p.suffix.lower() not in {".vtt", ".srt", ".json", ".part", ".ytdl"}
            ]
            if not candidates:
                raise RuntimeError("yt-dlp completed but no media file was found")
            raw_media_path = sorted(candidates, key=lambda p: p.stat().st_size, reverse=True)[0]
            embedded_subs = _read_subtitle_files(src_dir)
            info_file.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        local_path = Path(source).expanduser().resolve()
        if not local_path.exists():
            raise FileNotFoundError(f"Local media file not found: {local_path}")
        dest = src_dir / f"raw{local_path.suffix.lower()}"
        if dest.resolve() != local_path:
            shutil.copy2(local_path, dest)
        raw_media_path = dest
        title = local_path.stem.replace("_", " ").replace("-", " ").strip()

    _extract_wav(
        raw_media_path,
        master_wav,
        sample_rate=48000,
        channels=2,
        trim_start_sec=trim_start_sec,
        trim_duration_sec=trim_duration_sec,
    )
    _extract_wav(master_wav, analysis_16k, sample_rate=16000, channels=1)

    duration_ms = _probe_duration_ms(master_wav)
    audio_sha = _sha256_file(master_wav)
    hashtags = _extract_hashtags(f"{title} {description}")

    # Clean unhelpful generic TikTok audio titles / artists
    track, artist = clean_generic_metadata(track, artist, title)

    media_info = MediaInfo(
        source=source,
        is_url=is_url,
        title=title,
        artist=artist,
        track=track,
        description=description,
        hashtags=hashtags,
        duration_ms=duration_ms,
        master_audio_path=str(master_wav),
        analysis_16k_path=str(analysis_16k),
        audio_sha256=audio_sha,
        embedded_subtitles=embedded_subs,
        source_url=source_url,
        uploader=uploader,
    )
    meta_dump = media_info.to_dict()
    meta_dump["trim_start_sec"] = float(trim_start_sec or 0.0)
    meta_dump["trim_duration_sec"] = float(trim_duration_sec) if trim_duration_sec is not None else None
    meta_path.write_text(
        json.dumps(meta_dump, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return media_info
