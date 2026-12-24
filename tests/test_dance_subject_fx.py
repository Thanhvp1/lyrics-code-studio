from __future__ import annotations

from collections import deque

import numpy as np

from backend.dance_fx import (
    DANCE_FX_PRESETS,
    OpticalFlowFrameInterpolator,
    VelocityRampSpec,
    VelocityRampWindow,
    composite_subject_focus_frame,
    normalize_dance_fx,
)
from backend.transpiler.fx_director import resolve_fx_config
from backend.transpiler.jizura_bridge import jizura_to_project_json, project_json_to_jizura
from backend.versioning import build_export_filename, compute_project_diff_summary


def test_velocity_ramp_monotonic_and_slowmo_minima():
    spec = VelocityRampSpec(
        windows=[
            VelocityRampWindow(center_sec=3.0, half_width_sec=0.8, min_speed=0.45, pre_boost=1.16),
            VelocityRampWindow(center_sec=6.5, half_width_sec=0.8, min_speed=0.45, pre_boost=1.16),
        ],
        enabled=True,
    )
    assert abs(spec.speed_at(3.0) - 0.45) < 1e-4
    assert abs(spec.speed_at(6.5) - 0.45) < 1e-4
    assert spec.speed_at(2.0) > 1.0  # pre-boost before slow-mo entry
    assert abs(spec.speed_at(0.5) - 1.0) < 1e-4

    ts, vs = spec.build_timeline(0.0, 8.0, out_fps=60, target_out_duration=9.0)
    assert len(ts) == 540
    assert np.all(np.diff(ts) > 0), "Source timestamps must be strictly monotonic"
    assert float(np.min(vs)) <= 0.58
    assert ts[0] >= 0.0 and ts[-1] <= 8.0


def test_optical_flow_interpolator_30_to_60fps_smooth():
    h, w = 160, 90
    f0 = np.zeros((h, w, 3), dtype=np.uint8)
    f1 = np.zeros((h, w, 3), dtype=np.uint8)
    # Moving bright box
    f0[60:100, 20:50] = (40, 180, 255)
    f1[60:100, 30:60] = (40, 180, 255)
    m0 = np.zeros((h, w), dtype=np.uint8)
    m1 = np.zeros((h, w), dtype=np.uint8)
    m0[60:100, 20:50] = 255
    m1[60:100, 30:60] = 255

    interp = OpticalFlowFrameInterpolator(width=w, height=h, flow_w=w, flow_h=h)
    mid_f, mid_m = interp.interpolate((0, 1), f0, f1, 0.5, m0_q=m0, m1_q=m1, use_optical_flow=True)
    assert mid_f.shape == (h, w, 3)
    assert mid_f.dtype == np.uint8
    assert mid_f.mean() > 0.0
    assert mid_m is not None and mid_m.shape == (h, w)
    # Verify cached reuse on second alpha inside same pair
    mid_f2, _ = interp.interpolate((0, 1), f0, f1, 0.25, m0_q=m0, m1_q=m1, use_optical_flow=True)
    assert mid_f2.shape == (h, w, 3) and not np.isnan(mid_f2.astype(np.float32)).any()


def test_composite_zero_occlusion_on_dancer_core():
    h, w = 320, 180
    rng = np.random.default_rng(42)
    fg = rng.integers(30, 190, size=(h, w, 3), dtype=np.uint8)
    # Distinct dancer core rectangle
    fg[60:260, 60:120] = (45, 55, 190)
    mask = np.zeros((h, w), dtype=np.uint8)
    mask[60:260, 60:120] = 255
    core = mask >= 210

    # Giant bright white midground text rectangle crossing straight through dancer center
    mid_rgb = np.zeros((h, w, 3), dtype=np.uint8)
    mid_a = np.zeros((h, w), dtype=np.uint8)
    mid_rgb[120:190, 10:170] = (255, 255, 255)
    mid_a[120:190, 10:170] = 255

    cfg = normalize_dance_fx({
        "subjectFocusMode": True,
        "danceFxPreset": "idol-neon-focus",
        "neonAura": 0.9,
        "ghostTrail": 0.7,
        "subjectSpotlight": 0.8,
        "bgBokeh": 0.7,
        "autoTrackCam": False,
        "textBehindSubject": True,
    })

    for preset in DANCE_FX_PRESETS:
        out_no_text = composite_subject_focus_frame(
            fg, mask, 0.5, 0.5, preset_id=preset, cfg=cfg,
            beat_pulse=0.8, drop_pulse=0.6, time_sec=1.5,
            ghost_history=deque(maxlen=8), preserve_exact_fg_core=True,
        )
        out_with_text = composite_subject_focus_frame(
            fg, mask, 0.5, 0.5, preset_id=preset, cfg=cfg,
            beat_pulse=0.8, drop_pulse=0.6, time_sec=1.5,
            midground_bgr_premul=mid_rgb, midground_alpha_u8=mid_a,
            ghost_history=deque(maxlen=8), preserve_exact_fg_core=True,
        )
        # Strict 0% occlusion invariant: core pixels must remain byte-identical to raw foreground
        assert np.array_equal(out_with_text[core], fg[core]), f"Midground text occluded dancer core in {preset}"
        assert np.array_equal(out_with_text[core], out_no_text[core])
        # Background outside mask MUST clearly receive the bright white behind-subject text!
        bg_text_zone = (mid_a == 255) & (mask == 0)
        assert float(out_with_text[bg_text_zone].mean()) >= 254.0
        assert float(out_with_text[bg_text_zone].mean()) > float(out_no_text[bg_text_zone].mean()) + 10.0


