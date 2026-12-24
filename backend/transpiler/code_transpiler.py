from __future__ import annotations

import re
import unicodedata
from typing import Any

from unidecode import unidecode

from ..pipeline.models import BeatAnalysis, LyricSegment, MediaInfo, VerifiedLyricsResult, WordTiming

# Vietnamese & English subject starters for natural SVO code mapping
_MULTI_SUBJECTS = [
    "chúng ta", "chúng mình", "sáng nay", "đêm nay", "hôm nay", "ngày mai",
    "giờ đây", "từ nay", "lúc này", "con tim", "trái tim", "đôi ta",
    "bây giờ", "nơi đây", "ngày xưa", "mùa đông", "trời xanh", "kỷ niệm",
    "nguyệt quang", "không trách", "mà hương", "gửi tặng", "chút bình", "mắt phượng",
    "no one", "we both",
]
_SINGLE_SUBJECTS = {
    "anh", "em", "ta", "mình", "tôi", "bạn", "họ", "ai", "trời", "mưa", "gió",
    "đêm", "ngày", "tim", "lòng", "người", "nắng", "hoa", "mây", "biển", "đời",
    "i", "you", "we", "they", "she", "he", "it", "love", "life", "time", "night",
}

_COPULAS = [
    "chỉ có thể là", "chỉ là", "vẫn là", "đã là", "chẳng là", "không là", "mãi là",
    "sẽ là", "từng là", "là", "is", "was", "are", "were",
]

_COND_PREFIXES = ["giá như", "nếu như", "nếu mà", "nếu", "khi mà", "người ơi", "xin người", "if"]
_LOOP_PREFIXES = ["đêm ngày", "mãi mãi", "từng ngày", "mỗi khi", "cứ", "while"]

_ERROR_TRIGGERS = [
    "thay thế", "dối", "lừa", "chia tay", "đau", "lỗi", "sai", "khóc",
    "vỡ", "tan", "mất", "kết thúc", "buông", "chẳng còn", "không thể",
    "không còn", "vô vọng", "lạc lõng", "tổn thương", "cô đơn", "đắng cay",
    "chết", "hết rồi", "chia ly", "chấm hết", "mệt nhoài", "cồn cào", "phải buồn",
    "không thể quên", "lẻ loi", "bủa vây", "nước mắt", "thấm đẫm",
    "hurt", "lie", "broken", "error", "never", "goodbye",
    "cry", "alone", "lost", "end",
]

_TS_KEYWORDS = {"async", "function", "throw", "return", "const", "let", "if", "else", "while", "await", "new"}
_PY_KEYWORDS = {"async", "def", "raise", "return", "if", "elif", "else", "while", "await", "True", "False"}


def _to_camel_case(words: list[str], max_words: int = 4) -> str:
    cleaned: list[str] = []
    for w in words[:max_words]:
        asc = re.sub(r"[^a-zA-Z0-9]", "", unidecode(w)).lower()
        if asc:
            cleaned.append(asc)
    if not cleaned:
        return "lyric"
    return cleaned[0] + "".join(p.capitalize() for p in cleaned[1:])


def _to_snake_case(words: list[str], max_words: int = 4) -> str:
    cleaned: list[str] = []
    for w in words[:max_words]:
        asc = re.sub(r"[^a-zA-Z0-9]", "", unidecode(w)).lower()
        if asc:
            cleaned.append(asc)
    return "_".join(cleaned) if cleaned else "lyric"


def derive_song_identifiers(title: str, lang: str = "ts") -> tuple[str, str]:
    """Derive concise fileName and functionName matching @congabuon's 'thayThe.ts' / 'thayThe' style."""
    raw = unicodedata.normalize("NFC", title or "song")
    raw = re.sub(r"#\S+", " ", raw)
    raw = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", raw)
    # Strip trailing artist suffix like "Không Cảm Xúc - Hồ Quang Hiếu"
    raw = re.split(r"\s+[-–—|]\s+", raw)[0]
    raw = re.sub(r"(remix|vinahouse|official|mv|lyrics?|tiktok|audio|full|hd|4k|cover|ver\.?\s*\w*)", " ", raw, flags=re.IGNORECASE)
    # Preserve first song name cleanly for "Song A x Song B" mashups
    mashup_parts = [p.strip() for p in re.split(r"\s+(?:x|×)\s+", raw, flags=re.IGNORECASE) if p.strip()]
    if len(mashup_parts) >= 2:
        fn = derive_chapter_function_name(mashup_parts[0], lang=lang)
        if lang == "py":
            return f"{fn}_mashup.py", fn
        return f"{fn}Mashup.ts", fn
    words = [w for w in re.findall(r"[A-Za-zÀ-ỹ0-9]+", raw) if w]
    # Keep last 2 words for long titles ("Anh Chỉ Là Người Thay Thế" -> "thayThe"),
    # and keep all 3 words for crisp 3-word titles ("Không Cảm Xúc" -> "khongCamXuc")
    if len(words) >= 4:
        chosen = words[-2:]
    else:
        chosen = words or ["lyrics", "code"]

    if lang == "py":
        fn = _to_snake_case(chosen, max_words=3)
        return f"{fn}.py", fn
    fn = _to_camel_case(chosen, max_words=3)
    return f"{fn}.ts", fn


