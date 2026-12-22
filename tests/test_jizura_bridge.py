from __future__ import annotations

import json
import unicodedata
from pathlib import Path

from fastapi.testclient import TestClient

from backend.qa.video_flash_detector import verify_timeline_monotonicity
from backend.server import app
from backend.transpiler.jizura_bridge import jizura_to_project_json, project_json_to_jizura

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PROJECT_PATH = ROOT / "projects" / "khuc-hat-mung-sinh-nhat" / "project.json"


def test_project_json_to_jizura_sample() -> None:
    proj = json.loads(SAMPLE_PROJECT_PATH.read_text(encoding="utf-8"))
    jz = project_json_to_jizura(proj)

    assert jz["title"]
    assert jz["lyrics"]
    assert unicodedata.is_normalized("NFC", jz["lyrics"])
    assert "[" in jz["lyrics"] and "]" in jz["lyrics"]
    assert jz["_studioMeta"]["projectId"] == "khuc-hat-mung-sinh-nhat"
    assert len(jz["_studioMeta"]["beatsSec"]) > 0
    assert jz["extra"] is True and jz["extra2"] is True

    # Preserves existing user style/lyrics on re-sync
    jz_custom = dict(jz)
    jz_custom["style"] = "crimson"
    jz_custom["lyrics"] = "[00:01.00]Câu hát tùy chỉnh *đẹp*\n"
    jz_resync = project_json_to_jizura(proj, existing_jizura=jz_custom)
    assert jz_resync["style"] == "crimson"
    assert jz_resync["lyrics"] == "[00:01.00]Câu hát tùy chỉnh *đẹp*\n"


def test_jizura_to_project_json_roundtrip_and_antiflash() -> None:
    jz = {
        "title": "Bài Hát Thử Nghiệm",
        "artist": "Ca Sĩ A",
        "aspect": "9:16",
        "fps": 60,
        "lang": "vi",
        "lyrics": (
            "[ti:Bài Hát Thử Nghiệm]\n"
            "[00:01.00]Anh chỉ là *người thay thế*!\n"
            "[00:04.50][interlude 3]\n"
            "[00:08.00]Dẫu nước mắt|ghi chú rơi bên thềm\n"
        ),
        "timing": {
            "bpm": 128,
            "offset": 0.4,
            "lineScale": 1,
            "snap": True,
            "lineTimes": {"0": 1.25},
            "lastDur": 0,
        },
        "_studioMeta": {"visualMode": "hybrid", "durationSec": 14.0},
    }
    proj = jizura_to_project_json(jz, project_id="test-roundtrip", lang="ts", preset="macro-3d-vscode")

    assert proj["projectId"] == "test-roundtrip"
    assert proj["meta"]["title"] == "Bài Hát Thử Nghiệm"
    assert proj["meta"]["fps"] == 60
    assert proj["meta"]["width"] == 1080 and proj["meta"]["height"] == 1920
    assert len(proj["lines"]) >= 3

    # Manual lineTimes override at index 0 should place vocalStartMs at 1250ms (startMs includes code pre-roll)
    vocal_lines = [ln for ln in proj["lines"] if ln["kind"] not in ("declaration", "closer")]
    assert len(vocal_lines) >= 2
    assert vocal_lines[0]["vocalStartMs"] == 1250
    assert 1050 <= vocal_lines[0]["startMs"] <= 1250
    assert "*" not in vocal_lines[0]["lyricSource"]
    assert "|ghi chú" not in vocal_lines[-1]["lyricSource"]
    assert all(ln["tokens"] for ln in vocal_lines)

    # Layer 1 Anti-Flash monotonicity verification
    tl_check = verify_timeline_monotonicity(proj)
    assert tl_check["ok"] is True, f"Timeline monotonicity violations: {tl_check['violations']}"


def test_unified_server_routes() -> None:
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    h = r_health.json()
    assert h["status"] == "ok"
    assert h["version"] == "4.0.0"

    r_list = client.get("/api/projects")
    assert r_list.status_code == 200
    assert any(p["projectId"] == "khuc-hat-mung-sinh-nhat" for p in r_list.json())

    r_proj = client.get("/api/projects/khuc-hat-mung-sinh-nhat")
    assert r_proj.status_code == 200
    data = r_proj.json()
    assert "project" in data and "jizuraProject" in data
    assert data["jizuraProject"]["_studioMeta"]["projectId"] == "khuc-hat-mung-sinh-nhat"

    r_prev = client.post(
        "/api/transpile-preview",
        json={
            "jizuraProject": data["jizuraProject"],
            "existingProject": data["project"],
            "lang": "py",
            "preset": "cyberpunk-terminal",
        },
    )
    assert r_prev.status_code == 200
    p_data = r_prev.json()
    assert p_data["ok"] is True
    assert p_data["project"]["meta"]["language"] == "py"
    assert p_data["project"]["meta"]["preset"] == "cyberpunk-terminal"

    r_root = client.get("/")
    assert r_root.status_code == 200
    assert "JIZURA" in r_root.text
    assert "lcsModeSwitcher" in r_root.text or "studio_bridge" in r_root.text or "stage_embed.js" in r_root.text

    r_legacy = client.get("/legacy-code-studio")
    assert r_legacy.status_code == 200
    assert "Legacy UI" in r_legacy.text
