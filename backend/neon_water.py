from __future__ import annotations

import re
import unicodedata
from typing import Any


def split_display_title_lines(title: str) -> list[str]:
    """Split a Vietnamese song title into 2 balanced uppercase display lines for neon-water-remix.

    Preserves full NFC Vietnamese diacritics while stripping artist/remix suffixes.
    """
    raw = unicodedata.normalize("NFC", title or "Lyrics Remix").strip()
    raw = re.sub(r"#\S+", " ", raw)
    raw = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", raw)
    raw = re.split(r"\s+[-–—|]\s+", raw)[0]
    raw = re.sub(r"\s+", " ", raw).strip()
    if not raw:
        return ["LYRICS", "REMIX"]

    upper = raw.upper()
    words = upper.split()
    if len(words) <= 2:
        return [upper]
    if len(words) == 3:
        return [words[0], " ".join(words[1:])]

    # Pick split index minimizing character length difference between line 1 and line 2
    best_i = len(words) // 2
    best_diff = 10**9
    for i in range(1, len(words)):
        l1 = " ".join(words[:i])
        l2 = " ".join(words[i:])
        diff = abs(len(l1) - len(l2))
        if diff < best_diff:
            best_diff = diff
            best_i = i
    return [" ".join(words[:best_i]), " ".join(words[best_i:])]


def pair_segments_into_couplets(
    segments_or_lines: list[dict[str, Any]],
    duration_ms: int | None = None,
) -> list[dict[str, Any]]:
    """Pair sung lyric segments or project lines into contiguous 2-line couplets.

    Accepts either `LyricSegment.to_dict()` rows (`text`, `start_ms`, `end_ms`) or
    `project.json` line entries (`lyricSource`, `kind`, `startMs`, `endMs`).
    """
    cleaned: list[tuple[str, int, int]] = []
    for item in segments_or_lines or []:
        kind = str(item.get("kind") or "")
        if kind in ("declaration", "closer", "comment_glow"):
            continue
        text = str(item.get("text") if "text" in item else item.get("lyricSource") or "").strip()
        if not text:
            continue
        s_ms = int(item.get("start_ms") if "start_ms" in item else item.get("startMs") or 0)
        e_ms = int(item.get("end_ms") if "end_ms" in item else item.get("endMs") or s_ms + 1500)
        cleaned.append((text, max(0, s_ms), max(s_ms + 200, e_ms)))

    if not cleaned:
        return []

    couplets: list[dict[str, Any]] = []
    for i in range(0, len(cleaned), 2):
        t1, s1, e1 = cleaned[i]
        if i + 1 < len(cleaned):
            t2, _, e2 = cleaned[i + 1]
            c_end = max(e1, e2)
        else:
            t2 = ""
            c_end = e1
        couplets.append({
            "line1": t1,
            "line2": t2,
            "startMs": s1,
            "endMs": c_end,
        })

    # Make couplet spans contiguous so the moving soft-window cross-wipe runs cleanly at boundaries
    for idx in range(len(couplets) - 1):
        nxt_start = couplets[idx + 1]["startMs"]
        if nxt_start > couplets[idx]["startMs"]:
            couplets[idx]["endMs"] = nxt_start
    if duration_ms is not None and duration_ms > couplets[-1]["startMs"]:
        couplets[-1]["endMs"] = max(couplets[-1]["endMs"], int(duration_ms))

    return couplets


def build_neon_water_meta_patch(
    title: str,
    artist: str = "",
    segments_or_lines: list[dict[str, Any]] | None = None,
    duration_ms: int | None = None,
    title_lines: list[str] | None = None,
    creator_badge: str | None = None,
    verified_badge: bool = True,
    comment_hooks: list[dict[str, Any]] | None = None,
    backdrop_file: str | None = None,
) -> dict[str, Any]:
    """Return normalized metadata fields for the `neon-water-remix` preset."""
    resolved_title_lines = (
        [unicodedata.normalize("NFC", s).strip() for s in title_lines if str(s).strip()]
        if title_lines
        else split_display_title_lines(title)
    )
    resolved_creator = (creator_badge if creator_badge is not None else artist).strip() or "Lyrics Studio"
    patch: dict[str, Any] = {
        "titleLines": resolved_title_lines,
        "creatorBadge": resolved_creator,
        "verifiedBadge": bool(verified_badge),
        "lyricCouplets": pair_segments_into_couplets(segments_or_lines or [], duration_ms=duration_ms),
    }
    if comment_hooks is not None:
        norm_hooks: list[dict[str, Any]] = []
        for h in comment_hooks:
            text = str(h.get("text") or "").strip()
            if not text:
                continue
            s_ms = int(h.get("startMs") or 0)
            e_ms = int(h.get("endMs") or (s_ms + 2800))
            norm_hooks.append({
                "author": str(h.get("author") or resolved_creator),
                "badge": str(h.get("badge") or "Tác giả"),
                "text": text,
                "timeAgo": str(h.get("timeAgo") or "1 giây"),
                "startMs": max(0, s_ms),
                "endMs": max(s_ms + 200, e_ms),
                "compact": bool(h.get("compact", False)),
            })
        patch["commentHooks"] = norm_hooks
    if backdrop_file is not None:
        patch["backdropFile"] = backdrop_file
    return patch