def test_dance_fx_roundtrip_and_versioning():
    raw_cfg = {
        "visualMode": "jizura",
        "bgVideo": True,
        "subjectFocusMode": True,
        "danceFxPreset": "cyber-saber-club",
        "neonAura": 0.88,
        "ghostTrail": 0.62,
        "subjectSpotlight": 0.72,
        "bgBokeh": 0.50,
        "autoTrackCam": False,
        "slowMoMode": "optical-flow-60fps",
        "textBehindSubject": True,
        "danceCutMode": "highlight",
    }
    resolved = resolve_fx_config(raw_cfg)
    assert resolved["subjectFocusMode"] is True
    assert resolved["danceFxPreset"] == "cyber-saber-club"
    assert resolved["slowMoMode"] == "optical-flow-60fps"

    proj = {
        "projectId": "dance-demo",
        "meta": {
            "title": "Dance Demo",
            "artist": "DJ",
            "language": "ts",
            "preset": "jizura-kinetic-hybrid",
            "aspect": "9:16",
            "fps": 60,
            "durationMs": 10000,
            "bpm": 134.4,
            "hasSourceVideo": True,
            "sourceVideoFile": "source_video.mp4",
            "fxConfig": raw_cfg,
        },
        "beats": {"bpm": 134.4, "beatsMs": [0, 446, 892], "fps": 30, "bassEnvelope": [50, 90, 40]},
        "lines": [{"lineIndex": 0, "kind": "statement", "lyricSource": "DANCE", "startMs": 500, "endMs": 2000}],
    }
    jz = project_json_to_jizura(proj, refresh_lyrics=True)
    assert jz["centerFree"] is False
    assert jz["keyBg"] == "off"
    assert jz["enabled"]["layout"]["subtitleBar"] is False
    assert jz["enabled"]["layout"]["splitScreen"] is False
    assert jz["_studioMeta"]["videoOverlay"]["danceFxPreset"] == "cyber-saber-club"

    back = jizura_to_project_json(jz, existing_project=proj, project_id="dance-demo")
    fc = back["meta"]["fxConfig"]
    assert fc["subjectFocusMode"] is True
    assert fc["danceFxPreset"] == "cyber-saber-club"
    assert fc["slowMoMode"] == "optical-flow-60fps"
    assert fc["autoTrackCam"] is False
    assert fc["neonAura"] == 0.88

    fname = build_export_filename("dance-demo", 1, proj, tag="v1-test", ts_str="20261224-0300")
    assert "dance-cyber-saber-club-60fps" in fname

    p2 = {**proj, "meta": {**proj["meta"], "fxConfig": {**raw_cfg, "danceFxPreset": "dreamy-spotlight-slowmo"}}}
    tag, summary = compute_project_diff_summary(proj, p2)
    assert tag == "dreamy-spotlight-slowmo"
    assert "danceFxPreset" in summary

    # Round-trip kinetic-motion-pro clean defaults + danceTextMode='off'
    km_cfg = {
        "visualMode": "jizura",
        "bgVideo": True,
        "subjectFocusMode": True,
        "danceFxPreset": "kinetic-motion-pro",
        "motionBlur": 0.55,
        "cameraPunch": 0.68,
        "danceTextMode": "off",
        "slowMoMode": "optical-flow-60fps",
    }
    km_res = resolve_fx_config(km_cfg)
    assert km_res["danceFxPreset"] == "kinetic-motion-pro"
    assert km_res["neonAura"] == 0.0
    assert km_res["ghostTrail"] == 0.0
    assert km_res["motionBlur"] == 0.55
    assert km_res["cameraPunch"] == 0.68
    assert km_res["danceTextMode"] == "off"
    assert km_res["textBehindSubject"] is False

    km_proj = {**proj, "meta": {**proj["meta"], "fxConfig": km_cfg}}
    km_jz = project_json_to_jizura(km_proj, refresh_lyrics=True)
    km_back = jizura_to_project_json(km_jz, existing_project=km_proj, project_id="dance-demo")
    km_fc = km_back["meta"]["fxConfig"]
    assert km_fc["danceFxPreset"] == "kinetic-motion-pro"
    assert km_fc["motionBlur"] == 0.55
    assert km_fc["cameraPunch"] == 0.68
    assert km_fc["danceTextMode"] == "off"
    assert "dance-kinetic-motion-pro-60fps" in build_export_filename("dance-demo", 3, km_proj, tag="clean-v3", ts_str="20261224-0430")