def derive_chapter_function_name(title: str, lang: str = "ts") -> str:
    """Derive a clean full chapter function name (e.g. 'Em Thua Cô Ta' -> 'emThuaCoTa')."""
    raw = unicodedata.normalize("NFC", title or "chapter")
    raw = re.sub(r"#\S+", " ", raw)
    raw = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", raw)
    raw = re.split(r"\s+[-–—|]\s+", raw)[0]
    raw = re.sub(
        r"\b(remix|vinahouse|official|mv|lyrics?|tiktok|audio|full|hd|4k|cover|style|"
        r"huy\s*pt|cm1x|htrol|tuansieu|mee|vt|ver\.?\s*\w*)\b",
        " ",
        raw,
        flags=re.IGNORECASE,
    )
    words = [w for w in re.findall(r"[A-Za-zÀ-ỹ0-9]+", raw) if w]
    if not words:
        words = ["chapter"]
    chosen = words if len(words) <= 6 else words[:6]
    if lang == "py":
        return _to_snake_case(chosen, max_words=6)
    return _to_camel_case(chosen, max_words=6)


def _safe_str_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _word_match_prefix(words: list[str], phrases: list[str]) -> int:
    low_words = [w.lower().strip(".,!?;:\"'()") for w in words]
    for phrase in sorted(phrases, key=lambda p: len(p.split()), reverse=True):
        ptoks = phrase.split()
        k = len(ptoks)
        if len(low_words) >= k and low_words[:k] == ptoks:
            return k
    return 0


def _contains_error_trigger(text: str) -> bool:
    low = text.lower()
    return any(t in low for t in _ERROR_TRIGGERS)


