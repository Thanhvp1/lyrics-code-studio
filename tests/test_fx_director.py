from pathlib import Path
import tempfile

import soundfile as sf
from fastapi.testclient import TestClient

from backend.pipeline.foley_sfx import render_project_foley
from backend.server import app
from backend.transpiler.fx_director import build_fx_plan, extract_focus_word

client = TestClient(app)


def _sample_lines():
    return [
        {"lineIndex": 0, "kind": "declaration", "lyricSource": "Mỹ Nguyệt Quang", "rawCode": "async function myNguyetQuang() {", "startMs": 0, "endMs": 600, "vocalStartMs": 0, "charTimestampsMs": list(range(0, 600, 20))[:32]},
        {"lineIndex": 1, "kind": "error", "lyricSource": "Dường như anh không thể quên đi được hình dung", "rawCode": 'throw Error("Dường như anh không thể quên đi được hình dung");', "errorSquiggleRange": [12, 59], "startMs": 800, "endMs": 3200, "vocalStartMs": 800, "charTimestampsMs": [800 + i * 35 for i in range(61)]},
        {"lineIndex": 2, "kind": "statement", "lyricSource": "Nguyệt quang trong trái tim anh", "rawCode": 'nguyetQuang.trong("trái tim anh");', "startMs": 3400, "endMs": 5600, "vocalStartMs": 3400, "charTimestampsMs": [3400 + i * 50 for i in range(34)]},
        {"lineIndex": 3, "kind": "control", "lyricSource": "Người ơi có thể đến bên anh", "rawCode": 'if (nguoiOi("có thể đến bên anh")) {', "startMs": 6000, "endMs": 8200, "vocalStartMs": 6000, "charTimestampsMs": [6000 + i * 55 for i in range(36)]},
        {"lineIndex": 4, "kind": "statement", "lyricSource": "Nguyệt quang trong trái tim anh", "rawCode": 'nguyetQuang.trong("trái tim anh");', "startMs": 8600, "endMs": 10800, "vocalStartMs": 8600, "charTimestampsMs": [8600 + i * 50 for i in range(34)]},
        {"lineIndex": 5, "kind": "closer", "lyricSource": "", "rawCode": "}", "startMs": 11000, "endMs": 11200, "vocalStartMs": 11000, "charTimestampsMs": [11000]},
    ]


def test_fx_director_determinism_kime_and_unify():
    lines = _sample_lines()
    beats = {"bpm": 130.0, "fps": 30, "bassEnvelope": [60] * 400, "midEnvelope": [50] * 400, "dropMs": [5700]}

    p1 = build_fx_plan(lines, beats, 12000, fx_config={"mood": "auto-dynamic", "seed": 12345})
    p2 = build_fx_plan(lines, beats, 12000, fx_config={"mood": "auto-dynamic", "seed": 12345})
    assert p1 == p2

    p3 = build_fx_plan(lines, beats, 12000, fx_config={"mood": "auto-dynamic", "seed": 99999})
    assert p3["config"]["seed"] == 99999

    # Kime classification + windup-crash camera + events
    ch_err = next(c for c in p1["lineChoreo"] if c["lineIndex"] == 1)
    assert ch_err["role"] == "kime"
    assert ch_err["cameraRig"] == "windup-crash"
    ev_types = {e["type"] for e in p1["events"] if e.get("lineIndex") == 1}
    assert {"targetLock", "chromaSpike", "bloomFlash", "anamorphicFlare"}.issubset(ev_types)

    # Branch classification
    ch_br = next(c for c in p1["lineChoreo"] if c["lineIndex"] == 3)
    assert ch_br["role"] == "branch"
    assert ch_br["cameraRig"] == "top-inspect"

    # JIZURA Unify rule: identical lyrics share identical cameraRig & backdropMode
    ch_rep1 = next(c for c in p1["lineChoreo"] if c["lineIndex"] == 2)
    ch_rep2 = next(c for c in p1["lineChoreo"] if c["lineIndex"] == 4)
    assert ch_rep1["cameraRig"] == ch_rep2["cameraRig"]
    assert ch_rep1["backdropMode"] == ch_rep2["backdropMode"]

    assert extract_focus_word("Dường như anh không thể quên đi được hình dung") == "HÌNH DUNG"
    assert extract_focus_word("Đừng để anh phải lẻ loi bao xuân hạ thu đông") == "LẺ LOI"


def test_foley_sfx_synthesis():
    proj = {
        "meta": {"durationMs": 12000, "fxConfig": {"seed": 42}},
        "lines": _sample_lines(),
    }
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "foley.wav"
        render_project_foley(proj, out)
        assert out.exists()
        data, sr = sf.read(str(out))
        assert sr == 48000
        assert data.ndim == 2 and data.shape[1] == 2
        assert abs(data).max() > 0.01


def test_omakase_endpoint_updates_project_cleanly():
    r_orig = client.get("/api/projects/khong-cam-xuc-diep-khuc")
    assert r_orig.status_code == 200
    r_oma = client.post(
        "/api/projects/khong-cam-xuc-diep-khuc/omakase",
        json={"mood": "auto-dynamic", "seed": 20261222},
    )
    assert r_oma.status_code == 200
    data = r_oma.json()
    assert data["ok"] is True
    assert data["project"]["meta"]["fxConfig"]["seed"] == 20261222
    assert len(data["project"]["fxPlan"]["lineChoreo"]) == len(data["project"]["lines"])
