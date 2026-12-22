from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path
from typing import Any, Callable

import httpx
import numpy as np
import soundfile as sf
from rapidfuzz import fuzz
from scipy.signal import butter, sosfiltfilt
from unidecode import unidecode

from ..runtime_env import ensure_runtime_env
from .models import LyricSegment, MediaInfo, ReferenceCandidate, VerifiedLyricsResult, WordTiming

logger = logging.getLogger(__name__)

# Common Whisper hallucinations on instrumental/EDM breaks & YouTube intros/outros
HALLUCINATION_PATTERNS = [
    r"\bsubscribe\b",
    r"\bđăng ký kênh\b",
    r"\bđừng quên (nhấn|ấn|bấm|đăng ký)\b",
    r"\blike và share\b",
    r"\bnhấn chuông\b",
    r"\bghiền mì gõ\b",
    r"\bbỏ lỡ những video\b",
    r"\bcảm ơn (các )?bạn đã (theo dõi|xem|lắng nghe)\b",
    r"\bhẹn gặp lại\b",
    r"\bchúc các bạn nghe nhạc\b",
    r"\bsubtitles? by\b",
    r"\bamara\.org\b",
    r"\bterima kasih\b",
    r"\bmbc\b",
    r"\bphụ đề bởi\b",
    r"\blời bài hát tiếng việt\b",
    r"\bla\s+la\s+la\s+la\b",
]
_HALLUC_RE = re.compile("|".join(HALLUCINATION_PATTERNS), re.IGNORECASE)

_TITLE_NOISE_RE = re.compile(
    r"(\[[^\]]*\]|\([^\)]*\)|official\s*(mv|music\s*video|audio|lyric|lyrics)|"
    r"lyric(s)?\s*video|full\s*hd|4k|vinahouse|remix|tiktok|ver(\.|sion)?\s*\w*|"
    r"speed\s*up|slowed|reverb|cover|live|mashup|hot\s*trend|bgm|karaoke|"
    r"âm\s*thanh\s*gốc|original\s*sound|nhạc\s*nền)",
    re.IGNORECASE,
)

# Common Vietnamese & English hashtag syllables to break concatenated hashtags like #anhchilanguoithaythe
_VI_COMMON_TOKENS = sorted(
    [
        "nguoi", "thay", "khong", "chang", "chua", "duong", "thoi", "gian", "thuong", "nho",
        "buon", "chut", "quynh", "tinh", "duyen", "yeu", "xuan", "trang", "chieu", "trai",
        "tim", "phai", "ngay", "dem", "nhung", "cung", "muon", "chuyen", "giac", "nghe",
        "nhin", "trong", "ngoai", "truc", "lien", "duoc", "giot", "nuoc", "mat", "long",
        "minh", "nhau", "xanh", "nang", "phut", "giay", "cuoi", "truoc", "bien", "troi",
        "hoa", "roi", "may", "bay", "anh", "em", "chi", "la", "the", "con", "tin", "loi",
        "phan", "tran", "cua", "cho", "di", "ve", "lai", "mot", "hai", "tai", "sao", "dau",
        "vui", "hen", "gio", "day", "nam", "tay", "doi", "ta", "hay", "noi", "xin", "dung",
        "roi", "xa", "quen", "gui", "van", "mai", "het", "roi", "khi", "nao", "nhu", "vay",
        "nay", "qua", "lam", "hon", "ten", "ban", "be", "my", "girl", "love", "you", "and",
        "for", "the", "not", "can", "will", "just", "all", "are", "but", "was", "with",
        "bai", "hat", "nhac", "chill", "sad", "rap", "pop", "viet", "song",
    ],
    key=len,
    reverse=True,
)


def _segment_hashtag(tag: str) -> str:
    """Break concatenated hashtags like 'anhchilanguoithaythe' into space-separated words."""
    clean = re.sub(r"[^a-zA-ZÀ-ỹ0-9\s]", "", tag).strip()
    low = unidecode(clean).lower()
    # Skip generic TikTok tags
    if low in {"fyp", "viral", "xuhuong", "trending", "remix", "coder", "it", "tiktok", "music", "nhac", "lyrics", "lyric", "edit", "shorts", "reels", "pourtoi", "foryou", "foryoupage"}:
        return ""
    if " " in clean or len(clean) < 7:
        return clean
    # Greedy DP word segmentation using common Vietnamese/English tokens
    n = len(low)
    dp: list[tuple[int, list[str]] | None] = [None] * (n + 1)
    dp[0] = (0, [])
    for i in range(n):
        if dp[i] is None:
            continue
        score_i, words_i = dp[i]
        for tok in _VI_COMMON_TOKENS:
            L = len(tok)
            if i + L <= n and low[i : i + L] == tok:
                cand_score = score_i + L * L
                if dp[i + L] is None or cand_score > dp[i + L][0]:
                    dp[i + L] = (cand_score, words_i + [tok])
    if dp[n] is not None and len(dp[n][1]) >= 3:
        return " ".join(dp[n][1])
    return clean if any(ch.isupper() for ch in tag[1:]) else ""


