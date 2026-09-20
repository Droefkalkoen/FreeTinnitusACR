"""Pleasant, physically inspired instruments for the soundscape mode.

Every instrument is a *modal* model: a struck object rings with a set of
partials (vibration modes), each an exponentially decaying sinusoid with
its own frequency ratio, amplitude and decay time.  The ratios come from
measurements of real instruments:

* singing bowl (Tibetan bronze bowl): 1 : 2.68 : 4.9 : 7.8 : 11.2 ...
  (the (n,0) bending modes of a bowl; each mode is a *doublet*, two
  nearly identical frequencies whose beating gives the shimmering sound)
* crystal (quartz) singing bowl: an almost pure fundamental with a few
  weak, widely spaced partials and a very long decay
* temple / hand bell: hum 0.5, prime 1, tierce 1.2, quint 1.5, nominal 2,
  ... (the classic bell partial series)
* wind chime tube: 1 : 2.756 : 5.404 : 8.933 : 13.34 (free-free bar modes)

Notes are rendered once per (instrument, pitch, variant) with numpy and
cached by the soundscape engine, so long ringing bowls cost nothing at
play time.

A ``SampleInstrument`` plays a one-shot WAV file (e.g. exported from a DAW
such as Reason) at any pitch by resampling, so you can use your own
favourite bell or bowl recording.
"""
from __future__ import annotations

import math
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np


@dataclass(frozen=True)
class Partial:
    ratio: float        # frequency / fundamental
    amp: float          # relative amplitude
    t60: float          # seconds to decay by 60 dB
    detune: float = 0.0  # doublet split as a fraction of the frequency (0 = single sine)


@dataclass(frozen=True)
class ModalInstrument:
    name: str
    partials: Sequence[Partial]
    attack_ms: float = 3.0       # raised-cosine attack
    click: float = 0.0           # level of the short noise burst at the strike
    click_ms: float = 2.0
    default_octave: int = 0      # transposition below the CR tone that sounds natural
    default_incidence: float = 0.3
    max_seconds: float = 25.0    # cap on the rendered note length

    def render(self, f0: float, sr: int, decay: float = 1.0, brightness: float = 1.0,
               rng: Optional[np.random.Generator] = None) -> np.ndarray:
        """Render one strike at fundamental ``f0`` Hz, peak-normalised, float32.

        ``decay`` scales all decay times, ``brightness`` tilts the partial
        amplitudes (1 = neutral, >1 brighter, <1 darker).  ``rng`` adds a
        little random variation in phase, detune and partial level so that
        repeated strikes never sound identical.
        """
        rng = rng or np.random.default_rng(0)
        parts = [p for p in self.partials if f0 * p.ratio < 0.45 * sr]
        if not parts:
            parts = [self.partials[0]]
        t60_max = max(p.t60 for p in parts) * decay
        length = min(t60_max, self.max_seconds)
        n = max(int(length * sr), int(0.05 * sr))
        t = np.arange(n, dtype=np.float64) / sr
        out = np.zeros(n, dtype=np.float64)
        for p in parts:
            f = f0 * p.ratio * (1.0 + rng.uniform(-0.0015, 0.0015))
            if f >= 0.45 * sr:
                continue
            amp = p.amp * (brightness ** math.log2(max(p.ratio, 0.25))) \
                * (1.0 + rng.uniform(-0.15, 0.15))
            tau = p.t60 * decay / 6.908
            # each partial is only rendered until it has decayed by 60 dB
            m = min(n, max(int(p.t60 * decay * sr), int(0.05 * sr)))
            tm = t[:m]
            env = np.exp(-tm / tau)
            if p.detune > 0:
                split = p.detune * (1.0 + rng.uniform(-0.3, 0.3))
                for sign in (-0.5, 0.5):
                    fi = f * (1.0 + sign * split)
                    if fi < 0.45 * sr:
                        out[:m] += (0.5 * amp) * env * np.sin(2 * math.pi * fi * tm + rng.uniform(0, 2 * math.pi))
            else:
                out[:m] += amp * env * np.sin(2 * math.pi * f * tm + rng.uniform(0, 2 * math.pi))
        # attack
        na = max(1, int(self.attack_ms / 1000.0 * sr))
        if na > 1:
            att = 0.5 * (1 - np.cos(np.linspace(0, math.pi, na, endpoint=False)))
            out[:na] *= att
        # strike transient
        if self.click > 0:
            nc = max(2, int(self.click_ms * 4 / 1000.0 * sr))
            tc = np.arange(nc) / sr
            noise = rng.standard_normal(nc)
            noise = np.diff(noise, prepend=0.0)          # high-pass the burst
            burst = self.click * noise * np.exp(-tc / (self.click_ms / 1000.0))
            m = min(nc, n)
            out[:m] += burst[:m]
        # gentle fade at the very end so a truncated tail never clicks
        nf = min(n, int(0.05 * sr))
        out[-nf:] *= np.linspace(1.0, 0.0, nf)
        peak = float(np.abs(out).max()) or 1.0
        return (out / peak).astype(np.float32)


# ---------------------------------------------------------------------------
# Instrument library
# ---------------------------------------------------------------------------
BOWL = ModalInstrument(
    name="bowl",
    partials=(
        Partial(1.000, 1.00, 28.0, 0.0018),
        Partial(2.680, 0.65, 14.0, 0.0015),
        Partial(4.900, 0.32, 8.0, 0.0012),
        Partial(7.800, 0.15, 5.0, 0.0010),
        Partial(11.20, 0.07, 3.0, 0.0010),
        Partial(15.00, 0.03, 2.0, 0.0),
    ),
    attack_ms=12.0, click=0.02, click_ms=3.0, default_octave=-2, default_incidence=0.12,
)

