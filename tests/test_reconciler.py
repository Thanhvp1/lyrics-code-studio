import numpy as np
import soundfile as sf

from backend.pipeline.lyrics_verifier import (
    _segment_hashtag,
    is_probably_english,
    reconcile_asr_with_reference,
)
from backend.pipeline.models import LyricSegment, ReferenceCandidate, WordTiming


def _mk_seg(idx: int, start_ms: int, end_ms: int, text: str) -> LyricSegment:
    toks = text.split()
    step = max(80, (end_ms - start_ms) // max(1, len(toks)))
    words = [WordTiming(w, start_ms + i * step, start_ms + (i + 1) * step) for i, w in enumerate(toks)]
    return LyricSegment(index=idx, start_ms=start_ms, end_ms=end_ms, text=text, raw_asr_text=text, words=words)


def test_hashtag_segmentation_vietnamese():
    seg = _segment_hashtag("anhchilanguoithaythe")
    assert seg == "anh chi la nguoi thay the"
    assert _segment_hashtag("fyp") == ""
    assert _segment_hashtag("viral") == ""


def test_is_probably_english():
    assert is_probably_english("And I can't believe in")
    assert is_probably_english("Goodbye my girl")
    assert not is_probably_english("Anh vẫn chưa hề quên")
    assert not is_probably_english("Sự thật anh không còn tin em")


def test_reconcile_fixes_diacritics_and_preserves_remix_repeats():
    ref = ReferenceCandidate(
        source="lrclib",
        track_name="Anh Chỉ Là Người Thay Thế",
        artist_name="Mr. Siro",
        plain_lyrics="\n".join(
            [
                "You're not my girl",
                "Sự thật anh không còn tin em",
                "Chẳng còn muốn nghe lời phân trần của em",
                "Goodbye my girl",
                "Anh chỉ là người thay thế",
            ]
        ),
    )
    # Simulate noisy Whisper ASR output with wrong diacritics/homophones AND repeated chorus
    asr = [
        _mk_seg(0, 1000, 2600, "su that anh khong con tin em"),
        _mk_seg(1, 3000, 5000, "chang con muon nghe loi fan tran cua em"),
        _mk_seg(2, 6000, 7500, "anh chi la nguoi thay te"),
        # Mashup English hook not in Vietnamese ref
        _mk_seg(3, 8000, 9500, "And I can't believe in"),
        # Repeated remix drop line
        _mk_seg(4, 15000, 16500, "anh chi la nguoi thay te"),
    ]
    res = reconcile_asr_with_reference(asr, [ref], language="vi")
    assert res.verified_line_count == 4
    assert res.total_line_count == 5
    assert res.segments[0].text == "Sự thật anh không còn tin em"
    assert res.segments[1].text == "Chẳng còn muốn nghe lời phân trần của em"
    assert res.segments[2].text == "Anh chỉ là người thay thế"
    # Preserves mashup English line untouched
    assert res.segments[3].text == "And I can't believe in"
    assert res.segments[3].is_english is True
    # Preserves repeated chorus at 15s!
    assert res.segments[4].text == "Anh chỉ là người thay thế"
    assert res.segments[4].start_ms == 15000
    assert res.overall_confidence >= 70.0


def test_clean_generic_tiktok_metadata():
    from backend.pipeline.ingest import clean_generic_metadata

    t, a = clean_generic_metadata("âm thanh gốc - Ocean Music 🌊", "Ocean Music 🌊", "Khi bạn là dân IT #remix")
    assert t == "Khi bạn là dân IT #remix"
    assert a == ""

    t2, a2 = clean_generic_metadata("Original sound - DJ", "DJ", "âm thanh gốc - DJ")
    assert t2 == ""
    assert a2 == ""

    t3, a3 = clean_generic_metadata("Anh Chỉ Là Người Thay Thế", "Mr. Siro", "MV Official")
    assert t3 == "Anh Chỉ Là Người Thay Thế"
    assert a3 == "Mr. Siro"


def test_nfd_vietnamese_normalizes_to_nfc():
    import unicodedata

    nfd_line = unicodedata.normalize("NFD", "Thật quá khó để quên được em sao")
    assert nfd_line != unicodedata.normalize("NFC", nfd_line)

    ref = ReferenceCandidate(
        source="lrclib",
        track_name="Không Cảm Xúc",
        artist_name="Hồ Quang Hiếu",
        plain_lyrics=nfd_line,
    )
    asr = [_mk_seg(0, 1000, 3200, "that qua kho de quen duoc em sao")]
    res = reconcile_asr_with_reference(asr, [ref], language="vi")
    out = res.segments[0].text
    assert unicodedata.is_normalized("NFC", out)
    assert out == "Thật quá khó để quên được em sao"
    # Precomposed "được" is 4 codepoints (no dangling combining marks)
    assert "được" in out and len("được") == 4
    assert not any(0x0300 <= ord(ch) <= 0x036F for ch in out)


