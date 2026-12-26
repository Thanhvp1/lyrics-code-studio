from __future__ import annotations

from backend.neon_water import (
    build_neon_water_meta_patch,
    pair_segments_into_couplets,
    split_display_title_lines,
)


def test_split_display_title_lines_vietnamese_diacritics() -> None:
    assert split_display_title_lines("Anh Chỉ Là Người Thay Thế - Huy Remix") == [
        "ANH CHỈ LÀ",
        "NGƯỜI THAY THẾ",
    ]
    assert split_display_title_lines("Bạc Phận (Official MV)") == ["BẠC PHẬN"]
    assert split_display_title_lines("Không Cảm Xúc") == ["KHÔNG", "CẢM XÚC"]


def test_pair_segments_into_couplets_contiguous_and_odd_tail() -> None:
    segs = [
        {"start_ms": 5650, "end_ms": 7210, "text": "Anh vẫn chưa hề quên được ai đó"},
        {"start_ms": 7210, "end_ms": 10710, "text": "Anh vẫn đang còn nhớ về ai đó"},
        {"start_ms": 10710, "end_ms": 13730, "text": "Babe please don't don't hold me"},
        {"start_ms": 13730, "end_ms": 17510, "text": "Babe please don't don't don't touch me"},
        {"start_ms": 17510, "end_ms": 20000, "text": "Câu cuối lẻ"},
    ]
    couplets = pair_segments_into_couplets(segs, duration_ms=22000)
    assert len(couplets) == 3
    assert couplets[0] == {
        "line1": "Anh vẫn chưa hề quên được ai đó",
        "line2": "Anh vẫn đang còn nhớ về ai đó",
        "startMs": 5650,
        "endMs": 10710,
    }
    assert couplets[1]["endMs"] == 17510
    assert couplets[2] == {
        "line1": "Câu cuối lẻ",
        "line2": "",
        "startMs": 17510,
        "endMs": 22000,
    }


def test_build_neon_water_meta_patch_skips_code_declarations() -> None:
    lines = [
        {"kind": "declaration", "lyricSource": "Title", "startMs": 0, "endMs": 1000},
        {"kind": "statement", "lyricSource": "Dòng 1", "startMs": 1500, "endMs": 3000},
        {"kind": "statement", "lyricSource": "Dòng 2", "startMs": 3000, "endMs": 4500},
        {"kind": "closer", "lyricSource": "", "startMs": 4600, "endMs": 4700},
    ]
    patch = build_neon_water_meta_patch(
        title="Anh Chỉ Là Người Thay Thế",
        artist="Huy Remix",
        segments_or_lines=lines,
        duration_ms=5000,
        comment_hooks=[
            {"author": "Huy Remix", "text": "hãy tạo ra âm nhạc", "startMs": 100, "endMs": 1200}
        ],
        backdrop_file="backdrop_art.jpg",
    )
    assert patch["titleLines"] == ["ANH CHỈ LÀ", "NGƯỜI THAY THẾ"]
    assert patch["creatorBadge"] == "Huy Remix"
    assert patch["verifiedBadge"] is True
    assert patch["backdropFile"] == "backdrop_art.jpg"
    assert len(patch["lyricCouplets"]) == 1
    assert patch["lyricCouplets"][0]["line1"] == "Dòng 1"
    assert patch["lyricCouplets"][0]["line2"] == "Dòng 2"
    assert len(patch["commentHooks"]) == 1
    assert patch["commentHooks"][0]["badge"] == "Tác giả"
