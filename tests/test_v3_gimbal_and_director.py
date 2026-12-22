import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from backend.server import PROJECTS_DIR, SELECTION_FILE, app
from backend.transpiler.fx_director import DEFAULT_FX_CONFIG, MOOD_PRESETS

client = TestClient(app)
ROOT_DIR = Path(__file__).resolve().parents[1]
FRONTEND_DIR = ROOT_DIR / "frontend"
TSX_BIN = FRONTEND_DIR / "node_modules" / ".bin" / "tsx"


def test_v3_clean_default_fx_config():
    assert DEFAULT_FX_CONFIG["glyphScramble"] is False
    assert DEFAULT_FX_CONFIG["chromaGhost"] == 0.0
    assert DEFAULT_FX_CONFIG["glitchAmount"] == 0.0
    assert DEFAULT_FX_CONFIG["filmGrain"] is False
    assert DEFAULT_FX_CONFIG["hudMode"] == "off"
    assert DEFAULT_FX_CONFIG["cameraMode"] == "congabuon-gimbal"
    assert DEFAULT_FX_CONFIG["entranceMode"] == "congabuon-flow"
    assert DEFAULT_FX_CONFIG["lyricStageMode"] == "pure-macro-code"
    assert DEFAULT_FX_CONFIG["showLineNumbers"] is True
    assert DEFAULT_FX_CONFIG["showInterludeBar"] is True
    assert DEFAULT_FX_CONFIG["showReflection"] is True
    assert DEFAULT_FX_CONFIG["targetFps"] == 60
    # Zero glyph corruption across all mood presets by default
    for mood_name, preset in MOOD_PRESETS.items():
        assert preset.get("glyphScramble") is False, f"{mood_name} must disable glyphScramble by default"


def test_director_selection_round_trip():
    had_prev = SELECTION_FILE.exists()
    prev_bytes = SELECTION_FILE.read_bytes() if had_prev else None
    try:
        payload = {
            "projectId": "my-nguyet-quang-remix",
            "preset": "macro-3d-vscode",
            "fps": 60,
            "fxConfig": {
                "cameraMode": "jizura-arc-crane",
                "entranceMode": "jizura-caret-compose",
                "lyricStageMode": "jizura-karaoke-sweep",
                "targetFps": 60,
            },
        }
        post_res = client.post("/api/director/selection", json=payload)
        assert post_res.status_code == 200
        assert post_res.json()["ok"] is True

        get_res = client.get("/api/director/selection")
        assert get_res.status_code == 200
        saved = get_res.json()
        assert saved["projectId"] == "my-nguyet-quang-remix"
        assert saved["fxConfig"]["cameraMode"] == "jizura-arc-crane"
        assert saved["fxConfig"]["entranceMode"] == "jizura-caret-compose"
        assert saved["fxConfig"]["lyricStageMode"] == "jizura-karaoke-sweep"
    finally:
        if had_prev and prev_bytes is not None:
            SELECTION_FILE.write_bytes(prev_bytes)
        elif SELECTION_FILE.exists():
            SELECTION_FILE.unlink()


def test_gimbal_camera_solver_smoothness_60fps():
    proj_path = PROJECTS_DIR / "my-nguyet-quang-remix" / "project.json"
    assert proj_path.exists()
    assert TSX_BIN.exists(), f"tsx binary missing at {TSX_BIN}"

    js_code = f"""
import fs from 'node:fs';
import {{
  getContinuousCharProgress,
  precomputeGimbalTrack,
  sampleGimbalAt,
}} from './src/remotion/GimbalCameraSolver.ts';

const proj = JSON.parse(fs.readFileSync({json.dumps(str(proj_path))}, 'utf-8'));
const choreoByLine = new Map((proj.fxPlan?.lineChoreo || []).map((c) => [c.lineIndex, c]));
const track = precomputeGimbalTrack({{
  lines: proj.lines,
  choreoByLine,
  interludes: proj.fxPlan?.interludes || [],
  durationMs: proj.meta.durationMs,
  bpm: proj.meta.bpm || 108.3,
  fontSize: 72,
  indentSpaces: 2,
  lineHeightPx: 102,
  stageWidth: 1080,
  preset: 'macro-3d-vscode',
  cameraMode: 'congabuon-gimbal',
  cameraMotion: 0.72,
  showInterludeBar: true,
}});

// Measure horizontal jerk (second derivative of camX) across full song at 60fps
const dtMs = 1000 / 60;
const xs = [];
for (let t = 0; t <= proj.meta.durationMs; t += dtMs) {{
  xs.push(sampleGimbalAt(track, t).camX);
}}
let maxAccel = 0;
let maxJerk = 0;
for (let i = 2; i < xs.length; i++) {{
  const v1 = xs[i - 1] - xs[i - 2];
  const v2 = xs[i] - xs[i - 1];
  const acc = Math.abs(v2 - v1);
  if (acc > maxAccel) maxAccel = acc;
  if (i >= 3) {{
    const v0 = xs[i - 2] - xs[i - 3];
    const j = Math.abs((v2 - v1) - (v1 - v0));
    if (j > maxJerk) maxJerk = j;
  }}
}}

// Measure continuous char typing progress smoothness on a synthetic steady line (100ms/char)
const steadyLine = {{
  lineIndex: 0,
  kind: 'statement',
  indent: 1,
  lyricSource: 'test',
  rawCode: 'const a = "Mỹ Nguyệt Quang";',
  tokens: [],
  errorSquiggleRange: null,
  charTimestampsMs: Array.from({{ length: 28 }}, (_, i) => i * 100),
  startMs: 0,
  endMs: 2800,
  vocalStartMs: 0,
  vocalEndMs: 2800,
  source: 'manual',
  matchScore: 100,
}};
let maxCharStep = 0;
let prevC = getContinuousCharProgress(steadyLine, 0);
for (let t = dtMs; t <= 2800; t += dtMs) {{
  const c = getContinuousCharProgress(steadyLine, t);
  const d = Math.abs(c - prevC);
  if (d > maxCharStep) maxCharStep = d;
  prevC = c;
}}

console.log(JSON.stringify({{ samples: xs.length, maxAccel, maxJerk, maxCharStep }}));
"""
    proc = subprocess.run(
        [str(TSX_BIN), "-e", js_code],
        cwd=str(FRONTEND_DIR),
        capture_output=True,
        text=True,
        check=True,
    )
    metrics = json.loads(proc.stdout.strip().splitlines()[-1])
    assert metrics["samples"] > 2000
    assert metrics["maxCharStep"] < 0.45, f"Character stepping too coarse: {metrics}"
    assert metrics["maxJerk"] < 2.0, f"Camera horizontal jerk too high: {metrics}"
    assert metrics["maxAccel"] < 12.0, f"Camera horizontal accel too high: {metrics}"
