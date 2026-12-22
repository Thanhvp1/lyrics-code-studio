from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import soundfile as sf
from rapidfuzz import fuzz
from scipy.signal import butter, sosfiltfilt
from unidecode import unidecode

from .models import LyricSegment, MediaInfo, ReferenceCandidate, VerifiedLyricsResult, WordTiming

logger = logging.getLogger(__name__)

# Common Whisper hallucinations on instrumental/EDM breaks & YouTube intros
HALLUCINATION_PATTERNS = [
    r"\bsubscribe\b",
    r"\bđăng ký kênh\b",
    r"\blike và share\b",
    r"\bnhấn chuông\b",
    r"\bcảm ơn các bạn đã (theo dõi|xem)\b",
    r"\bsubtitles? by\b",
    r"\bamara\.org\b",
    r"\bterima kasih\b",
    r"\bmbc\b",
    r"\bphụ đề bởi\b",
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


def normalize_text(text: str, ascii_fold: bool = False, phonetic: bool = False) -> str:
    """Normalize Vietnamese/English lyric text for matching."""
    s = unicodedata.normalize("NFC", text).lower().strip()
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


def transcribe_vocals(
    vocals_wav: Path,
    model_size: str = "large-v3-turbo",
    language: str | None = None,
) -> tuple[list[LyricSegment], str, int, Any]:
    """Run faster-whisper int8 CPU transcription on isolated vocals.wav with anti-hallucination filtering."""
    from faster_whisper import WhisperModel

    rms_db, thresh_db, hop_ms = compute_vocal_activity_mask(vocals_wav)

    use_cuda = False
    try:
        import ctranslate2

        use_cuda = int(ctranslate2.get_cuda_device_count()) > 0
    except Exception:
        use_cuda = False

    whisper_model = None
    last_err = None
    for candidate_size in (model_size, "medium", "small"):
        if use_cuda:
            try:
                logger.info("Loading faster-whisper '%s' (CUDA float16)...", candidate_size)
                whisper_model = WhisperModel(candidate_size, device="cuda", compute_type="float16")
                break
            except Exception as exc:
                logger.warning("CUDA Whisper load failed for '%s' (%s); falling back to CPU int8...", candidate_size, exc)
                use_cuda = False
        try:
            logger.info("Loading faster-whisper '%s' (CPU int8, 4 threads)...", candidate_size)
            whisper_model = WhisperModel(candidate_size, device="cpu", compute_type="int8", cpu_threads=4)
            break
        except Exception as exc:
            last_err = exc
            logger.warning("Failed to load faster-whisper '%s': %s", candidate_size, exc)
    if whisper_model is None:
        raise RuntimeError(f"Could not load any faster-whisper model: {last_err}")

    import librosa

    audio_16k, _ = librosa.load(str(vocals_wav), sr=16000, mono=True)
    audio_16k = np.ascontiguousarray(audio_16k, dtype=np.float32)

    def _run_model(model: Any, vad_on: bool, prompt: str | None) -> tuple[list[LyricSegment], str, int]:
        transcribe_kwargs: dict[str, Any] = dict(
            language=language,
            word_timestamps=True,
            condition_on_previous_text=False,  # Crucial to avoid EDM drop repeat loops
            beam_size=3,
            vad_filter=vad_on,
            no_speech_threshold=0.55,
            log_prob_threshold=-1.2,
        )
        if vad_on:
            transcribe_kwargs["vad_parameters"] = dict(
                min_silence_duration_ms=450,
                speech_pad_ms=260,
                threshold=0.32,
            )
        if prompt:
            transcribe_kwargs["initial_prompt"] = prompt
        if language is None:
            transcribe_kwargs["multilingual"] = True

        segments_gen, info = model.transcribe(audio_16k, **transcribe_kwargs)
        det_lang = getattr(info, "language", None) or language or "vi"
        kept: list[LyricSegment] = []
        drop_cnt = 0

        for seg in segments_gen:
            text = unicodedata.normalize("NFC", (seg.text or "").strip())
            if not text:
                continue
            start_ms = max(0, int(round(seg.start * 1000)))
            end_ms = max(start_ms + 50, int(round(seg.end * 1000)))

            if _HALLUC_RE.search(text):
                drop_cnt += 1
                logger.info("Dropped hallucination boilerplate: %r", text)
                continue

            has_vocal, active_ratio = _segment_has_vocal_energy(start_ms, end_ms, rms_db, thresh_db, hop_ms)
            if not has_vocal:
                drop_cnt += 1
                logger.info("Dropped low-vocal-energy segment (ratio=%.2f): %r", active_ratio, text)
                continue

            toks = text.split()
            if len(toks) >= 5 and len(set(t.lower() for t in toks)) <= 2:
                drop_cnt += 1
                logger.info("Dropped repetition loop: %r", text)
                continue

            words: list[WordTiming] = []
            if seg.words:
                for w in seg.words:
                    wt = (w.word or "").strip()
                    if not wt:
                        continue
                    ws = max(start_ms, int(round(w.start * 1000)))
                    we = max(ws + 20, int(round(w.end * 1000)))
                    words.append(WordTiming(word=wt, start_ms=ws, end_ms=we, confidence=float(getattr(w, "probability", 1.0))))
            if not words:
                words = _distribute_words_evenly(text, start_ms, end_ms)

            kept.append(
                LyricSegment(
                    index=len(kept),
                    start_ms=words[0].start_ms,
                    end_ms=words[-1].end_ms,
                    text=text,
                    raw_asr_text=text,
                    words=words,
                    source="asr",
                    is_english=is_probably_english(text),
                )
            )
        return kept, det_lang, drop_cnt

    vi_prompt = "Lời bài hát tiếng Việt:" if language == "vi" else None
    out, detected_lang, dropped = _run_model(whisper_model, vad_on=True, prompt=vi_prompt)

    # Auto-fallback: if primary model produced 0 usable segments despite active vocal energy
    # (e.g. large-v3-turbo emitting only YouTube subscribe boilerplate on high-reverb chorus singing),
    # retry with Whisper 'medium' and vad_filter=False.
    active_frac = float(np.mean(rms_db >= thresh_db)) if len(rms_db) else 0.0
    if len(out) == 0 and active_frac >= 0.25:
        logger.warning(
            "Primary ASR yielded 0 segments on active vocals (active_frac=%.2f); retrying with 'medium' (no VAD)...",
            active_frac,
        )
        del whisper_model
        whisper_model = WhisperModel("medium", device="cpu", compute_type="int8", cpu_threads=4)
        out, detected_lang, dropped_retry = _run_model(
            whisper_model,
            vad_on=False,
            prompt="Lời bài hát tiếng Việt:" if (language in (None, "vi")) else None,
        )
        dropped += dropped_retry

    logger.info("ASR extracted %d vocal segments (lang=%s, dropped=%d)", len(out), detected_lang, dropped)
    return out, detected_lang, dropped, whisper_model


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

    # 1. Explicit track + artist metadata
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
            plain = str(item.get("plainLyrics") or "").strip()
            synced = str(item.get("syncedLyrics") or "").strip()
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
            has_ts = bool(re.search(r"\[\d+:\d+", res))
            return [
                ReferenceCandidate(
                    source="syncedlyrics",
                    track_name=query,
                    artist_name="",
                    plain_lyrics="" if has_ts else res.strip(),
                    synced_lyrics=res.strip() if has_ts else "",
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
        text = manual_lyrics_path.read_text(encoding="utf-8", errors="ignore").strip()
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


def _best_matching_span(asr_text: str, ref_line: str) -> tuple[str, float]:
    """Find best full-line or sub-span match inside a reference line (handles split lines cleanly)."""
    asr_words = asr_text.split()
    ref_words = ref_line.split()
    if not asr_words or not ref_words:
        return ref_line, 0.0

    best_span = ref_line
    best_score = _span_similarity(asr_text, ref_line)

    # Check sliding sub-spans if ref_line is longer than asr_text (common when Whisper splits a chorus line)
    na = len(asr_words)
    nr = len(ref_words)
    if nr >= na + 2:
        for win_len in (max(2, na - 1), na, min(nr, na + 1)):
            for i in range(0, nr - win_len + 1):
                sub = " ".join(ref_words[i : i + win_len])
                sc = _span_similarity(asr_text, sub)
                if sc > best_score:
                    best_score = sc
                    best_span = sub

    return best_span, best_score


def reconcile_asr_with_reference(
    asr_segments: list[LyricSegment],
    candidates: list[ReferenceCandidate],
    language: str = "vi",
    min_match_score: float = 68.0,
    dropped_hallucinations: int = 0,
    queries_used: list[str] | None = None,
    sources_queried: list[str] | None = None,
) -> VerifiedLyricsResult:
    """Reconcile draft ASR segments with official reference lyrics.

    Fixes Whisper spelling and Vietnamese diacritic errors while strictly preserving the
    actual timeline order, cuts, loops, and bilingual mashup lines present in the audio.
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

    # Score each candidate by how well it explains the actual sung ASR segments
    scored_candidates: list[tuple[float, int, ReferenceCandidate, list[str]]] = []
    for cand in candidates:
        ref_lines = cand.lines()
        if not ref_lines:
            continue
        hits = 0
        score_sum = 0.0
        for seg in asr_segments:
            best_sc = 0.0
            for rl in ref_lines:
                _, sc = _best_matching_span(seg.raw_asr_text, rl)
                if sc > best_sc:
                    best_sc = sc
            if best_sc >= min_match_score:
                hits += 1
                score_sum += best_sc
        if hits > 0 or cand.source == "manual_file":
            # Bonus for exact lyric coverage and slight bonus for manual file
            bonus = 1000.0 if cand.source == "manual_file" else 0.0
            scored_candidates.append((bonus + score_sum, hits, cand, ref_lines))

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

    # Also build combined consecutive line pairs for cases where Whisper merged 2 short ref lines
    verified_segments: list[LyricSegment] = []
    verified_count = 0
    scores_all: list[float] = []

    for seg in asr_segments:
        best_text = seg.raw_asr_text
        best_score = 0.0
        best_track = ""
        best_source = "asr"

        for cand, ref_lines in active_refs:
            # 1. Single reference line or sub-span
            for rl in ref_lines:
                span, sc = _best_matching_span(seg.raw_asr_text, rl)
                if sc > best_score:
                    best_score = sc
                    best_text = span
                    best_track = f"{cand.track_name} - {cand.artist_name}".strip(" -")
                    best_source = "manual" if cand.source == "manual_file" else "reference_verified"

            # 2. Adjacent merged pair of short reference lines
            for i in range(len(ref_lines) - 1):
                merged = f"{ref_lines[i]} {ref_lines[i + 1]}"
                if len(merged.split()) <= len(seg.raw_asr_text.split()) + 2:
                    sc = _span_similarity(seg.raw_asr_text, merged)
                    if sc > best_score + 1.5:  # prefer single line unless merged clearly wins
                        best_score = sc
                        best_text = merged
                        best_track = f"{cand.track_name} - {cand.artist_name}".strip(" -")
                        best_source = "manual" if cand.source == "manual_file" else "reference_verified"

        use_ref = best_score >= min_match_score
        final_text = unicodedata.normalize("NFC", best_text if use_ref else seg.raw_asr_text)
        if use_ref:
            verified_count += 1
            scores_all.append(best_score)
            # Re-map word timings proportionally if word count changed slightly
            words = seg.words
            final_tokens = final_text.split()
            if len(final_tokens) == len(words):
                new_words = [
                    WordTiming(word=ft, start_ms=ow.start_ms, end_ms=ow.end_ms, confidence=ow.confidence)
                    for ft, ow in zip(final_tokens, words)
                ]
            else:
                new_words = _distribute_words_evenly(final_text, seg.start_ms, seg.end_ms)
        else:
            scores_all.append(max(35.0, min(65.0, best_score)))
            new_words = seg.words

        verified_segments.append(
            LyricSegment(
                index=seg.index,
                start_ms=new_words[0].start_ms if new_words else seg.start_ms,
                end_ms=new_words[-1].end_ms if new_words else seg.end_ms,
                text=final_text,
                raw_asr_text=seg.raw_asr_text,
                words=new_words,
                source=best_source if use_ref else "asr",
                match_score=best_score if use_ref else best_score,
                matched_track=best_track if use_ref else "",
                is_english=is_probably_english(final_text),
            )
        )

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
) -> tuple[VerifiedLyricsResult, Any]:
    """End-to-end vocal ASR + public lyric database lookup + phonetic reconciliation."""
    asr_segments, detected_lang, dropped, whisper_model = transcribe_vocals(
        vocals_wav,
        model_size=model_size,
        language=language,
    )
    candidates, queries, sources = fetch_reference_lyrics(
        meta,
        asr_segments,
        manual_lyrics_path=manual_lyrics_path,
    )
    verified = reconcile_asr_with_reference(
        asr_segments=asr_segments,
        candidates=candidates,
        language=detected_lang,
        dropped_hallucinations=dropped,
        queries_used=queries,
        sources_queried=sources,
    )
    return verified, whisper_model
