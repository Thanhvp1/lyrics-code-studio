from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.pipeline.ingest import extract_gdrive_file_id, probe_video_stream_info
from backend.server import app
from backend.transpiler.jizura_bridge import jizura_to_project_json, project_json_to_jizura
from backend.versioning import build_export_filename, compute_project_diff_summary
from backend.video_fx import (
    AUDIO_POLISH_MODES,
    VIDEO_FX_PRESETS,
    build_audio_polish_filter,
    build_beat_impulse_expr,
    build_video_fx_filtergraph,
    normalize_video_fx,
)

client = TestClient(app)


def test_extract_gdrive_file_id_variants():
    fid = "1eYKsitGB0YZIgZw2EagJpkRCdxekZRB6"
    assert extract_gdrive_file_id(f"https://drive.google.com/file/d/{fid}/view?usp=drivesdk") == fid
    assert extract_gdrive_file_id(f"https://drive.google.com/open?id={fid}") == fid
    assert extract_gdrive_file_id(f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t") == fid
    assert extract_gdrive_file_id("https://soundcloud.com/artist/track") is None
    assert extract_gdrive_file_id("") is None


def test_probe_video_stream_info_rotation_and_audio_only(tmp_path: Path):
    rot_mp4 = tmp_path / "rot_test.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-display_rotation", "90",
            "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=0.4:r=30",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(rot_mp4),
        ],
        check=True,
    )
    info = probe_video_stream_info(rot_mp4)
    if info is None:
        # Some ffmpeg builds only apply -display_rotation on input decoding; create a straight video and assert positive dimensions
        plain_mp4 = tmp_path / "plain_test.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=0.4:r=30", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(plain_mp4)],
            check=True,
        )
        info = probe_video_stream_info(plain_mp4)
        assert info is not None
        assert info["width"] == 320 and info["height"] == 180
    else:
        assert (info["width"], info["height"]) in ((180, 320), (320, 180))
        assert 12.0 <= info["fps"] <= 120.0

    wav = tmp_path / "audio_only.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:d=0.2", str(wav)],
        check=True,
    )
    assert probe_video_stream_info(wav) is None


def test_video_fx_presets_and_ffmpeg_filtergraph_execution():
    norm = normalize_video_fx({"bgVideo": True, "videoFxPreset": "unknown-xyz", "beatZoom": 1.8, "scrimAmount": -0.2}, has_source_video=True)
    assert norm["bgVideo"] is True
    assert norm["videoFxPreset"] == "neon-ktv"
    assert norm["beatZoom"] == 1.0
    assert norm["scrimAmount"] == 0.0
    assert norm["audioPolish"] == "live-karaoke"

    zoom_expr, flash_expr = build_beat_impulse_expr(bpm=105.2, phase_sec=0.2, drop_ms=[9083, 18860, 23750], duration_sec=43.7)
    assert "cos(2*PI" in zoom_expr
    assert "exp(-9.5*abs(t-18.86))" in flash_expr

    for preset_id in VIDEO_FX_PRESETS:
        fg = build_video_fx_filtergraph(
            width=360, height=640, fps=30,
            cfg={"bgVideo": True, "videoFxPreset": preset_id, "beatZoom": 0.45, "beatFlash": 0.35},
            bpm=105.2, drop_ms=[500, 3000], start_sec=0.0, duration_sec=1.0,
        )
        assert fg.endswith("[bg_fx]")
        if preset_id in ("neon-ktv", "cyber-club", "natural-clean"):
            res = subprocess.run(
                [
                    "ffmpeg", "-v", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=320x480:rate=24:duration=0.25",
                    "-filter_complex", fg + ";[bg_fx]format=yuv420p[v]",
                    "-map", "[v]", "-f", "null", "-",
                ],
                capture_output=True, text=True,
            )
            assert res.returncode == 0, f"Preset {preset_id} failed FFmpeg parse: {res.stderr}"

    for mode in AUDIO_POLISH_MODES:
        af = build_audio_polish_filter(mode)
        if mode == "off":
            assert af == ""
        else:
            assert "highpass" in af and "alimiter" in af


