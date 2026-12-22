import json
import subprocess
from pathlib import Path

import numpy as np

from backend.qa.video_flash_detector import (
    scan_mp4_for_ephemeral_flashes,
    verify_timeline_monotonicity,
)
from backend.server import PROJECTS_DIR

ROOT_DIR = Path(__file__).resolve().parents[1]
FRONTEND_DIR = ROOT_DIR / "frontend"
TSX_BIN = FRONTEND_DIR / "node_modules" / ".bin" / "tsx"

ALL_PROJECTS = [
    "nhu-mot-nguoi-rung",
    "my-nguyet-quang-remix",
    "khong-cam-xuc-diep-khuc",
    "anh-chi-la-nguoi-thay-the",
    "khuc-hat-mung-sinh-nhat",
]


def test_timeline_monotonicity_all_projects_30_and_60fps():
    for pid in ALL_PROJECTS:
        pj = PROJECTS_DIR / pid / "project.json"
        assert pj.exists(), f"Missing {pj}"
        project = json.loads(pj.read_text(encoding="utf-8"))
        res = verify_timeline_monotonicity(project, fps_list=(30, 60), subframes=2)
        assert res["ok"] is True, f"Timeline violation in {pid}: {res['violations'][:5]}"
        assert res["checkedSteps"] > 100


def test_typescript_solver_matches_anti_flash_invariants():
    assert TSX_BIN.exists(), f"tsx binary missing at {TSX_BIN}"
    project_paths = [str(PROJECTS_DIR / pid / "project.json") for pid in ALL_PROJECTS]
    js_code = f"""
import fs from 'node:fs';
import {{
  getActiveLineIndexSmooth,
  getContinuousCharProgress,
}} from './src/remotion/GimbalCameraSolver.ts';

const paths = {json.dumps(project_paths)};
const violations = [];
for (const p of paths) {{
  const proj = JSON.parse(fs.readFileSync(p, 'utf-8'));
  const lines = proj.lines || [];
  const interludes = proj.fxPlan?.interludes || [];
  const durMs = proj.meta?.durationMs || 0;
  const totalSteps = Math.ceil((durMs / 1000) * 60) + 2;
  const prev = new Array(lines.length).fill(0);

  for (let s = 0; s < totalSteps; s++) {{
    const t = (s / 60) * 1000;
    const activeIdx = getActiveLineIndexSmooth(lines, t);
    const inInterlude = interludes.some((sp) => t >= sp.startMs && t <= sp.endMs);
    for (let i = 0; i < lines.length; i++) {{
      const ln = lines[i];
      const isActive = i === activeIdx && !inInterlude;
      const rowFloatChars = getContinuousCharProgress(ln, t);
      const vis = (rowFloatChars <= 0 && !isActive) ? 0 : rowFloatChars;
      const ts0 = (ln.charTimestampsMs && ln.charTimestampsMs.length > 0) ? ln.charTimestampsMs[0] : ln.startMs;
      if (s > 0 && vis + 1e-9 < prev[i]) {{
        violations.push({{ project: proj.projectId, type: 'non_monotonic', line: i, t, prev: prev[i], vis }});
      }}
      if (t < ts0 && vis > 0) {{
        violations.push({{ project: proj.projectId, type: 'future_leak', line: i, t, ts0, vis }});
      }}
      prev[i] = vis;
    }}
  }}
}}
console.log(JSON.stringify({{ ok: violations.length === 0, violations: violations.slice(0, 10) }}));
"""
    proc = subprocess.run(
        [str(TSX_BIN), "-e", js_code],
        cwd=str(FRONTEND_DIR),
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["ok"] is True, f"TypeScript anti-flash invariant failed: {out['violations']}"


def test_mp4_detector_catches_synthetic_one_frame_flash(tmp_path: Path):
    """Ensure Layer 2 catches a single injected bright horizontal text-like flash frame."""
    w, h, n = 180, 320, 20
    frames = np.full((n, h, w, 3), 8, dtype=np.uint8)
    # Inject a bright 1-frame stripe inside the middle stage at frame 10
    frames[10, 140:148, 20:160, :] = 235
    mp4_path = tmp_path / "synthetic_flash.mp4"
    proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", "60",
            "-i", "-",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "10", "-pix_fmt", "yuv420p",
            str(mp4_path),
        ],
        stdin=subprocess.PIPE,
    )
    assert proc.stdin is not None
    proc.stdin.write(frames.tobytes())
    proc.stdin.close()
    assert proc.wait() == 0

    res = scan_mp4_for_ephemeral_flashes(mp4_path, threshold_px=35)
    assert res["ok"] is False
    assert any(fl["frame"] == 10 for fl in res["flashes"])


def test_rendered_videos_have_zero_ephemeral_flashes():
    for pid in ("nhu-mot-nguoi-rung", "my-nguyet-quang-remix", "khong-cam-xuc-diep-khuc"):
        mp4 = PROJECTS_DIR / pid / "output.mp4"
        assert mp4.exists(), f"Missing rendered MP4: {mp4}"
        res = scan_mp4_for_ephemeral_flashes(mp4, threshold_px=35)
        assert res["ok"] is True, f"Ephemeral flashes detected in {pid}: {res['flashes'][:10]}"
