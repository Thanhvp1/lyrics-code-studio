from __future__ import annotations

import gc
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Callable

from unidecode import unidecode

from ..runtime_env import ensure_runtime_env
from ..transpiler.code_transpiler import build_project_json, export_lrc, export_srt
from ..transpiler.jizura_bridge import project_json_to_jizura
from ..versioning import resolve_clean_project_id
from .align_and_beat import align_verified_lyrics, analyze_beats
from .ingest import ingest_media
from .lyrics_verifier import extract_and_verify_lyrics
from .separate import separate_vocals

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[str, int, str], None]
CancelCheckCallback = Callable[[], bool]


class JobCancelledError(RuntimeError):
    """Raised when an active studio pipeline job is cancelled by the user."""


def slugify_project_id(
    text: str,
    projects_root: Path | None = None,
    create_new: bool = False,
) -> str:
    return resolve_clean_project_id(text, projects_root=projects_root, create_new=create_new)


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
    use_stable_ts: bool = False,
    trim_start_sec: float = 0.0,
    trim_duration_sec: float | None = None,
    title_hint: str = "",
    artist_hint: str = "",
    on_progress: ProgressCallback | None = None,
    cancel_check: CancelCheckCallback | None = None,
) -> dict[str, Any]:
    """Run complete URL/file -> Demucs -> Whisper -> LRCLIB/iTunes verify -> stable-ts align -> Beat -> Code AST pipeline."""
    ensure_runtime_env()

    def report(stage: str, pct: int, msg: str) -> None:
        if cancel_check and cancel_check():
            raise JobCancelledError("Đã hủy tác vụ theo yêu cầu người dùng.")
        logger.info("[%s %d%%] %s", stage, pct, msg)
        if on_progress:
            on_progress(stage, pct, msg)

    base_name = title_hint.strip() or (Path(source).stem if not source.startswith("http") else "track")
    pid = resolve_clean_project_id(
        base_name,
        projects_root=projects_root,
        explicit_id=project_id,
        create_new=(project_id is None),
    )
    project_dir = projects_root / pid
    project_dir.mkdir(parents=True, exist_ok=True)

    # 1. Media Ingestion
    report("ingest", 8, "[1/6] Đang tải/chuẩn bị âm thanh chuẩn 48kHz...")
    media_info = ingest_media(
        source,
        project_dir,
        trim_start_sec=trim_start_sec,
        trim_duration_sec=trim_duration_sec,
        title_hint=title_hint,
        artist_hint=artist_hint,
    )

    # 2. Vocal Isolation
    stem_label = "bỏ qua tách nhạc (--fast)" if skip_separation else "Demucs htdemucs (GPU/CPU)"
    report("separate", 20, f"[2/6] Đang tách giọng hát & nhạc nền ({stem_label})...")
    vocals_wav, no_vocals_wav = separate_vocals(
        master_wav=Path(media_info.master_audio_path),
        cache_dir=cache_dir,
        audio_sha256=media_info.audio_sha256,
        skip_separation=skip_separation,
    )

    # 3. Extract lyrics & cross-verify against public databases
    report("verify", 34, "[3/6] Đang nhận diện giọng hát Whisper & đối chiếu lời chuẩn LRCLIB/iTunes...")
    verified, whisper_model = extract_and_verify_lyrics(
        vocals_wav=vocals_wav,
        meta=media_info,
        manual_lyrics_path=manual_lyrics_path,
        model_size=whisper_model_size,
        language=language_hint,
        on_progress=report,
    )
    # Free heavy Whisper model RAM & CUDA pool before loading stable-ts aligner
    del whisper_model
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass

    # 4. Windowed Forced Alignment + Vocal Onset Snap
    report("align", 72, "[4/6] Đang căn khớp từng từ theo âm tiết hát (Forced Alignment)...")
    aligned_segments = align_verified_lyrics(
        vocals_wav=vocals_wav,
        verified_segments=verified.segments,
        duration_ms=media_info.duration_ms,
        language=verified.language,
        use_stable_ts=use_stable_ts,
        on_progress=report,
    )
    verified.segments = aligned_segments
    gc.collect()

    # 5. Multiband Beat & Bass-Drop Analysis
    report("beats", 86, "[5/6] Đang phân tích BPM, lưới nhịp & phổ năng lượng Bass-Drop...")
    beats = analyze_beats(
        no_vocals_wav=no_vocals_wav,
        master_wav=Path(media_info.master_audio_path),
        fps=fps,
        duration_ms=media_info.duration_ms,
    )

    # 6. Transpile to Lyrics Code AST + JIZURA Project & Save Single Source of Truth
    report("transpile", 95, "[6/6] Đang biên dịch JIZURA Motion & Lyrics Code 3D...")
    existing_fx_cfg: dict[str, Any] | None = None
    existing_pj = project_dir / "project.json"
    if existing_pj.exists():
        try:
            existing_fx_cfg = (json.loads(existing_pj.read_text(encoding="utf-8")).get("meta") or {}).get("fxConfig")
        except Exception:
            existing_fx_cfg = None

    project_json = build_project_json(
        project_id=pid,
        meta=media_info,
        verified=verified,
        beats=beats,
        lang=lang,
        preset=preset,
        aspect=aspect,
        fps=fps,
        fx_config=existing_fx_cfg,
    )

    (project_dir / "verification_report.json").write_text(
        json.dumps(verified.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (project_dir / "project.json").write_text(
        json.dumps(project_json, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    existing_jz: dict[str, Any] | None = None
    jp_path = project_dir / "jizura_project.json"
    if jp_path.exists():
        try:
            existing_jz = json.loads(jp_path.read_text(encoding="utf-8"))
        except Exception:
            existing_jz = None
    jz_data = project_json_to_jizura(project_json, existing_jizura=existing_jz, refresh_lyrics=True)
    jp_path.write_text(json.dumps(jz_data, ensure_ascii=False, indent=2), encoding="utf-8")

    (project_dir / "lyrics_verified.lrc").write_text(export_lrc(verified.segments), encoding="utf-8")
    (project_dir / "lyrics_verified.srt").write_text(export_srt(verified.segments), encoding="utf-8")
    (project_dir / "stems.json").write_text(
        json.dumps({"vocals": str(vocals_wav), "no_vocals": str(no_vocals_wav)}, indent=2),
        encoding="utf-8",
    )

    report(
        "done",
        100,
        f"Hoàn tất! Đã xác thực {verified.verified_line_count}/{verified.total_line_count} dòng ({verified.overall_confidence:.1f}% tin cậy), BPM={beats.bpm}",
    )
    return project_json
