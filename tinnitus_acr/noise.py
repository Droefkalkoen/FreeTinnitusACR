"""Shaped ambient noise (white / pink / brown) with slow, wave-like motion.

Noise is synthesised in the frequency domain, one frame at a time, with a
magnitude envelope that combines the noise colour with a band-pass or
notch around a chosen frequency (by default the tinnitus frequency).  The
frames are overlap-added with a sine window, so the spectrum can change
smoothly from frame to frame without clicks or filter artefacts.

``SlowModulator`` produces the slow, never quite repeating swell that is
used for the level and band centre (and for the gusts of the wind chimes).
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np

NOISE_COLORS = ("none", "white", "pink", "brown")
NOISE_BANDS = ("full", "band", "notch")


class SlowModulator:
    """Sum of a few slow sines with incommensurate periods and random
    phases.  ``value(t)`` is in [-1, 1]; ``unipolar(t)`` in [0, 1]."""

    def __init__(self, period_s: float, seed: Optional[int] = None, n: int = 3):
        rng = np.random.default_rng(seed)
        ratios = np.array([1.0, 0.618, 1.732][:n])
        self.periods = period_s * ratios * rng.uniform(0.85, 1.15, size=len(ratios))
        self.phases = rng.uniform(0, 2 * math.pi, size=len(ratios))
        self.weights = np.array([1.0, 0.5, 0.3][:len(ratios)])
        self.weights /= self.weights.sum()

    def value(self, t: float) -> float:
        v = 0.0
        for p, ph, w in zip(self.periods, self.phases, self.weights):
            v += w * math.sin(2 * math.pi * t / max(p, 1e-3) + ph)
        return max(-1.0, min(1.0, v * 1.15))

    def unipolar(self, t: float) -> float:
        return 0.5 * (1.0 + self.value(t))


def band_shape(freqs: np.ndarray, mode: str, center_hz: float, width_oct: float,
               depth: float = 1.0) -> np.ndarray:
    """Amplitude shape over ``freqs`` for a band-pass or notch centred on
    ``center_hz`` with a width of ``width_oct`` octaves (Gaussian in log
    frequency, about -4 dB at +-width/2)."""
    if mode == "full":
        return np.ones_like(freqs)
    x = np.log2(np.maximum(freqs, 1.0) / center_hz)
    sigma = max(width_oct, 0.05) / 2.0
    g = np.exp(-0.5 * (x / sigma) ** 2)
    if mode == "band":
        return g
    if mode == "notch":
        return 1.0 - depth * g
    raise ValueError(f"unknown band mode {mode!r}")


def color_shape(freqs: np.ndarray, color: str) -> np.ndarray:
    f = np.maximum(freqs, 20.0)
    if color == "white":
        return np.ones_like(f)
    if color == "pink":
        return (1000.0 / f) ** 0.5
    if color == "brown":
        return 1000.0 / f
    if color == "none":
        return np.zeros_like(f)
    raise ValueError(f"unknown noise colour {color!r}")


class SpectralNoise:
    """Overlap-add spectral noise generator.  Each ``next_block`` call returns
    ``hop`` stereo samples; the spectral shape may change every call."""

    def __init__(self, sr: int, hop: int = 4096, seed: Optional[int] = None):
        self.sr = sr
        self.hop = int(hop)
        self.frame = 2 * self.hop
        self.rng = np.random.default_rng(seed)
        self.window = np.sin(np.pi * (np.arange(self.frame) + 0.5) / self.frame).astype(np.float32)
        self.freqs = np.fft.rfftfreq(self.frame, 1.0 / sr)
        self.overlap = np.zeros((self.hop, 2), dtype=np.float32)
        # keep the sub-audio and very low end out
        self.hp = (1.0 / np.sqrt(1.0 + (30.0 / np.maximum(self.freqs, 1.0)) ** 4)).astype(np.float64)

    def next_block(self, color: str, rms: float, band: str = "full",
                   center_hz: float = 1000.0, width_oct: float = 1.0,
                   depth: float = 1.0, stereo_width: float = 1.0) -> np.ndarray:
        """Return (hop, 2) float32 samples with the given RMS level."""
        if color == "none" or rms <= 0.0:
            out = self.overlap.copy()
            self.overlap[:] = 0.0
            return out
        mag = color_shape(self.freqs, color) * band_shape(self.freqs, band, center_hz, width_oct, depth) * self.hp
        mag[0] = 0.0
        nb = len(self.freqs)
        frame = np.zeros((self.frame, 2), dtype=np.float32)
        phase_c = self.rng.uniform(0, 2 * math.pi, nb)     # shared (centre) component
        for ch in range(2):
            phase_s = self.rng.uniform(0, 2 * math.pi, nb)
            # mix a common phase with an independent one for adjustable width
            spec = mag * ((1.0 - stereo_width) * np.exp(1j * phase_c) + stereo_width * np.exp(1j * phase_s))
            x = np.fft.irfft(spec, n=self.frame)
            cur = math.sqrt(float(np.mean(x ** 2))) or 1.0
            frame[:, ch] = (x * (rms / cur)).astype(np.float32)
        frame *= self.window[:, None]
        out = self.overlap + frame[: self.hop]
        self.overlap = frame[self.hop:].copy()
        return out
