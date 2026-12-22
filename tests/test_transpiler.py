from backend.pipeline.models import BeatAnalysis, LyricSegment, MediaInfo, VerifiedLyricsResult, WordTiming
from backend.transpiler.code_transpiler import build_project_json, derive_song_identifiers


def _make_sample_verified() -> VerifiedLyricsResult:
    segs = [
        LyricSegment(
            index=0, start_ms=1400, end_ms=2800,
            text="And I can't believe in", raw_asr_text="And I can't believe in",
            words=[
                WordTiming("And", 1400, 1650),
                WordTiming("I", 1650, 1850),
                WordTiming("can't", 1850, 2150),
                WordTiming("believe", 2150, 2550),
                WordTiming("in", 2550, 2800),
            ],
            source="reference_verified", match_score=96.0, is_english=True,
        ),
        LyricSegment(
            index=1, start_ms=3100, end_ms=5200,
            text="Anh vẫn chưa hề quên ai", raw_asr_text="anh van chua he quen ai",
            words=[
                WordTiming("Anh", 3100, 3400),
                WordTiming("vẫn", 3400, 3700),
                WordTiming("chưa", 3700, 4050),
                WordTiming("hề", 4050, 4350),
                WordTiming("quên", 4350, 4750),
                WordTiming("ai", 4750, 5200),
            ],
            source="reference_verified", match_score=94.0, is_english=False,
        ),
        LyricSegment(
            index=2, start_ms=5600, end_ms=7500,
            text="Anh chỉ là người thay thế", raw_asr_text="anh chi la nguoi thay the",
            words=[
                WordTiming("Anh", 5600, 5900),
                WordTiming("chỉ", 5900, 6200),
                WordTiming("là", 6200, 6500),
                WordTiming("người", 6500, 6850),
                WordTiming("thay", 6850, 7150),
                WordTiming("thế", 7150, 7500),
            ],
            source="reference_verified", match_score=99.0, is_english=False,
        ),
    ]
    return VerifiedLyricsResult(
        language="vi",
        segments=segs,
        identified_tracks=[{"source": "lrclib", "track_name": "Anh Chỉ Là Người Thay Thế", "artist_name": "Mr. Siro", "line_count": 20, "has_synced": True}],
        queries_used=["anh chi la nguoi thay the"],
        sources_queried=["lrclib"],
        overall_confidence=96.3,
        verified_line_count=3,
        total_line_count=3,
        dropped_hallucinations=0,
    )


def _make_media() -> MediaInfo:
    return MediaInfo(
        source="demo.wav", is_url=False, title="Anh Chỉ Là Người Thay Thế", artist="Mr. Siro",
        track="Anh Chỉ Là Người Thay Thế", description="", hashtags=[], duration_ms=10000,
        master_audio_path="/tmp/demo.wav", analysis_16k_path="/tmp/demo16k.wav", audio_sha256="abc",
    )


def _make_beats() -> BeatAnalysis:
    return BeatAnalysis(bpm=138.0, beats_ms=[0, 435, 870], drop_ms=[], fps=30, bass_envelope=[50] * 300, mid_envelope=[40] * 300, high_envelope=[30] * 300)


def test_derive_song_identifiers():
    assert derive_song_identifiers("Anh Chỉ Là Người Thay Thế (Remix)", "ts") == ("thayThe.ts", "thayThe")
    assert derive_song_identifiers("Anh Chỉ Là Người Thay Thế (Remix)", "py") == ("thay_the.py", "thay_the")
    assert derive_song_identifiers("Không Cảm Xúc - Hồ Quang Hiếu", "ts") == ("khongCamXuc.ts", "khongCamXuc")
    assert derive_song_identifiers("Không Cảm Xúc - Hồ Quang Hiếu", "py") == ("khong_cam_xuc.py", "khong_cam_xuc")


def test_ts_transpile_character_timestamp_locking_and_error_squiggle():
    proj = build_project_json("p1", _make_media(), _make_sample_verified(), _make_beats(), lang="ts")
    lines = proj["lines"]
    assert lines[0]["rawCode"] == "async function thayThe() {"
    # English line becomes glowing comment
    en_line = next(l for l in lines if "believe in" in l["rawCode"])
    assert en_line["kind"] == "comment_glow"
    assert en_line["rawCode"].startswith("// ")
    # First lyric char locked tightly to vocal start (1400ms)
    idx_and = en_line["rawCode"].find("And")
    assert abs(en_line["charTimestampsMs"][idx_and] - 1400) <= 35

    # Heartbreak error trigger generates throw Error with red squiggle range
    err_line = next(l for l in lines if l["kind"] == "error")
    assert 'throw Error("Anh chỉ là người thay thế");' == err_line["rawCode"]
    assert err_line["errorSquiggleRange"] is not None

    # Every line has exact 1:1 char timestamps and strictly non-decreasing timestamps
    for ln in lines:
        ts = ln["charTimestampsMs"]
        assert len(ts) == len(ln["rawCode"])
        assert ts == sorted(ts)


def test_py_transpile_valid_syntax_shape():
    proj = build_project_json("p2", _make_media(), _make_sample_verified(), _make_beats(), lang="py")
    lines = proj["lines"]
    assert lines[0]["rawCode"] == "async def thay_the():"
    en_line = next(l for l in lines if "believe in" in l["rawCode"])
    assert en_line["rawCode"].startswith("# ")
    err_line = next(l for l in lines if l["kind"] == "error")
    assert err_line["rawCode"].startswith("raise ValueError(")
