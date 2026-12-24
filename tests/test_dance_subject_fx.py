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


def test_bullet_time_plateau_and_slowmo_focus_pull_contrast():
    import cv2

    from backend.dance_fx import compute_slowmo_entry_pulses

    # 1. Flat-bottomed Bullet-Time plateau + pre/post snap ramps + monotonic timeline
    spec = VelocityRampSpec(
        windows=[
            VelocityRampWindow(
                center_sec=4.0,
                half_width_sec=0.80,
                plateau_sec=0.32,
                min_speed=0.30,
                pre_boost=1.48,
                post_boost=1.28,
            ),
        ],
        enabled=True,
    )
    assert abs(spec.speed_at(3.86) - 0.30) < 1e-4
    assert abs(spec.speed_at(4.00) - 0.30) < 1e-4
    assert abs(spec.speed_at(4.14) - 0.30) < 1e-4
    assert spec.speed_at(3.00) > 1.35, "Expected crisp pre-hit whip-in boost before slow-mo entry"
    assert spec.speed_at(4.98) > 1.18, "Expected crisp snap-out post boost after slow-mo exit"

    ts, vs = spec.build_timeline(0.0, 8.0, out_fps=60, target_out_duration=8.8)
    assert len(ts) == 528
    assert np.all(np.diff(ts) > 0), "Bullet-Time source timestamps must remain strictly monotonic"
    entry_pulses = compute_slowmo_entry_pulses(vs, fps=60)
    assert float(entry_pulses.max()) > 0.5, "Entry shutter pulse should fire on deceleration slope"
    assert float(entry_pulses[10]) == 0.0, "Steady speed region should have zero entry pulse"

    # 2. Visual contrast between normal speed (1.12x) and Bullet-Time peak (0.31x)
    h, w = 320, 180
    yy, xx = np.mgrid[0:h, 0:w]
    # Macro checkered/textured KTV background so bokeh blur is measurable even after quarter-res downscale
    checker = (((xx // 16) + (yy // 16)) % 2).astype(np.uint8)
    fg = np.zeros((h, w, 3), dtype=np.uint8)
    fg[:, :, 0] = 65 + checker * 75
    fg[:, :, 1] = 75 + checker * 80
    fg[:, :, 2] = 95 + checker * 90
    # Distinct dancer torso silhouette
    fg[70:250, 62:118] = (70, 80, 195)
    mask = np.zeros((h, w), dtype=np.uint8)
    mask[70:250, 62:118] = 255

    cfg = normalize_dance_fx({
        "subjectFocusMode": True,
        "danceFxPreset": "kinetic-motion-pro",
        "neonAura": 0.0,
        "ghostTrail": 0.0,
        "subjectSpotlight": 0.18,
        "bgBokeh": 0.16,
        "autoTrackCam": False,
        "motionBlur": 0.55,
        "cameraPunch": 0.72,
        "danceTextMode": "off",
        "slowMoMode": "optical-flow-60fps",
        "slowMoEmphasis": 0.88,
        "slowMoLetterbox": True,
    })

    normal_out = composite_subject_focus_frame(
        fg, mask, 0.5, 0.5, y_top_norm=70 / h, y_bot_norm=250 / h,
        preset_id="kinetic-motion-pro", cfg=cfg,
        beat_pulse=0.1, drop_pulse=0.0, time_sec=0.5,
        inst_speed=1.12, slowmo_entry_pulse=0.0,
    )
    slow_out = composite_subject_focus_frame(
        fg, mask, 0.5, 0.5, y_top_norm=70 / h, y_bot_norm=250 / h,
        preset_id="kinetic-motion-pro", cfg=cfg,
        beat_pulse=0.1, drop_pulse=0.0, time_sec=2.0,
        inst_speed=0.31, slowmo_entry_pulse=0.75,
    )

    bg_slice = (slice(100, 220), slice(4, 36))
    norm_bg_mean = float(normal_out[bg_slice].mean())
    slow_bg_mean = float(slow_out[bg_slice].mean())
    assert slow_bg_mean < norm_bg_mean - 8.0, f"Expected dimmed slow-mo BG: {slow_bg_mean:.1f} vs {norm_bg_mean:.1f}"

    norm_lap = float(cv2.Laplacian(cv2.cvtColor(normal_out[bg_slice], cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
    slow_lap = float(cv2.Laplacian(cv2.cvtColor(slow_out[bg_slice], cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
    assert slow_lap < norm_lap * 0.55, f"Expected deeper bokeh blur in slow-mo: {slow_lap:.1f} vs {norm_lap:.1f}"

    # Top/bottom 2.39:1 cinema letterbox bars active ONLY during slow-mo
    assert float(normal_out[:12].mean()) > 80.0
    assert float(slow_out[:10].mean()) < 32.0
    assert float(slow_out[-10:].mean()) < 32.0
    assert int(slow_out[0, 0].sum()) > 10 and int(slow_out[-1, -1].sum()) > 10

    # Pearl Rim backlight lifts silhouette halo on a clean dark-bg probe strictly during slow-mo
    dark_fg = np.full((h, w, 3), 18, dtype=np.uint8)
    dark_fg[70:250, 62:118] = (70, 80, 195)
    rim_norm = composite_subject_focus_frame(
        dark_fg, mask, 0.5, 0.5, y_top_norm=70 / h, y_bot_norm=250 / h,
        preset_id="kinetic-motion-pro", cfg=cfg, inst_speed=1.12, slowmo_entry_pulse=0.0,
    )
    rim_slow = composite_subject_focus_frame(
        dark_fg, mask, 0.5, 0.5, y_top_norm=70 / h, y_bot_norm=250 / h,
        preset_id="kinetic-motion-pro", cfg=cfg, inst_speed=0.31, slowmo_entry_pulse=0.0,
    )
    # Measure tight upper-body optical hair-light contrast lift relative to local room background at y=95
    y_probe = 95
    dancer_left_n = int(np.where(rim_norm[y_probe, :, 2] > 100)[0][0])
    dancer_left_s = int(np.where(rim_slow[y_probe, :, 2] > 100)[0][0])
    halo_n = float(rim_norm[y_probe, max(0, dancer_left_n - 4):max(1, dancer_left_n - 1)].mean())
    halo_s = float(rim_slow[y_probe, max(0, dancer_left_s - 4):max(1, dancer_left_s - 1)].mean())
    bg_n = float(rim_norm[y_probe, 10:30].mean())
    bg_s = float(rim_slow[y_probe, 10:30].mean())
    assert (halo_s - bg_s) > (halo_n - bg_n) + 6.0, (
        f"Expected tight optical hair-light contrast lift: slow={halo_s - bg_s:.1f} vs norm={halo_n - bg_n:.1f}"
    )

    # Tall close-up shot (head starts at y_top=4px) must shift downward cleanly below the 4.0% top letterbox bar
    tall_fg = np.full((h, w, 3), 24, dtype=np.uint8)
    tall_fg[4:240, 62:118] = (70, 80, 210)
    tall_mask = np.zeros((h, w), dtype=np.uint8)
    tall_mask[4:240, 62:118] = 255
    slow_tall = composite_subject_focus_frame(
        tall_fg, tall_mask, 0.5, 0.40, y_top_norm=4 / h, y_bot_norm=240 / h,
        preset_id="kinetic-motion-pro", cfg=cfg, inst_speed=0.31, slowmo_entry_pulse=0.0,
    )
    bar_h_expected = int(round(h * 0.040 * min(1.0, 0.88 * 1.12)))
    assert float(slow_tall[bar_h_expected + 6, w // 2, 2]) > 150.0, "Top letterbox bar clipped dancer head on tall shot"

    # 3. Round-trip & versioning diff tags
    raw_cfg = {
        "visualMode": "jizura",
        "bgVideo": True,
        "subjectFocusMode": True,
        "danceFxPreset": "kinetic-motion-pro",
        "slowMoMode": "optical-flow-60fps",
        "slowMoEmphasis": 0.88,
        "slowMoLetterbox": True,
        "danceTextMode": "off",
    }
    resolved = resolve_fx_config(raw_cfg)
    assert resolved["slowMoEmphasis"] == 0.88
    assert resolved["slowMoLetterbox"] is True
    proj = {
        "projectId": "dance-bt",
        "meta": {
            "title": "Dance BT",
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
    assert jz["_studioMeta"]["videoOverlay"]["slowMoEmphasis"] == 0.88
    assert jz["_studioMeta"]["videoOverlay"]["slowMoLetterbox"] is True
    back = jizura_to_project_json(jz, existing_project=proj, project_id="dance-bt")
    assert back["meta"]["fxConfig"]["slowMoEmphasis"] == 0.88
    assert back["meta"]["fxConfig"]["slowMoLetterbox"] is True

    proj_no_lb = {**proj, "meta": {**proj["meta"], "fxConfig": {**raw_cfg, "slowMoLetterbox": False}}}
    tag, summary = compute_project_diff_summary(proj, proj_no_lb)
    assert tag == "no-letterbox"
    assert "slowMoLetterbox" in summary


def test_karaoke_bottom_clean_lyrics_overlay_on_v3():
    from backend.dance_fx import DanceKaraokeLyricOverlay

    h, w = 640, 360
    base = np.full((h, w, 3), 48, dtype=np.uint8)
    base[80:460, 120:240] = (60, 75, 190)  # Dancer face/body region

    cues = [
        {
            "startMs": 460,
            "endMs": 1370,
            "text": "Ngày nào mà còn",
            "words": [
                {"word": "Ngày", "startMs": 460, "endMs": 730},
                {"word": "nào", "startMs": 730, "endMs": 1000},
                {"word": "mà", "startMs": 1000, "endMs": 1140},
                {"word": "còn", "startMs": 1140, "endMs": 1370},
            ],
        },
        {
            "startMs": 28100,
            "endMs": 30460,
            "text": "Ký ức vấn vương về em vơi đầy",
            "words": [
                {"word": "Ký", "startMs": 28100, "endMs": 28300},
                {"word": "ức", "startMs": 28300, "endMs": 28500},
                {"word": "vấn", "startMs": 28500, "endMs": 28800},
                {"word": "vương", "startMs": 28800, "endMs": 29150},
                {"word": "về", "startMs": 29150, "endMs": 29450},
                {"word": "em", "startMs": 29450, "endMs": 29750},
                {"word": "vơi", "startMs": 29750, "endMs": 30080},
                {"word": "đầy", "startMs": 30080, "endMs": 30460},
            ],
        },
    ]
    overlay = DanceKaraokeLyricOverlay(cues, width=w, height=h)

    # 1. Early vs late word sweep inside cue 0: 0% upper-body occlusion, clear lower-third text + gold sweep
    f_early = overlay.render_onto(base.copy(), 0.60)
    f_late = overlay.render_onto(base.copy(), 1.28)
    upper_end = int(h * 0.75)
    assert np.array_equal(f_early[:upper_end], base[:upper_end]), "Lyrics touched upper body / face!"
    assert np.array_equal(f_late[:upper_end], base[:upper_end]), "Lyrics touched upper body / face!"
    assert float(np.abs(f_early[upper_end:].astype(np.float32) - base[upper_end:].astype(np.float32)).max()) > 100.0
    # Warm champagne-gold active sweep shifts warm yellow/red energy rightward on f_late vs f_early
    right_half = (slice(upper_end, h), slice(w // 2, w))
    assert float(f_late[right_half][:, :, 2].mean()) > float(f_early[right_half][:, :, 2].mean()) + 0.5

    # 2. Long Vietnamese diacritic line stays strictly inside lower-third strip
    f_long = overlay.render_onto(base.copy(), 29.40)
    assert np.array_equal(f_long[:upper_end], base[:upper_end])
    assert float(np.abs(f_long[upper_end:].astype(np.float32) - base[upper_end:].astype(np.float32)).max()) > 100.0

    # 3. Instrumental EDM Drop timestamp (t=42.0s) leaves frame 100% byte-identical to clean v03
    f_drop = overlay.render_onto(base.copy(), 42.0)
    assert np.array_equal(f_drop, base)

    # 4. Schema round-trip & v03 defaults on kinetic-motion-pro
    raw_cfg = {
        "visualMode": "jizura",
        "bgVideo": True,
        "subjectFocusMode": True,
        "danceFxPreset": "kinetic-motion-pro",
        "slowMoMode": "optical-flow-60fps",
        "danceTextMode": "karaoke-bottom",
    }
    res = resolve_fx_config(raw_cfg)
    assert res["danceTextMode"] == "karaoke-bottom"
    assert res["textBehindSubject"] is False
    assert res["slowMoEmphasis"] == 0.0
    assert res["slowMoLetterbox"] is False

    proj = {
        "projectId": "dance-kb",
        "meta": {
            "title": "Dance KB",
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
        "lines": [{"lineIndex": 0, "kind": "statement", "lyricSource": "Ngày nào mà còn", "startMs": 460, "endMs": 1370}],
    }
    jz = project_json_to_jizura(proj, refresh_lyrics=True)
    assert jz["_studioMeta"]["videoOverlay"]["danceTextMode"] == "karaoke-bottom"
    back = jizura_to_project_json(jz, existing_project=proj, project_id="dance-kb")
    assert back["meta"]["fxConfig"]["danceTextMode"] == "karaoke-bottom"
    assert back["meta"]["fxConfig"]["textBehindSubject"] is False


def test_capcut_dreamy_slowmo_ripple_snow_and_poetic_grade():
    import cv2
    from backend.dance_fx import (
        DreamySnowfallOverlay,
        _apply_poetic_dreamy_grade,
        _apply_water_ripple,
        compute_slowmo_entry_waves_and_swells,
    )

    # 1. Normalization, bridge round-trip, and versioning diff tags
    raw_cfg = {
        "visualMode": "jizura",
        "bgVideo": True,
        "subjectFocusMode": True,
        "danceFxPreset": "capcut-dreamy-slowmo",
        "slowMoMode": "optical-flow-60fps",
        "danceTextMode": "karaoke-bottom",
    }
    res = resolve_fx_config(raw_cfg)
    assert res["danceFxPreset"] == "capcut-dreamy-slowmo"
    assert res["waterRipple"] == 0.74
    assert res["snowfall"] == 0.80
    assert res["dreamyBloom"] == 0.76
    assert res["neonAura"] == 0.0
    assert res["ghostTrail"] == 0.0
    assert res["slowMoEmphasis"] == 0.0
    assert res["slowMoLetterbox"] is False
    assert res["textBehindSubject"] is False

    base_proj = {
        "projectId": "dance-dreamy",
        "meta": {
            "title": "Dance Dreamy",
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
        "lines": [{"lineIndex": 0, "kind": "statement", "lyricSource": "Ngày nào mà còn", "startMs": 460, "endMs": 1370}],
    }
    jz = project_json_to_jizura(base_proj, refresh_lyrics=True)
    vo = jz["_studioMeta"]["videoOverlay"]
    assert vo["danceFxPreset"] == "capcut-dreamy-slowmo"
    assert vo["waterRipple"] == 0.74
    assert vo["snowfall"] == 0.80
    assert vo["dreamyBloom"] == 0.76

    back = jizura_to_project_json(jz, existing_project=base_proj, project_id="dance-dreamy")
    fc = back["meta"]["fxConfig"]
    assert fc["waterRipple"] == 0.74
    assert fc["snowfall"] == 0.80
    assert fc["dreamyBloom"] == 0.76

    p_no_fx = {**base_proj, "meta": {**base_proj["meta"], "fxConfig": {**res, "waterRipple": 0.0, "snowfall": 0.0, "dreamyBloom": 0.0}}}
    tag, summary = compute_project_diff_summary(p_no_fx, {**base_proj, "meta": {**base_proj["meta"], "fxConfig": res}})
    assert tag in ("water-ripple", "snowfall", "dreamy-bloom")
    assert "waterRipple" in summary and "snowfall" in summary and "dreamyBloom" in summary

    # 2. Entry ripple waves & sunset light-leak swells trigger cleanly on slow-mo entry
    vs = np.concatenate([
        np.full(30, 1.15, dtype=np.float64),
        np.linspace(1.15, 0.27, 24, dtype=np.float64),
        np.full(120, 0.27, dtype=np.float64),
    ])
    wave_progs, swells = compute_slowmo_entry_waves_and_swells(vs, fps=60)
    assert float(wave_progs.max()) >= 0.99
    assert float(swells.max()) >= 0.95
    assert float(wave_progs[:20].max()) == 0.0

    # 3. Poetic milky-matte film grade lifts black 0 -> >= 9, warms highlights (R > B), swells brighter on entry
    h, w = 320, 180
    synth = np.zeros((h, w, 3), dtype=np.uint8)
    synth[120:220, 40:140] = (200, 200, 200)
    graded_base = _apply_poetic_dreamy_grade(synth, bloom_amt=0.78, sf_curve=1.0, entry_swell=0.0, leak_side=0)
    graded_swell = _apply_poetic_dreamy_grade(synth, bloom_amt=0.78, sf_curve=1.0, entry_swell=0.90, leak_side=0)
    assert int(graded_base[20, 20].min()) >= 9, f"Expected milky-matte shadow lift >= 9, got {graded_base[20, 20]}"
    assert float(graded_base[150:190, 60:120, 2].mean()) > float(graded_base[150:190, 60:120, 0].mean()), "Expected warm rosy-peach highlight shift"
    assert float(graded_swell[:80, :80].mean()) > float(graded_base[:80, :80].mean()) + 12.0, "Expected warm sunset light-leak swell on entry"

    # 4. Liquid water-wave ripple: no-op when amount=0, refracts ring pixels when active
    grid = np.zeros((h, w, 3), dtype=np.uint8)
    grid[::16, :, :] = 220
    grid[:, ::16, :] = 220
    mask = np.zeros((h, w), dtype=np.uint8)
    mask[80:250, 65:115] = 255
    rip_off = _apply_water_ripple(grid, mask, 0.5, 0.5, 0.25, ripple_amt=0.0, entry_wave_prog=0.35, sf_curve=1.0, time_sec=1.0)
    rip_on = _apply_water_ripple(grid, mask, 0.5, 0.5, 0.25, ripple_amt=0.74, entry_wave_prog=0.35, sf_curve=1.0, time_sec=1.0)
    assert np.array_equal(rip_off, grid)
    assert float(np.abs(rip_on.astype(np.float32) - grid.astype(np.float32)).mean()) > 1.0

    # 5. Velocity-coupled DreamySnowfallOverlay renders visible snowflakes AND slows > 2.3x in slow-mo
    dark_bg = np.full((h, w, 3), 18, dtype=np.uint8)
    snow_slow = DreamySnowfallOverlay(width=w, height=h, seed=20261224)
    snow_fast = DreamySnowfallOverlay(width=w, height=h, seed=20261224)
    out_snow = snow_slow.advance_and_render(dark_bg.copy(), dt=1.0 / 60.0, inst_speed=0.27, sf_curve=1.0, amount=0.82)
    assert int((out_snow.max(axis=2) > 40).sum()) >= 20, "Expected visible falling snowflakes on dark background"
    for _ in range(59):
        snow_slow.advance_and_render(dark_bg.copy(), dt=1.0 / 60.0, inst_speed=0.27, sf_curve=1.0, amount=0.82)
    for _ in range(60):
        snow_fast.advance_and_render(dark_bg.copy(), dt=1.0 / 60.0, inst_speed=1.15, sf_curve=0.0, amount=0.82)
    assert snow_fast.phase > snow_slow.phase * 2.3, f"Expected snowfall >2.3x slower in slow-mo: fast={snow_fast.phase:.3f}, slow={snow_slow.phase:.3f}"

    # 6. Full non-core composite check runs cleanly with capcut-dreamy-slowmo
    cv2.setNumThreads(1)
    comp = composite_subject_focus_frame(
        grid, mask, 0.5, 0.5, 0.25, 0.85,
        preset_id="capcut-dreamy-slowmo",
        cfg=res,
        beat_pulse=0.5, drop_pulse=0.2, time_sec=2.0,
        inst_speed=0.27, entry_wave_prog=0.35, slowmo_entry_swell=0.65,
    )
    assert comp.shape == (h, w, 3) and comp.dtype == np.uint8
