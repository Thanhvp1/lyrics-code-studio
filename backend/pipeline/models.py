from __future__ import annotations

import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass
class MediaInfo:
    source: str
    is_url: bool
    title: str
    artist: str
    track: str
    description: str
    hashtags: list[str]
    duration_ms: int
    master_audio_path: str
    analysis_16k_path: str
    audio_sha256: str
    embedded_subtitles: list[str] = field(default_factory=list)
    source_url: Optional[str] = None
    uploader: str = ""
    has_source_video: bool = False
    source_video_path: Optional[str] = None
    video_width: int = 0
    video_height: int = 0
    video_fps: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class WordTiming:
    word: str
    start_ms: int
    end_ms: int
    confidence: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class LyricSegment:
    index: int
    start_ms: int
    end_ms: int
    text: str
    raw_asr_text: str
    words: list[WordTiming] = field(default_factory=list)
    source: str = "asr"  # asr | reference_verified | manual
    match_score: float = 0.0
    matched_track: str = ""
    is_english: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "text": self.text,
            "raw_asr_text": self.raw_asr_text,
            "words": [w.to_dict() for w in self.words],
            "source": self.source,
            "match_score": round(self.match_score, 2),
            "matched_track": self.matched_track,
            "is_english": self.is_english,
        }


@dataclass
class ReferenceCandidate:
    source: str  # lrclib | syncedlyrics | itunes+lrclib | manual_file
    track_name: str
    artist_name: str
    plain_lyrics: str
    synced_lyrics: str = ""
    duration_sec: Optional[float] = None

    def lines(self) -> list[str]:
        raw = self.plain_lyrics or self.synced_lyrics or ""
        out: list[str] = []
        for ln in raw.splitlines():
            clean = ln.strip()
            if not clean:
                continue
            # Strip leading LRC timestamps like [01:23.45]
            while clean.startswith("[") and "]" in clean:
                end = clean.index("]")
                tag = clean[1:end]
                if ":" in tag and any(c.isdigit() for c in tag):
                    clean = clean[end + 1 :].strip()
                else:
                    clean = ""
                    break
            if clean:
                out.append(unicodedata.normalize("NFC", clean))
        return out

    def to_summary(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "track_name": self.track_name,
            "artist_name": self.artist_name,
            "line_count": len(self.lines()),
            "has_synced": bool(self.synced_lyrics),
            "duration_sec": self.duration_sec,
        }


@dataclass
class VerifiedLyricsResult:
    language: str
    segments: list[LyricSegment]
    identified_tracks: list[dict[str, Any]]
    queries_used: list[str]
    sources_queried: list[str]
    overall_confidence: float
    verified_line_count: int
    total_line_count: int
    dropped_hallucinations: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "identified_tracks": self.identified_tracks,
            "queries_used": self.queries_used,
            "sources_queried": self.sources_queried,
            "overall_confidence": round(self.overall_confidence, 2),
            "verified_line_count": self.verified_line_count,
            "total_line_count": self.total_line_count,
            "dropped_hallucinations": self.dropped_hallucinations,
            "lines": [s.to_dict() for s in self.segments],
        }


@dataclass
class BeatAnalysis:
    bpm: float
    beats_ms: list[int]
    drop_ms: list[int]
    fps: int
    bass_envelope: list[int]  # 0..100 quantized per frame
    mid_envelope: list[int]
    high_envelope: list[int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "bpm": round(self.bpm, 1),
            "beats_ms": self.beats_ms,
            "drop_ms": self.drop_ms,
            "fps": self.fps,
            "bass_envelope": self.bass_envelope,
            "mid_envelope": self.mid_envelope,
            "high_envelope": self.high_envelope,
        }
