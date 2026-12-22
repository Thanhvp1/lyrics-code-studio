from __future__ import annotations

import numpy as np
from fastapi.testclient import TestClient

from backend.pipeline.lyrics_verifier import (
    _HALLUC_RE,
    _distribute_words_evenly,
    detect_vocal_islands,
    reconcile_asr_with_reference,
)
from backend.pipeline.models import LyricSegment, ReferenceCandidate
from backend.server import app
from backend.transpiler.jizura_bridge import project_json_to_jizura


def _mk_seg(idx: int, s_ms: int, e_ms: int, text: str) -> LyricSegment:
    return LyricSegment(
        index=idx,
        start_ms=s_ms,
        end_ms=e_ms,
        text=text,
        raw_asr_text=text,
        words=_distribute_words_evenly(text, s_ms, e_ms),
        source="asr",
    )


def test_detect_vocal_islands_splits_edm_drops_and_caps_22s() -> None:
    hop_ms = 20
    total_ms = 60000
    n = total_ms // hop_ms
    rms_db = np.full(n, -48.0, dtype=np.float32)
    thresh_db = -30.0

    # 1s..29s: 28s active singing (must be split into two <=22s islands)
    rms_db[1000 // hop_ms : 29000 // hop_ms] = -16.0
    # 29s..44s: 15s EDM instrumental drop (< thresh_db)
    # 44s..55s: 11s active singing
    rms_db[44000 // hop_ms : 55000 // hop_ms] = -17.0

    islands = detect_vocal_islands(rms_db, thresh_db, hop_ms, total_ms, max_island_ms=22000)
    assert len(islands) == 3
    for s_ms, e_ms in islands:
        assert 0 <= s_ms < e_ms <= total_ms
        assert (e_ms - s_ms) <= 22000
    # Middle EDM instrumental gap (30s..43s) is excluded
    assert all(not (s_ms <= 36000 <= e_ms) for s_ms, e_ms in islands)


def test_hallucination_patterns_catch_ghien_mi_go_and_outros() -> None:
    assert _HALLUC_RE.search("Hãy subscribe cho kênh Ghiền Mì Gõ Để không bỏ lỡ những video hấp dẫn")
    assert _HALLUC_RE.search("Cảm ơn các bạn đã theo dõi và hẹn gặp lại.")
    assert _HALLUC_RE.search("Đừng quên nhấn đăng ký kênh để ủng hộ mình nhé")
    assert not _HALLUC_RE.search("Anh vẫn chưa hề quên được quá khứ")
    assert not _HALLUC_RE.search("Goodbye boy, sự thật em không còn tin anh")


def test_cover_perspective_adaptation_female_vocal() -> None:
    male_ref = ReferenceCandidate(
        source="lrclib",
        track_name="Anh Chỉ Là Người Thay Thế",
        artist_name="Mr. Siro",
        plain_lyrics="\n".join(
            [
                "Em vẫn chưa hề quên được ai đó",
                "Em vẫn đang vẫn còn nhớ về ai đó",
                "Em vẫn chưa hề quên được quá khứ",
                "Sao vẫn chấp nhận nói lời yêu anh",
                "Như vậy anh chẳng qua chỉ là người thay thế",
                "Goodbye my girl, sự thật anh không còn tin em",
                "Nhưng sao em có thể nói dối nhiều lần",
                "Em nói rằng chỉ yêu mình anh thôi?",
                "Hay chính anh đã quá tin?",
                "Từ đầu em chẳng hề yêu anh",
            ]
        ),
    )

    female_asr = [
        _mk_seg(0, 2660, 5720, "Anh vẫn chưa hề quên được ai đó"),
        _mk_seg(1, 5720, 9180, "Anh vẫn đã còn nhớ về ai đó"),
        _mk_seg(2, 16220, 19440, "Anh vẫn chưa hề quên được quá khứ"),
        _mk_seg(3, 19440, 22920, "Sao vẫn chẳng niệm nói là yêu em"),
        _mk_seg(4, 23130, 26390, "Như vậy em trong quá trường thay thế"),
        _mk_seg(5, 56160, 57080, "Goodbye boy"),
        _mk_seg(6, 57080, 60540, "Giờ tất em không còn tin anh"),
        _mk_seg(7, 170250, 173270, "Nhưng sao anh có thể nói dối nhờ là"),
        _mk_seg(8, 173270, 177820, "Anh nói rằng chỉ yêu mình em thôi"),
        _mk_seg(9, 178100, 181340, "Hay chính em đã quá tin"),
    ]

    res = reconcile_asr_with_reference(female_asr, [male_ref], language="vi")
    texts = [s.text for s in res.segments]
    joined = " | ".join(texts)

    assert res.verified_line_count == len(res.segments)
    assert "Anh vẫn chưa hề quên được ai đó" in texts
    assert "Sao vẫn chấp nhận nói lời yêu em" in texts
    assert "Như vậy em chẳng qua chỉ là người thay thế" in texts
    assert "Goodbye boy, sự thật em không còn tin anh" in joined
    assert "Goodbye my" not in joined
    assert "trong quá trường" not in joined


def test_multi_segment_reconciler_heals_split_lines_and_eliminates_gibberish() -> None:
    ref = ReferenceCandidate(
        source="lrclib",
        track_name="Anh Chỉ Là Người Thay Thế",
        artist_name="Mr. Siro",
        plain_lyrics="\n".join(
            [
                "Giờ đây em đang tay nắm tay ai, vui cười sáng nay trên con đường của đôi ta",
                "Trời xanh bỗng có một đám mây đen trêu đùa, cứ bao vây tâm trạng tối tăm giữa vực thẳm",
            ]
        ),
    )

    asr = [
        _mk_seg(0, 28590, 31500, "Giờ đây nghe tắm cá"),
        _mk_seg(1, 31500, 35750, "Cứ sáng nay trên con đường của đôi ta"),
        _mk_seg(2, 35750, 37850, "Vậy trời xanh mông có mùa"),
        _mk_seg(3, 37850, 40450, "Đêm chưa đưa cứ vào"),
        _mk_seg(4, 40450, 43130, "Vì tình trạng tôi thăm giữ vực thẳng"),
    ]

    res = reconcile_asr_with_reference(asr, [ref], language="vi")
    full_out = " ".join(s.text for s in res.segments)

    assert res.verified_line_count == len(res.segments)
    assert "đám mây đen trêu đùa" in full_out
    assert "vây tâm trạng tối tăm giữa vực thẳm" in full_out
    assert "Đêm chưa đưa cứ vào" not in full_out
    assert "tắm cá" not in full_out

    # Strict monotonic timestamps
    prev = 0
    for s in res.segments:
        assert s.start_ms >= prev
        assert s.end_ms > s.start_ms
        prev = s.end_ms


def test_preview_audio_and_slim_transpile_preview_endpoints() -> None:
    client = TestClient(app)

    r_proj = client.get("/api/projects/anh-chi-la-nguoi-thay-the")
    assert r_proj.status_code == 200
    data = r_proj.json()
    assert data.get("previewAudioUrl") == "/api/projects/anh-chi-la-nguoi-thay-the/preview-audio"

    r_head = client.head("/api/projects/anh-chi-la-nguoi-thay-the/preview-audio")
    assert r_head.status_code == 200
    assert "audio/mpeg" in r_head.headers.get("content-type", "")

    # Slim /api/transpile-preview with ONLY projectId (no 500 KB existingProject payload!)
    r_prev = client.post(
        "/api/transpile-preview",
        json={
            "jizuraProject": data["jizuraProject"],
            "projectId": "anh-chi-la-nguoi-thay-the",
            "lang": "ts",
            "preset": "macro-3d-vscode",
        },
    )
    assert r_prev.status_code == 200
    p_out = r_prev.json()["project"]
    assert len(p_out["beats"]["beatsMs"]) > 100

    # Web UI AI endpoints are intentionally removed (AI prep runs via Antigravity Agent)
    r_removed1 = client.post("/api/auto-sync", content=b"12345678")
    assert r_removed1.status_code in (404, 405)
    r_removed2 = client.post("/api/projects/analyze")
    assert r_removed2.status_code in (404, 405)

    # refresh_lyrics=True updates stale JIZURA lyrics while preserving visual style
    stale_jz = dict(data["jizuraProject"])
    stale_jz["style"] = "crimson"
    stale_jz["lyrics"] = "[00:01.00]Lời cũ bị thiếu"
    refreshed = project_json_to_jizura(data["project"], existing_jizura=stale_jz, refresh_lyrics=True)
    assert refreshed["style"] == "crimson"
    assert "Lời cũ bị thiếu" not in refreshed["lyrics"]
