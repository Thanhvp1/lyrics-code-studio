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


_GDRIVE_PATTERNS = (
    re.compile(r"drive\.google\.com/file/d/([A-Za-z0-9_-]{15,})"),
    re.compile(r"drive\.google\.com/open\?(?:.*&)?id=([A-Za-z0-9_-]{15,})"),
    re.compile(r"drive\.usercontent\.google\.com/download\?(?:.*&)?id=([A-Za-z0-9_-]{15,})"),
)


def extract_gdrive_file_id(url: str) -> str | None:
    """Return the Google Drive file ID if `url` is a Drive share or download URL."""
    if not url:
        return None
    for pat in _GDRIVE_PATTERNS:
        m = pat.search(url)
        if m:
            return m.group(1)
    return None


def _parse_content_disposition_filename(header_val: str) -> str:
    if not header_val:
        return ""
    m_utf = re.search(r"filename\*\s*=\s*UTF-8''([^;]+)", header_val, flags=re.IGNORECASE)
    if m_utf:
        from urllib.parse import unquote
        return unquote(m_utf.group(1)).strip().strip('"')
    m = re.search(r'filename\s*=\s*"([^"]+)"', header_val, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip()
    m2 = re.search(r"filename\s*=\s*([^;]+)", header_val, flags=re.IGNORECASE)
    if m2:
        return m2.group(1).strip().strip('"')
    return ""


def _download_gdrive_file(file_id: str, dest_dir: Path) -> tuple[Path, str]:
    """Stream-download a publicly shared Google Drive file (including >100MB virus-scan bypass)."""
    import urllib.request

    dl_url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    req = urllib.request.Request(dl_url, headers={"User-Agent": "Mozilla/5.0"})
    dest_dir.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(req, timeout=180) as resp:
        ctype = str(resp.headers.get("Content-Type") or "").lower()
        if "text/html" in ctype:
            raise RuntimeError(
                "Google Drive trả về trang HTML thay vì tệp media. "
                "Hãy đảm bảo liên kết đã bật 'Bất kỳ ai có đường liên kết đều có thể xem' và chưa vượt giới hạn lượt tải."
            )
        cd = str(resp.headers.get("Content-Disposition") or "")
        orig_name = _parse_content_disposition_filename(cd)
        ext = Path(orig_name).suffix.lower() if orig_name else ""
        if ext not in {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".mp3", ".m4a", ".wav", ".ogg", ".flac"}:
            if "mp4" in ctype:
                ext = ".mp4"
            elif "webm" in ctype:
                ext = ".webm"
            elif "quicktime" in ctype or "mov" in ctype:
                ext = ".mov"
            elif "mpeg" in ctype:
                ext = ".mp3"
            elif "wav" in ctype:
                ext = ".wav"
            else:
                ext = ".mp4"
        dest_path = dest_dir / f"raw{ext}"
        tmp_path = dest_dir / f".raw{ext}.part"
        total = 0
        with tmp_path.open("wb") as out_f:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                out_f.write(chunk)
                total += len(chunk)
        if total < 1024:
            tmp_path.unlink(missing_ok=True)
            raise RuntimeError("Tệp tải từ Google Drive quá nhỏ hoặc bị lỗi.")
        tmp_path.replace(dest_path)
    stem = Path(orig_name).stem if orig_name else f"gdrive_{file_id[:8]}"
    return dest_path, stem.replace("_", " ").strip()


def _parse_rate(rate_str: str | None) -> float:
    if not rate_str or rate_str in {"0/0", "N/A"}:
        return 0.0
    try:
        if "/" in rate_str:
            a, b = rate_str.split("/", 1)
            den = float(b)
            return float(a) / den if den > 0 else 0.0
        return float(rate_str)
    except Exception:
        return 0.0


def probe_video_stream_info(path: Path) -> dict[str, Any] | None:
    """Inspect real display resolution (applying Display Matrix rotation) and FPS of the primary video stream.

    Returns None for audio-only files or embedded static cover art.
    """
    ffprobe_bin = find_ffprobe() or "ffprobe"
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_name,width,height,avg_frame_rate,r_frame_rate,nb_frames:stream_tags=rotate:stream_side_data=rotation",
        "-of",
        "json",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0 or not res.stdout.strip():
        return None
    try:
        data = json.loads(res.stdout)
    except Exception:
        return None
    streams = data.get("streams") or []
    if not streams:
        return None
    st = streams[0]
    codec = str(st.get("codec_name") or "").lower()
    if codec in {"mjpeg", "png", "webp", "bmp", "gif"}:
        return None
    nb_frames_raw = st.get("nb_frames")
    try:
        if nb_frames_raw is not None and int(nb_frames_raw) <= 1:
            return None
    except Exception:
        pass
    w = int(st.get("width") or 0)
    h = int(st.get("height") or 0)
    if w <= 0 or h <= 0:
        return None

    rotation = 0.0
    tags = st.get("tags") or {}
    if "rotate" in tags:
        try:
            rotation = float(tags["rotate"])
        except Exception:
            rotation = 0.0
    for sd in st.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                rotation = float(sd["rotation"])
                break
            except Exception:
                pass
    rot_norm = abs(int(round(rotation))) % 360
    disp_w, disp_h = (h, w) if rot_norm in (90, 270) else (w, h)
    fps = _parse_rate(st.get("avg_frame_rate")) or _parse_rate(st.get("r_frame_rate")) or 30.0
    fps = max(12.0, min(120.0, fps))
    return {
        "codec": codec,
        "width": disp_w,
        "height": disp_h,
        "fps": round(fps, 3),
        "rotation": rotation,
    }


def _preserve_source_video(
    raw_media_path: Path,
    out_video_path: Path,
    trim_start_sec: float = 0.0,
    trim_duration_sec: float | None = None,
) -> None:
    """Hardlink/copy an MP4 source video, or trim/remux into `projects/<id>/source_video.mp4`."""
    out_video_path.parent.mkdir(parents=True, exist_ok=True)
    need_trim = (trim_start_sec and trim_start_sec > 0.01) or (
        trim_duration_sec is not None and trim_duration_sec > 0.01
    )
    if not need_trim and raw_media_path.suffix.lower() == ".mp4":
        if out_video_path.exists():
            try:
                if os.path.samefile(raw_media_path, out_video_path):
                    return
            except OSError:
                pass
            out_video_path.unlink(missing_ok=True)
        try:
            os.link(raw_media_path, out_video_path)
        except OSError:
            shutil.copy2(raw_media_path, out_video_path)
        return

    ffmpeg_bin = find_ffmpeg() or "ffmpeg"
    cmd = [ffmpeg_bin, "-y"]
    if trim_start_sec and trim_start_sec > 0.01:
        cmd += ["-ss", f"{trim_start_sec:.3f}"]
    cmd += ["-i", str(raw_media_path)]
    if trim_duration_sec is not None and trim_duration_sec > 0.01:
        cmd += ["-t", f"{trim_duration_sec:.3f}"]
    cmd += [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(out_video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg source video preparation failed: {res.stderr[-800:]}")



def ingest_media(
    source: str,
    project_dir: Path,
    trim_start_sec: float = 0.0,
    trim_duration_sec: float | None = None,
    title_hint: str = "",
    artist_hint: str = "",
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

    prev_meta: dict[str, Any] = {}
    if meta_path.exists():
        try:
            prev_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            prev_meta = {}

    is_url = source.startswith(("http://", "https://", "ytsearch", "scsearch"))
    source_is_project_local = False
    if not is_url:
        try:
            src_resolved = Path(source).expanduser().resolve()
            source_is_project_local = (
                src_resolved == master_wav.resolve()
                or project_dir.resolve() in src_resolved.parents
            )
        except Exception:
            source_is_project_local = False

    # Reuse cached ingested audio if source AND trim bounds match (or re-analyzing existing project audio)
    if master_wav.exists() and prev_meta:
        try:
            existing = dict(prev_meta)
            cached_start = float(existing.get("trim_start_sec", 0.0) or 0.0)
            cached_dur = existing.get("trim_duration_sec")
            same_trim = abs(cached_start - float(trim_start_sec or 0.0)) < 0.01 and (
                (cached_dur is None and trim_duration_sec is None)
                or (
                    cached_dur is not None
                    and trim_duration_sec is not None
                    and abs(float(cached_dur) - float(trim_duration_sec)) < 0.01
                )
            )
            if same_trim and (existing.get("source") == source or source_is_project_local):
                if not analysis_16k.exists():
                    _extract_wav(master_wav, analysis_16k, sample_rate=16000, channels=1)
                raw_title = title_hint.strip() or str(existing.get("title") or "")
                raw_track = title_hint.strip() or str(existing.get("track") or "")
                raw_artist = artist_hint.strip() or str(existing.get("artist") or "")
                t_clean, a_clean = clean_generic_metadata(raw_track, raw_artist, raw_title)
                existing["title"] = raw_title
                existing["track"] = t_clean
                existing["artist"] = a_clean
                existing["master_audio_path"] = str(master_wav)
                existing["analysis_16k_path"] = str(analysis_16k)
                existing.pop("trim_start_sec", None)
                existing.pop("trim_duration_sec", None)
                allowed = set(MediaInfo.__dataclass_fields__.keys())
                return MediaInfo(**{k: v for k, v in existing.items() if k in allowed})
        except Exception:
            pass
    title = ""
    artist = ""
    track = ""
    description = ""
    uploader = ""
    source_url: str | None = source if is_url else None
    raw_media_path: Path | None = None
    embedded_subs: list[str] = []

    if is_url:
        gdrive_id = extract_gdrive_file_id(source)
        if gdrive_id:
            # Reuse cached raw file if already downloaded for this Drive URL
            existing_raw = [
                p
                for p in src_dir.iterdir()
                if p.is_file()
                and p.name.startswith("raw.")
                and p.suffix.lower() not in {".vtt", ".srt", ".json", ".part", ".ytdl"}
            ]
            info_file = src_dir / "gdrive_info.json"
            if existing_raw and info_file.exists():
                ginfo = json.loads(info_file.read_text(encoding="utf-8"))
                if ginfo.get("_lcs_source") == source:
                    raw_media_path = sorted(existing_raw, key=lambda p: p.stat().st_size, reverse=True)[0]
                    title = title_hint.strip() or str(ginfo.get("title") or "").strip()
                    track = title_hint.strip() or title
                    artist = artist_hint.strip()
                    source_url = source
            if raw_media_path is None:
                raw_media_path, stem_name = _download_gdrive_file(gdrive_id, src_dir)
                title = title_hint.strip() or stem_name
                track = title_hint.strip() or title
                artist = artist_hint.strip()
                source_url = source
                info_file.write_text(
                    json.dumps({"_lcs_source": source, "gdrive_id": gdrive_id, "title": title}, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
        else:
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
        if local_path == master_wav.resolve():
            raw_media_path = master_wav
        else:
            dest = src_dir / f"raw{local_path.suffix.lower()}"
            if dest.resolve() != local_path:
                shutil.copy2(local_path, dest)
            raw_media_path = dest

        stem_title = local_path.stem.replace("_", " ").replace("-", " ").strip()
        if stem_title.lower() in {"upload", "raw", "master audio", "audio", "song", "track"}:
            stem_title = ""

        if source_is_project_local and prev_meta:
            title = title_hint.strip() or str(prev_meta.get("title") or stem_title)
            track = title_hint.strip() or str(prev_meta.get("track") or title)
            artist = artist_hint.strip() or str(prev_meta.get("artist") or "")
            description = str(prev_meta.get("description") or "")
            uploader = str(prev_meta.get("uploader") or "")
            source_url = prev_meta.get("source_url")
            embedded_subs = list(prev_meta.get("embedded_subtitles") or [])
        else:
            title = title_hint.strip() or stem_title
            track = title_hint.strip() or title
            artist = artist_hint.strip()

    has_source_video = False
    source_video_rel: str | None = None
    vid_w = 0
    vid_h = 0
    vid_fps = 0.0
    if raw_media_path != master_wav:
        vinfo = probe_video_stream_info(raw_media_path)
        if vinfo is not None:
            _preserve_source_video(
                raw_media_path,
                project_dir / "source_video.mp4",
                trim_start_sec=trim_start_sec,
                trim_duration_sec=trim_duration_sec,
            )
            has_source_video = True
            source_video_rel = "source_video.mp4"
            vid_w = int(vinfo["width"])
            vid_h = int(vinfo["height"])
            vid_fps = float(vinfo["fps"])

    if raw_media_path != master_wav or trim_start_sec > 0 or (trim_duration_sec is not None and trim_duration_sec > 0):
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
    if prev_meta.get("hashtags") and source_is_project_local:
        for h in prev_meta["hashtags"]:
            if h not in hashtags:
                hashtags.append(h)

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
        has_source_video=has_source_video,
        source_video_path=source_video_rel,
        video_width=vid_w,
        video_height=vid_h,
        video_fps=vid_fps,
    )
    meta_dump = media_info.to_dict()
    meta_dump["master_audio_path"] = "master_audio.wav"
    meta_dump["analysis_16k_path"] = "analysis_16k.wav"
    meta_dump["source_video_path"] = source_video_rel
    meta_dump["trim_start_sec"] = float(trim_start_sec or 0.0)
    meta_dump["trim_duration_sec"] = float(trim_duration_sec) if trim_duration_sec is not None else None
    meta_path.write_text(
        json.dumps(meta_dump, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return media_info
