"""Perceptually motivated tone levels.

A generated file has no absolute calibration, so only *relative* levels
between the CR tones can be controlled here.  Three corrections are
combined (all in dB, later normalised so the loudest tone peaks at the
chosen dBFS level):

1. Hearing-loss compensation: each tone is raised by ``hl_compensation *
   h(f)`` where ``h`` is the audiogram in dB HL, so that all tones sit at
   the same sensation level above their own threshold (the clinical
   protocol sets the lowest tone at threshold + 20 dB and matches the
   others for equal loudness).
2. Equal-loudness correction from ISO 226:2003: the sound pressure level
   needed at each tone frequency to reach ``phon`` loudness, relative to
   1 kHz, so that for a normal-hearing listener the tones sound equally
   loud on headphones with a flat response.
3. Manual per-tone trim.
"""
from __future__ import annotations

import math
from typing import Callable, List, Optional, Sequence

# ISO 226:2003 Table 1
_F = [20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000,
      1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500]
_AF = [0.532, 0.506, 0.480, 0.455, 0.432, 0.409, 0.387, 0.367, 0.349, 0.330, 0.315, 0.301,
       0.288, 0.276, 0.267, 0.259, 0.253, 0.250, 0.246, 0.244, 0.243, 0.243, 0.243, 0.242,
       0.242, 0.245, 0.254, 0.271, 0.301]
_LU = [-31.6, -27.2, -23.0, -19.1, -15.9, -13.0, -10.3, -8.1, -6.2, -4.5, -3.1, -2.0, -1.1,
       -0.4, 0.0, 0.3, 0.5, 0.0, -2.7, -4.1, -1.0, 1.7, 2.5, 1.2, -2.1, -7.1, -11.2, -10.7, -3.1]
_TF = [78.5, 68.7, 59.5, 51.1, 44.0, 37.5, 31.5, 26.5, 22.1, 17.9, 14.4, 11.4, 8.6, 6.2, 4.4,
       3.0, 2.2, 2.4, 3.5, 1.7, -1.3, -4.2, -6.0, -5.4, -1.5, 6.0, 12.6, 13.9, 12.3]
_LOGF = [math.log(f) for f in _F]


def _interp(f: float, table: Sequence[float]) -> float:
    """Linear interpolation on a log-frequency axis, clamped at both ends."""
    if f <= _F[0]:
        return table[0]
    if f >= _F[-1]:
        return table[-1]
    x = math.log(f)
    for i in range(len(_F) - 1):
        if _LOGF[i] <= x <= _LOGF[i + 1]:
            w = (x - _LOGF[i]) / (_LOGF[i + 1] - _LOGF[i])
            return table[i] + w * (table[i + 1] - table[i])
    return table[-1]


def iso226_spl(f: float, phon: float) -> float:
    """Sound pressure level (dB SPL) of a pure tone at ``f`` Hz that has a
    loudness level of ``phon`` phons (ISO 226:2003).  Above 12.5 kHz the
    12.5 kHz parameters are reused."""
    af = _interp(f, _AF)
    lu = _interp(f, _LU)
    tf = _interp(f, _TF)
    a_f = 4.47e-3 * (10 ** (0.025 * phon) - 1.15) + (0.4 * 10 ** ((tf + lu) / 10 - 9)) ** af
    return (10.0 / af) * math.log10(a_f) - lu + 94.0


def hearing_threshold_spl(f: float) -> float:
    """Normal threshold of hearing in dB SPL (ISO 226 Tf)."""
    return _interp(f, _TF)


def tone_gains_db(
    freqs: Sequence[float],
    hl: Optional[Callable[[float], float]] = None,
    hl_compensation: float = 1.0,
    equal_loudness: bool = True,
    phon: float = 40.0,
    trim_db: Optional[Sequence[float]] = None,
) -> List[float]:
    """Relative gain in dB for each tone (not normalised)."""
    hl = hl or (lambda f: 0.0)
    ref = iso226_spl(1000.0, phon)
    gains = []
    for i, f in enumerate(freqs):
        g = 0.0
        g += hl_compensation * max(0.0, hl(f))
        if equal_loudness:
            g += iso226_spl(f, phon) - ref
        if trim_db:
            g += trim_db[i]
        gains.append(g)
    return gains
