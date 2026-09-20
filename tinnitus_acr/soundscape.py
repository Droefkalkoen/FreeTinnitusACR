"""The musical soundscape: aCR played by bowls, bells and chimes over
shaped, breathing noise, in a hall.

How it works
------------
* The CR tone frequencies (``erb.plan_tones``) are the *pitches*.  Each
  instrument transposes them by a number of octaves (a bowl two octaves
  below a 6 kHz tinnitus sits at 1.5 kHz; its partials still reach up
  into the tinnitus region).
* ``rhythm = "cr"``: strikes follow the exact aCR timing (cycle rate,
  cycles ON/OFF, a random permutation of the tones per cycle).  Every CR
  tone event triggers an instrument with probability ``incidence``.
  ``rhythm = "free"``: every instrument strikes at random moments with a
  mean rate of ``free_rate_per_min * incidence``; pitches still cycle
  through random permutations of the CR tones.
* Every instrument has a slow *presence* curve (``evolution``,
  ``evolution_period_s``) that scales both its incidence and its level, so
  instruments drift in and out over minutes.
* Wind chimes can follow the swell of the noise (``wind_follow``) and then
  ring in gusts.
* Instruments go through a convolution reverb; the noise layer (pink /
  brown / white, band-passed or notched around the tinnitus frequency)
  is added dry, with its level and band centre slowly swelling like waves
  or wind.
* Everything is read from the ``Params`` object at every block, so the
  GUI can change any setting while the sound plays.
"""
from __future__ import annotations

import copy
import math
import random
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Tuple

import numpy as np

from .erb import plan_tones
from .instruments import get_instrument
from .scales import snap_ratios, describe as describe_scale
from .noise import SpectralNoise, SlowModulator
from .params import Params
from .reverb import synth_impulse_response, PartitionedConvolver
from .synth import PatternSynth

BLOCK = 4096
MAX_VOICES = 160
N_VARIANTS = 2
MIN_FUNDAMENTAL_HZ = 80.0   # instrument fundamentals are transposed up until they reach this


@dataclass
class Voice:
    wave: np.ndarray
    start: int
    gain_l: float
    gain_r: float
    wet: bool = True      # through the reverb (instruments) or direct (pure tones)

    @property
    def end(self) -> int:
        return self.start + len(self.wave)


@dataclass
class Strike:
    """A strike that happened (for the GUI activity display and tests)."""
    time_s: float
    instrument: int
    kind: str
    freq_hz: float
    gain: float


def soft_clip(x: np.ndarray, ceiling: float = 0.98, knee: float = 0.6) -> np.ndarray:
    a = np.abs(x)
    over = a > knee
    if not over.any():
        return x
    y = x.copy()
    y[over] = np.sign(x[over]) * (knee + (ceiling - knee) * np.tanh((a[over] - knee) / (ceiling - knee)))
    return y


def _smoothstep(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3.0 - 2.0 * u)