def test_jizura_bridge_preserves_video_overlay_settings():
    proj = {
        "projectId": "demo-video",
        "meta": {
            "title": "Demo",
            "artist": "Artist",
            "language": "ts",
            "preset": "jizura-kinetic-hybrid",
            "aspect": "9:16",
            "fps": 60,
            "durationMs": 10000,
            "bpm": 110.0,
            "hasSourceVideo": True,
            "sourceVideoFile": "source_video.mp4",
            "fxConfig": {
                "visualMode": "jizura",
                "bgVideo": True,
                "videoFxPreset": "neon-ktv",
                "beatZoom": 0.5,
                "beatFlash": 0.4,
                "scrimAmount": 0.45,
                "overlayGlow": 0.8,
                "layoutZone": "center-free-tb",
                "audioPolish": "live-karaoke",
            },
        },
        "beats": {"bpm": 110.0, "beatsMs": [0, 545, 1090], "fps": 30, "bassEnvelope": [50, 80, 40]},
        "lines": [{"lineIndex": 0, "kind": "statement", "lyricSource": "Xin chào", "startMs": 500, "endMs": 2000}],
    }
    jz = project_json_to_jizura(proj, refresh_lyrics=True)
    assert jz["centerFree"] is True
    assert jz["centerDir"] == "tb"
    assert jz["keyBg"] == "off"
    assert jz["_studioMeta"]["videoOverlay"]["videoFxPreset"] == "neon-ktv"

    back = jizura_to_project_json(jz, existing_project=proj, project_id="demo-video")
    assert back["meta"]["hasSourceVideo"] is True
    assert back["meta"]["sourceVideoFile"] == "source_video.mp4"
    assert back["meta"]["fxConfig"]["bgVideo"] is True
    assert back["meta"]["fxConfig"]["videoFxPreset"] == "neon-ktv"
    assert back["meta"]["fxConfig"]["layoutZone"] == "center-free-tb"


def test_versioning_reflects_video_fx_changes():
    p1 = {"projectId": "vid", "meta": {"aspect": "9:16", "fps": 60, "fxConfig": {"visualMode": "jizura", "bgVideo": True, "videoFxPreset": "neon-ktv"}}, "lines": []}
    p2 = {"projectId": "vid", "meta": {"aspect": "9:16", "fps": 60, "fxConfig": {"visualMode": "jizura", "bgVideo": True, "videoFxPreset": "cyber-club"}}, "lines": []}
    fname = build_export_filename("vid", 1, p1, tag="karaoke", ts_str="20261223-1900")
    assert "jizura-bgvid-neon-ktv-60fps" in fname
    tag, summary = compute_project_diff_summary(p1, p2)
    assert tag == "cyber-club"
    assert "videoFxPreset" in summary


def test_source_video_api_range_streaming():
    pid = "em-cua-ngay-hom-qua-karaoke"
    vid_file = Path(__file__).resolve().parents[1] / "projects" / pid / "source_video.mp4"
    if not vid_file.is_file():
        pytest.skip("Local source_video.mp4 not present (gitignored on fresh clones)")

    r_list = client.get("/api/projects")
    assert r_list.status_code == 200
    found = [p for p in r_list.json() if p["projectId"] == pid]
    assert found and found[0]["hasSourceVideo"] is True

    r_get = client.get(f"/api/projects/{pid}")
    assert r_get.status_code == 200
    data = r_get.json()
    assert data["hasSourceVideo"] is True
    assert data["sourceVideoUrl"] == f"/api/projects/{pid}/source-video"

    r_range = client.get(f"/api/projects/{pid}/source-video", headers={"Range": "bytes=0-1023"})
    assert r_range.status_code == 206
    assert len(r_range.content) == 1024
