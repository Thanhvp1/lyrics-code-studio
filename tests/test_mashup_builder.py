import math

import numpy as np

from backend.pipeline.mashup_builder import (
    TARGET_SR,
    compute_tempo_and_pitch_plan,
    measure_integrated_lufs,
    mix_stem_aware_mashup,
)
from backend.pipeline.models import (
    BeatAnalysis,
    LyricSegment,
    MediaInfo,
    VerifiedLyricsResult,
    WordTiming,
)
from backend.qa.video_flash_detector import verify_timeline_monotonicity
from backend.transpiler.code_transpiler import (
    build_project_json,
    derive_chapter_function_name,
)


def _mk_tone_stereo(dur_sec: float, freq_hz: float, amp: float = 0.25, sr: int = TARGET_SR) -> np.ndarray:
    n = int(round(dur_sec * sr))
    t = np.arange(n, dtype=np.float32) / float(sr)
    sig = (amp * np.sin(2.0 * math.pi * freq_hz * t)).astype(np.float32)
    return np.stack([sig, sig], axis=1)


def _mk_seg(idx: int, s_ms: int, e_ms: int, text: str, track: str) -> LyricSegment:
    toks = text.split()
    step = max(80, (e_ms - s_ms) // max(1, len(toks)))
    words = [WordTiming(w, s_ms + i * step, s_ms + (i + 1) * step) for i, w in enumerate(toks)]
    return LyricSegment(
        index=idx,
        start_ms=s_ms,
        end_ms=words[-1].end_ms if words else e_ms,
        text=text,
        raw_asr_text=text,
        words=words,
        source="reference_verified",
        match_score=96.0,
        matched_track=track,
    )


def test_derive_chapter_function_name_vietnamese():
    assert derive_chapter_function_name("Em Thua Cô Ta", "ts") == "emThuaCoTa"
    assert derive_chapter_function_name("Khó Vẽ Nụ Cười (CM1X Remix)", "ts") == "khoVeNuCuoi"
    assert derive_chapter_function_name("Họ Yêu Ai Mất Rồi - Doãn Hiếu", "ts") == "hoYeuAiMatRoi"
    assert derive_chapter_function_name("Chia Tay", "ts") == "chiaTay"
    assert derive_chapter_function_name("Em Thua Cô Ta", "py") == "em_thua_co_ta"


def test_compute_tempo_and_pitch_plan_bounds():
    # Double/half octave-aware lock for 132 BPM remix
    ratio, eff, is_bridge, shift, _ = compute_tempo_and_pitch_plan(66.0, 9, 132.0, 9)
    assert abs(ratio - 1.0) < 0.01
    assert not is_bridge
    assert shift == 0

    # Ballad 85 BPM bridged cleanly to 132 BPM without chipmunking vocals
    ratio2, eff2, is_bridge2, shift2, _ = compute_tempo_and_pitch_plan(85.0, 10, 132.0, 9)
    assert is_bridge2 is True
    assert 0.88 <= ratio2 <= 1.10
    assert -2 <= shift2 <= 2


def test_mix_stem_aware_mashup_zero_vocal_overlap_and_lufs():
    chapters = []
    titles = ["Em Thua Cô Ta", "Khó Vẽ Nụ Cười", "Họ Yêu Ai Mất Rồi"]
    for i, t in enumerate(titles):
        inst = _mk_tone_stereo(8.0, 110.0 + i * 35.0, amp=0.18)
        voc = np.zeros_like(inst)
        s0 = int(1.0 * TARGET_SR)
        s1 = int(6.0 * TARGET_SR)
        voc[s0:s1] = _mk_tone_stereo(5.0, 330.0 + i * 50.0, amp=0.22)
        segs = [
            _mk_seg(0, 1000, 3200, "Cô ấy tốt hơn em à", t),
            _mk_seg(1, 3400, 5800, "Cô ta cũng thương anh à", t),
        ]
        chapters.append(
            {
                "vocals": voc,
                "inst": inst,
                "segments": segs,
                "effective_bpm": 132.0,
                "is_tempo_bridge": (i == 2),
                "title": t,
                "meta": {"title": t},
            }
        )

    res = mix_stem_aware_mashup(
        chapter_arrays=chapters,
        sr=TARGET_SR,
        target_bpm=132.0,
        crossfade_beats=4.0,
        target_lufs=-14.0,
        min_vocal_gap_sec=1.18,
    )

    assert res["master"].shape[1] == 2
    assert res["peak_linear"] <= 0.90  # <= -0.9 dBFS (target -1.0 dBTP)
    assert -15.5 <= res["integrated_lufs"] <= -12.5
    assert len(res["transitions"]) == 2
    for tr in res["transitions"]:
        assert tr["vocalOverlapMs"] == 0
        assert tr["vocalGapMs"] >= 1150
    measured = measure_integrated_lufs(res["master"], sr=TARGET_SR)
    assert -15.5 <= measured <= -12.5


def test_build_project_json_multi_chapter_monotonic():
    ch_specs = [
        {"title": "Em Thua Cô Ta", "artist": "Min Quỳnh Anh", "function_name": "emThuaCoTa", "mashup_start_ms": 0, "vocal_start_ms": 1200},
        {"title": "Khó Vẽ Nụ Cười", "artist": "ĐạtG x DuUyên", "function_name": "khoVeNuCuoi", "mashup_start_ms": 6200, "vocal_start_ms": 7200},
        {"title": "Họ Yêu Ai Mất Rồi", "artist": "Doãn Hiếu", "function_name": "hoYeuAiMatRoi", "mashup_start_ms": 12000, "vocal_start_ms": 13200},
        {"title": "Chia Tay", "artist": "Bùi Anh Tuấn", "function_name": "chiaTay", "mashup_start_ms": 18000, "vocal_start_ms": 19200},
    ]
    segs = [
        _mk_seg(0, 1200, 3200, "Cô ấy tốt hơn em à", "Em Thua Cô Ta"),
        _mk_seg(1, 3500, 5600, "Bao lâu dựng xây nay phải thua một người thứ ba", "Em Thua Cô Ta"),
        _mk_seg(2, 7200, 9200, "Nhiều lần em muốn anh vui mà thôi", "Khó Vẽ Nụ Cười"),
        _mk_seg(3, 9500, 11400, "Hoạ vào nét môi anh nở cười tươi", "Khó Vẽ Nụ Cười"),
        _mk_seg(4, 13200, 15200, "Em ra đi để lại nỗi cô đơn đằng sau", "Họ Yêu Ai Mất Rồi"),
        _mk_seg(5, 15500, 17400, "Mặc cho những vỡ nát nơi anh em có thấy đâu", "Họ Yêu Ai Mất Rồi"),
        _mk_seg(6, 19200, 21400, "Chia tay có như là mình vô tâm chẳng nhớ nhung gì", "Chia Tay"),
        _mk_seg(7, 21700, 24000, "Vậy thì ta nên chia tay chia tay nhau nhé", "Chia Tay"),
    ]
    meta = MediaInfo(
        source="mashup",
        is_url=False,
        title="Mashup 4 Bài",
        artist="Lyrics Code Studio",
        track="Mashup 4 Bài",
        description="",
        hashtags=[],
        duration_ms=26000,
        master_audio_path="",
        analysis_16k_path="",
        audio_sha256="abc123",
    )
    ver = VerifiedLyricsResult(
        language="vi",
        segments=segs,
        identified_tracks=[{"track_name": c["title"], "artist_name": c["artist"]} for c in ch_specs],
        queries_used=[],
        sources_queried=["lrclib"],
        overall_confidence=96.0,
        verified_line_count=len(segs),
        total_line_count=len(segs),
        dropped_hallucinations=0,
    )
    beats = BeatAnalysis(
        bpm=132.0,
        beats_ms=list(range(0, 26000, 455)),
        drop_ms=[7200, 13200, 19200],
        fps=60,
        bass_envelope=[40] * 1560,
        mid_envelope=[30] * 1560,
        high_envelope=[20] * 1560,
    )

    proj = build_project_json(
        project_id="test-mashup-4",
        meta=meta,
        verified=ver,
        beats=beats,
        lang="ts",
        preset="macro-3d-vscode",
        aspect="9:16",
        fps=60,
        chapters=ch_specs,
    )

    decls = [ln["rawCode"] for ln in proj["lines"] if ln["kind"] == "declaration"]
    assert decls == [
        "async function emThuaCoTa() {",
        "async function khoVeNuCuoi() {",
        "async function hoYeuAiMatRoi() {",
        "async function chiaTay() {",
    ]
    assert proj["meta"]["fileName"] == "mashupLyricsCode.ts"

    tl_check = verify_timeline_monotonicity(proj, fps_list=(30, 60), subframes=2)
    assert tl_check["ok"] is True, f"Timeline violations found: {tl_check['violations'][:5]}"


def test_solve_optimal_key_chain_camelot_zero_clash():
    from backend.pipeline.mashup_builder import camelot_step_cost, solve_optimal_key_chain

    # G#m(8), C#m(1), Fm(5), Bm(11) -> shift [0, 0, +1, 0] => G#m -> C#m -> F#m -> Bm (all -1 Camelot steps!)
    pcs = [8, 1, 5, 11]
    shifts = solve_optimal_key_chain(pcs, max_shift=2)
    assert shifts == [0, 0, 1, 0]
    shifted = [(p + s) % 12 for p, s in zip(pcs, shifts)]
    for a, b in zip(shifted, shifted[1:]):
        assert camelot_step_cost(a, b) <= 0.6


def test_fx_director_loading_interludes_on_gaps():
    ch_specs = [
        {"title": "Em Thua Cô Ta", "artist": "Min Quỳnh Anh", "function_name": "emThuaCoTa", "mashup_start_ms": 0, "vocal_start_ms": 1800},
        {"title": "Khó Vẽ Nụ Cười", "artist": "ĐạtG x DuUyên", "function_name": "khoVeNuCuoi", "mashup_start_ms": 5000, "vocal_start_ms": 8200},
    ]
    segs = [
        _mk_seg(0, 1800, 4200, "Cô ấy tốt hơn em à", "Em Thua Cô Ta"),
        _mk_seg(1, 8200, 10800, "Nhiều lần em muốn anh vui mà thôi", "Khó Vẽ Nụ Cười"),
    ]
    meta = MediaInfo(
        source="mashup",
        is_url=False,
        title="Mashup Loading Test",
        artist="Test",
        track="Mashup Loading Test",
        description="",
        hashtags=[],
        duration_ms=14000,
        master_audio_path="",
        analysis_16k_path="",
        audio_sha256="def456",
    )
    ver = VerifiedLyricsResult(
        language="vi",
        segments=segs,
        identified_tracks=[],
        queries_used=[],
        sources_queried=["lrclib"],
        overall_confidence=99.0,
        verified_line_count=2,
        total_line_count=2,
        dropped_hallucinations=0,
    )
    beats = BeatAnalysis(
        bpm=88.0,
        beats_ms=list(range(0, 14000, 682)),
        drop_ms=[],
        fps=60,
        bass_envelope=[35] * 840,
        mid_envelope=[30] * 840,
        high_envelope=[20] * 840,
    )
    proj = build_project_json("test-loading", meta, ver, beats, lang="ts", fps=60, chapters=ch_specs)
    interludes = proj["fxPlan"]["interludes"]
    assert len(interludes) >= 2
    assert all(sp["label"] == "LOADING" for sp in interludes)
    # Ensure no LOADING interlude overlaps any code line
    for sp in interludes:
        for ln in proj["lines"]:
            assert sp["endMs"] <= ln["startMs"] or sp["startMs"] >= ln["endMs"], f"Overlap {sp} with {ln['rawCode']}"

    tl_check = verify_timeline_monotonicity(proj, fps_list=(30, 60), subframes=2)
    assert tl_check["ok"] is True, f"Timeline violations found: {tl_check['violations'][:5]}"


def test_solve_single_tonic_key_chain_locks_all_chapters_to_dm():
    from backend.pipeline.mashup_builder import solve_single_tonic_key_chain

    # D#m(3), C#m(1), Fm(5), Bm(11) -> Dm(2) with shifts [-1, +1, -3, +3]
    pcs = [3, 1, 5, 11]
    tonic_pc, shifts = solve_single_tonic_key_chain(pcs, max_shift=3)
    assert tonic_pc == 2
    assert shifts == [-1, 1, -3, 3]
    assert all((pc + sh) % 12 == 2 for pc, sh in zip(pcs, shifts))


def test_harmonic_locked_f0_octave_folding_preserves_pitch_class():
    from backend.pipeline.vocal_unifier import compute_harmonic_locked_f0

    # Two phrases one octave apart (~185 Hz male + ~370 Hz female) with 25-frame silent gap
    p1 = np.full(40, 185.0, dtype=np.float32)
    gap = np.zeros(25, dtype=np.float32)
    p2 = np.full(40, 370.0, dtype=np.float32)
    raw_f0 = np.concatenate([p1, gap, p2])

    shift_harmonic = 1
    ref_med = 196.0
    locked, octs = compute_harmonic_locked_f0(raw_f0, shift_harmonic=shift_harmonic, ref_median_f0_hz=ref_med)

    assert len(octs) == 2
    assert octs == [0, -1]
    voiced = raw_f0 > 1.0
    shifted_only = raw_f0[voiced] * (2.0 ** (shift_harmonic / 12.0))
    # Both phrases land within +-2 semitones of ref_med
    semi_dist = np.abs(12.0 * np.log2(locked[voiced] / ref_med))
    assert float(np.max(semi_dist)) <= 2.0
    # Pitch-class deviation vs shifted_only must be 0.00 cents (mod 1200)
    cents_diff = np.abs(1200.0 * np.log2(locked[voiced] / shifted_only))
    pc_err = np.minimum(cents_diff % 1200.0, 1200.0 - (cents_diff % 1200.0))
    assert float(np.max(pc_err)) < 1e-3


def test_ltas_spectral_matching_reduces_centroid_spread():
    from scipy.signal import butter, sosfiltfilt

    from backend.pipeline.vocal_unifier import (
        compute_ltas_profile_db,
        match_ltas_spectral_envelope,
        measure_f0_and_centroid,
    )

    sr = TARGET_SR
    dur = 2.5
    t = np.arange(int(sr * dur), dtype=np.float64) / float(sr)
    # Rich harmonic source (~220 Hz) shaped into dark vs bright vocal-like spectra
    base = sum((1.0 / (k ** 0.7)) * np.sin(2.0 * math.pi * 220.0 * k * t) for k in range(1, 28))
    sos_dark = butter(2, 1600.0 / (0.5 * sr), btype="lowpass", output="sos")
    sos_bright = butter(2, 1400.0 / (0.5 * sr), btype="highpass", output="sos")
    dark = sosfiltfilt(sos_dark, base).astype(np.float32)
    bright = (0.35 * base + 0.9 * sosfiltfilt(sos_bright, base)).astype(np.float32)
    target = (0.75 * base).astype(np.float32)

    dark_m = match_ltas_spectral_envelope(dark, compute_ltas_profile_db(target, sr=sr), sr=sr, max_gain_db=4.5)
    bright_m = match_ltas_spectral_envelope(bright, compute_ltas_profile_db(target, sr=sr), sr=sr, max_gain_db=4.5)

    _, c_dark_raw = measure_f0_and_centroid(dark, sr=sr)
    _, c_bright_raw = measure_f0_and_centroid(bright, sr=sr)
    _, c_dark_new = measure_f0_and_centroid(dark_m, sr=sr)
    _, c_bright_new = measure_f0_and_centroid(bright_m, sr=sr)

    raw_spread = abs(c_bright_raw - c_dark_raw)
    new_spread = abs(c_bright_new - c_dark_new)
    assert raw_spread > 800.0
    assert new_spread < raw_spread * 0.65, f"Expected substantial LTAS convergence: {raw_spread} -> {new_spread}"


def test_sanitize_lyric_homoglyphs_and_mashup_queries():
    from backend.pipeline.lyrics_verifier import _build_search_queries, sanitize_lyric_homoglyphs

    dirty = (
        "[00:12.50]\u03f9òn hoài loa\u0443 hoa\u0443\n"
        "Hàng ngàn ngôi sao dìu em đến (dìu em đến)\n"
        "\u0405ao chưa xiết đôi bàn ta\u0443\n"
        "(YA)\n"
    )
    cleaned = sanitize_lyric_homoglyphs(dirty)
    lines = [ln for ln in cleaned.splitlines() if ln.strip()]
    assert lines == [
        "[00:12.50]Còn hoài loay hoay",
        "Hàng ngàn ngôi sao dìu em đến",
        "Sao chưa xiết đôi bàn tay",
    ]
    for ch in ("\u03f9", "\u0405", "\u0443"):
        assert ch not in cleaned

    meta = MediaInfo(
        source="https://api.soundcloud.com/tracks/test",
        is_url=True,
        title="Siêu Cô Đơn x Sao Mình Chưa Nắm Tay Nhau",
        artist="Yan Nguyễn",
        track="Siêu Cô Đơn x Sao Mình Chưa Nắm Tay Nhau",
        description="",
        hashtags=[],
        duration_ms=284500,
        master_audio_path="",
        analysis_16k_path="",
        audio_sha256="xyz",
    )
    qs = _build_search_queries(meta, [])
    low_qs = [q.lower() for q in qs]
    assert any("siêu cô đơn" in q and "sao mình" not in q for q in low_qs), qs
    assert any("sao mình chưa nắm tay nhau" in q and "siêu cô đơn" not in q for q in low_qs), qs


def test_derive_song_identifiers_mashup_and_section_reset_closes_all_blocks():
    from backend.transpiler.code_transpiler import derive_song_identifiers

    fname_ts, fn_ts = derive_song_identifiers("Siêu Cô Đơn x Sao Mình Chưa Nắm Tay Nhau", lang="ts")
    assert fname_ts == "sieuCoDonMashup.ts"
    assert fn_ts == "sieuCoDon"
    fname_py, fn_py = derive_song_identifiers("Siêu Cô Đơn x Sao Mình Chưa Nắm Tay Nhau", lang="py")
    assert fname_py == "sieu_co_don_mashup.py"
    assert fn_py == "sieu_co_don"

    # Conditional block ("Nếu mai...") followed by a 6s EDM drop must close BOTH '{' braces and switch function name
    segs = [
        _mk_seg(0, 1000, 3200, "Quanh mình quạnh hiu như khi đôi mi chưa khép bao giờ", "Siêu Cô Đơn - Yan Nguyễn"),
        _mk_seg(1, 3600, 6200, "Nếu mai sau ta còn gặp nhau", "Siêu Cô Đơn - Yan Nguyễn"),
        _mk_seg(2, 12500, 15200, "Vậy sao chưa cầm tay nhau để đông không còn", "Sao Mình Chưa Nắm Tay Nhau - Yan Nguyễn"),
    ]
    meta = MediaInfo(
        source="sc",
        is_url=True,
        title="Siêu Cô Đơn x Sao Mình Chưa Nắm Tay Nhau",
        artist="Yan Nguyễn",
        track="Siêu Cô Đơn x Sao Mình Chưa Nắm Tay Nhau",
        description="",
        hashtags=[],
        duration_ms=18000,
        master_audio_path="",
        analysis_16k_path="",
        audio_sha256="mash1",
    )
    ver = VerifiedLyricsResult(
        language="vi",
        segments=segs,
        identified_tracks=[
            {"track_name": "Siêu Cô Đơn", "artist_name": "Yan Nguyễn"},
            {"track_name": "Sao Mình Chưa Nắm Tay Nhau", "artist_name": "Yan Nguyễn"},
        ],
        queries_used=[],
        sources_queried=["lrclib"],
        overall_confidence=95.0,
        verified_line_count=3,
        total_line_count=3,
        dropped_hallucinations=0,
    )
    beats = BeatAnalysis(
        bpm=140.0,
        beats_ms=list(range(0, 18000, 428)),
        drop_ms=[7500],
        fps=60,
        bass_envelope=[40] * 1080,
        mid_envelope=[30] * 1080,
        high_envelope=[20] * 1080,
    )
    proj = build_project_json("test-mash-reset", meta, ver, beats, lang="ts", fps=60)
    raw_lines = [ln["rawCode"] for ln in proj["lines"]]
    assert raw_lines[0] == "async function sieuCoDon() {"
    assert "async function saoMinhChuaNamTayNhau() {" in raw_lines
    # Count brace balance before the second declaration and at EOF
    opens = sum(ln.count("{") for ln in raw_lines)
    closes = sum(ln.count("}") for ln in raw_lines)
    assert opens == closes, f"Unbalanced braces: {raw_lines}"
    tl_check = verify_timeline_monotonicity(proj, fps_list=(30, 60), subframes=2)
    assert tl_check["ok"] is True, tl_check["violations"][:5]