CRYSTAL = ModalInstrument(
    name="crystal",
    partials=(
        Partial(1.000, 1.00, 32.0, 0.0010),
        Partial(2.420, 0.14, 12.0, 0.0008),
        Partial(4.400, 0.05, 5.0, 0.0),
        Partial(6.900, 0.02, 2.5, 0.0),
    ),
    attack_ms=45.0, click=0.0, click_ms=2.0, default_octave=-2, default_incidence=0.08,
)

BELL = ModalInstrument(
    name="bell",
    partials=(
        Partial(0.500, 0.55, 18.0, 0.0006),   # hum
        Partial(1.000, 1.00, 11.0, 0.0005),   # prime
        Partial(1.200, 0.45, 7.0, 0.0),       # tierce
        Partial(1.500, 0.30, 6.0, 0.0),       # quint
        Partial(2.000, 0.85, 5.5, 0.0004),    # nominal
        Partial(2.510, 0.22, 3.0, 0.0),
        Partial(2.660, 0.18, 2.5, 0.0),
        Partial(3.000, 0.28, 2.5, 0.0),
        Partial(4.000, 0.14, 1.6, 0.0),
        Partial(5.400, 0.06, 1.0, 0.0),
    ),
    attack_ms=2.0, click=0.05, click_ms=2.0, default_octave=-1, default_incidence=0.1,
)

CHIME = ModalInstrument(
    name="chime",
    partials=(
        Partial(1.000, 1.00, 6.0, 0.0008),
        Partial(2.756, 0.55, 3.0, 0.0),
        Partial(5.404, 0.28, 1.6, 0.0),
        Partial(8.933, 0.12, 0.9, 0.0),
        Partial(13.34, 0.05, 0.5, 0.0),
    ),
    attack_ms=1.0, click=0.12, click_ms=1.5, default_octave=0, default_incidence=0.5,
    max_seconds=8.0,
)

INSTRUMENTS: Dict[str, ModalInstrument] = {i.name: i for i in (BOWL, CRYSTAL, BELL, CHIME)}
INSTRUMENT_KINDS = tuple(INSTRUMENTS) + ("sample",)


# ---------------------------------------------------------------------------
# Sample based instrument (your own one-shot recordings)
# ---------------------------------------------------------------------------
def load_wav_mono(path: str | Path) -> tuple:
    """Read a 8/16/24/32-bit PCM WAV file, mixed down to mono float64.
    Returns (samples, sample_rate)."""
    with wave.open(str(path), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if sw == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
    elif sw == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    elif sw == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        ints = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        ints = np.where(ints >= 1 << 23, ints - (1 << 24), ints)
        data = ints.astype(np.float64) / float(1 << 23)
    elif sw == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float64) / float(1 << 31)
    else:
        raise ValueError(f"unsupported WAV sample width {sw}")
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data, sr


@dataclass
class SampleInstrument:
    """One-shot sample pitched by resampling.  ``root_hz`` is the pitch of
    the recording (e.g. 440 for an A4 bowl)."""
    path: str
    root_hz: float = 440.0
    name: str = "sample"
    default_octave: int = -2
    default_incidence: float = 0.15
    max_seconds: float = 30.0
    _data: Optional[np.ndarray] = field(default=None, repr=False)
    _sr: int = field(default=0, repr=False)

    def _load(self) -> None:
        if self._data is None:
            data, sr = load_wav_mono(self.path)
            if len(data) == 0:
                raise ValueError(f"empty WAV file {self.path}")
            self._data, self._sr = data, sr

    def render(self, f0: float, sr: int, decay: float = 1.0, brightness: float = 1.0,
               rng: Optional[np.random.Generator] = None) -> np.ndarray:
        self._load()
        assert self._data is not None
        ratio = (f0 / self.root_hz) * (self._sr / sr)   # playback speed
        n_out = int(min(len(self._data) / ratio, self.max_seconds * sr))
        n_out = max(n_out, int(0.05 * sr))
        src_pos = np.arange(n_out) * ratio
        out = np.interp(src_pos, np.arange(len(self._data)), self._data,
                        left=0.0, right=0.0)
        if decay != 1.0:
            # shorten (decay < 1) or leave the natural tail (decay >= 1)
            if decay < 1.0:
                tau = max(0.05, (n_out / sr) * decay / 3.0)
                out *= np.exp(-np.arange(n_out) / sr / tau)
        nf = min(n_out, int(0.05 * sr))
        out[-nf:] *= np.linspace(1.0, 0.0, nf)
        peak = float(np.abs(out).max()) or 1.0
        return (out / peak).astype(np.float32)


def get_instrument(kind: str, sample_path: str = "", sample_root_hz: float = 440.0):
    if kind == "sample":
        if not sample_path:
            raise ValueError("sample instrument needs sample_path")
        return SampleInstrument(sample_path, sample_root_hz)
    try:
        return INSTRUMENTS[kind]
    except KeyError:
        raise ValueError(f"unknown instrument {kind!r}, choose from {INSTRUMENT_KINDS}")


def scale_snap(ratio: float, scale_semitones: Sequence[int] = (0, 2, 4, 7, 9)) -> float:
    """Snap a frequency ratio (relative to the tinnitus tone) to the nearest
    note of a scale (default: major pentatonic) in any octave."""
    cents = 1200.0 * math.log2(ratio)
    octave, rem = divmod(cents, 1200.0)
    candidates = [s * 100.0 for s in scale_semitones] + [1200.0]
    best = min(candidates, key=lambda c: abs(c - rem))
    return 2 ** ((octave * 1200.0 + best) / 1200.0)
