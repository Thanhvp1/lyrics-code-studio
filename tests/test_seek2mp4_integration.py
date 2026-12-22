import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from backend.server import PROJECTS_DIR, app

client = TestClient(app)
ROOT_DIR = Path(__file__).resolve().parents[1]
FRONTEND_DIR = ROOT_DIR / "frontend"
RENDER_SCRIPT = FRONTEND_DIR / "scripts" / "render.mjs"


def test_renderer_status_reports_seek2mp4_ready():
    res = client.get("/api/renderer/status")
    assert res.status_code == 200
    data = res.json()
    assert data["seek2mp4"]["installed"] is True
    assert data["seek2mp4"]["ready"] is True
    assert data["seek2mp4"]["version"] == "0.2.9"
    assert data["defaultRenderer"] == "seek2mp4"
    assert data["remotion"]["ready"] is True

    health = client.get("/api/health")
    assert health.status_code == 200
    hdata = health.json()
    assert hdata["seek2mp4Ready"] is True
    assert hdata["defaultRenderer"] == "seek2mp4"


def test_cli_render_help_includes_seek2mp4_flags():
    proc = subprocess.run(
        [sys.executable, "-m", "backend.cli", "render", "--help"],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        check=True,
    )
    out = proc.stdout
    for flag in ("--renderer", "--workers", "--subframes", "--no-composite-transforms", "--stats-json"):
        assert flag in out, f"Missing CLI flag {flag} in `lcs render --help`"


def test_seek2mp4_end_to_end_short_clip_and_stats(tmp_path: Path):
    project_dir = PROJECTS_DIR / "khong-cam-xuc-diep-khuc"
    assert (project_dir / "project.json").exists()

    out_mp4 = tmp_path / "seek_smoke.mp4"
    stats_json = tmp_path / "seek_stats.json"

    proc = subprocess.run(
        [
            "node",
            str(RENDER_SCRIPT),
            "video",
            "--project",
            str(project_dir),
            "--duration",
            "1.0",
            "--fps",
            "30",
            "--workers",
            "2",
            "--renderer",
            "seek2mp4",
            "--out",
            str(out_mp4),
            "--stats-json",
            str(stats_json),
        ],
        cwd=str(FRONTEND_DIR),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"seek2mp4 render failed:\n{proc.stdout}\n{proc.stderr}"
    assert out_mp4.exists() and out_mp4.stat().st_size > 10_000
    assert stats_json.exists()

    stats = json.loads(stats_json.read_text(encoding="utf-8"))
    assert stats["engine"] == "seek2mp4"
    assert stats["frames"] == 30
    assert stats["renderWallMs"] > 0
    assert stats["totalWallMs"] >= stats["renderWallMs"]
    assert stats["effectiveRenderFps"] > 0

    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate",
            "-of",
            "json",
            str(out_mp4),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    streams = json.loads(probe.stdout)["streams"]
    v_streams = [s for s in streams if s["codec_type"] == "video"]
    a_streams = [s for s in streams if s["codec_type"] == "audio"]
    assert len(v_streams) == 1
    assert v_streams[0]["codec_name"] == "h264"
    assert v_streams[0]["width"] == 1080
    assert v_streams[0]["height"] == 1920
    assert len(a_streams) == 1
    assert a_streams[0]["codec_name"] == "aac"
    assert str(a_streams[0]["sample_rate"]) == "48000"