class SoundscapeSynth:
    """Iterate over ``blocks()`` to get float32 arrays (n, 2)."""

    def __init__(self, p: Params):
        p.validate()
        self.p = p
        self.sr = p.sample_rate
        self.n_channels = 2
        self.block = BLOCK
        self.seed = p.seed if p.seed is not None else random.randrange(1 << 30)
        self.rng = np.random.default_rng(self.seed)
        self.pos = 0
        self.voices: List[Voice] = []
        self.recent: List[Strike] = []
        self._note_cache: Dict[tuple, np.ndarray] = {}
        self._plan_key: Optional[tuple] = None
        self.pitches: List[float] = []
        self.pattern: Optional[PatternSynth] = None
        self._cr_origin = 0
        self._cr_index = 0
        self._cr_pending: List[dict] = []
        self._reverb_key: Optional[tuple] = None
        self.conv: Optional[PartitionedConvolver] = None
        self.noise = SpectralNoise(self.sr, BLOCK, self.seed + 7)
        self._swell_key: Optional[float] = None
        self._presence_key: Optional[float] = None
        self._presence: Dict[int, SlowModulator] = {}
        self._last_strike: Dict[int, int] = {}
        self._perm: Dict[int, List[int]] = {}
        self._refresh()

    # ------------------------------------------------------------------
    # lazily rebuilt parts (so every setting can change while playing)
    # ------------------------------------------------------------------
    def _refresh(self) -> None:
        p = self.p
        s = p.soundscape
        key = (p.tinnitus_hz, p.method, p.overlap, p.tinnitus_overlap, tuple(p.custom_ratios),
               tuple(sorted(p.audiogram.left.items())), tuple(sorted(p.audiogram.right.items())),
               p.cycle_rate_hz, p.tone_ms, p.ramp_ms, p.cycles_on, p.cycles_off,
               p.randomize, p.no_repeat_order, p.jitter_ms, p.hl_compensation,
               p.equal_loudness, p.phon, tuple(p.tone_trim_db))
        if key != self._plan_key:
            self._plan_key = key
            hl_l, hl_r = p.audiogram.fn("left"), p.audiogram.fn("right")
            hl = (lambda f: 0.5 * (hl_l(f) + hl_r(f)))
            plan = plan_tones(p.tinnitus_hz, hl, method=p.method, overlap=p.overlap,
                              tinnitus_overlap=p.tinnitus_overlap,
                              ratios=p.custom_ratios if p.method == "custom" else None)
            self.plan = plan
            self.pitches = list(plan.frequencies)
            self._scale_key = None
            pc = copy.deepcopy(p)
            pc.mode = "classic"
            pc.channels = "stereo"
            pc.fade_s = 0.0
            pc.level_dbfs = 0.0
            pc.seed = self.seed + 1
            self.pattern = PatternSynth(pc)
            self._cr_origin = self.pos
            self._cr_index = 0
            self._cr_pending = []
            self._perm = {}
        rk = (s.reverb.time_s, s.reverb.damping, s.reverb.predelay_ms, self.sr)
        if rk != self._reverb_key:
            self._reverb_key = rk
            ir = synth_impulse_response(self.sr, s.reverb.time_s, s.reverb.damping,
                                        s.reverb.predelay_ms, seed=self.seed + 2)
            self.conv = PartitionedConvolver(ir, BLOCK)
        if s.noise.swell_period_s != self._swell_key:
            self._swell_key = s.noise.swell_period_s
            self.swell_level = SlowModulator(s.noise.swell_period_s, self.seed + 3)
            self.swell_center = SlowModulator(s.noise.swell_period_s * 1.7, self.seed + 4)
        sk = (s.scale, s.just_intonation)
        if sk != getattr(self, "_scale_key", None):
            self._scale_key = sk
            ratios = [f / p.tinnitus_hz for f in self.pitches]
            self.scale_ratios = snap_ratios(ratios, s.scale, s.just_intonation)
        if s.evolution_period_s != self._presence_key:
            self._presence_key = s.evolution_period_s
            self._presence = {}

    def _presence_mod(self, i: int) -> SlowModulator:
        if i not in self._presence:
            jitter = 0.7 + 0.7 * ((self.seed * 31 + i * 17) % 100) / 100.0
            self._presence[i] = SlowModulator(self.p.soundscape.evolution_period_s * jitter,
                                              self.seed + 10 + i)
        return self._presence[i]

    # ------------------------------------------------------------------
    def now(self) -> float:
        return self.pos / self.sr

    def gust(self, t: float) -> float:
        """0..2 - how strong the wind is blowing right now."""
        u = self.swell_level.unipolar(t)
        return 2.0 * u * u

    def presence(self, i: int, t: float) -> float:
        """0..1 - how present instrument ``i`` is right now."""
        s = self.p.soundscape
        if s.evolution <= 0:
            return 1.0
        pres = _smoothstep(self._presence_mod(i).unipolar(t))
        return 1.0 - s.evolution * (1.0 - pres)

    def scaled_pitch(self, pitch_hz: float) -> float:
        """CR pitch after snapping to the selected scale (no transposition)."""
        try:
            idx = self.pitches.index(pitch_hz)
            return self.p.tinnitus_hz * self.scale_ratios[idx]
        except (ValueError, IndexError):
            return pitch_hz

    def effective_octave(self, i: int) -> int:
        """The instrument's octave setting, raised (for all its pitches
        together, so intervals are kept) until the lowest fundamental is at
        least MIN_FUNDAMENTAL_HZ - matters for low tinnitus frequencies."""
        ip = self.p.soundscape.instruments[i]
        octave = ip.octave
        lowest = min((self.scaled_pitch(f) for f in self.pitches), default=self.p.tinnitus_hz)
        while lowest * 2.0 ** octave < MIN_FUNDAMENTAL_HZ:
            octave += 1
        return octave

    def instrument_pitch(self, i: int, pitch_hz: float) -> float:
        """Fundamental of instrument ``i`` for CR pitch ``pitch_hz``: scale
        snapping, then octave transposition."""
        return self.scaled_pitch(pitch_hz) * (2.0 ** self.effective_octave(i))

    def _note(self, i: int, f0: float, variant: int) -> np.ndarray:
        ip = self.p.soundscape.instruments[i]
        key = (ip.kind, ip.sample_path, ip.sample_root_hz, round(f0, 2), round(ip.decay, 3),
               round(ip.brightness, 3), variant, self.sr)
        w = self._note_cache.get(key)
        if w is None:
            inst = get_instrument(ip.kind, ip.sample_path, ip.sample_root_hz)
            rng = np.random.default_rng([self.seed, variant, int(round(f0 * 100))])
            w = inst.render(f0, self.sr, decay=ip.decay, brightness=ip.brightness, rng=rng)
            if len(self._note_cache) > 200:
                self._note_cache.pop(next(iter(self._note_cache)))
            self._note_cache[key] = w
        return w

    def prewarm(self, progress=None) -> None:
        """Render every (instrument, pitch, variant) note now, so that live
        playback never has to wait for a long bowl note to be computed."""
        self._refresh()
        s = self.p.soundscape
        jobs = [(i, f, v) for i, ip in enumerate(s.instruments) if ip.enabled
                for f in self.pitches for v in range(N_VARIANTS)]
        for k, (i, f, v) in enumerate(jobs):
            f0 = self.instrument_pitch(i, f)
            if 20.0 <= f0 < 0.45 * self.sr:
                self._note(i, f0, v)
            if progress:
                progress(k + 1, len(jobs))

    def strike(self, i: int, pitch_hz: float, start: int) -> None:
        s = self.p.soundscape
        ip = s.instruments[i]
        t = start / self.sr
        f0 = self.instrument_pitch(i, pitch_hz)
        if f0 >= 0.45 * self.sr or f0 < 20.0:
            return
        variant = int(self.rng.integers(0, N_VARIANTS))
        wave = self._note(i, f0, variant)
        vel = 10 ** (self.rng.uniform(-s.velocity_var_db, s.velocity_var_db) / 20.0)
        gain = 0.7 * 10 ** (ip.level_db / 20.0) * self.presence(i, t) * vel
        pan = float(self.rng.uniform(-ip.spread, ip.spread))
        theta = (pan + 1.0) * math.pi / 4.0
        self.voices.append(Voice(wave, start, gain * math.cos(theta), gain * math.sin(theta)))
        self._last_strike[i] = start
        self.recent.append(Strike(t, i, ip.kind, f0, gain))
        del self.recent[:-64]
        if len(self.voices) > MAX_VOICES:
            self.voices.sort(key=lambda v: v.end)
            del self.voices[: len(self.voices) - MAX_VOICES]

    def _tone_voice(self, ear: str, tone: int, start: int, channel: int) -> None:
        s = self.p.soundscape
        if s.tone_level_db is None or self.pattern is None:
            return
        g = 10 ** (s.tone_level_db / 20.0)
        w = self.pattern._tone(ear, tone)
        self.voices.append(Voice(w, start, g if channel == 0 else 0.0,
                                 g if channel == 1 else 0.0, wet=False))

    # ------------------------------------------------------------------
    # scheduling
    # ------------------------------------------------------------------
    def _effective_incidence(self, i: int, t: float) -> float:
        ip = self.p.soundscape.instruments[i]
        if not ip.enabled:
            return 0.0
        wf = 1.0 - ip.wind_follow + ip.wind_follow * self.gust(t)
        return min(1.0, ip.incidence * self.presence(i, t) * wf)

    def _schedule_cr(self, block_end: int) -> None:
        assert self.pattern is not None
        pat = self.pattern
        # generate CR blocks that start before the end of this audio block
        while self._cr_origin + self._cr_index * pat.block_samples < block_end:
            base = self._cr_origin + self._cr_index * pat.block_samples
            for ev in pat.schedule_block(self._cr_index):
                ev = dict(ev)
                ev["start"] += base
                self._cr_pending.append(ev)
            self._cr_index += 1
        keep = []
        n_inst = len(self.p.soundscape.instruments)
        for ev in self._cr_pending:
            if ev["start"] >= block_end:
                keep.append(ev)
                continue
            if ev["start"] < self.pos:
                continue
            t = ev["start"] / self.sr
            if ev["channel"] == 0:
                pitch = self.pitches[ev["tone"]] if ev["tone"] < len(self.pitches) else ev["freq"]
                for i in range(n_inst):
                    if self.rng.random() < self._effective_incidence(i, t):
                        self.strike(i, pitch, ev["start"])
            self._tone_voice(ev["ear"], ev["tone"], ev["start"], ev["channel"])
        self._cr_pending = keep

    def _next_pitch(self, i: int) -> float:
        q = self._perm.get(i)
        if not q:
            q = list(range(len(self.pitches)))
            self.rng.shuffle(q)
            last = self._perm.get(("last", i))
            if len(q) > 1 and q[0] == last:
                q.append(q.pop(0))
            self._perm[i] = q
        idx = q.pop(0)
        self._perm[("last", i)] = idx
        return self.pitches[idx]

    def _schedule_free(self, block_end: int) -> None:
        s = self.p.soundscape
        t = self.pos / self.sr
        min_gap = int(0.12 * self.sr)
        for i in range(len(s.instruments)):
            rate = s.free_rate_per_min / 60.0 * self._effective_incidence(i, t)
            if rate <= 0:
                continue
            prob = 1.0 - math.exp(-rate * self.block / self.sr)
            if self.rng.random() < prob:
                start = self.pos + int(self.rng.integers(0, self.block))
                if start - self._last_strike.get(i, -min_gap) < min_gap:
                    continue
                pitch = self._next_pitch(i)
                self.strike(i, pitch, start)
                if s.tone_level_db is not None:
                    idx = self.pitches.index(pitch)
                    self._tone_voice("left", idx, start, 0)
                    self._tone_voice("right", idx, start, 1)

    # ------------------------------------------------------------------
    def _render_block(self) -> np.ndarray:
        self._refresh()
        p = self.p
        s = p.soundscape
        block_end = self.pos + self.block
        if s.rhythm == "cr":
            self._schedule_cr(block_end)
        else:
            self._schedule_free(block_end)

        inst = np.zeros((self.block, 2), dtype=np.float32)
        direct = np.zeros((self.block, 2), dtype=np.float32)
        alive = []
        for v in self.voices:
            if v.end <= self.pos:
                continue
            alive.append(v)
            a = max(v.start, self.pos)
            b = min(v.end, block_end)
            if b <= a:
                continue
            seg = v.wave[a - v.start: b - v.start]
            bus = inst if v.wet else direct
            if v.gain_l:
                bus[a - self.pos: b - self.pos, 0] += seg * v.gain_l
            if v.gain_r:
                bus[a - self.pos: b - self.pos, 1] += seg * v.gain_r
        self.voices = alive

        mix = s.reverb.mix
        if mix > 0 and self.conv is not None:
            wet = self.conv.process(inst)
            out = inst * math.sqrt(1.0 - mix) + wet * (1.4 * math.sqrt(mix))
        else:
            out = inst
        out = out + direct

        n = s.noise
        if n.color != "none":
            t = (self.pos + self.block / 2) / self.sr
            rms = 10 ** ((n.level_db + n.swell_db * self.swell_level.value(t)) / 20.0)
            center = (n.center_hz or p.tinnitus_hz) * 2.0 ** (n.swell_oct * self.swell_center.value(t))
            out = out + self.noise.next_block(n.color, rms, n.band, center, n.width_oct,
                                              n.notch_depth, n.stereo_width)

        master = 10 ** (p.level_dbfs / 20.0)
        out = soft_clip(out * master)
        self.pos = block_end
        return out.astype(np.float32)

    def blocks(self, total_seconds: Optional[float] = None) -> Iterator[np.ndarray]:
        """Yield float32 arrays (block, 2).  ``None`` = endless."""
        total = None if total_seconds is None else int(round(total_seconds * self.sr))
        produced = 0
        fade = int(round(self.p.fade_s * self.sr))
        while total is None or produced < total:
            buf = self._render_block()
            if total is not None and produced + len(buf) > total:
                buf = buf[: total - produced]
            if fade > 0:
                if produced < fade:
                    k = min(fade - produced, len(buf))
                    ramp = np.linspace(produced, produced + k, k, endpoint=False) / fade
                    buf[:k] *= ramp[:, None].astype(np.float32)
                if total is not None and produced + len(buf) > total - fade:
                    idx = np.arange(produced, produced + len(buf))
                    ramp = np.clip((total - idx) / fade, 0.0, 1.0).astype(np.float32)
                    buf *= ramp[:, None]
            produced += len(buf)
            yield buf

    # ------------------------------------------------------------------
    def summary(self) -> str:
        p = self.p
        s = p.soundscape
        lines = ["=== Soundscape ==="]
        lines.append(f"CR pitches: {', '.join(f'{f:.0f}' for f in self.pitches)} Hz  "
                     f"({p.method}, tinnitus {p.tinnitus_hz:g} Hz)")
        if s.rhythm == "cr":
            lines.append(f"Rhythm: aCR pattern, {p.cycle_rate_hz:g} Hz cycles, "
                         f"{p.cycles_on} ON / {p.cycles_off} OFF")
        else:
            lines.append(f"Rhythm: free, {s.free_rate_per_min:g} strikes/min at incidence 1")
        lines.append(f"Evolution: {s.evolution:.2f} over ~{s.evolution_period_s:.0f} s")
        lines.append(f"Scale: {describe_scale(s.scale, s.just_intonation)}")
        if s.scale != "none":
            lines.append("  pitches -> " + ", ".join(
                f"{self.scaled_pitch(f):.0f}" for f in self.pitches) + " Hz")
        if s.tone_level_db is not None:
            lines.append(f"Pure aCR tones blended in at {s.tone_level_db:+.1f} dB")
        lines.append("")
        lines.append(f"{'#':>2} {'instrument':<10} {'on':>3} {'level':>7} {'incid.':>6} {'oct':>4} "
                     f"{'decay':>5} {'bright':>6} {'pitches Hz'}")
        for i, ip in enumerate(s.instruments, start=1):
            pit = ", ".join(f"{self.instrument_pitch(i - 1, f):.0f}" for f in self.pitches)
            lines.append(f"{i:>2} {ip.kind:<10} {'yes' if ip.enabled else 'no':>3} "
                         f"{ip.level_db:>+7.1f} {ip.incidence:>6.2f} {self.effective_octave(i - 1):>4d} "
                         f"{ip.decay:>5.2f} {ip.brightness:>6.2f} {pit}")
        if not s.instruments:
            lines.append("   (no instruments)")
        lines.append("")
        n = s.noise
        if n.color == "none":
            lines.append("Noise: off")
        else:
            c = n.center_hz or p.tinnitus_hz
            shape = {"full": "full spectrum", "band": f"band {n.width_oct:g} oct around {c:g} Hz",
                     "notch": f"notch {n.width_oct:g} oct around {c:g} Hz"}[n.band]
            lines.append(f"Noise: {n.color}, {n.level_db:+.1f} dB RMS, {shape}, swell +-{n.swell_db:g} dB / "
                         f"+-{n.swell_oct:g} oct every ~{n.swell_period_s:g} s")
        r = s.reverb
        lines.append(f"Reverb: mix {r.mix:.2f}, {r.time_s:g} s, damping {r.damping:.2f}, "
                     f"pre-delay {r.predelay_ms:g} ms")
        lines.append(f"Output: {p.sample_rate} Hz stereo, master {p.level_dbfs:g} dBFS, "
                     f"{p.duration_s / 60:.1f} min")
        return "\n".join(lines)


def make_synth(p: Params):
    """Return the synthesizer for ``p.mode``."""
    if p.mode == "soundscape":
        return SoundscapeSynth(p)
    return PatternSynth(p)
