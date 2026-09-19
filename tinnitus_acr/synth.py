"""Streaming synthesis of the aCR stimulation pattern.

One *cycle* lasts 1/cycle_rate seconds and is divided into ``n`` equal
slots, one per CR tone.  Within an ON cycle every tone is played exactly
once, in random order.  ``cycles_on`` ON cycles are followed by
``cycles_off`` silent cycles, and this block repeats.

Audio is produced block by block so that multi-hour files never have to be
held in memory.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional

import numpy as np

from .erb import TonePlan, plan_tones
from .levels import tone_gains_db
from .params import Params


@dataclass
class EarSetup:
    ear: str
    plan: TonePlan
    gains_db: List[float]          # relative gain per tone (before master level)
    amplitudes: List[float]        # linear peak amplitude per tone (after master level)


def build_ear_setups(p: Params) -> Dict[str, EarSetup]:
    """Compute tone plans and amplitudes for the left and right ear."""
    setups: Dict[str, EarSetup] = {}
    ears = ["left", "right"]
    raw: Dict[str, tuple] = {}
    for ear in ears:
        hl = p.audiogram.fn(ear)
        plan = plan_tones(
            p.tinnitus_hz, hl, method=p.method, overlap=p.overlap,
            tinnitus_overlap=p.tinnitus_overlap,
            ratios=p.custom_ratios if p.method == "custom" else None,
        )
        gains = tone_gains_db(
            [t.f for t in plan.tones], hl,
            hl_compensation=p.hl_compensation,
            equal_loudness=p.equal_loudness, phon=p.phon,
            trim_db=p.tone_trim_db or None,
        )
        raw[ear] = (plan, gains)
    # Master level: the loudest tone of either ear peaks at level_dbfs.
    g_max = max(max(g) for _, g in raw.values())
    master = 10 ** (p.level_dbfs / 20.0)
    for ear, (plan, gains) in raw.items():
        amps = [master * 10 ** ((g - g_max) / 20.0) for g in gains]
        setups[ear] = EarSetup(ear, plan, gains, amps)
    return setups


def _ramp_envelope(n: int, n_ramp: int) -> np.ndarray:
    env = np.ones(n, dtype=np.float32)
    if n_ramp > 0:
        r = 0.5 * (1 - np.cos(np.linspace(0, math.pi, n_ramp, endpoint=False)))
        env[:n_ramp] = r
        env[-n_ramp:] = r[::-1]
    return env


class PatternSynth:
    """Iterate over ``blocks()`` to get float32 arrays of shape (n, channels)."""

    def __init__(self, p: Params):
        p.validate()
        self.p = p
        self.sr = p.sample_rate
        self.setups = build_ear_setups(p)
        self.n_tones = p.n_tones()
        self.rng = random.Random(p.seed)
        self.rng_right = random.Random(None if p.seed is None else p.seed + 1)
        self.n_channels = 1 if p.channels in ("mono", "left", "right") else 2
        self.cycle_samples = int(round(self.sr / p.cycle_rate_hz))
        self.slot_samples = self.cycle_samples / self.n_tones
        self.tone_ms = p.effective_tone_ms()
        self.tone_samples = int(round(self.tone_ms / 1000.0 * self.sr))
        self.ramp_samples = int(round(p.ramp_ms / 1000.0 * self.sr))
        self.envelope = _ramp_envelope(self.tone_samples, self.ramp_samples)
        self.block_cycles = p.cycles_on + p.cycles_off
        self.block_samples = self.block_cycles * self.cycle_samples
        self._last_order: Dict[str, Optional[List[int]]] = {"left": None, "right": None}
        self._tone_cache: Dict[tuple, np.ndarray] = {}

    # -- helpers -----------------------------------------------------------
    def _channel_ears(self) -> List[str]:
        if self.p.channels == "left":
            return ["left"]
        if self.p.channels == "right":
            return ["right"]
        if self.p.channels == "mono":
            return ["left"]
        return ["left", "right"]

    def _order(self, ear: str, rng: random.Random) -> List[int]:
        order = list(range(self.n_tones))
        if self.p.randomize:
            rng.shuffle(order)
            if self.p.no_repeat_order and self.n_tones > 1:
                last = self._last_order[ear]
                tries = 0
                while last is not None and order == last and tries < 20:
                    rng.shuffle(order)
                    tries += 1
        self._last_order[ear] = list(order)
        return order

    def _tone(self, ear: str, idx: int) -> np.ndarray:
        key = (ear, idx)
        if key not in self._tone_cache:
            s = self.setups[ear]
            f = s.plan.tones[idx].f
            t = np.arange(self.tone_samples, dtype=np.float64) / self.sr
            wave = np.sin(2 * math.pi * f * t).astype(np.float32)
            self._tone_cache[key] = (wave * self.envelope * s.amplitudes[idx]).astype(np.float32)
        return self._tone_cache[key]

    def schedule_block(self, block_index: int) -> List[dict]:
        """Return the tone events of one ON/OFF block (for previews/tests)."""
        events = []
        ears = self._channel_ears()
        for c in range(self.p.cycles_on):
            orders = {}
            for ear in ears:
                if ear == "right" and self.p.independent_ears:
                    orders[ear] = self._order(ear, self.rng_right)
                elif ear == "right":
                    orders[ear] = orders.get("left") or self._order(ear, self.rng)
                else:
                    orders[ear] = self._order(ear, self.rng)
            for slot in range(self.n_tones):
                for ch, ear in enumerate(ears):
                    idx = orders[ear][slot]
                    start = c * self.cycle_samples + int(round(slot * self.slot_samples))
                    if self.p.jitter_ms > 0:
                        max_j = int(self.p.jitter_ms / 1000.0 * self.sr)
                        room = int(self.slot_samples) - self.tone_samples
                        start += self.rng.randint(0, max(0, min(max_j, room)))
                    events.append({"channel": ch, "ear": ear, "tone": idx,
                                   "freq": self.setups[ear].plan.tones[idx].f,
                                   "start": start, "cycle": c})
        return events

    # -- main generator ----------------------------------------------------
    def blocks(self, total_seconds: Optional[float] = None) -> Iterator[np.ndarray]:
        """Yield float32 arrays (block_samples, channels).  ``None`` = endless."""
        total = None if total_seconds is None else int(round(total_seconds * self.sr))
        produced = 0
        fade = int(round(self.p.fade_s * self.sr))
        block_index = 0
        while total is None or produced < total:
            buf = np.zeros((self.block_samples, self.n_channels), dtype=np.float32)
            for ev in self.schedule_block(block_index):
                tone = self._tone(ev["ear"], ev["tone"])
                s = ev["start"]
                e = min(s + self.tone_samples, self.block_samples)
                buf[s:e, ev["channel"]] += tone[: e - s]
            if total is not None and produced + len(buf) > total:
                buf = buf[: total - produced]
            # global fade in / out
            if fade > 0:
                if produced < fade:
                    n = min(fade - produced, len(buf))
                    ramp = np.linspace(produced, produced + n, n, endpoint=False) / fade
                    buf[:n] *= ramp[:, None].astype(np.float32)
                if total is not None and produced + len(buf) > total - fade:
                    idx = np.arange(produced, produced + len(buf))
                    ramp = np.clip((total - idx) / fade, 0.0, 1.0).astype(np.float32)
                    buf *= ramp[:, None]
            produced += len(buf)
            block_index += 1
            yield buf

    def summary(self) -> str:
        p = self.p
        lines = []
        for ear in self._channel_ears():
            s = self.setups[ear]
            label = "Both ears" if (p.channels in ("mono", "stereo") and p.audiogram.symmetric()) else ear.capitalize()
            lines.append(f"=== {label} ===")
            lines.append(s.plan.describe())
            lines.append("")
            lines.append("Tone levels (relative to loudest tone):")
            g_max = max(max(x.gains_db) for x in self.setups.values())
            for i, (g, a) in enumerate(zip(s.gains_db, s.amplitudes), start=1):
                lines.append(f"  tone {i}: {g - g_max:+6.1f} dB  ->  {20 * math.log10(max(a, 1e-9)):6.1f} dBFS peak")
            lines.append("")
            if p.channels in ("mono", "stereo") and p.audiogram.symmetric():
                break
        slot_ms = p.slot_ms()
        lines.append("Timing:")
        lines.append(f"  cycle rate {p.cycle_rate_hz:g} Hz  ({1000 / p.cycle_rate_hz:.1f} ms per cycle, "
                     f"{self.n_tones} tones, {slot_ms:.1f} ms slot)")
        lines.append(f"  tone {self.tone_ms:.1f} ms{' (auto)' if p.tone_ms is None else ''} with {p.ramp_ms:g} ms ramps, "
                     f"{p.cycles_on} cycles ON / {p.cycles_off} cycles OFF, "
                     f"order {'randomised' if p.randomize else 'fixed'}")
        lines.append(f"  output: {p.sample_rate} Hz, {p.channels}, peak {p.level_dbfs:g} dBFS, "
                     f"{p.duration_s / 60:.1f} min")
        return "\n".join(lines)
