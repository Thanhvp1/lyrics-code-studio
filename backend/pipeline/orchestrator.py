from __future__ import annotations

import gc
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Callable

from unidecode import unidecode

from ..transpiler.code_transpiler import build_project_json, export_lrc, export_srt
from .align_and_beat import align_verified_lyrics, analyze_beats
from .ingest import ingest_media
from .lyrics_verifier import extract_and_verify_lyrics
from .separate import separate_vocals

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[str, int, str], None]


def slugify_project_id(text: str) -> str:
    asc = unidecode(text or "song").lower()
    asc = re.sub(r"[^a-z0-9]+", "-", asc).strip("-")
    slug = asc[:36].strip("-") or "song"
    stamp = time.strftime("%H%M%S")
    return f"{slug}-{stamp}"


def run_analyze_pipeline(
    source: str,
    projects_root: Path,
    cache_dir: Path,
    project_id: str | None = None,
    lang: str = "ts",
    preset: str = "macro-3d-vscode",
    aspect: str = "9:16",
    fps: int = 30,
    manual_lyrics_path: Path | None = None,
    whisper_model_size: str = "large-v3-turbo",
    language_hint: str | None = None,
    skip_separation: bool = False,
    use_stable_ts: bool = True,
    trim_start_sec: float = 0.0,
    trim_duration_sec: float | None = None,
    on_progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Run complete URL/file -> Demucs -> Whisper -> LRCLIB/iTunes verify -> stable-ts align -> Beat -> Code AST pipeline."""

    def report(stage: str, pct: int, msg: str) -> None:
        logger.info("[%s %d%%] %s", stage, pct, msg)
        if on_progress:
            on_progress(stage, pct, msg)

    pid = project_id or slugify_project_id(Path(source).stem if not source.startswith("http") else "track")
    project_dir = projects_root / pid
    project_dir.mkdir(parents=True, exist_ok=True)

    # 1. Media Ingestion
    report("ingest", 8, "Downloading media and extracting 48kHz master audio...")
    media_info = ingest_media(
        source,
        project_dir,
        trim_start_sec=trim_start_sec,
        trim_duration_sec=trim_duration_sec,
    )

    # Update generic project folder metadata without renaming mid-flight
    report("separate", 22, "Isolating vocals and instrumental stems (Demucs htdemucs)...")
    vocals_wav, no_vocals_wav = separate_vocals(
        master_wav=Path(media_info.master_audio_path),
        cache_dir=cache_dir,
        audio_sha256=media_info.audio_sha256,
        skip_separation=skip_separation,
    )

    # 2. Extract lyrics & cross-verify against public databases
    report("verify", 45, "Transcribing isolated vocals & cross-checking reference lyrics...")
    verified, whisper_model = extract_and_verify_lyrics(
        vocals_wav=vocals_wav,
        meta=media_info,
        manual_lyrics_path=manual_lyrics_path,
        model_size=whisper_model_size,
        language=language_hint,
    )
    # Free heavy Whisper model RAM before loading stable-ts aligner
    del whisper_model
    gc.collect()

    # 3. Windowed Forced Alignment + Vocal Onset Snap
    report("align", 70, "Running forced alignment & snapping to vocal onsets...")
    aligned_segments = align_verified_lyrics(
        vocals_wav=vocals_wav,
        verified_segments=verified.segments,
        duration_ms=media_info.duration_ms,
        language=verified.language,
        use_stable_ts=use_stable_ts,
    )
    verified.segments = aligned_segments
    gc.collect()

    # 4. Multiband Beat & Bass-Drop Analysis
    report("beats", 85, "Analyzing multiband beat grid & bass-drop energy envelope...")
    beats = analyze_beats(
        no_vocals_wav=no_vocals_wav,
        master_wav=Path(media_info.master_audio_path),
        fps=fps,
        duration_ms=media_info.duration_ms,
    )

    # 5. Transpile to Lyrics Code AST & Save Single Source of Truth
    report("transpile", 94, "Transpiling verified lyrics into beat-locked code AST...")
    project_json = build_project_json(
        project_id=pid,
        meta=media_info,
        verified=verified,
        beats=beats,
        lang=lang,
        preset=preset,
        aspect=aspect,
        fps=fps,
    )

    (project_dir / "verification_report.json").write_text(
        json.dumps(verified.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (project_dir / "project.json").write_text(
        json.dumps(project_json, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (project_dir / "lyrics_verified.lrc").write_text(export_lrc(verified.segments), encoding="utf-8")
    (project_dir / "lyrics_verified.srt").write_text(export_srt(verified.segments), encoding="utf-8")
    (project_dir / "stems.json").write_text(
        json.dumps({"vocals": str(vocals_wav), "no_vocals": str(no_vocals_wav)}, indent=2),
        encoding="utf-8",
    )

    report("done", 100, f"Ready! {verified.verified_line_count}/{verified.total_line_count} lines verified ({verified.overall_confidence:.1f}% confidence), BPM={beats.bpm}")
    return project_json
