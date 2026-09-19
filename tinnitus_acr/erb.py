"""ERB-based CR tone placement (Tass, Silchenko & Popelka, Sci Rep 2019).

All frequencies are in Hz, hearing loss ``h`` in dB HL.

Equations from the paper
------------------------
(1-4)  Original aCR tones:   f1 = 0.766 fT, f2 = 0.9 fT, f3 = 1.1 fT, f4 = 1.4 fT
(5)    ERB_N(f)  = 24.7 (0.00437 f + 1)                 (Glasberg & Moore 1990)
(6)    ERB(f,h)  = ERB_N(f) (1 + h / 50 dB HL)          (widening with hearing loss)
(7-10) Band edges: a = f - ERB/2,  b = f + ERB/2
(15-17) Relative overlap of neighbouring bands j < k:
          rdERB(j,k) = (b_j - a_k) / min(b_j - a_j, b_k - a_k)
        rdERB = 0  -> edges coincide,  > 0 -> overlap,  < 0 -> gap.

Alignments
----------
* ``enclosing`` (4 tones): no tone sits on fT.  The upper edge of tone 2
  and the lower edge of tone 3 are aligned to the edges of the tinnitus
  band (overlap ``tinnitus_overlap``); tones 1 and 4 are placed outward
  from tones 2 and 3 (overlap ``overlap``).
* ``centered`` (5 tones): tone 3 == fT, tones 2/4 and 1/5 are placed
  outward with overlap ``overlap``.
* ``original`` (4 tones): the fixed ratios of the 2012 protocol.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

ORIGINAL_RATIOS = (0.766, 0.9, 1.1, 1.4)

HearingLossFn = Callable[[float], float]


def erb_n(f: float) -> float:
    """Equivalent rectangular bandwidth of the normal auditory filter (Eq. 5)."""
    return 24.7 * (0.00437 * f + 1.0)


def erb_width(f: float, h: float = 0.0) -> float:
    """ERB widened by sensorineural hearing loss ``h`` in dB HL (Eq. 6).

    The paper's model is stated for 0-50 dB HL.  Negative values are
    clamped to 0; values above 50 dB are extrapolated linearly.
    """
    h = max(0.0, float(h))
    return erb_n(f) * (1.0 + h / 50.0)


def erb_number(f: float) -> float:
    """ERB-number scale (Cams): E = 21.4 log10(0.00437 f + 1)."""
    return 21.4 * math.log10(0.00437 * f + 1.0)


def erb_number_to_hz(e: float) -> float:
    return (10 ** (e / 21.4) - 1.0) / 0.00437


@dataclass
class Band:
    f: float          # centre frequency (Hz)
    h: float          # hearing loss at f (dB HL)
    width: float      # ERB(f, h) in Hz

    @property
    def a(self) -> float:  # lower edge
        return self.f - 0.5 * self.width

    @property
    def b(self) -> float:  # upper edge
        return self.f + 0.5 * self.width


def make_band(f: float, hl: HearingLossFn) -> Band:
    h = hl(f)
    return Band(f=f, h=h, width=erb_width(f, h))


def rd_erb(lower: Band, upper: Band) -> float:
    """Relative overlap of two neighbouring bands (Eq. 15-17)."""
    return (lower.b - upper.a) / min(lower.width, upper.width)


def _place_above(ref: Band, r: float, hl: HearingLossFn, tol: float = 1e-6) -> Band:
    """Find the band whose LOWER edge is aligned with ``ref``'s UPPER edge
    with relative overlap ``r``:  a = ref.b - r * min(w, ref.width)."""
    f = ref.b + 0.5 * ref.width  # initial guess: same width as ref
    for _ in range(200):
        band = make_band(f, hl)
        f_new = ref.b - r * min(band.width, ref.width) + 0.5 * band.width
        if abs(f_new - f) < tol:
            return make_band(f_new, hl)
        f = f_new
    return make_band(f, hl)


def _place_below(ref: Band, r: float, hl: HearingLossFn, tol: float = 1e-6) -> Band:
    """Find the band whose UPPER edge is aligned with ``ref``'s LOWER edge
    with relative overlap ``r``:  b = ref.a + r * min(w, ref.width)."""
    f = ref.a - 0.5 * ref.width
    for _ in range(200):
        band = make_band(f, hl)
        f_new = ref.a + r * min(band.width, ref.width) - 0.5 * band.width
        if abs(f_new - f) < tol:
            return make_band(f_new, hl)
        f = f_new
    return make_band(f, hl)


@dataclass
class TonePlan:
    tinnitus: Band
    tones: List[Band]
    method: str
    overlap: float
    tinnitus_overlap: Optional[float] = None

    @property
    def frequencies(self) -> List[float]:
        return [t.f for t in self.tones]

    @property
    def ratios(self) -> List[float]:
        return [t.f / self.tinnitus.f for t in self.tones]

    def neighbour_overlaps(self) -> List[float]:
        return [rd_erb(self.tones[i], self.tones[i + 1]) for i in range(len(self.tones) - 1)]

    def tinnitus_overlaps(self) -> Dict[int, float]:
        """Relative overlap of every tone band with the tinnitus band
        (Eq. 11-14 style, normalised by the tinnitus ERB)."""
        out = {}
        t = self.tinnitus
        for i, band in enumerate(self.tones, start=1):
            ov = min(band.b, t.b) - max(band.a, t.a)
            out[i] = ov / t.width
        return out

    def describe(self) -> str:
        lines = []
        t = self.tinnitus
        lines.append(f"Tinnitus tone: {t.f:.1f} Hz  (hearing loss {t.h:.0f} dB HL, "
                     f"ERB {t.width:.1f} Hz, band {t.a:.1f}-{t.b:.1f} Hz)")
        lines.append(f"Method: {self.method}   neighbour overlap rdERB = {self.overlap:+.2f}"
                     + (f"   tinnitus overlap = {self.tinnitus_overlap:+.2f}"
                        if self.tinnitus_overlap is not None else ""))
        lines.append("")
        lines.append(f"{'tone':>4} {'freq Hz':>9} {'ratio':>7} {'HL dB':>6} {'ERB Hz':>8} "
                     f"{'band Hz':>19} {'ovl->next':>9}")
        rows = [(str(i + 1), b) for i, b in enumerate(self.tones)]
        if self.method == "enclosing":
            rows.insert(2, ("T", t))          # tinnitus band sits between tones 2 and 3
        for i, (label, band) in enumerate(rows):
            nxt = f"{rd_erb(band, rows[i + 1][1]):+.2f}" if i + 1 < len(rows) else "-"
            lines.append(f"{label:>4} {band.f:>9.1f} {band.f / t.f:>7.3f} {band.h:>6.0f} "
                         f"{band.width:>8.1f} {band.a:>9.1f}-{band.b:<9.1f} {nxt:>9}")
        if self.method == "enclosing":
            lines.append("  (T = tinnitus tone, not played)")
        return "\n".join(lines)


def plan_tones(
    f_t: float,
    hl: Optional[HearingLossFn] = None,
    method: str = "enclosing",
    overlap: float = 0.0,
    tinnitus_overlap: float = 0.0,
    ratios: Optional[Sequence[float]] = None,
) -> TonePlan:
    """Compute CR tone frequencies around tinnitus frequency ``f_t``.

    Parameters
    ----------
    f_t : tinnitus pitch-match frequency (Hz)
    hl : function f -> hearing loss in dB HL (None = normal hearing)
    method : 'enclosing' (4 tones), 'centered' (5 tones) or 'original'
    overlap : rdERB between neighbouring CR tones (0 = coinciding edges,
              +0.25 = 25 % overlap, -0.25 = 25 % gap)
    tinnitus_overlap : rdERB between tones 2/3 and the tinnitus band
              (enclosing method only)
    ratios : custom f/f_t ratios (method 'custom')
    """
    if f_t <= 0:
        raise ValueError("tinnitus frequency must be > 0")
    hl = hl or (lambda f: 0.0)
    t = make_band(f_t, hl)

    if method == "original" or (method == "custom" and ratios is None):
        ratios = ORIGINAL_RATIOS
    if method in ("original", "custom"):
        tones = [make_band(f_t * r, hl) for r in ratios]
        return TonePlan(t, tones, method, overlap=float("nan"))

    if method == "enclosing":
        t2 = _place_below(t, tinnitus_overlap, hl)
        t3 = _place_above(t, tinnitus_overlap, hl)
        t1 = _place_below(t2, overlap, hl)
        t4 = _place_above(t3, overlap, hl)
        return TonePlan(t, [t1, t2, t3, t4], method, overlap, tinnitus_overlap)

    if method == "centered":
        t3 = t
        t2 = _place_below(t3, overlap, hl)
        t1 = _place_below(t2, overlap, hl)
        t4 = _place_above(t3, overlap, hl)
        t5 = _place_above(t4, overlap, hl)
        return TonePlan(t, [t1, t2, t3, t4, t5], method, overlap)

    raise ValueError(f"unknown method {method!r}")


# ---------------------------------------------------------------------------
# Audiogram helper
# ---------------------------------------------------------------------------
def interpolate_audiogram(points: Dict[float, float]) -> HearingLossFn:
    """Return h(f): linear interpolation of dB HL on a log-frequency axis,
    clamped to the nearest measured value outside the measured range."""
    if not points:
        return lambda f: 0.0
    freqs = sorted(points)
    xs = [math.log(f) for f in freqs]
    ys = [float(points[f]) for f in freqs]

    def h(f: float) -> float:
        if f <= freqs[0]:
            return ys[0]
        if f >= freqs[-1]:
            return ys[-1]
        x = math.log(f)
        for i in range(len(xs) - 1):
            if xs[i] <= x <= xs[i + 1]:
                w = (x - xs[i]) / (xs[i + 1] - xs[i])
                return ys[i] + w * (ys[i + 1] - ys[i])
        return ys[-1]

    return h
