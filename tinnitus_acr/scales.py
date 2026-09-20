"""Musical scales rooted on the tinnitus frequency.

By default the soundscape plays the exact ERB-spaced CR frequencies.  With
a scale selected, every CR pitch is moved to the nearest note of that scale
(in any octave), with the *tinnitus frequency as the root*.  Two CR tones
that would land on the same note are spread to neighbouring scale degrees,
so the number of distinct pitches stays the same.

Tuning is 12-tone equal temperament, or just intonation (pure ratios
relative to the root) when ``just=True`` - the latter makes long ringing
bowls beat less against each other.
"""
from __future__ import annotations

import math
from typing import Dict, List, Sequence

# semitone sets, root = tinnitus frequency
SCALES: Dict[str, Sequence[int]] = {
    "none": (),                                   # exact CR frequencies
    "chromatic": tuple(range(12)),
    # western modes
    "major": (0, 2, 4, 5, 7, 9, 11),
    "minor": (0, 2, 3, 5, 7, 8, 10),
    "dorian": (0, 2, 3, 5, 7, 9, 10),
    "phrygian": (0, 1, 3, 5, 7, 8, 10),
    "lydian": (0, 2, 4, 6, 7, 9, 11),
    "mixolydian": (0, 2, 4, 5, 7, 9, 10),
    "harmonic_minor": (0, 2, 3, 5, 7, 8, 11),
    # pentatonic
    "pentatonic_major": (0, 2, 4, 7, 9),
    "pentatonic_minor": (0, 3, 5, 7, 10),
    # eastern
    "hirajoshi": (0, 2, 3, 7, 8),                 # Japanese, koto
    "in_sen": (0, 1, 5, 7, 10),                   # Japanese
    "yo": (0, 2, 5, 7, 9),                        # Japanese folk (no semitones)
    "ryukyu": (0, 4, 5, 7, 11),                   # Okinawan
    "chinese_gong": (0, 2, 4, 7, 9),              # Chinese pentatonic (gong mode)
    "raga_bhairav": (0, 1, 4, 5, 7, 8, 11),       # Indian, morning raga
    "raga_yaman": (0, 2, 4, 6, 7, 9, 11),         # Indian (lydian-like)
    "hijaz": (0, 1, 4, 5, 7, 8, 10),              # Arabic / Phrygian dominant
    "bayati": (0, 1, 3, 5, 7, 8, 10),             # Arabic maqam (approximated)
    # symmetric / ambient
    "whole_tone": (0, 2, 4, 6, 8, 10),
    "fifths": (0, 7),                             # open fifths only
    "octaves": (0,),                              # everything on the tinnitus tone
}

SCALE_GROUPS = {
    "western": ("major", "minor", "dorian", "phrygian", "lydian", "mixolydian", "harmonic_minor"),
    "pentatonic": ("pentatonic_major", "pentatonic_minor"),
    "eastern": ("hirajoshi", "in_sen", "yo", "ryukyu", "chinese_gong", "raga_bhairav", "raga_yaman",
                "hijaz", "bayati"),
    "other": ("chromatic", "whole_tone", "fifths", "octaves"),
}

# just intonation ratios for the 12 semitones (5-limit)
JUST_RATIOS = (1.0, 16 / 15, 9 / 8, 6 / 5, 5 / 4, 4 / 3, 45 / 32, 3 / 2, 8 / 5, 5 / 3, 9 / 5, 15 / 8)


def degree_ratio(semitone: int, just: bool = False) -> float:
    """Frequency ratio of a scale degree (may be outside 0..11) to the root."""
    octave, st = divmod(int(semitone), 12)
    base = JUST_RATIOS[st] if just else 2.0 ** (st / 12.0)
    return base * 2.0 ** octave


def snap_ratio(ratio: float, scale: str = "pentatonic_major", just: bool = False) -> float:
    """Nearest scale note (in any octave) to the frequency ratio ``ratio``."""
    degrees = SCALES[scale]
    if not degrees:
        return ratio
    cents = 1200.0 * math.log2(ratio)
    best = None
    for octave in (-1, 0, 1):
        for d in degrees:
            st = d + 12 * (int(math.floor(cents / 1200.0)) + octave)
            c = 1200.0 * math.log2(degree_ratio(st, just))
            if best is None or abs(c - cents) < abs(best[1] - cents):
                best = (st, c)
    return degree_ratio(best[0], just)


def snap_ratios(ratios: Sequence[float], scale: str = "pentatonic_major", just: bool = False) -> List[float]:
    """Snap a sorted list of ratios, keeping them distinct: a tone that would
    collide with the previous one is moved to the next higher scale note."""
    if scale not in SCALES:
        raise ValueError(f"unknown scale {scale!r}, choose from {list(SCALES)}")
    degrees = SCALES[scale]
    if not degrees:
        return list(ratios)
    out: List[float] = []
    last_st = None
    for r in ratios:
        snapped = snap_ratio(r, scale, just)
        st = round(12 * math.log2(snapped / degree_ratio(0, just)))  # semitone index
        # exact semitone index of the snapped note
        st = _semitone_index(snapped, just)
        if last_st is not None and st <= last_st:
            st = _next_degree(last_st, degrees)
        out.append(degree_ratio(st, just))
        last_st = st
    return out


def _semitone_index(ratio: float, just: bool) -> int:
    cents = 1200.0 * math.log2(ratio)
    best = min(range(int(cents // 100) - 2, int(cents // 100) + 3),
               key=lambda st: abs(1200.0 * math.log2(degree_ratio(st, just)) - cents))
    return best


def _next_degree(st: int, degrees: Sequence[int]) -> int:
    octave, rem = divmod(st, 12)
    higher = [d for d in degrees if d > rem]
    if higher:
        return octave * 12 + higher[0]
    return (octave + 1) * 12 + degrees[0]


def describe(scale: str, just: bool = False) -> str:
    if scale == "none":
        return "exact CR frequencies"
    names = ("1", "b2", "2", "b3", "3", "4", "#4", "5", "b6", "6", "b7", "7")
    return f"{scale} ({' '.join(names[d] for d in SCALES[scale])}), " \
           f"{'just intonation' if just else 'equal temperament'}, root = tinnitus tone"
