"""Convolution reverb with a synthetic hall impulse response.

The impulse response is built from decorrelated stereo noise whose decay
time depends on frequency (high frequencies die away faster, like air and
soft surfaces absorb them), a few early reflections and a low cut so the
reverb never gets muddy.  It is applied with a uniformly partitioned
FFT convolution (overlap-save), which is exact, cheap and free of the
metallic ringing that simple comb/allpass reverbs have.
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np


def synth_impulse_response(sr: int, rt60: float = 3.0, damping: float = 0.5,
                           predelay_ms: float = 20.0, lowcut_hz: float = 150.0,
                           seed: Optional[int] = 0, max_seconds: float = 8.0) -> np.ndarray:
    """Return a stereo impulse response, shape (n, 2), float32, unit energy
    per channel.

    rt60      : decay time (seconds) of the low/mid frequencies
    damping   : 0 = same decay everywhere, 1 = highs decay much faster
    predelay  : gap before the reverb starts (ms)
    lowcut_hz : reverb is rolled off below this frequency
    """
    rng = np.random.default_rng(seed)
    rt60 = max(0.2, min(float(rt60), max_seconds))
    n = int(rt60 * sr) + int(0.1 * sr)
    n_fft = n
    t = np.arange(n) / sr
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    out = np.zeros((n, 2), dtype=np.float64)

    # frequency-dependent decay: bands of one octave from 125 Hz upward
    edges = [0.0] + [125.0 * 2 ** k for k in range(0, 8)] + [sr]
    hp = 1.0 / np.sqrt(1.0 + (lowcut_hz / np.maximum(freqs, 1.0)) ** 4)
    for ch in range(2):
        spectrum = np.fft.rfft(rng.standard_normal(n_fft))
        acc = np.zeros(n)
        for lo, hi in zip(edges[:-1], edges[1:]):
            mask = (freqs >= lo) & (freqs < hi)
            if not mask.any():
                continue
            fc = math.sqrt(max(lo, 60.0) * min(hi, sr / 2))
            octaves_above_1k = max(0.0, math.log2(fc / 1000.0))
            rt = rt60 / (1.0 + 1.2 * damping * octaves_above_1k)
            # smooth band edges a little to avoid ringing of the masks
            band = np.fft.irfft(spectrum * (mask * hp), n=n_fft)[:n]
            acc += band * np.exp(-6.908 * t / rt)
        # diffuse tail builds up over the first ~15 ms
        build = np.clip(t / 0.015, 0.0, 1.0)
        out[:, ch] = acc * build

    # early reflections: a handful of sparse taps in the first 40 ms
    n_pre = int(predelay_ms / 1000.0 * sr)
    for ch in range(2):
        for k in range(8):
            pos = int((0.004 + 0.036 * rng.random()) * sr)
            amp = 0.6 * (1.0 - k / 10.0) * rng.choice([-1.0, 1.0])
            if pos < n:
                out[pos, ch] += amp * out[:, ch].std() * 4.0
    # pre-delay
    if n_pre > 0:
        out = np.vstack([np.zeros((n_pre, 2)), out])
    # unit energy per channel
    for ch in range(2):
        e = math.sqrt(float(np.sum(out[:, ch] ** 2))) or 1.0
        out[:, ch] /= e
    return out.astype(np.float32)


class PartitionedConvolver:
    """Streaming stereo convolution (uniformly partitioned overlap-save).

    ``process(x)`` takes and returns arrays of shape (block, 2).  Channel 0
    of the input is convolved with channel 0 of the IR and likewise for
    channel 1.  Blocks must always have exactly ``block`` samples.
    """

    def __init__(self, ir: np.ndarray, block: int):
        ir = np.asarray(ir, dtype=np.float32)
        if ir.ndim == 1:
            ir = np.stack([ir, ir], axis=1)
        self.block = int(block)
        b = self.block
        n_part = max(1, int(math.ceil(len(ir) / b)))
        padded = np.zeros((n_part * b, 2), dtype=np.float32)
        padded[: len(ir)] = ir
        parts = padded.reshape(n_part, b, 2)
        self.H = np.fft.rfft(parts, n=2 * b, axis=1)          # (P, b+1, 2)
        self.n_part = n_part
        self.fdl = np.zeros_like(self.H)                      # frequency delay line
        self.idx = 0
        self.prev = np.zeros((b, 2), dtype=np.float32)
        self._order = np.arange(n_part)

    def process(self, x: np.ndarray) -> np.ndarray:
        b = self.block
        buf = np.concatenate([self.prev, x.astype(np.float32)], axis=0)
        self.prev = x.astype(np.float32)
        X = np.fft.rfft(buf, axis=0)
        self.fdl[self.idx] = X
        order = (self.idx - self._order) % self.n_part
        Y = np.einsum("pfc,pfc->fc", self.fdl[order], self.H)
        self.idx = (self.idx + 1) % self.n_part
        y = np.fft.irfft(Y, n=2 * b, axis=0)[b:]
        return y.astype(np.float32)