def test_kinetic_motion_pro_zero_visual_clutter_and_smooth_motion():
    h, w = 320, 180
    # Uniform dark background outside dancer mask -> proves 0 sparks, 0 shockwave rings, 0 neon aura, 0 ghost clones
    fg = np.full((h, w, 3), 18, dtype=np.uint8)
    fg[70:250, 62:118] = (50, 60, 180)
    # Bright horizontal stripe across room to verify directional blur + zoom/roll motion
    fg[40:48, :] = (210, 210, 210)
    mask = np.zeros((h, w), dtype=np.uint8)
    mask[70:250, 62:118] = 255

    cfg = normalize_dance_fx({
        "subjectFocusMode": True,
        "danceFxPreset": "kinetic-motion-pro",
        "neonAura": 0.0,
        "ghostTrail": 0.0,
        "subjectSpotlight": 0.0,
        "bgBokeh": 0.0,
        "autoTrackCam": False,
        "motionBlur": 0.55,
        "cameraPunch": 0.68,
        "danceTextMode": "off",
    })
    hist = deque(maxlen=8)
    # 1. Neutral frame with high beat/drop pulse must stay free of sparks, rings, aura, and ghost clones
    clean_out = composite_subject_focus_frame(
        fg, mask, 0.5, 0.5, preset_id="kinetic-motion-pro", cfg=cfg,
        beat_pulse=0.95, drop_pulse=0.95, time_sec=1.2,
        ghost_history=hist, preserve_exact_fg_core=True,
    )
    far_bg = clean_out[160:240, 5:45]
    # Only uniform bg brightness/gamma lift; zero bright spark dots (>40) or neon cyan/magenta rim spikes
    assert int(far_bg.max()) <= 35, f"Unexpected spark/aura/ring clutter on static bg: max={far_bg.max()}"
    assert len(hist) == 0, "ghost_history should stay untouched when ghost_mult == 0"

    # 2. Slow-Mo Dolly-In + 3-DOF Gimbal Roll must produce finite non-empty output with no black borders
    slow_out = composite_subject_focus_frame(
        fg, mask, 0.5, 0.5, preset_id="kinetic-motion-pro", cfg=cfg,
        beat_pulse=0.8, drop_pulse=0.4, time_sec=2.0,
        inst_speed=0.44, vx_norm=0.35, kick_pulse=0.85, whip_dir=1.0,
    )
    assert slow_out.shape == (h, w, 3) and slow_out.dtype == np.uint8
    assert int(slow_out[0, 0].sum()) > 10 and int(slow_out[-1, -1].sum()) > 10, "Gimbal roll guard left black corner"

    # 3. Pre-hit speed ramp + Whip-Zoom seam must NOT inject white flash wash or RGB split
    whip_out = composite_subject_focus_frame(
        fg, mask, 0.5, 0.5, preset_id="kinetic-motion-pro", cfg=cfg,
        beat_pulse=0.2, drop_pulse=0.0, time_sec=3.0,
        inst_speed=1.28, vx_norm=0.25, kick_pulse=0.2, whip_dir=-1.0, transition_whip=0.8,
    )
    # Dark uniform zone stays dark (zero +75 white flash) and neutral gray stripe keeps R == B (zero RGB split)
    assert float(whip_out[160:220, 5:40].mean()) < 36.0, "Whip-Zoom injected unwanted white flash"
    gray_band = whip_out[0:60, 0:45, :]
    assert abs(float(gray_band[:, :, 2].mean()) - float(gray_band[:, :, 0].mean())) < 1.0