def clean_song_title(raw: str) -> str:
    if not raw:
        return ""
    # Remove hashtags and emojis / odd symbols
    s = re.sub(r"#\S+", " ", raw)
    s = _TITLE_NOISE_RE.sub(" ", s)
    s = re.sub(r"[|_•·/\\—–-]+", " ", s)
    s = re.sub(r"[^\w\sÀ-ỹ'&-]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


_HOMOGLYPH_TRANS = str.maketrans({
    "\u0443": "y", "\u0423": "Y",
    "\u03f9": "C", "\u03f2": "c",
    "\u0421": "C", "\u0441": "c",
    "\u0405": "S", "\u0455": "s",
    "\u0456": "i", "\u0406": "I",
    "\u0430": "a", "\u0410": "A",
    "\u0435": "e", "\u0415": "E",
    "\u043e": "o", "\u041e": "O",
    "\u0440": "p", "\u0420": "P",
    "\u0445": "x", "\u0425": "X",
})


def sanitize_lyric_homoglyphs(text: str) -> str:
    """Normalize anti-scrape Cyrillic/Greek lookalike chars to Latin, strip redundant echo parens, and drop ad-lib-only lines."""
    if not text:
        return ""
    out_lines: list[str] = []
    for raw_ln in text.splitlines():
        # Preserve LRC timestamp prefix if present
        ts_prefix = ""
        m_ts = re.match(r"^((?:\[\d+:\d+(?:[.,]\d+)?\])+)\s*(.*)$", raw_ln)
        if m_ts:
            ts_prefix = m_ts.group(1)
            body = m_ts.group(2)
        else:
            body = raw_ln
        body = unicodedata.normalize("NFC", body).translate(_HOMOGLYPH_TRANS).strip()
        if not body:
            if not ts_prefix:
                out_lines.append("")
            continue
        # Drop standalone ad-lib lines like "(YA)" or "(Oh)"
        if re.fullmatch(r"\([^()]{1,20}\)", body):
            continue
        # Strip trailing echo parenthetical when normalized echo text already appears earlier on the line
        m_echo = re.search(r"\s*\(([^()]{1,35})\)\s*$", body)
        if m_echo:
            inner = m_echo.group(1).strip()
            before = body[: m_echo.start()].strip()
            norm_inner = unidecode(inner).lower()
            norm_before = unidecode(before).lower()
            norm_inner = re.sub(r"[^a-z0-9\s]+", " ", norm_inner).strip()
            norm_before = re.sub(r"[^a-z0-9\s]+", " ", norm_before).strip()
            if norm_inner and norm_inner in norm_before:
                body = before
        out_lines.append(f"{ts_prefix}{body}" if ts_prefix else body)
    return "\n".join(out_lines)


def normalize_text(text: str, ascii_fold: bool = False, phonetic: bool = False) -> str:
    """Normalize Vietnamese/English lyric text for matching."""
    s = unicodedata.normalize("NFC", text).translate(_HOMOGLYPH_TRANS).lower().strip()
    # Expand common English contractions nicely
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[^\w\sÀ-ỹ']", " ", s)
    if ascii_fold:
        s = unidecode(s)
    if phonetic:
        s = unidecode(s)
        # Common Vietnamese sung-homophone folding (Northern/Southern & Whisper confusions)
        s = re.sub(r"\b(gi|r|d)", "d", s)
        s = re.sub(r"\btr", "ch", s)
        s = re.sub(r"\bx", "s", s)
        s = re.sub(r"y\b", "i", s)
        s = re.sub(r"qu", "kw", s)
        s = re.sub(r"k", "c", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def is_probably_english(text: str) -> bool:
    """Detect English lines inside bilingual Vietnamese remix/mashup tracks."""
    words = [w for w in re.findall(r"[A-Za-zÀ-ỹ']+", text) if w]
    if not words:
        return False
    # If any word contains Vietnamese-specific diacritics, it's Vietnamese
    if re.search(r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]", text.lower()):
        return False
    en_markers = {
        "i", "you", "my", "me", "your", "we", "our", "and", "the", "is", "are", "was",
        "don't", "can't", "won't", "not", "in", "on", "to", "for", "of", "with", "believe",
        "goodbye", "girl", "boy", "love", "heart", "baby", "never", "forever", "know",
        "that", "this", "feel", "need", "want", "got", "have", "been", "all", "no", "yes",
        "away", "stay", "say", "back", "time", "night", "day", "life", "mind", "eyes",
        "goodbye", "sorry", "you're", "i'm", "it's", "we're", "there", "here", "what",
    }
    low_words = [w.lower() for w in words]
    hit = sum(1 for w in low_words if w in en_markers)
    return hit >= 1 and hit / len(low_words) >= 0.25


def compute_vocal_activity_mask(vocals_wav: Path, hop_ms: int = 20) -> tuple[np.ndarray, float, int]:
    """Compute bandpass (140Hz-4kHz) vocal RMS dB curve and threshold."""
    audio, sr = sf.read(str(vocals_wav), dtype="float32", always_2d=True)
    mono = audio.mean(axis=1)
    if len(mono) < sr // 10:
        return np.array([-20.0], dtype=np.float32), -45.0, hop_ms

    # Focus on vocal fundamental + formant band
    nyq = sr / 2.0
    low = max(50.0, 140.0) / nyq
    high = min(nyq - 100.0, 4000.0) / nyq
    sos = butter(4, [low, high], btype="bandpass", output="sos")
    filtered = sosfiltfilt(sos, mono)

    hop = max(1, int(sr * hop_ms / 1000))
    n_frames = max(1, len(filtered) // hop)
    trimmed = filtered[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(trimmed * trimmed, axis=1) + 1e-12)
    rms_db = 20.0 * np.log10(rms + 1e-9)

    peak_db = float(np.percentile(rms_db, 98))
    thresh_db = max(-46.0, peak_db - 28.0)
    return rms_db.astype(np.float32), thresh_db, hop_ms


def _segment_has_vocal_energy(
    start_ms: int,
    end_ms: int,
    rms_db: np.ndarray,
    thresh_db: float,
    hop_ms: int,
) -> tuple[bool, float]:
    i0 = max(0, start_ms // hop_ms)
    i1 = min(len(rms_db), max(i0 + 1, (end_ms + hop_ms - 1) // hop_ms))
    if i0 >= len(rms_db):
        return False, 0.0
    window = rms_db[i0:i1]
    active_ratio = float(np.mean(window >= thresh_db))
    peak_in_win = float(np.max(window))
    return (active_ratio >= 0.12 or peak_in_win >= thresh_db + 4.0), active_ratio


def detect_vocal_islands(
    rms_db: np.ndarray,
    thresh_db: float,
    hop_ms: int,
    total_ms: int,
    min_silence_ms: int = 850,
    min_active_ms: int = 300,
    pad_ms: int = 280,
    max_island_ms: int = 22000,
) -> list[tuple[int, int]]:
    """Segment isolated vocals into tight active-vocal islands (<=22s) so 30s Whisper windows
    never straddle long EDM instrumental drops and collapse into YouTube boilerplate hallucinations.
    """
    n = len(rms_db)
    if n == 0 or total_ms <= 0:
        return []

    active = rms_db >= thresh_db
    if not np.any(active):
        return []

    # Bridge short breath gaps (< min_silence_ms) inside singing phrases
    max_gap_frames = max(1, min_silence_ms // hop_ms)
    bridged = active.copy()
    idx_active = np.flatnonzero(active)
    for k in range(len(idx_active) - 1):
        a0 = int(idx_active[k])
        a1 = int(idx_active[k + 1])
        if 1 < (a1 - a0) <= max_gap_frames:
            bridged[a0:a1] = True

    # Extract contiguous runs
    raw_islands: list[tuple[int, int]] = []
    min_frames = max(1, min_active_ms // hop_ms)
    i = 0
    while i < n:
        if not bridged[i]:
            i += 1
            continue
        j = i + 1
        while j < n and bridged[j]:
            j += 1
        true_active_frames = int(np.sum(active[i:j]))
        peak_db = float(np.max(rms_db[i:j]))
        if true_active_frames >= min_frames or peak_db >= thresh_db + 6.5:
            s_ms = max(0, i * hop_ms - pad_ms)
            e_ms = min(total_ms, j * hop_ms + pad_ms + 40)
            if raw_islands and s_ms <= raw_islands[-1][1] + 120:
                raw_islands[-1] = (raw_islands[-1][0], max(raw_islands[-1][1], e_ms))
            else:
                raw_islands.append((s_ms, e_ms))
        i = j

    # Subdivide any island > max_island_ms at its deepest local vocal energy valley
    final_islands: list[tuple[int, int]] = []
    smooth_win = max(3, 180 // hop_ms)
    kernel = np.ones(smooth_win, dtype=np.float32) / float(smooth_win)
    smooth_db = np.convolve(rms_db, kernel, mode="same")

    def _split_recursive(s_ms: int, e_ms: int) -> None:
        if e_ms - s_ms <= max_island_ms:
            final_islands.append((s_ms, e_ms))
            return
        # Look for quietest valley between 35% and 68% of the span
        lo_ms = s_ms + int((e_ms - s_ms) * 0.35)
        hi_ms = s_ms + int((e_ms - s_ms) * 0.68)
        f0 = max(0, lo_ms // hop_ms)
        f1 = min(n, max(f0 + 1, hi_ms // hop_ms))
        valley_f = f0 + int(np.argmin(smooth_db[f0:f1]))
        cut_ms = max(s_ms + 2000, min(e_ms - 2000, valley_f * hop_ms))
        _split_recursive(s_ms, min(total_ms, cut_ms + 120))
        _split_recursive(max(0, cut_ms - 120), e_ms)

    for s_ms, e_ms in raw_islands:
        _split_recursive(s_ms, e_ms)

    return final_islands


def _load_whisper_with_fallback(model_size: str, prefer_cuda: bool = True) -> tuple[Any, str]:
    from faster_whisper import WhisperModel

    ensure_runtime_env()
    use_cuda = False
    if prefer_cuda:
        try:
            import ctranslate2

            use_cuda = int(ctranslate2.get_cuda_device_count()) > 0
        except Exception:
            use_cuda = False

    probe_clip = np.zeros(8000, dtype=np.float32)
    last_err: Exception | None = None
    for candidate_size in dict.fromkeys((model_size, "medium", "small")):
        if use_cuda:
            for cuda_compute in ("int8_float16", "float16"):
                try:
                    logger.info("Loading faster-whisper '%s' (CUDA %s)...", candidate_size, cuda_compute)
                    m = WhisperModel(candidate_size, device="cuda", compute_type=cuda_compute)
                    list(m.transcribe(probe_clip, language="vi", beam_size=1, vad_filter=False)[0])
                    return m, f"{candidate_size}:cuda:{cuda_compute}"
                except Exception as exc:
                    logger.warning("CUDA Whisper (%s) unavailable for '%s': %s", cuda_compute, candidate_size, exc)
            use_cuda = False
        try:
            logger.info("Loading faster-whisper '%s' (CPU int8, 4 threads)...", candidate_size)
            m = WhisperModel(candidate_size, device="cpu", compute_type="int8", cpu_threads=4)
            return m, f"{candidate_size}:cpu"
        except Exception as exc:
            last_err = exc
            logger.warning("Failed to load faster-whisper '%s': %s", candidate_size, exc)
    raise RuntimeError(f"Could not load any faster-whisper model: {last_err}")


def transcribe_vocals(
    vocals_wav: Path,
    model_size: str = "large-v3-turbo",
    language: str | None = None,
    on_progress: Callable[[str, int, str], None] | None = None,
) -> tuple[list[LyricSegment], str, int, Any]:
    """Run island-segmented faster-whisper transcription on isolated vocals.wav with active hallucination rescue."""
    rms_db, thresh_db, hop_ms = compute_vocal_activity_mask(vocals_wav)
    whisper_model, model_tag = _load_whisper_with_fallback(model_size, prefer_cuda=True)
    use_cuda_active = model_tag.endswith(":cuda")

    from math import gcd
    from scipy.signal import resample_poly

    raw_audio, raw_sr = sf.read(str(vocals_wav), dtype="float32", always_2d=True)
    mono_full = raw_audio.mean(axis=1)
    if raw_sr != 16000:
        g = gcd(int(raw_sr), 16000)
        audio_16k = resample_poly(mono_full, 16000 // g, int(raw_sr) // g).astype(np.float32)
    else:
        audio_16k = mono_full.astype(np.float32)
    audio_16k = np.ascontiguousarray(audio_16k, dtype=np.float32)
    total_ms = int(round(len(audio_16k) * 1000.0 / 16000.0))

    islands = detect_vocal_islands(rms_db, thresh_db, hop_ms, total_ms)
    if not islands:
        islands = [(0, total_ms)]

    def _decode_slice(
        model: Any,
        s_ms: int,
        e_ms: int,
        vad_on: bool,
        prompt: str | None,
        temps: float | tuple[float, ...] = 0.0,
    ) -> tuple[list[LyricSegment], str | None, int, bool]:
        i0 = max(0, int(s_ms * 16))
        i1 = min(len(audio_16k), max(i0 + 800, int(e_ms * 16)))
        clip = np.ascontiguousarray(audio_16k[i0:i1], dtype=np.float32)
        if len(clip) < 1600:
            return [], None, 0, False

        kwargs: dict[str, Any] = dict(
            language=language,
            word_timestamps=True,
            condition_on_previous_text=False,
            beam_size=2,
            temperature=temps,
            vad_filter=vad_on,
            no_speech_threshold=0.58,
            log_prob_threshold=-1.25,
        )
        if vad_on:
            kwargs["vad_parameters"] = dict(
                min_silence_duration_ms=380,
                speech_pad_ms=220,
                threshold=0.28,
            )
        if prompt:
            kwargs["initial_prompt"] = prompt
        if language is None:
            kwargs["multilingual"] = True

        segs_gen, info = model.transcribe(clip, **kwargs)
        det_l = getattr(info, "language", None)
        kept_local: list[LyricSegment] = []
        drop_local = 0
        had_halluc = False

        for seg in segs_gen:
            text = unicodedata.normalize("NFC", (seg.text or "").strip())
            if not text:
                continue
            seg_s = s_ms + max(0, int(round(seg.start * 1000)))
            seg_e = s_ms + max(int(round(seg.start * 1000)) + 50, int(round(seg.end * 1000)))

            if _HALLUC_RE.search(text):
                drop_local += 1
                had_halluc = True
                logger.info("Dropped hallucination boilerplate [%d-%dms]: %r", seg_s, seg_e, text)
                continue

            has_vocal, active_ratio = _segment_has_vocal_energy(seg_s, seg_e, rms_db, thresh_db, hop_ms)
            if not has_vocal:
                drop_local += 1
                logger.info("Dropped low-vocal-energy segment (ratio=%.2f): %r", active_ratio, text)
                continue

            toks = text.split()
            uniq_toks = len({t.lower().strip(",.!?;:") for t in toks})
            if (len(toks) >= 5 and uniq_toks <= 2) or (len(toks) >= 9 and uniq_toks <= 4):
                drop_local += 1
                had_halluc = True
                logger.info("Dropped repetition loop: %r", text)
                continue

            words: list[WordTiming] = []
            if seg.words:
                for w in seg.words:
                    wt = (w.word or "").strip()
                    if not wt:
                        continue
                    ws = max(seg_s, s_ms + int(round(w.start * 1000)))
                    we = max(ws + 20, s_ms + int(round(w.end * 1000)))
                    words.append(
                        WordTiming(
                            word=wt,
                            start_ms=ws,
                            end_ms=we,
                            confidence=float(getattr(w, "probability", 1.0)),
                        )
                    )
            if not words:
                words = _distribute_words_evenly(text, seg_s, seg_e)

            kept_local.append(
                LyricSegment(
                    index=0,
                    start_ms=words[0].start_ms,
                    end_ms=words[-1].end_ms,
                    text=text,
                    raw_asr_text=text,
                    words=words,
                    source="asr",
                    is_english=is_probably_english(text),
                )
            )
        return kept_local, det_l, drop_local, had_halluc

    def _island_active_stats(s_ms: int, e_ms: int) -> tuple[int, float]:
        f0 = max(0, s_ms // hop_ms)
        f1 = min(len(rms_db), max(f0 + 1, e_ms // hop_ms))
        win = rms_db[f0:f1]
        if len(win) == 0:
            return 0, -60.0
        act_ms = int(np.sum(win >= thresh_db + 1.5)) * hop_ms
        return act_ms, float(np.max(win))

    def _transcribe_island_with_rescue(s_ms: int, e_ms: int, depth: int = 0) -> tuple[list[LyricSegment], str | None, int]:
        segs, det_l, drops, had_halluc = _decode_slice(whisper_model, s_ms, e_ms, vad_on=True, prompt=None)
        act_ms, peak_db = _island_active_stats(s_ms, e_ms)

        # Check if a large portion (>3.5s) of an active vocal island was swallowed by a hallucination or VAD miss
        covered_ms = sum(max(0, x.end_ms - x.start_ms) for x in segs)
        needs_rescue = (
            act_ms >= 1100
            and peak_db >= thresh_db + 4.0
            and (len(segs) == 0 or (had_halluc and covered_ms < act_ms * 0.45))
        )
        if not needs_rescue:
            return segs, det_l, drops

        # Rescue Step 1: Split long island (>= 5.5s) at quietest internal valley and retry each half tightly
        if depth < 2 and (e_ms - s_ms) >= 5500:
            lo_f = max(0, (s_ms + (e_ms - s_ms) // 3) // hop_ms)
            hi_f = min(len(rms_db), max(lo_f + 1, (s_ms + 2 * (e_ms - s_ms) // 3) // hop_ms))
            mid_ms = (lo_f + int(np.argmin(rms_db[lo_f:hi_f]))) * hop_ms
            mid_ms = max(s_ms + 2000, min(e_ms - 2000, mid_ms))
            s1, l1, d1 = _transcribe_island_with_rescue(s_ms, mid_ms + 80, depth + 1)
            s2, l2, d2 = _transcribe_island_with_rescue(max(s_ms, mid_ms - 80), e_ms, depth + 1)
            combined = s1 + s2
            if combined:
                return combined, l1 or l2 or det_l, drops + d1 + d2

        # Rescue Step 2: Trim leading/trailing low-energy frames tightly and re-decode with temperature fallback on primary model
        f0 = max(0, s_ms // hop_ms)
        f1 = min(len(rms_db), max(f0 + 1, e_ms // hop_ms))
        strong = np.flatnonzero(rms_db[f0:f1] >= thresh_db + 2.0)
        ts_ms = max(s_ms, (f0 + int(strong[0])) * hop_ms - 100) if len(strong) > 0 else s_ms
        te_ms = min(e_ms, (f0 + int(strong[-1]) + 1) * hop_ms + 140) if len(strong) > 0 else e_ms

        segs_b, det_b, drops_b, _ = _decode_slice(
            whisper_model,
            ts_ms,
            te_ms,
            vad_on=False,
            prompt=None,
            temps=(0.0, 0.2, 0.4),
        )
        if segs_b:
            logger.info("Rescued %d vocal segments in [%d-%dms] via tight-slice decode!", len(segs_b), ts_ms, te_ms)
            return segs_b, det_b or det_l, drops + drops_b
        return segs, det_l, drops + drops_b

    # Pass 1: Fast single-sweep GPU transcription across full vocals (~8-12s total instead of 22x 30s Mel windows!)
    if on_progress:
        on_progress("verify", 38, f"[3/6] Đang nhận diện giọng hát toàn bài ({model_tag})...")
    pass1_segs, pass1_lang, pass1_drops, _ = _decode_slice(
        whisper_model,
        0,
        total_ms,
        vad_on=True,
        prompt=None,
    )

    all_segments: list[LyricSegment] = list(pass1_segs)
    lang_votes: dict[str, int] = {}
    if pass1_lang:
        lang_votes[pass1_lang] = max(1, len(pass1_segs))
    dropped_total = pass1_drops

    # Pass 2: Targeted Active-Vocal Gap Rescue — inspect uncovered timeline intervals (>= 2.2s)
    # and rescue ONLY active vocal islands that Pass 1 missed or dropped due to 30s YouTube hallucinations!
    covered_spans = sorted((s.start_ms, s.end_ms) for s in pass1_segs)
    uncovered_gaps: list[tuple[int, int]] = []
    cursor_ms = 0
    for cs, ce in covered_spans:
        if cs - cursor_ms >= 4200:
            uncovered_gaps.append((cursor_ms, cs))
        cursor_ms = max(cursor_ms, ce)
    if total_ms - cursor_ms >= 4200:
        uncovered_gaps.append((cursor_ms, total_ms))

    rescue_islands: list[tuple[int, int]] = []
    for gs, ge in uncovered_gaps:
        for is_ms, ie_ms in islands:
            ov_s = max(gs, is_ms)
            ov_e = min(ge, ie_ms)
            if ov_e - ov_s >= 2200:
                act_ms, peak_db = _island_active_stats(ov_s, ov_e)
                if act_ms >= 2000 and peak_db >= thresh_db + 5.5:
                    rescue_islands.append((max(0, ov_s - 140), min(total_ms, ov_e + 180)))

    n_rescue = len(rescue_islands)
    for idx, (is_ms, ie_ms) in enumerate(rescue_islands):
        if on_progress:
            pct = 48 + int(round(12.0 * (idx + 1) / max(1, n_rescue)))
            on_progress(
                "verify",
                min(60, pct),
                f"[3/6] Đang khôi phục phân đoạn vocal ẩn ({idx + 1}/{n_rescue}: {is_ms/1000:.0f}s-{ie_ms/1000:.0f}s)...",
            )
        segs_i, lang_i, drop_i = _transcribe_island_with_rescue(is_ms, ie_ms)
        dropped_total += drop_i
        if lang_i:
            lang_votes[lang_i] = lang_votes.get(lang_i, 0) + max(1, len(segs_i))
        all_segments.extend(segs_i)

    # Deduplicate / enforce monotonic ordering across island boundary overlaps
    all_segments.sort(key=lambda s: (s.start_ms, s.end_ms))
    deduped: list[LyricSegment] = []
    for seg in all_segments:
        if deduped:
            prev = deduped[-1]
            overlap_ms = prev.end_ms - seg.start_ms
            if overlap_ms > 220 and fuzz.ratio(normalize_text(prev.text, True), normalize_text(seg.text, True)) >= 80:
                continue
            if seg.start_ms < prev.end_ms:
                # Trim minor boundary overlap cleanly
                new_start = min(seg.end_ms - 60, prev.end_ms)
                if new_start >= seg.end_ms - 60:
                    continue
                seg.start_ms = new_start
                for w in seg.words:
                    if w.start_ms < new_start:
                        w.start_ms = new_start
                    if w.end_ms <= w.start_ms:
                        w.end_ms = w.start_ms + 30
        seg.index = len(deduped)
        deduped.append(seg)

    if language:
        detected_lang = language
    elif lang_votes:
        detected_lang = max(lang_votes.items(), key=lambda kv: kv[1])[0]
    else:
        detected_lang = "vi"

    logger.info(
        "ASR extracted %d vocal segments (pass1=%d, rescued_gaps=%d, lang=%s, model=%s, dropped=%d)",
        len(deduped),
        len(pass1_segs),
        n_rescue,
        detected_lang,
        model_tag,
        dropped_total,
    )
    return deduped, detected_lang, dropped_total, whisper_model


def _distribute_words_evenly(text: str, start_ms: int, end_ms: int) -> list[WordTiming]:
    toks = [t for t in text.split() if t]
    if not toks:
        return []
    total_dur = max(len(toks) * 40, end_ms - start_ms)
    weights = [max(2, len(t)) for t in toks]
    wsum = sum(weights)
    out: list[WordTiming] = []
    cur = start_ms
    for i, (tok, w) in enumerate(zip(toks, weights)):
        dur = int(round(total_dur * w / wsum))
        nxt = start_ms + total_dur if i == len(toks) - 1 else min(start_ms + total_dur - 20, cur + max(30, dur))
        out.append(WordTiming(word=tok, start_ms=cur, end_ms=max(cur + 25, nxt), confidence=0.5))
        cur = nxt
    return out


def _build_search_queries(meta: MediaInfo, asr_segments: list[LyricSegment]) -> list[str]:
    queries: list[str] = []
    seen: set[str] = set()

    def add(q: str) -> None:
        clean = re.sub(r"\s+", " ", q).strip()
        key = unidecode(clean).lower()
        if len(clean) >= 4 and key not in seen:
            seen.add(key)
            queries.append(clean)

    # 1. Explicit track + artist metadata (including individual parts of "Song A x Song B" mashups)
    def _add_split_parts(raw_title: str, artist_str: str) -> None:
        if not raw_title:
            return
        parts = [p.strip() for p in re.split(r"\s+(?:x|×|vs\.?|ft\.?)\s+|/", raw_title, flags=re.IGNORECASE) if p.strip()]
        if len(parts) >= 2:
            c_artist = clean_song_title(artist_str) if artist_str else ""
            for part in parts:
                c_part = clean_song_title(part)
                if len(c_part) >= 4:
                    if c_artist:
                        add(f"{c_part} {c_artist}")
                    add(c_part)

    if meta.track:
        _add_split_parts(meta.track, meta.artist)
    if meta.title:
        _add_split_parts(meta.title, meta.artist)

    if meta.track and meta.artist:
        add(f"{clean_song_title(meta.track)} {clean_song_title(meta.artist)}")
    if meta.track:
        add(clean_song_title(meta.track))
    if meta.title:
        cleaned = clean_song_title(meta.title)
        if cleaned and not any(g in cleaned.lower() for g in ("khi ban la", "pov", "dan it", "remix")):
            add(cleaned)

    # 2. Segmented hashtags (huge win for TikTok videos like #anhchilanguoithaythe!)
    for tag in meta.hashtags:
        seg = _segment_hashtag(tag)
        if seg and len(seg.split()) >= 3:
            add(seg)

    # 3. Longest/highest-confidence sung lines from ASR (identifies unnamed TikTok audios / mashups)
    ranked = sorted(
        [s for s in asr_segments if 4 <= len(s.text.split()) <= 14],
        key=lambda s: (len(s.text.split()), sum(w.confidence for w in s.words) / max(1, len(s.words))),
        reverse=True,
    )
    for seg in ranked[:5]:
        add(seg.text)

    return queries[:10]


def _query_lrclib(client: httpx.Client, query: str) -> list[ReferenceCandidate]:
    out: list[ReferenceCandidate] = []
    try:
        resp = client.get("https://lrclib.net/api/search", params={"q": query})
        if resp.status_code != 200:
            return out
        items = resp.json()
        if not isinstance(items, list):
            return out
        for item in items[:6]:
            plain = sanitize_lyric_homoglyphs(str(item.get("plainLyrics") or "")).strip()
            synced = sanitize_lyric_homoglyphs(str(item.get("syncedLyrics") or "")).strip()
            if not plain and not synced:
                continue
            out.append(
                ReferenceCandidate(
                    source="lrclib",
                    track_name=str(item.get("trackName") or item.get("name") or "").strip(),
                    artist_name=str(item.get("artistName") or "").strip(),
                    plain_lyrics=plain,
                    synced_lyrics=synced,
                    duration_sec=item.get("duration"),
                )
            )
    except Exception as exc:
        logger.debug("LRCLIB query failed for %r: %s", query, exc)
    return out


def _query_itunes_track_names(client: httpx.Client, query: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    try:
        resp = client.get(
            "https://itunes.apple.com/search",
            params={"term": query, "entity": "song", "limit": 4},
        )
        if resp.status_code != 200:
            return found
        data = resp.json()
        for item in data.get("results", []):
            tn = str(item.get("trackName") or "").strip()
            an = str(item.get("artistName") or "").strip()
            if tn and an:
                found.append((tn, an))
    except Exception as exc:
        logger.debug("iTunes query failed for %r: %s", query, exc)
    return found


def _query_syncedlyrics(query: str) -> list[ReferenceCandidate]:
    try:
        import syncedlyrics

        res = syncedlyrics.search(query, providers=["Lrclib", "NetEase", "Megalobiz"])
        if res and isinstance(res, str) and len(res.strip()) > 30:
            cleaned_res = sanitize_lyric_homoglyphs(res).strip()
            has_ts = bool(re.search(r"\[\d+:\d+", cleaned_res))
            return [
                ReferenceCandidate(
                    source="syncedlyrics",
                    track_name=query,
                    artist_name="",
                    plain_lyrics="" if has_ts else cleaned_res,
                    synced_lyrics=cleaned_res if has_ts else "",
                )
            ]
    except Exception as exc:
        logger.debug("syncedlyrics query failed for %r: %s", query, exc)
    return []


def fetch_reference_lyrics(
    meta: MediaInfo,
    asr_segments: list[LyricSegment],
    manual_lyrics_path: Path | None = None,
) -> tuple[list[ReferenceCandidate], list[str], list[str]]:
    """Query compliant public lyric APIs (LRCLIB, iTunes canonical lookup, syncedlyrics)
    plus optional user-supplied manual lyrics file.
    """
    candidates: list[ReferenceCandidate] = []
    sources_queried: list[str] = []
    queries = _build_search_queries(meta, asr_segments)

    if manual_lyrics_path and manual_lyrics_path.exists():
        text = sanitize_lyric_homoglyphs(manual_lyrics_path.read_text(encoding="utf-8", errors="ignore")).strip()
        if text:
            has_ts = bool(re.search(r"\[\d+:\d+", text))
            candidates.append(
                ReferenceCandidate(
                    source="manual_file",
                    track_name=meta.track or meta.title or manual_lyrics_path.stem,
                    artist_name=meta.artist,
                    plain_lyrics="" if has_ts else text,
                    synced_lyrics=text if has_ts else "",
                )
            )
            sources_queried.append("manual_file")
            return candidates, queries, sources_queried

    seen_tracks: set[str] = set()
    headers = {"User-Agent": "LyricsCodeStudio/1.0 (+local-tool)"}
    canonical_queries: list[str] = []

    with httpx.Client(timeout=8.0, headers=headers, follow_redirects=True) as client:
        sources_queried.extend(["lrclib", "itunes"])
        for q in queries:
            for cand in _query_lrclib(client, q):
                key = f"{unidecode(cand.track_name).lower()}|{unidecode(cand.artist_name).lower()}|{len(cand.lines())}"
                if key not in seen_tracks:
                    seen_tracks.add(key)
                    candidates.append(cand)
            # Also resolve canonical title+artist via iTunes for unaccented hashtags or lyric snippets
            if len(canonical_queries) < 6:
                for tn, an in _query_itunes_track_names(client, q):
                    clean_tn = clean_song_title(tn) or tn
                    cq = f"{clean_tn} {an}".strip()
                    if cq not in canonical_queries and cq not in queries:
                        canonical_queries.append(cq)

        for cq in canonical_queries[:4]:
            for cand in _query_lrclib(client, cq):
                key = f"{unidecode(cand.track_name).lower()}|{unidecode(cand.artist_name).lower()}|{len(cand.lines())}"
                if key not in seen_tracks:
                    seen_tracks.add(key)
                    cand.source = "itunes+lrclib"
                    candidates.append(cand)

    # Secondary fallback via syncedlyrics only if LRCLIB returned few candidates
    if len(candidates) < 2:
        sources_queried.append("syncedlyrics")
        for q in (canonical_queries[:2] + queries[:2])[:3]:
            for cand in _query_syncedlyrics(q):
                candidates.append(cand)

    logger.info("Fetched %d reference lyric candidates from %s", len(candidates), sources_queried)
    return candidates, queries + canonical_queries[:4], sources_queried


def _span_similarity(asr_text: str, ref_span: str) -> float:
    """Weighted similarity combining accented Vietnamese, ASCII-folded, and sung-homophone matching."""
    a_acc = normalize_text(asr_text, ascii_fold=False)
    r_acc = normalize_text(ref_span, ascii_fold=False)
    a_asc = normalize_text(asr_text, ascii_fold=True)
    r_asc = normalize_text(ref_span, ascii_fold=True)
    a_pho = normalize_text(asr_text, ascii_fold=True, phonetic=True)
    r_pho = normalize_text(ref_span, ascii_fold=True, phonetic=True)

    if not a_asc or not r_asc:
        return 0.0

    # Length compatibility penalty to prevent matching 4 words against 12 words
    na = len(a_asc.split())
    nr = len(r_asc.split())
    ratio_len = min(na, nr) / max(na, nr)
    if ratio_len < 0.55:
        return 0.0

    s_acc = fuzz.ratio(a_acc, r_acc)
    s_asc = fuzz.ratio(a_asc, r_asc)
    s_pho = fuzz.ratio(a_pho, r_pho)
    raw = 0.40 * s_acc + 0.35 * s_asc + 0.25 * s_pho
    # Slight length penalty when word counts differ noticeably
    return raw * (0.85 + 0.15 * ratio_len)


_DANGLING_TAIL_WORDS = {
    "một", "những", "các", "mọi", "mỗi", "chỉ", "là", "có", "được",
    "vẫn", "đang", "sẽ", "đã", "chẳng", "không", "chưa", "cứ", "hãy",
    "sự", "của", "trên", "dưới", "giữa", "trong", "với", "vào", "ra",
    "my", "your", "the", "a", "an", "to", "in", "of", "don't", "please",
}

_PRONOUN_SWAP_RE = re.compile(
    r"\b(my\s+girl|my\s+boy|anh|em|girl|boy)\b",
    re.IGNORECASE,
)


def _match_case(src: str, target_lower: str) -> str:
    if src.isupper() and len(src) > 1:
        return target_lower.upper()
    if src[0].isupper():
        return target_lower[0].upper() + target_lower[1:]
    return target_lower


def swap_cover_perspective_line(line: str) -> str:
    """Swap Vietnamese/English first/second-person romantic cover perspective (anh <-> em, my girl/girl <-> boy)."""
    def _repl(m: re.Match[str]) -> str:
        raw = m.group(0)
        low = re.sub(r"\s+", " ", raw.lower())
        if low == "anh":
            return _match_case(raw, "em")
        if low == "em":
            return _match_case(raw, "anh")
        if low == "my girl":
            return _match_case(raw, "boy")
        if low == "my boy":
            return _match_case(raw, "my girl")
        if low == "girl":
            return _match_case(raw, "boy")
        if low == "boy":
            return _match_case(raw, "girl")
        return raw

    return _PRONOUN_SWAP_RE.sub(_repl, line)


def _extract_pronoun_tokens(text: str) -> list[str]:
    norm = normalize_text(text, ascii_fold=False)
    return re.findall(r"\b(?:anh|em|boy|girl)\b", norm)


def _adapt_candidate_perspective(
    asr_segments: list[LyricSegment],
    ref_lines: list[str],
) -> tuple[list[str], bool]:
    """Detect whether the singer consistently sings a gender-swapped cover perspective (e.g. female cover of male song)
    and return perspective-adapted reference lines when statistically decisive.
    """
    if not asr_segments or not ref_lines:
        return ref_lines, False

    swapped_lines = [swap_cover_perspective_line(rl) for rl in ref_lines]
    if swapped_lines == ref_lines:
        return ref_lines, False

    orig_total = 0.0
    swap_total = 0.0
    orig_pronoun_hits = 0
    swap_pronoun_hits = 0
    pronoun_Bearing_segs = 0

    for seg in asr_segments:
        asr_p = _extract_pronoun_tokens(seg.raw_asr_text)
        best_o_sc = 0.0
        best_o_line = ""
        for rl in ref_lines:
            _, sc = _best_matching_span(seg.raw_asr_text, rl)
            if sc > best_o_sc:
                best_o_sc = sc
                best_o_line = rl

        best_s_sc = 0.0
        best_s_line = ""
        for rl in swapped_lines:
            _, sc = _best_matching_span(seg.raw_asr_text, rl)
            if sc > best_s_sc:
                best_s_sc = sc
                best_s_line = rl

        if max(best_o_sc, best_s_sc) >= 66.0:
            orig_total += best_o_sc
            swap_total += best_s_sc
            if asr_p:
                ref_o_p = _extract_pronoun_tokens(best_o_line)
                ref_s_p = _extract_pronoun_tokens(best_s_line)
                if ref_o_p or ref_s_p:
                    pronoun_Bearing_segs += 1
                    for p in ("anh", "em", "boy", "girl"):
                        orig_pronoun_hits += min(asr_p.count(p), ref_o_p.count(p))
                        swap_pronoun_hits += min(asr_p.count(p), ref_s_p.count(p))

    if (
        pronoun_Bearing_segs >= 4
        and swap_pronoun_hits >= orig_pronoun_hits + 4
        and swap_total >= orig_total + 12.0
    ):
        logger.info(
            "Detected gender-swapped cover vocal perspective (pronoun hits swapped=%d vs orig=%d; sim +%.1f)",
            swap_pronoun_hits,
            orig_pronoun_hits,
            swap_total - orig_total,
        )
        return swapped_lines, True

    return ref_lines, False


def _is_dangling_subspan(sub_words: list[str], ref_words: list[str], start_idx: int) -> bool:
    """Return True if a proper sub-span cuts off mid-modifier/determiner leaving an incomplete Vietnamese/English phrase."""
    if not sub_words or len(sub_words) >= len(ref_words):
        return False
    end_idx = start_idx + len(sub_words)
    last_raw = sub_words[-1]
    # If the span ends right at natural punctuation (comma, exclamation, question, closing paren), it's a clean clause break!
    if last_raw[-1:] in {",", ";", "!", "?", ")", "."}:
        return False
    last_clean = normalize_text(last_raw, ascii_fold=False)
    if end_idx < len(ref_words) and last_clean in _DANGLING_TAIL_WORDS:
        return True
    if len(sub_words) >= 2 and end_idx < len(ref_words):
        last_two = f"{normalize_text(sub_words[-2], False)} {last_clean}"
        if last_two in {"chẳng qua", "qua chỉ", "bỗng có", "chưa hề", "vẫn chưa", "tay nắm"}:
            return True
    return False


def _best_matching_span(asr_text: str, ref_line: str, allow_subspan: bool = True) -> tuple[str, float]:
    """Find best full-line or clean clause sub-span match inside a reference line."""
    asr_words = asr_text.split()
    ref_words = ref_line.split()
    if not asr_words or not ref_words:
        return ref_line, 0.0

    full_score = _span_similarity(asr_text, ref_line)
    best_span = ref_line
    best_score = full_score

    if not allow_subspan:
        return best_span, best_score

    # Check sliding sub-spans only when ref_line is substantially longer than asr_text (never clip off just 1 trailing word!)
    na = len(asr_words)
    nr = len(ref_words)
    if nr >= na + 2:
        max_sub = nr - 2
        for win_len in sorted({w for w in (max(2, na - 1), na, min(max_sub, na + 1)) if 2 <= w <= max_sub}):
            for i in range(0, nr - win_len + 1):
                sub_w = ref_words[i : i + win_len]
                if _is_dangling_subspan(sub_w, ref_words, i):
                    continue
                sub = " ".join(sub_w)
                sc = _span_similarity(asr_text, sub)
                # Slight bonus for prefix/suffix or comma-bounded clause, slight threshold over full line
                clause_bonus = 1.2 if (i == 0 or i + win_len == nr or sub_w[-1].endswith(",")) else 0.0
                if sc + clause_bonus > best_score + 1.5:
                    best_score = sc
                    best_span = sub

    return best_span, best_score


def _split_long_ref_line_into_clauses(ref_line: str, target_parts: int, weights: list[int]) -> list[str]:
    """Split a long compound reference line (e.g. 16-20 words) into natural comma/phrase clauses matching segment weights."""
    words = ref_line.split()
    if target_parts <= 1 or len(words) < 12:
        return [ref_line]

    # Prefer natural comma/semicolon break if available near the middle
    comma_breaks = [i + 1 for i, w in enumerate(words[:-3]) if i >= 2 and w.endswith((",", ";"))]
    total_w = max(1, sum(weights))
    first_ratio = weights[0] / total_w
    ideal_cut = max(3, min(len(words) - 3, int(round(len(words) * first_ratio))))

    if comma_breaks:
        cut = min(comma_breaks, key=lambda c: abs(c - ideal_cut))
        left = " ".join(words[:cut]).strip()
        right = " ".join(words[cut:]).strip()
        if left and right:
            return [left, right]

    # Otherwise avoid cutting right after a dangling modifier
    best_cut = ideal_cut
    for delta in (0, 1, -1, 2, -2):
        cand = ideal_cut + delta
        if 3 <= cand <= len(words) - 3 and not _is_dangling_subspan(words[:cand], words, 0):
            best_cut = cand
            break
    return [" ".join(words[:best_cut]), " ".join(words[best_cut:])]


def _project_lines_onto_asr_group(
    group: list[LyricSegment],
    out_lines: list[str],
    score: float,
    track_label: str,
    source_label: str,
) -> list[LyricSegment]:
    """Map 1..M verified reference lines onto the exact time envelope & word curve of 1..K consecutive ASR segments."""
    s_ms = group[0].start_ms
    e_ms = max(s_ms + 120 * len(out_lines), group[-1].end_ms)
    clean_lines = [unicodedata.normalize("NFC", ln.strip()) for ln in out_lines if ln.strip()]
    if not clean_lines:
        return list(group)

    # Single output line across 1..K ASR segments
    if len(clean_lines) == 1:
        txt = clean_lines[0]
        flat_asr_words = [w for seg in group for w in seg.words]
        toks = txt.split()
        if len(toks) == len(flat_asr_words) and flat_asr_words:
            mapped_words = [
                WordTiming(word=ft, start_ms=ow.start_ms, end_ms=ow.end_ms, confidence=ow.confidence)
                for ft, ow in zip(toks, flat_asr_words)
            ]
        else:
            mapped_words = _distribute_words_evenly(txt, s_ms, e_ms)
        return [
            LyricSegment(
                index=0,
                start_ms=mapped_words[0].start_ms if mapped_words else s_ms,
                end_ms=mapped_words[-1].end_ms if mapped_words else e_ms,
                text=txt,
                raw_asr_text=" ".join(g.raw_asr_text for g in group),
                words=mapped_words,
                source=source_label,
                match_score=score,
                matched_track=track_label,
                is_english=is_probably_english(txt),
            )
        ]

    # Multiple output lines: allocate timeline anchored along the flat ASR word timing curve
    flat_asr_words = [w for seg in group for w in seg.words]
    line_char_weights = [max(4, sum(len(t) for t in ln.split())) for ln in clean_lines]
    total_weight = sum(line_char_weights)
    result: list[LyricSegment] = []
    acc_w = 0
    cur_start = s_ms

    for idx, (ln_txt, lw) in enumerate(zip(clean_lines, line_char_weights)):
        acc_w += lw
        if idx == len(clean_lines) - 1:
            ln_end = e_ms
        elif len(flat_asr_words) >= len(clean_lines) * 2:
            frac = acc_w / total_weight
            w_pos = min(len(flat_asr_words) - 1, max(0, int(round(frac * len(flat_asr_words))) - 1))
            ln_end = max(cur_start + 220, min(e_ms - 180 * (len(clean_lines) - 1 - idx), flat_asr_words[w_pos].end_ms))
        else:
            frac = acc_w / total_weight
            ln_end = max(cur_start + 220, int(round(s_ms + frac * (e_ms - s_ms))))

        words = _distribute_words_evenly(ln_txt, cur_start, ln_end)
        raw_ref = group[min(idx, len(group) - 1)].raw_asr_text
        result.append(
            LyricSegment(
                index=0,
                start_ms=words[0].start_ms if words else cur_start,
                end_ms=words[-1].end_ms if words else ln_end,
                text=ln_txt,
                raw_asr_text=raw_ref,
                words=words,
                source=source_label,
                match_score=score,
                matched_track=track_label,
                is_english=is_probably_english(ln_txt),
            )
        )
        cur_start = min(e_ms - 80, ln_end + (30 if ln_end + 120 < e_ms else 0))
    return result


def _is_bilingual_line(text: str) -> bool:
    if "," not in text and ";" not in text:
        return False
    clauses = [cl.strip() for cl in re.split(r"[,;]", text) if cl.strip()]
    if len(clauses) < 2:
        return False
    langs = {is_probably_english(cl) for cl in clauses}
    return len(langs) == 2


def _is_lang_compatible(asr_text: str, ref_text: str) -> bool:
    asr_en = is_probably_english(asr_text)
    if asr_en == is_probably_english(ref_text):
        return True
    return asr_en and _is_bilingual_line(ref_text)


def reconcile_asr_with_reference(
    asr_segments: list[LyricSegment],
    candidates: list[ReferenceCandidate],
    language: str = "vi",
    min_match_score: float = 68.0,
    dropped_hallucinations: int = 0,
    queries_used: list[str] | None = None,
    sources_queried: list[str] | None = None,
) -> VerifiedLyricsResult:
    """2-pass sequence-aware & perspective-adaptive reconciler between draft ASR segments and official reference lyrics.

    1. Adapts reference pronouns when a gender-swapped cover is statistically detected (e.g. female cover of male song).
    2. Reconciles 1..4 consecutive ASR fragments against 1..3 consecutive full reference lines via Dynamic Programming,
       preventing mid-sentence truncations and rescuing noisy EDM chorus fragments via neighbor sequence continuity.
    """
    if not asr_segments:
        return VerifiedLyricsResult(
            language=language,
            segments=[],
            identified_tracks=[],
            queries_used=queries_used or [],
            sources_queried=sources_queried or [],
            overall_confidence=0.0,
            verified_line_count=0,
            total_line_count=0,
            dropped_hallucinations=dropped_hallucinations,
        )

    # Score each candidate (testing both original & cover-perspective-adapted lines)
    scored_candidates: list[tuple[float, int, ReferenceCandidate, list[str]]] = []
    for cand in candidates:
        raw_ref_lines = cand.lines()
        if not raw_ref_lines:
            continue
        adapted_lines, _ = _adapt_candidate_perspective(asr_segments, raw_ref_lines)
        hits = 0
        score_sum = 0.0
        for seg in asr_segments:
            best_sc = 0.0
            for rl in adapted_lines:
                if not _is_lang_compatible(seg.raw_asr_text, rl):
                    continue
                _, sc = _best_matching_span(seg.raw_asr_text, rl)
                if sc > best_sc:
                    best_sc = sc
            if best_sc >= min_match_score:
                hits += 1
                score_sum += best_sc
        if hits > 0 or cand.source == "manual_file":
            bonus = 1000.0 if cand.source == "manual_file" else 0.0
            scored_candidates.append((bonus + score_sum, hits, cand, adapted_lines))

    scored_candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
    # Keep top 2 distinct songs so bilingual mashups/remixes can match across both tracks!
    active_refs: list[tuple[ReferenceCandidate, list[str]]] = []
    seen_titles: set[str] = set()
    for _, hits, cand, ref_lines in scored_candidates:
        tkey = unidecode(f"{cand.track_name}|{cand.artist_name}").lower()
        if tkey in seen_titles:
            continue
        if cand.source == "manual_file" or hits >= max(1 if len(asr_segments) < 2 else 2, int(len(asr_segments) * 0.12)):
            seen_titles.add(tkey)
            active_refs.append((cand, ref_lines))
        if len(active_refs) >= 2:
            break

    if not active_refs:
        # No reference match: return clean NFC ASR segments
        clean_only: list[LyricSegment] = []
        for idx, seg in enumerate(asr_segments):
            txt = unicodedata.normalize("NFC", seg.raw_asr_text)
            clean_only.append(
                LyricSegment(
                    index=idx,
                    start_ms=seg.start_ms,
                    end_ms=seg.end_ms,
                    text=txt,
                    raw_asr_text=seg.raw_asr_text,
                    words=seg.words,
                    source="asr",
                    match_score=0.0,
                    matched_track="",
                    is_english=is_probably_english(txt),
                )
            )
        return VerifiedLyricsResult(
            language=language,
            segments=clean_only,
            identified_tracks=[],
            queries_used=queries_used or [],
            sources_queried=sources_queried or [],
            overall_confidence=45.0,
            verified_line_count=0,
            total_line_count=len(clean_only),
            dropped_hallucinations=dropped_hallucinations,
        )

    n_asr = len(asr_segments)

    # Precompute candidate block matches for ASR slices [i : i+k] (k in 1..4)
    # Transition tuple: (k, cand_idx, ref_start_j, ref_end_j, raw_sim, out_lines, track_label, src_label)
    block_options: list[list[tuple[int, int, int, int, float, list[str], str, str]]] = [[] for _ in range(n_asr)]
    neighbor_floor = max(53.0, min_match_score - 13.0)

    for i in range(n_asr):
        # Always include fallback unverified 1-segment ASR option
        seg_i = asr_segments[i]

        for k in range(1, min(4, n_asr - i) + 1):
            group = asr_segments[i : i + k]
            # Do not merge across large instrumental breaks (> 2.4s gap)
            if k > 1 and any(group[t].start_ms - group[t - 1].end_ms > 2400 for t in range(1, k)):
                break
            combined_asr = " ".join(g.raw_asr_text for g in group).strip()

            for c_idx, (cand, ref_lines) in enumerate(active_refs):
                track_lbl = f"{cand.track_name} - {cand.artist_name}".strip(" -")
                src_lbl = "manual" if cand.source == "manual_file" else "reference_verified"
                n_ref = len(ref_lines)

                if k == 1:
                    # Single ASR segment against single ref line (full line preferred, clean clause sub-span allowed)
                    best_per_j: list[tuple[float, int, int, list[str]]] = []
                    for j, rl in enumerate(ref_lines):
                        if not _is_lang_compatible(combined_asr, rl):
                            continue
                        span, sc = _best_matching_span(combined_asr, rl, allow_subspan=True)
                        if sc >= neighbor_floor:
                            # Prefer full reference line if similarity is close (within 3.5 pts and duration >= 2.0s)
                            full_sc = _span_similarity(combined_asr, rl)
                            chosen_txt = rl if (full_sc >= sc - 3.5 and (seg_i.end_ms - seg_i.start_ms) >= 1900) else span
                            best_per_j.append((sc, j, j, [chosen_txt]))

                    # Also check merged pair of 2 short consecutive ref lines for k=1
                    for j in range(n_ref - 1):
                        if not (
                            _is_lang_compatible(combined_asr, ref_lines[j])
                            and _is_lang_compatible(combined_asr, ref_lines[j + 1])
                        ):
                            continue
                        merged_ref = f"{ref_lines[j]} {ref_lines[j + 1]}"
                        if len(merged_ref.split()) <= len(combined_asr.split()) + 3:
                            sc2 = _span_similarity(combined_asr, merged_ref)
                            if sc2 >= min_match_score:
                                best_per_j.append((sc2 + 0.8, j, j + 1, [merged_ref]))

                    best_per_j.sort(key=lambda x: x[0], reverse=True)
                    for sc, j0, j1, lines_out in best_per_j[:6]:
                        block_options[i].append((1, c_idx, j0, j1, sc, lines_out, track_lbl, src_lbl))
                else:
                    # Multi-segment ASR group (k in 2..4) against m in 1..3 consecutive FULL reference lines!
                    group_langs = [is_probably_english(g.raw_asr_text) for g in group]
                    mixed_group = len(set(group_langs)) > 1
                    best_multi: list[tuple[float, int, int, list[str]]] = []
                    for m in range(1, min(3, n_ref) + 1):
                        if mixed_group and m != k and m != 1:
                            continue
                        for j in range(0, n_ref - m + 1):
                            ref_slice = ref_lines[j : j + m]
                            ref_langs = [is_probably_english(r) for r in ref_slice]
                            if mixed_group:
                                if m == 1:
                                    if not _is_bilingual_line(ref_slice[0]):
                                        continue
                                elif group_langs != ref_langs:
                                    continue
                            elif not all(rl_lang == group_langs[0] for rl_lang in ref_langs):
                                continue
                            joined_ref = " ".join(ref_slice)
                            sc = _span_similarity(combined_asr, joined_ref)
                            # Require multi-segment merge to solidly match the complete reference sentence(s)
                            min_req = max(61.0, min_match_score - 5.0)
                            if sc < min_req:
                                continue
                            if m == 1:
                                # Split extra-long compound line (>12 words & >5.2s) at natural comma/clause break
                                dur_group = group[-1].end_ms - group[0].start_ms
                                if len(ref_slice[0].split()) >= 13 and dur_group >= 5000:
                                    weights = [max(1, g.end_ms - g.start_ms) for g in group]
                                    clauses = _split_long_ref_line_into_clauses(ref_slice[0], 2, [weights[0], sum(weights[1:])])
                                    best_multi.append((sc + 2.2, j, j, clauses))
                                else:
                                    best_multi.append((sc + 2.2, j, j, [ref_slice[0]]))
                            else:
                                # Emit each complete reference line cleanly!
                                best_multi.append((sc + 2.6, j, j + m - 1, list(ref_slice)))

                    best_multi.sort(key=lambda x: x[0], reverse=True)
                    for sc, j0, j1, lines_out in best_multi[:4]:
                        block_options[i].append((k, c_idx, j0, j1, sc, lines_out, track_lbl, src_lbl))

    # Sequence-aware Dynamic Programming over ASR positions 0..n_asr
    # State keys at index i: (last_cand_idx, last_ref_j) -> (total_dp_score, back_ptr_info)
    dp_states: list[dict[tuple[int, int], tuple[float, tuple[int, int] | None, dict[str, Any] | None]]] = [
        {} for _ in range(n_asr + 1)
    ]
    dp_states[0][(-1, -999)] = (0.0, None, None)

    for i in range(n_asr):
        cur_map = dp_states[i]
        if not cur_map:
            continue

        # Keep top 8 states at each step for crisp O(N) performance
        top_states = sorted(cur_map.items(), key=lambda kv: kv[1][0], reverse=True)[:8]

        # Compute best raw 1-seg score for fallback diagnostic reporting
        best_raw_1 = 0.0
        for opt in block_options[i]:
            if opt[0] == 1 and opt[4] > best_raw_1:
                best_raw_1 = opt[4]

        for prev_key, (prev_dp, _, _) in top_states:
            prev_c, prev_j = prev_key

            # Option A: Verified reference transition (k in 1..4)
            for k, c_idx, j0, j1, raw_sc, lines_out, track_lbl, src_lbl in block_options[i]:
                is_contiguous = prev_c == c_idx and (j0 == prev_j + 1 or (j0 == prev_j and k == 1))
                is_near_forward = prev_c == c_idx and (prev_j + 1 < j0 <= prev_j + 3)

                # Borderline matches (< min_match_score) are ONLY accepted when anchored by sequence continuity!
                if raw_sc < min_match_score and not is_contiguous:
                    continue

                seq_bonus = 5.5 if (prev_c == c_idx and j0 == prev_j + 1) else (2.0 if is_near_forward else 0.0)
                step_gain = (raw_sc + seq_bonus) * k
                nxt_i = i + k
                nxt_key = (c_idx, j1)
                cand_dp = prev_dp + step_gain
                old = dp_states[nxt_i].get(nxt_key)
                if old is None or cand_dp > old[0]:
                    dp_states[nxt_i][nxt_key] = (
                        cand_dp,
                        prev_key,
                        {
                            "prev_i": i,
                            "k": k,
                            "verified": True,
                            "raw_sc": min(100.0, raw_sc),
                            "lines_out": lines_out,
                            "track_lbl": track_lbl,
                            "src_lbl": src_lbl,
                        },
                    )

            # Option B: Unverified raw ASR fallback for segment i (only pays ~57 pts so any solid verified match wins)
            fallback_gain = max(40.0, min(57.5, best_raw_1 * 0.85))
            nxt_key_fb = prev_key
            cand_fb = prev_dp + fallback_gain
            old_fb = dp_states[i + 1].get(nxt_key_fb)
            if old_fb is None or cand_fb > old_fb[0]:
                dp_states[i + 1][nxt_key_fb] = (
                    cand_fb,
                    prev_key,
                    {
                        "prev_i": i,
                        "k": 1,
                        "verified": False,
                        "raw_sc": best_raw_1,
                        "lines_out": [asr_segments[i].raw_asr_text],
                        "track_lbl": "",
                        "src_lbl": "asr",
                    },
                )

    # Backtrack optimal sequence
    end_key, _ = max(dp_states[n_asr].items(), key=lambda kv: kv[1][0])
    chosen_actions: list[dict[str, Any]] = []
    cur_i = n_asr
    cur_key: tuple[int, int] | None = end_key
    while cur_i > 0 and cur_key is not None:
        _, prev_key, action = dp_states[cur_i][cur_key]
        if action is None:
            break
        chosen_actions.append(action)
        cur_i = int(action["prev_i"])
        cur_key = prev_key
    chosen_actions.reverse()

    verified_segments: list[LyricSegment] = []
    verified_count = 0
    scores_all: list[float] = []

    for act in chosen_actions:
        i0 = int(act["prev_i"])
        k = int(act["k"])
        group = asr_segments[i0 : i0 + k]
        raw_sc = float(act["raw_sc"])
        if act["verified"]:
            emitted = _project_lines_onto_asr_group(
                group=group,
                out_lines=act["lines_out"],
                score=raw_sc,
                track_label=act["track_lbl"],
                source_label=act["src_lbl"],
            )
            for em in emitted:
                em.index = len(verified_segments)
                verified_segments.append(em)
                verified_count += 1
                scores_all.append(raw_sc)
        else:
            seg = group[0]
            txt = unicodedata.normalize("NFC", seg.raw_asr_text)
            verified_segments.append(
                LyricSegment(
                    index=len(verified_segments),
                    start_ms=seg.start_ms,
                    end_ms=seg.end_ms,
                    text=txt,
                    raw_asr_text=seg.raw_asr_text,
                    words=seg.words,
                    source="asr",
                    match_score=raw_sc,
                    matched_track="",
                    is_english=is_probably_english(txt),
                )
            )
            scores_all.append(max(35.0, min(65.0, raw_sc)))

    overall_conf = float(np.mean(scores_all)) if scores_all else 0.0
    return VerifiedLyricsResult(
        language=language,
        segments=verified_segments,
        identified_tracks=[c.to_summary() for c, _ in active_refs],
        queries_used=queries_used or [],
        sources_queried=sources_queried or [],
        overall_confidence=overall_conf,
        verified_line_count=verified_count,
        total_line_count=len(verified_segments),
        dropped_hallucinations=dropped_hallucinations,
    )


def extract_and_verify_lyrics(
    vocals_wav: Path,
    meta: MediaInfo,
    manual_lyrics_path: Path | None = None,
    model_size: str = "large-v3-turbo",
    language: str | None = None,
    on_progress: Callable[[str, int, str], None] | None = None,
) -> tuple[VerifiedLyricsResult, Any]:
    """End-to-end vocal ASR + public lyric database lookup + sequence/perspective reconciliation."""
    asr_segments, detected_lang, dropped, whisper_model = transcribe_vocals(
        vocals_wav,
        model_size=model_size,
        language=language,
        on_progress=on_progress,
    )
    if on_progress:
        on_progress("verify", 62, "[3/6] Đang tra cứu lời bài hát chuẩn từ LRCLIB / iTunes...")
    candidates, queries, sources = fetch_reference_lyrics(
        meta,
        asr_segments,
        manual_lyrics_path=manual_lyrics_path,
    )
    if on_progress:
        on_progress("verify", 67, "[3/6] Đang đối chiếu chuỗi phụ đề & chuẩn hóa ngôi xưng tiếng Việt...")
    verified = reconcile_asr_with_reference(
        asr_segments=asr_segments,
        candidates=candidates,
        language=detected_lang,
        dropped_hallucinations=dropped,
        queries_used=queries,
        sources_queried=sources,
    )
    return verified, whisper_model
