from pathlib import Path
import numpy as np
import soundfile as sf

from backend.pipeline.align_and_beat import analyze_beats


def test_multiband_dp_beat_tracker_128_bpm(tmp_path: Path):
    sr = 22050
    dur = 12.0
    n = int(sr * dur)
    audio = np.zeros(n, dtype=np.float32)

    # Synthesize crisp 128 BPM kick drum (60/128 = 0.46875s per beat)
    period = 60.0 / 128.0
    kick_len = int(sr * 0.14)
    kt = np.arange(kick_len) / sr
    kick = (np.sin(2 * np.pi * (120 * np.exp(-kt * 18) + 48) * kt) * np.exp(-kt * 20)).astype(np.float32)

    t = 0.25
    while t + 0.15 < dur:
        i0 = int(t * sr)
        audio[i0 : i0 + kick_len] += kick * 0.85
        t += period

    wav_path = tmp_path / "kick128.wav"
    sf.write(str(wav_path), np.stack([audio, audio], axis=1), sr)

    res = analyze_beats(wav_path, wav_path, fps=30, duration_ms=int(dur * 1000))
    assert abs(res.bpm - 128.0) <= 3.0, f"Expected ~128 BPM, got {res.bpm}"
    assert len(res.beats_ms) >= 20
    assert len(res.bass_envelope) >= 350
    assert max(res.bass_envelope) >= 90
