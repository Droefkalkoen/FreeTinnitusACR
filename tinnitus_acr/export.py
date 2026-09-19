"""WAV / MP3 writers that consume the streaming synthesizer."""
from __future__ import annotations

import wave
from pathlib import Path
from typing import Callable, Iterable, Optional

import numpy as np

ProgressFn = Callable[[int, int], None]


def _to_pcm16(block: np.ndarray) -> bytes:
    clipped = np.clip(block, -1.0, 1.0)
    return (clipped * 32767.0).astype("<i2").tobytes()


def write_wav(path: str | Path, blocks: Iterable[np.ndarray], sample_rate: int,
              channels: int, total_samples: Optional[int] = None,
              progress: Optional[ProgressFn] = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    done = 0
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        for block in blocks:
            w.writeframes(_to_pcm16(block))
            done += len(block)
            if progress and total_samples:
                progress(done, total_samples)
    return path


def write_mp3(path: str | Path, blocks: Iterable[np.ndarray], sample_rate: int,
              channels: int, bitrate: int = 192, total_samples: Optional[int] = None,
              progress: Optional[ProgressFn] = None) -> Path:
    try:
        import lameenc
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("MP3 export needs the 'lameenc' package: pip install lameenc") from e
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    enc = lameenc.Encoder()
    enc.set_bit_rate(int(bitrate))
    enc.set_in_sample_rate(int(sample_rate))
    enc.set_channels(int(channels))
    enc.set_quality(2)
    enc.silence()
    done = 0
    with open(path, "wb") as fh:
        for block in blocks:
            fh.write(enc.encode(_to_pcm16(block)))
            done += len(block)
            if progress and total_samples:
                progress(done, total_samples)
        fh.write(enc.flush())
    return path


def write_audio(path: str | Path, blocks, sample_rate: int, channels: int,
                bitrate: int = 192, total_samples: Optional[int] = None,
                progress: Optional[ProgressFn] = None) -> Path:
    ext = Path(path).suffix.lower()
    if ext == ".mp3":
        return write_mp3(path, blocks, sample_rate, channels, bitrate, total_samples, progress)
    if ext == ".wav":
        return write_wav(path, blocks, sample_rate, channels, total_samples, progress)
    raise ValueError(f"unsupported output format {ext!r} (use .wav or .mp3)")
