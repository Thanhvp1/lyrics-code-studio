from __future__ import annotations

import gc
import logging
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
import torchaudio

logger = logging.getLogger(__name__)


def separate_vocals(
    master_wav: Path,
    cache_dir: Path,
    audio_sha256: str,
    model_name: str = "htdemucs",
    skip_separation: bool = False,
) -> tuple[Path, Path]:
    """Separate audio into vocals.wav and no_vocals.wav using Demucs htdemucs on CPU.

    Saves outputs directly with soundfile (avoiding torchaudio.save backend issues).
    Caches results by SHA256 of master_audio.wav for instant re-runs.
    """
    stem_dir = cache_dir / "stems" / audio_sha256[:16]
    stem_dir.mkdir(parents=True, exist_ok=True)
    vocals_path = stem_dir / "vocals.wav"
    no_vocals_path = stem_dir / "no_vocals.wav"

    if vocals_path.exists() and no_vocals_path.exists():
        logger.info("Using cached Demucs stems at %s", stem_dir)
        return vocals_path, no_vocals_path

    if skip_separation:
        logger.info("Skipping Demucs separation (--fast-no-sep)")
        data, sr = sf.read(str(master_wav), dtype="float32", always_2d=True)
        sf.write(str(vocals_path), data, sr)
        sf.write(str(no_vocals_path), data, sr)
        return vocals_path, no_vocals_path

    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    use_cuda = False
    try:
        use_cuda = bool(torch.cuda.is_available())
    except Exception:
        use_cuda = False
    device_name = "cuda" if use_cuda else "cpu"

    logger.info("Loading Demucs model '%s' on %s...", model_name, "CUDA GPU" if use_cuda else "CPU (4 threads)")
    if not use_cuda:
        torch.set_num_threads(4)
    model = get_model(model_name)
    model.eval()
    target_sr = int(model.samplerate)

    wav_np, sr = sf.read(str(master_wav), dtype="float32", always_2d=True)  # (N, C)
    if wav_np.shape[1] == 1:
        wav_np = np.repeat(wav_np, 2, axis=1)
    elif wav_np.shape[1] > 2:
        wav_np = wav_np[:, :2]

    wav_tensor = torch.from_numpy(wav_np.T.copy())  # (2, N)
    if sr != target_sr:
        wav_tensor = torchaudio.functional.resample(wav_tensor, orig_freq=sr, new_freq=target_sr)

    # Normalize for numerical stability as Demucs expects
    ref = wav_tensor.mean(0)
    ref_mean = ref.mean()
    ref_std = ref.std() + 1e-8
    wav_norm = (wav_tensor - ref_mean) / ref_std

    logger.info(
        "Running htdemucs vocal isolation on %s (duration=%.1fs, target_sr=%d)...",
        device_name,
        wav_tensor.shape[1] / target_sr,
        target_sr,
    )
    try:
        model.to(device_name)
        with torch.no_grad():
            sources = apply_model(
                model,
                wav_norm[None],
                device=device_name,
                shifts=0,
                split=True,
                overlap=0.25,
                progress=False,
                num_workers=0,
            )[0].cpu()  # (S, 2, N)
    except Exception as exc:
        if device_name == "cpu":
            raise
        logger.warning("Demucs CUDA execution failed (%s); falling back to CPU...", exc)
        torch.set_num_threads(4)
        model.cpu()
        with torch.no_grad():
            sources = apply_model(
                model,
                wav_norm[None],
                device="cpu",
                shifts=0,
                split=True,
                overlap=0.25,
                progress=False,
                num_workers=0,
            )[0]  # (S, 2, N)

    sources = sources * ref_std + ref_mean
    src_names = list(model.sources)
    vocal_idx = src_names.index("vocals")
    vocals = sources[vocal_idx].numpy().T  # (N, 2)

    no_vocals_t = torch.zeros_like(sources[vocal_idx])
    for idx, name in enumerate(src_names):
        if name != "vocals":
            no_vocals_t += sources[idx]
    no_vocals = no_vocals_t.numpy().T

    # Prevent clipping while preserving level
    v_peak = float(np.max(np.abs(vocals)))
    if v_peak > 0.99:
        vocals = vocals * (0.99 / v_peak)
    nv_peak = float(np.max(np.abs(no_vocals)))
    if nv_peak > 0.99:
        no_vocals = no_vocals * (0.99 / nv_peak)

    sf.write(str(vocals_path), vocals, target_sr, subtype="PCM_16")
    sf.write(str(no_vocals_path), no_vocals, target_sr, subtype="PCM_16")

    # Free RAM & GPU VRAM pool aggressively before loading CTranslate2 Whisper on 4GB GPUs!
    del model, sources, wav_tensor, wav_norm, no_vocals_t, vocals, no_vocals
    gc.collect()
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
    logger.info("Saved separated stems to %s", stem_dir)
    return vocals_path, no_vocals_path