def _format_lrc_time(ms: int) -> str:
    total_cs = max(0, ms // 10)
    cs = total_cs % 100
    s = (total_cs // 100) % 60
    m = total_cs // 6000
    return f"{m:02d}:{s:02d}.{cs:02d}"


def _format_srt_time(ms: int) -> str:
    ms = max(0, ms)
    hrs = ms // 3600000
    mins = (ms % 3600000) // 60000
    secs = (ms % 60000) // 1000
    rem = ms % 1000
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{rem:03d}"


def export_lrc(segments: list[LyricSegment]) -> str:
    return "\n".join(f"[{_format_lrc_time(s.start_ms)}]{s.text}" for s in segments) + "\n"


def export_srt(segments: list[LyricSegment]) -> str:
    blocks = []
    for i, s in enumerate(segments, 1):
        blocks.append(f"{i}\n{_format_srt_time(s.start_ms)} --> {_format_srt_time(s.end_ms)}\n{s.text}")
    return "\n\n".join(blocks) + "\n"


def tokenize_code_line(raw_code: str, lang: str = "ts", kind: str = "statement") -> list[dict[str, str]]:
    """Deterministic syntax lexer producing Tokyo Night / One Dark token classes."""
    if not raw_code:
        return []

    if kind == "comment_glow" or raw_code.lstrip().startswith("//") or (lang == "py" and raw_code.lstrip().startswith("#")):
        lead_ws_len = len(raw_code) - len(raw_code.lstrip())
        tokens: list[dict[str, str]] = []
        if lead_ws_len > 0:
            tokens.append({"text": raw_code[:lead_ws_len], "type": "plain"})
        tokens.append({"text": raw_code[lead_ws_len:], "type": "commentGlow"})
        return tokens

    # Special hybrid closer: "} // giờ đây"
    hybrid = re.match(r"^(\s*\}\s*)(//.*)$", raw_code)
    if hybrid:
        brace_part, comment_part = hybrid.group(1), hybrid.group(2)
        out = []
        for ch in brace_part:
            if ch in "{}":
                out.append({"text": ch, "type": "bracketGold"})
            else:
                out.append({"text": ch, "type": "plain"})
        out.append({"text": comment_part, "type": "commentGlow"})
        return out

    keywords = _PY_KEYWORDS if lang == "py" else _TS_KEYWORDS
    tokens = []
    i = 0
    n = len(raw_code)
    prev_was_dot = False
    prev_keyword = ""

    while i < n:
        ch = raw_code[i]

        # String literal
        if ch == '"':
            j = i + 1
            while j < n:
                if raw_code[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if raw_code[j] == '"':
                    j += 1
                    break
                j += 1
            tokens.append({"text": raw_code[i:j], "type": "string"})
            i = j
            prev_was_dot = False
            continue

        # Whitespace
        if ch.isspace():
            j = i + 1
            while j < n and raw_code[j].isspace():
                j += 1
            tokens.append({"text": raw_code[i:j], "type": "plain"})
            i = j
            continue

        # Brackets
        if ch in "{}":
            tokens.append({"text": ch, "type": "bracketGold"})
            i += 1
            prev_was_dot = False
            continue
        if ch in "()":
            tokens.append({"text": ch, "type": "bracketCyan"})
            i += 1
            prev_was_dot = False
            continue

        # Operators & punctuation
        if ch in ".;:,=":
            tokens.append({"text": ch, "type": "operator" if ch == "=" else "plain"})
            prev_was_dot = ch == "."
            i += 1
            continue

        # Identifier / Keyword
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (raw_code[j].isalnum() or raw_code[j] == "_"):
                j += 1
            word = raw_code[i:j]
            # Peek next non-space char
            k = j
            while k < n and raw_code[k].isspace():
                k += 1
            next_ch = raw_code[k] if k < n else ""

            if word in keywords:
                tok_type = "keyword"
                prev_keyword = word
            elif word in ("Error", "ValueError", "RuntimeError", "Exception"):
                tok_type = "identifier"  # coral/red error class like @congabuon
            elif prev_was_dot or prev_keyword in ("function", "def") or next_ch == "(":
                tok_type = "function"
                prev_keyword = ""
            else:
                tok_type = "identifier"
                prev_keyword = ""

            tokens.append({"text": word, "type": tok_type})
            i = j
            prev_was_dot = False
            continue

        tokens.append({"text": ch, "type": "plain"})
        i += 1
        prev_was_dot = False

    return tokens


def _assign_char_timestamps_from_spans(
    raw_code: str,
    spans: list[tuple[int, int, int, int]],
    fallback_start_ms: int,
    fallback_end_ms: int,
    prev_line_end_ms: int,
) -> list[int]:
    """Build strictly non-decreasing `charTimestampsMs` (length == len(raw_code)).

    Each span is `(char_start, char_end, word_start_ms, word_end_ms)` derived from the actual vocal word timing.
    Syntax prefixes before the first mapped word type rapidly in a tight 140-210ms lead-in so
    `charTimestampsMs[first_lyric_char]` locks straight onto `w_0.start_ms`!
    """
    n = len(raw_code)
    if n == 0:
        return []

    ts: list[int | None] = [None] * n
    for c0, c1, ws, we in spans:
        c0 = max(0, min(n, c0))
        c1 = max(c0, min(n, c1))
        length = c1 - c0
        if length <= 0:
            continue
        for k in range(length):
            frac = k / max(1, length)
            t = int(round(ws + frac * max(1, we - ws)))
            ts[c0 + k] = t

    mapped_indices = [idx for idx, v in enumerate(ts) if v is not None]
    if not mapped_indices:
        dur = max(120, fallback_end_ms - fallback_start_ms)
        return [int(round(fallback_start_ms + (i / max(1, n)) * dur)) for i in range(n)]

    # Leading syntax prefix before first vocal word
    first_idx = mapped_indices[0]
    if first_idx > 0:
        first_word_ms = ts[first_idx] or fallback_start_ms
        lead_dur = min(220, max(60, first_idx * 18))
        lead_start = max(prev_line_end_ms + 30, first_word_ms - lead_dur)
        if lead_start >= first_word_ms:
            lead_start = max(0, first_word_ms - first_idx * 4)
        for i in range(first_idx):
            ts[i] = int(round(lead_start + (i / first_idx) * max(1, first_word_ms - lead_start)))

    # Interpolate gaps between mapped words (dots, quotes, spaces, parens)
    for a, b in zip(mapped_indices, mapped_indices[1:]):
        if b - a > 1:
            ta = ts[a] or fallback_start_ms
            tb = ts[b] or ta
            for i in range(a + 1, b):
                frac = (i - a) / (b - a)
                ts[i] = int(round(ta + frac * max(0, tb - ta)))

    # Trailing syntax suffix (e.g. '");')
    last_idx = mapped_indices[-1]
    if last_idx < n - 1:
        tail_start = (ts[last_idx] or fallback_end_ms) + 18
        tail_count = n - 1 - last_idx
        for k in range(tail_count):
            ts[last_idx + 1 + k] = tail_start + k * 22

    # Enforce strict non-decreasing monotonicity
    out: list[int] = []
    cur_min = 0
    for val in ts:
        v = int(val if val is not None else cur_min)
        if v < cur_min:
            v = cur_min
        out.append(v)
        cur_min = v
    return out


def _map_words_to_code_spans(
    raw_code: str,
    groups: list[tuple[list[WordTiming], str]],
) -> list[tuple[int, int, int, int]]:
    """Locate each rendered fragment (snake/camel/raw words) in raw_code and tie it to its WordTiming list."""
    spans: list[tuple[int, int, int, int]] = []
    search_from = 0
    for wlist, rendered in groups:
        if not wlist or not rendered:
            continue
        pos = raw_code.find(rendered, search_from)
        if pos < 0:
            continue
        ws = wlist[0].start_ms
        we = wlist[-1].end_ms
        spans.append((pos, pos + len(rendered), ws, we))
        search_from = pos + len(rendered)
    return spans


def _build_line_entry(
    line_index: int,
    kind: str,
    indent: int,
    raw_code: str,
    lyric_source: str,
    words: list[WordTiming],
    spans: list[tuple[int, int, int, int]],
    fallback_start_ms: int,
    fallback_end_ms: int,
    prev_line_end_ms: int,
    lang: str,
    source: str,
    match_score: float,
    squiggle_substr: str | None = None,
) -> dict[str, Any]:
    raw_code = unicodedata.normalize("NFC", raw_code)
    lyric_source = unicodedata.normalize("NFC", lyric_source)
    if squiggle_substr:
        squiggle_substr = unicodedata.normalize("NFC", squiggle_substr)
    char_ts = _assign_char_timestamps_from_spans(
        raw_code=raw_code,
        spans=spans,
        fallback_start_ms=fallback_start_ms,
        fallback_end_ms=fallback_end_ms,
        prev_line_end_ms=prev_line_end_ms,
    )
    error_range: list[int] | None = None
    if squiggle_substr:
        p = raw_code.find(squiggle_substr)
        if p >= 0:
            error_range = [p, p + len(squiggle_substr)]
    tokens = tokenize_code_line(raw_code, lang=lang, kind=kind)
    return {
        "lineIndex": line_index,
        "kind": kind,
        "indent": indent,
        "lyricSource": lyric_source,
        "rawCode": raw_code,
        "tokens": tokens,
        "errorSquiggleRange": error_range,
        "charTimestampsMs": char_ts,
        "startMs": char_ts[0] if char_ts else fallback_start_ms,
        "endMs": char_ts[-1] if char_ts else fallback_end_ms,
        "vocalStartMs": words[0].start_ms if words else fallback_start_ms,
        "vocalEndMs": words[-1].end_ms if words else fallback_end_ms,
        "source": source,
        "matchScore": round(match_score, 2),
        "locked": False,
    }


def _transpile_segment(
    seg: LyricSegment,
    lang: str,
    indent: int,
    lines_since_error: int,
    prev_line_end_ms: int,
    next_line_index: int,
    open_blocks: int,
) -> tuple[list[dict[str, Any]], int, int, int]:
    """Transpile a single LyricSegment into 1 (or 2 if long) rich code lines."""
    words = seg.words if seg.words else [WordTiming(t, seg.start_ms, seg.end_ms) for t in seg.text.split()]
    raw_tokens = [w.word for w in words]
    if not raw_tokens:
        return [], indent, lines_since_error, open_blocks

    comment_pfx = "# " if lang == "py" else "// "
    is_en = seg.is_english
    low_joined = seg.text.lower()

    # Pattern 1: English mashup hook, question, or very short ad-lib -> glowing pink comment
    if is_en or len(raw_tokens) <= 3 or (seg.text.strip().endswith("?") and len(raw_tokens) <= 5):
        if lang == "ts" and open_blocks > 1 and len(raw_tokens) <= 3 and lines_since_error >= 1:
            rendered = " ".join(raw_tokens)
            raw_code = f"}} // {rendered}"
            spans = _map_words_to_code_spans(raw_code, [(words, rendered)])
            indent = max(1, indent - 1)
            open_blocks -= 1
            entry = _build_line_entry(
                next_line_index, "comment_glow", indent - 1 if indent > 0 else 0, raw_code, seg.text, words, spans,
                seg.start_ms, seg.end_ms, prev_line_end_ms, lang, seg.source, seg.match_score,
            )
            return [entry], indent, lines_since_error + 1, open_blocks

        rendered = " ".join(raw_tokens)
        raw_code = f"{comment_pfx}{rendered}"
        # Map word-by-word accurately inside comment
        word_spans: list[tuple[int, int, int, int]] = []
        pos = len(comment_pfx)
        for w in words:
            word_spans.append((pos, pos + len(w.word), w.start_ms, w.end_ms))
            pos += len(w.word) + 1
        entry = _build_line_entry(
            next_line_index, "comment_glow", indent, raw_code, seg.text, words, word_spans,
            seg.start_ms, seg.end_ms, prev_line_end_ms, lang, seg.source, seg.match_score,
        )
        return [entry], indent, lines_since_error + 1, open_blocks

    # Pattern 2: Heartbreak / climax error throw (capped ~1 in 3 lines for dramatic punch)
    if _contains_error_trigger(low_joined) and lines_since_error >= 2:
        rendered_inner = _safe_str_escape(" ".join(raw_tokens))
        if lang == "py":
            raw_code = f'raise ValueError("{rendered_inner}")'
            squiggle = f'"{rendered_inner}"'
        else:
            raw_code = f'throw Error("{rendered_inner}");'
            squiggle = f'"{rendered_inner}"'
        word_spans = []
        start_q = raw_code.find('"') + 1
        pos = start_q
        for w in words:
            esc = _safe_str_escape(w.word)
            word_spans.append((pos, pos + len(esc), w.start_ms, w.end_ms))
            pos += len(esc) + 1
        entry = _build_line_entry(
            next_line_index, "error", indent, raw_code, seg.text, words, word_spans,
            seg.start_ms, seg.end_ms, prev_line_end_ms, lang, seg.source, seg.match_score,
            squiggle_substr=squiggle,
        )
        return [entry], indent, 0, open_blocks

    # Pattern 3: Conditional ("nếu ...") / Loop ("mãi ...")
    cond_len = _word_match_prefix(raw_tokens, _COND_PREFIXES)
    if cond_len > 0 and len(raw_tokens) >= cond_len + 2 and open_blocks < 2:
        cond_words = words[cond_len : cond_len + 2]
        rest_words = words[cond_len + 2 :]
        cond_id = _to_snake_case([w.word for w in cond_words], 2) if lang == "py" else _to_camel_case([w.word for w in cond_words], 2)
        if rest_words:
            rest_str = _safe_str_escape(" ".join(w.word for w in rest_words))
            raw_code = f'if {cond_id}("{rest_str}"):' if lang == "py" else f'if ({cond_id}("{rest_str}")) {{'
            spans = _map_words_to_code_spans(raw_code, [(cond_words, cond_id)])
            pos = raw_code.find('"') + 1
            for w in rest_words:
                esc = _safe_str_escape(w.word)
                spans.append((pos, pos + len(esc), w.start_ms, w.end_ms))
                pos += len(esc) + 1
        else:
            raw_code = f"if {cond_id}():" if lang == "py" else f"if ({cond_id}()) {{"
            spans = _map_words_to_code_spans(raw_code, [(cond_words, cond_id)])
        entry = _build_line_entry(
            next_line_index, "control", indent, raw_code, seg.text, words, spans,
            seg.start_ms, seg.end_ms, prev_line_end_ms, lang, seg.source, seg.match_score,
        )
        return [entry], indent + 1, lines_since_error + 1, open_blocks + 1

    # Pattern 4: Subject + Copula Assignment ("em chỉ là người thay thế" -> em.chiLa = "người thay thế";)
    subj_len = _word_match_prefix(raw_tokens, _MULTI_SUBJECTS)
    if subj_len == 0 and raw_tokens[0].lower().strip(".,!?;:") in _SINGLE_SUBJECTS:
        subj_len = 1

    if subj_len > 0 and len(raw_tokens) >= subj_len + 2:
        cop_len = _word_match_prefix(raw_tokens[subj_len:], _COPULAS)
        if cop_len > 0 and len(raw_tokens) > subj_len + cop_len:
            subj_words = words[:subj_len]
            cop_words = words[subj_len : subj_len + cop_len]
            rest_words = words[subj_len + cop_len :]
            subj_id = _to_snake_case([w.word for w in subj_words], 2) if lang == "py" else _to_camel_case([w.word for w in subj_words], 2)
            cop_id = _to_snake_case([w.word for w in cop_words], 2) if lang == "py" else _to_camel_case([w.word for w in cop_words], 2)
            rest_str = _safe_str_escape(" ".join(w.word for w in rest_words))
            semi = "" if lang == "py" else ";"
            raw_code = f'{subj_id}.{cop_id} = "{rest_str}"{semi}'
            spans = _map_words_to_code_spans(raw_code, [(subj_words, subj_id), (cop_words, cop_id)])
            pos = raw_code.find('"') + 1
            for w in rest_words:
                esc = _safe_str_escape(w.word)
                spans.append((pos, pos + len(esc), w.start_ms, w.end_ms))
                pos += len(esc) + 1
            entry = _build_line_entry(
                next_line_index, "assignment", indent, raw_code, seg.text, words, spans,
                seg.start_ms, seg.end_ms, prev_line_end_ms, lang, seg.source, seg.match_score,
            )
            return [entry], indent, lines_since_error + 1, open_blocks

    # Pattern 5: Expressive Subject.verbMethod("exact Vietnamese lyrics");
    if subj_len == 0:
        subj_len = 1
    subj_words = words[:subj_len]
    remaining = words[subj_len:]
    if len(remaining) >= 4:
        verb_count = 3 if len(remaining) >= 5 else 2
    elif len(remaining) >= 2:
        verb_count = 1
    else:
        verb_count = 0

    verb_words = remaining[:verb_count]
    arg_words = remaining[verb_count:]
    subj_id = _to_snake_case([w.word for w in subj_words], 2) if lang == "py" else _to_camel_case([w.word for w in subj_words], 2)
    verb_id = (
        (_to_snake_case([w.word for w in verb_words], 3) if lang == "py" else _to_camel_case([w.word for w in verb_words], 3))
        if verb_words
        else "say"
    )
    semi = "" if lang == "py" else ";"

    # Check if very long line should wrap cleanly onto 2 lines (like @congabuon 03:52)
    arg_str = _safe_str_escape(" ".join(w.word for w in arg_words))
    single_line = f'{subj_id}.{verb_id}("{arg_str}"){semi}' if arg_words else f"{subj_id}.{verb_id}(){semi}"

    if len(single_line) > 38 and len(arg_words) >= 3:
        line1 = f"{subj_id}.{verb_id}("
        spans1 = _map_words_to_code_spans(line1, [(subj_words, subj_id), (verb_words, verb_id)])
        e1 = _build_line_entry(
            next_line_index, "statement", indent, line1, " ".join(w.word for w in subj_words + verb_words),
            subj_words + verb_words, spans1,
            seg.start_ms, (verb_words[-1].end_ms if verb_words else subj_words[-1].end_ms),
            prev_line_end_ms, lang, seg.source, seg.match_score,
        )
        line2 = f'"{arg_str}"){semi}'
        spans2: list[tuple[int, int, int, int]] = []
        pos = 1
        for w in arg_words:
            esc = _safe_str_escape(w.word)
            spans2.append((pos, pos + len(esc), w.start_ms, w.end_ms))
            pos += len(esc) + 1
        e2 = _build_line_entry(
            next_line_index + 1, "statement_arg", indent + 1, line2, " ".join(w.word for w in arg_words),
            arg_words, spans2, arg_words[0].start_ms, arg_words[-1].end_ms,
            e1["endMs"], lang, seg.source, seg.match_score,
        )
        return [e1, e2], indent, lines_since_error + 1, open_blocks

    spans_all = _map_words_to_code_spans(single_line, [(subj_words, subj_id)] + ([(verb_words, verb_id)] if verb_words else []))
    if arg_words:
        pos = single_line.find('"') + 1
        for w in arg_words:
            esc = _safe_str_escape(w.word)
            spans_all.append((pos, pos + len(esc), w.start_ms, w.end_ms))
            pos += len(esc) + 1

    entry = _build_line_entry(
        next_line_index, "statement", indent, single_line, seg.text, words, spans_all,
        seg.start_ms, seg.end_ms, prev_line_end_ms, lang, seg.source, seg.match_score,
    )
    return [entry], indent, lines_since_error + 1, open_blocks


def _resolve_chapter_index(
    seg: LyricSegment,
    chapters: list[dict[str, Any]],
    fallback_idx: int,
) -> int:
    if not chapters:
        return 0
    mt_norm = unidecode((seg.matched_track or "").lower()).strip()
    if mt_norm:
        for idx, ch in enumerate(chapters):
            title_norm = unidecode(str(ch.get("title") or "").lower()).strip()
            if title_norm and (title_norm in mt_norm or mt_norm in title_norm):
                return idx
    # Fall back to timeline bounds if provided
    best = fallback_idx
    for idx, ch in enumerate(chapters):
        c_start = ch.get("vocal_start_ms")
        if c_start is None:
            c_start = ch.get("mashup_start_ms", ch.get("start_ms"))
        if c_start is not None and seg.start_ms + 80 >= int(c_start):
            best = idx
    return max(0, min(len(chapters) - 1, best))


def build_project_json(
    project_id: str,
    meta: MediaInfo,
    verified: VerifiedLyricsResult,
    beats: BeatAnalysis,
    lang: str = "ts",
    preset: str = "macro-3d-vscode",
    aspect: str = "9:16",
    fps: int = 30,
    fx_config: dict[str, Any] | None = None,
    chapters: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compile verified lyric segments and beat analysis into Remotion's single-source-of-truth project.json."""
    from .fx_director import build_fx_plan

    is_multi_song = bool((chapters and len(chapters) >= 2) or len(verified.identified_tracks) >= 2)
    display_title = (
        meta.track or meta.title or project_id
        if is_multi_song
        else (
            verified.identified_tracks[0]["track_name"]
            if verified.identified_tracks and verified.identified_tracks[0].get("track_name")
            else (meta.track or meta.title or project_id)
        )
    )
    display_artist = (
        meta.artist
        if (chapters and len(chapters) >= 2)
        else (
            verified.identified_tracks[0]["artist_name"]
            if verified.identified_tracks and verified.identified_tracks[0].get("artist_name")
            else meta.artist
        )
    )

    if chapters:
        ch_funcs = [
            str(ch.get("function_name") or derive_chapter_function_name(str(ch.get("title") or "chapter"), lang=lang))
            for ch in chapters
        ]
        ch_titles = [unicodedata.normalize("NFC", str(ch.get("title") or display_title)) for ch in chapters]
        func_name = ch_funcs[0]
        if len(chapters) >= 2:
            stem_base = _to_snake_case(["mashup", "lyrics", "code"]) if lang == "py" else _to_camel_case(["mashup", "lyrics", "code"])
            file_name = f"{stem_base}.{'py' if lang == 'py' else 'ts'}"
        else:
            file_name, _ = derive_song_identifiers(ch_titles[0], lang=lang)
    else:
        ch_funcs = []
        ch_titles = []
        file_name, func_name = derive_song_identifiers(display_title, lang=lang)

    width, height = (1080, 1920)
    if aspect == "16:9":
        width, height = (1920, 1080)
    elif aspect == "1:1":
        width, height = (1080, 1080)

    lines: list[dict[str, Any]] = []
    indent = 0
    open_blocks = 0
    lines_since_error = 2  # allow early dramatic throw Error when triggered

    # Opening function declaration (paced cleanly before the first vocal line with zero overlap)
    first_vocal_ms = verified.segments[0].start_ms if verified.segments else 1500
    if first_vocal_ms > 1000:
        opener_start = max(120, min(first_vocal_ms - 900, 450))
        opener_end = max(opener_start + 350, min(first_vocal_ms - 120, opener_start + 950))
    elif first_vocal_ms >= 220:
        opener_start = 0
        opener_end = max(100, first_vocal_ms - 40)
    else:
        opener_start = 0
        opener_end = 90
    opener_title = ch_titles[0] if ch_titles else display_title
    if not ch_funcs and verified.segments and verified.segments[0].matched_track:
        init_fn = derive_chapter_function_name(verified.segments[0].matched_track, lang=lang)
        func_name = init_fn
        opener_title = verified.segments[0].matched_track
    opener_code = f"async def {func_name}():" if lang == "py" else f"async function {func_name}() {{"
    opener_words = [WordTiming(opener_code, opener_start, opener_end)]
    opener_spans = [(0, len(opener_code), opener_start, opener_end)]
    lines.append(
        _build_line_entry(
            0, "declaration", 0, opener_code, opener_title, opener_words, opener_spans,
            opener_start, opener_end, 0, lang, "declaration", 100.0,
        )
    )
    indent = 1
    open_blocks = 1
    prev_end = opener_end
    last_vocal_end = opener_end
    cur_chapter_idx = 0

    for seg in verified.segments:
        chapter_switched = False
        if chapters:
            target_ch = _resolve_chapter_index(seg, chapters, cur_chapter_idx)
            if target_ch != cur_chapter_idx and len(lines) > 1:
                ch_fn = ch_funcs[target_ch]
                ch_title = ch_titles[target_ch]
                avail = seg.start_ms - prev_end
                n_closers = open_blocks if lang == "ts" else 0
                min_needed = n_closers * 70 + 180
                if avail >= min_needed:
                    if lang == "ts":
                        while open_blocks > 0:
                            open_blocks -= 1
                            c_start = prev_end + 40
                            max_c_end = seg.start_ms - 200 - open_blocks * 70
                            c_end = max(c_start + 25, min(max_c_end, c_start + 75))
                            close_entry = _build_line_entry(
                                len(lines), "closer", open_blocks, "}", "", [], [],
                                c_start, c_end, prev_end, lang, "declaration", 100.0,
                            )
                            lines.append(close_entry)
                            prev_end = close_entry["endMs"]
                    rem = seg.start_ms - prev_end
                    if rem >= 1750:
                        # Close '}' promptly after previous song and leave a clean >=1150ms window for // loading......
                        reopen_start = max(prev_end + 35, seg.start_ms - 600)
                        reopen_end = max(reopen_start + 140, seg.start_ms - 70)
                    else:
                        reopen_start = max(prev_end + 35, seg.start_ms - min(820, max(220, int(rem * 0.72))))
                        reopen_end = max(reopen_start + 120, min(seg.start_ms - 45, reopen_start + 560))
                    if reopen_end > seg.start_ms - 40:
                        reopen_start = max(prev_end + 30, seg.start_ms - 120)
                        reopen_end = max(reopen_start + 40, seg.start_ms - 40)
                    reopen_code = f"async def {ch_fn}():" if lang == "py" else f"async function {ch_fn}() {{"
                    decl_entry = _build_line_entry(
                        len(lines), "declaration", 0, reopen_code, ch_title,
                        [WordTiming(reopen_code, reopen_start, reopen_end)],
                        [(0, len(reopen_code), reopen_start, reopen_end)],
                        reopen_start, reopen_end, prev_end, lang, "declaration", 100.0,
                    )
                    lines.append(decl_entry)
                    indent = 1
                    open_blocks = 1
                    lines_since_error = 2
                    prev_end = decl_entry["endMs"]
                    chapter_switched = True
                cur_chapter_idx = target_ch

        # Insert section reset opener after a major instrumental break / remix drop (>= 4.5s gap)
        gap = seg.start_ms - last_vocal_end
        if not chapter_switched and gap >= 4500 and len(lines) > 2:
            active_fn = (
                ch_funcs[cur_chapter_idx]
                if ch_funcs
                else (derive_chapter_function_name(seg.matched_track, lang=lang) if seg.matched_track else func_name)
            )
            active_title = (
                ch_titles[cur_chapter_idx]
                if ch_titles
                else (seg.matched_track or display_title)
            )
            if lang == "ts":
                while open_blocks > 0:
                    open_blocks -= 1
                    close_start = max(prev_end + 60, last_vocal_end + 220)
                    close_end = close_start + 90
                    lines.append(
                        _build_line_entry(
                            len(lines), "closer", open_blocks, "}", "", [], [],
                            close_start, close_end, prev_end, lang, "declaration", 100.0,
                        )
                    )
                    prev_end = close_end
            reopen_start = max(prev_end + 200, seg.start_ms - 950)
            reopen_end = max(reopen_start + 450, seg.start_ms - 120)
            reopen_code = f"async def {active_fn}():" if lang == "py" else f"async function {active_fn}() {{"
            lines.append(
                _build_line_entry(
                    len(lines), "declaration", 0, reopen_code, active_title,
                    [WordTiming(reopen_code, reopen_start, reopen_end)],
                    [(0, len(reopen_code), reopen_start, reopen_end)],
                    reopen_start, reopen_end, prev_end, lang, "declaration", 100.0,
                )
            )
            indent = 1
            open_blocks = 1
            lines_since_error = 2
            prev_end = reopen_end

        new_entries, indent, lines_since_error, open_blocks = _transpile_segment(
            seg=seg,
            lang=lang,
            indent=indent,
            lines_since_error=lines_since_error,
            prev_line_end_ms=prev_end,
            next_line_index=len(lines),
            open_blocks=open_blocks,
        )
        for e in new_entries:
            lines.append(e)
            prev_end = e["endMs"]
        last_vocal_end = max(last_vocal_end, seg.end_ms)

    # Close remaining open blocks at end of track
    if lang == "ts":
        while open_blocks > 0 and prev_end + 55 < meta.duration_ms:
            open_blocks -= 1
            c_start = min(prev_end + 180, max(prev_end + 25, meta.duration_ms - 85))
            c_end = min(c_start + 120, meta.duration_ms - 15)
            lines.append(
                _build_line_entry(
                    len(lines), "closer", open_blocks, "}", "", [], [],
                    c_start, c_end, prev_end, lang, "declaration", 100.0,
                )
            )
            prev_end = c_end

    beats_dict = {
        "bpm": beats.bpm,
        "beatsMs": beats.beats_ms,
        "dropMs": beats.drop_ms,
        "fps": beats.fps,
        "bassEnvelope": beats.bass_envelope,
        "midEnvelope": beats.mid_envelope,
        "highEnvelope": beats.high_envelope,
    }
    fx_plan = build_fx_plan(lines, beats_dict, meta.duration_ms, fx_config=fx_config)

    meta_dict: dict[str, Any] = {
        "title": display_title,
        "artist": display_artist,
        "sourceTitle": meta.title,
        "sourceUrl": meta.source_url,
        "fileName": file_name,
        "functionName": func_name,
        "language": lang,
        "preset": preset,
        "aspect": aspect,
        "width": width,
        "height": height,
        "fps": fps,
        "durationMs": meta.duration_ms,
        "bpm": beats.bpm,
        "audioFile": "master_audio.wav",
        "verificationConfidence": round(verified.overall_confidence, 2),
        "verifiedLineCount": verified.verified_line_count,
        "totalLineCount": verified.total_line_count,
        "droppedHallucinations": verified.dropped_hallucinations,
        "fxConfig": fx_plan["config"],
    }
    if getattr(meta, "has_source_video", False):
        meta_dict["hasSourceVideo"] = True
        meta_dict["sourceVideoFile"] = meta.source_video_path or "source_video.mp4"
    if chapters:
        meta_dict["chapters"] = chapters

    return {
        "projectId": project_id,
        "meta": meta_dict,
        "beats": beats_dict,
        "lines": lines,
        "fxPlan": fx_plan,
        "rawSegments": [s.to_dict() for s in verified.segments],
    }
