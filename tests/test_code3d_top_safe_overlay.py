from __future__ import annotations

import cv2
import numpy as np

from backend.dance_fx import extract_dual_back_foreground_mask
from backend.pipeline.models import BeatAnalysis, LyricSegment, MediaInfo, VerifiedLyricsResult, WordTiming
from backend.transpiler.code_transpiler import build_project_json
from backend.video_fx import LAYOUT_ZONES, normalize_video_fx


def test_top_safe_layout_zone_supported_and_preserved() -> None:
    assert "top-safe" in LAYOUT_ZONES
    res = normalize_video_fx({"bgVideo": True, "layoutZone": "top-safe", "scrimAmount": 0.46}, has_source_video=True)
    assert res["layoutZone"] == "top-safe"
    assert res["bgVideo"] is True
    assert abs(res["scrimAmount"] - 0.46) < 1e-6


def test_bac_phan_transpiler_error_trigger_and_closing_brace() -> None:
    segs = [
        LyricSegment(
            index=0,
            start_ms=1740,
            end_ms=5240,
            text="Không trách người không thương",
            raw_asr_text="Không trách người không thương",
            words=[WordTiming("Không", 1740, 2300), WordTiming("trách", 2300, 2860), WordTiming("người", 2860, 3280), WordTiming("không", 3280, 3960), WordTiming("thương", 3960, 5240)],
            source="reference_verified",
            match_score=100.0,
        ),
        LyricSegment(
            index=1,
            start_ms=14740,
            end_ms=16680,
            text="Nước mắt nào thấm đẫm cả hai vai",
            raw_asr_text="Nước mắt nào thấm đẫm cả hai vai",
            words=[
                WordTiming("Nước", 14740, 14940),
                WordTiming("mắt", 14940, 15240),
                WordTiming("nào", 15240, 15480),
                WordTiming("thấm", 15480, 15860),
                WordTiming("đẫm", 15860, 16020),
                WordTiming("cả", 16020, 16200),
                WordTiming("hai", 16200, 16500),
                WordTiming("vai", 16500, 16680),
            ],
            source="reference_verified",
            match_score=100.0,
        ),
    ]
    verified = VerifiedLyricsResult(
        language="vi",
        segments=segs,
        identified_tracks=[],
        queries_used=[],
        sources_queried=[],
        overall_confidence=100.0,
        verified_line_count=2,
        total_line_count=2,
        dropped_hallucinations=0,
    )
    meta = MediaInfo(
        source="synthetic",
        is_url=False,
        title="Bạc Phận - Jack & K-ICM",
        artist="Jack & K-ICM",
        track="Bạc Phận",
        description="",
        hashtags=[],
        duration_ms=16800,
        master_audio_path="",
        analysis_16k_path="",
        audio_sha256="0" * 16,
    )
    beats = BeatAnalysis(bpm=101.4, beats_ms=[0, 592], drop_ms=[], fps=60, bass_envelope=[0], mid_envelope=[0], high_envelope=[0])
    proj = build_project_json("bac-phan-test", meta, verified, beats, lang="ts", preset="macro-3d-vscode", aspect="9:16", fps=60)
    raw_lines = [ln["rawCode"] for ln in proj["lines"]]
    assert raw_lines[0] == "async function bacPhan() {"
    assert any(ln["kind"] == "error" and "Nước mắt nào thấm đẫm cả hai vai" in ln["rawCode"] for ln in proj["lines"])
    assert raw_lines[-1] == "}"
    for ln in proj["lines"]:
        ts = ln["charTimestampsMs"]
        assert all(ts[i] <= ts[i + 1] for i in range(len(ts) - 1))


def test_dual_background_porter_duff_alpha_recovery() -> None:
    """Verify exact premultiplied RGB & alpha recovery for dark frosted bars, bright neon text, and empty bg."""
    # (alpha, fg_rgb)
    samples = np.array(
        [
            [0.0, 120.0, 140.0, 180.0],    # fully transparent pixel
            [0.72, 20.0, 28.0, 56.0],      # dark frosted highlight bar (must darken bright wall!)
            [0.45, 8.0, 13.0, 28.0],       # soft upper glass scrim
            [1.0, 255.0, 199.0, 119.0],    # opaque warm syntax string token
        ],
        dtype=np.float32,
    )
    alpha_gt = samples[:, 0:1]
    fg_rgb = samples[:, 1:4]

    c_black = np.rint(alpha_gt * fg_rgb).astype(np.uint8)
    c_white = np.rint(alpha_gt * fg_rgb + (1.0 - alpha_gt) * 255.0).astype(np.uint8)

    diff = np.abs(c_white.astype(np.int16) - c_black.astype(np.int16))
    rec_alpha = np.clip(255 - diff.mean(axis=1), 0, 255)
    assert np.allclose(rec_alpha, alpha_gt[:, 0] * 255.0, atol=1.5)

    # Composite recovered (c_black premul + rec_alpha) over bright wall RGB(192, 194, 196)
    wall = np.array([192.0, 194.0, 196.0], dtype=np.float32)
    a_f = (rec_alpha / 255.0)[:, None]
    out = c_black.astype(np.float32) + (1.0 - a_f) * wall[None, :]
    expected = alpha_gt * fg_rgb + (1.0 - alpha_gt) * wall[None, :]
    assert np.allclose(out, expected, atol=1.5)
    # Dark frosted bar must genuinely darken the bright wall
    assert out[1].mean() < wall.mean() - 100.0


def test_extract_dual_back_foreground_mask_synthetic_collage() -> None:
    """Synthetic dual back-facing sticker collage (no dependency on gitignored source_video.mp4)."""
    H, W = 640, 360
    img = np.full((H, W, 3), (196, 194, 190), dtype=np.uint8)  # light grey wall backdrop
    # Upper-zone noise that must NEVER leak into the foreground matte
    cv2.rectangle(img, (20, 40), (160, 180), (40, 40, 40), -1)
    # Center V-gap picnic food area
    cv2.rectangle(img, (150, 260), (205, 390), (180, 140, 100), -1)
    # Left back-facing character with cream sticker halo
    cv2.ellipse(img, (80, 390), (74, 130), 0, 0, 360, (190, 224, 240), -1)
    cv2.ellipse(img, (80, 390), (66, 122), 0, 0, 360, (32, 32, 38), -1)
    # Right back-facing character with cream sticker halo
    cv2.ellipse(img, (285, 375), (72, 138), 0, 0, 360, (190, 224, 240), -1)
    cv2.ellipse(img, (285, 375), (64, 130), 0, 0, 360, (58, 72, 82), -1)
    # Lower torso fill
    cv2.rectangle(img, (0, 440), (175, H), (28, 28, 32), -1)
    cv2.rectangle(img, (205, 440), (W, H), (70, 82, 88), -1)

    mask = extract_dual_back_foreground_mask(img)
    assert mask.shape == (H, W)
    assert mask.dtype == np.uint8
    # Strict 0% mask in upper code-lyrics zone
    assert int((mask[: int(0.356 * H), :] > 0).sum()) == 0
    # Both lower characters strongly covered
    assert float((mask[int(0.65 * H) :, : W // 3] >= 220).mean()) > 0.90
    assert float((mask[int(0.65 * H) :, (2 * W) // 3 :] >= 220).mean()) > 0.90
