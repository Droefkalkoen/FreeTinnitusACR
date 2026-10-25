"""Settings of the musical soundscape mode, with built-in presets."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict, fields
from typing import Dict, List, Optional

from .instruments import INSTRUMENT_KINDS, INSTRUMENTS
from .noise import NOISE_COLORS, NOISE_BANDS
from .scales import SCALES

RHYTHMS = ("cr", "free")


@dataclass
class InstrumentParams:
    kind: str = "bowl"              # bowl | crystal | bell | chime | sample
    enabled: bool = True
    level_db: float = 0.0           # relative level of this instrument
    incidence: float = 0.3          # 0..1: probability per CR tone (cr rhythm) or share of the free rate
    octave: int = -2                # transposition of the CR tone in octaves
    decay: float = 1.0              # decay time multiplier
    brightness: float = 1.0         # partial tilt (1 = neutral)
    spread: float = 0.8             # stereo spread 0..1
    wind_follow: float = 0.0        # 0..1 how much the strike rate follows the noise swell (gusts)
    sample_path: str = ""           # for kind == "sample": a one-shot WAV
    sample_root_hz: float = 440.0   # pitch of that recording

    def validate(self) -> None:
        if self.kind not in INSTRUMENT_KINDS:
            raise ValueError(f"instrument kind must be one of {INSTRUMENT_KINDS}")
        if self.kind == "sample" and not self.sample_path:
            raise ValueError("sample instrument needs sample_path")
        if not 0.0 <= self.incidence <= 1.0:
            raise ValueError("instrument incidence must be between 0 and 1")
        if not -5 <= self.octave <= 3:
            raise ValueError("instrument octave must be between -5 and 3")
        if not 0.1 <= self.decay <= 4.0:
            raise ValueError("instrument decay must be between 0.1 and 4")
        if not 0.25 <= self.brightness <= 4.0:
            raise ValueError("instrument brightness must be between 0.25 and 4")
        if not 0.0 <= self.spread <= 1.0 or not 0.0 <= self.wind_follow <= 1.0:
            raise ValueError("spread and wind_follow must be between 0 and 1")

    @classmethod
    def for_kind(cls, kind: str, **kw) -> "InstrumentParams":
        inst = INSTRUMENTS.get(kind)
        p = cls(kind=kind)
        if inst is not None:
            p.octave = inst.default_octave
            p.incidence = inst.default_incidence
        for k, v in kw.items():
            setattr(p, k, v)
        return p


@dataclass
class NoiseParams:
    color: str = "brown"            # none | white | pink | brown
    level_db: float = -14.0         # RMS level relative to the master level
    band: str = "band"              # full | band | notch
    center_hz: Optional[float] = None   # None = tinnitus frequency
    width_oct: float = 1.5          # band / notch width in octaves
    notch_depth: float = 1.0        # 1 = full notch
    swell_db: float = 6.0           # level swell depth (+- dB)
    swell_oct: float = 0.25         # band-centre swell depth (+- octaves)
    swell_period_s: float = 14.0    # typical period of the swell
    stereo_width: float = 1.0       # 0 = mono, 1 = fully decorrelated

    def validate(self) -> None:
        if self.color not in NOISE_COLORS:
            raise ValueError(f"noise colour must be one of {NOISE_COLORS}")
        if self.band not in NOISE_BANDS:
            raise ValueError(f"noise band must be one of {NOISE_BANDS}")
        if self.center_hz is not None and self.center_hz <= 0:
            raise ValueError("noise centre must be positive")
        if not 0.05 <= self.width_oct <= 10:
            raise ValueError("noise width must be between 0.05 and 10 octaves")
        if self.swell_period_s <= 0:
            raise ValueError("swell period must be positive")
        if not 0 <= self.notch_depth <= 1 or not 0 <= self.stereo_width <= 1:
            raise ValueError("notch_depth and stereo_width must be between 0 and 1")


@dataclass
class ReverbParams:
    mix: float = 0.35               # 0 = dry, 1 = only reverb
    time_s: float = 3.5             # RT60 of the low/mid frequencies
    damping: float = 0.5            # 0..1 high-frequency damping
    predelay_ms: float = 20.0

    def validate(self) -> None:
        if not 0 <= self.mix <= 1:
            raise ValueError("reverb mix must be between 0 and 1")
        if not 0.2 <= self.time_s <= 8.0:
            raise ValueError("reverb time must be between 0.2 and 8 s")
        if not 0 <= self.damping <= 1:
            raise ValueError("reverb damping must be between 0 and 1")
        if not 0 <= self.predelay_ms <= 200:
            raise ValueError("predelay must be between 0 and 200 ms")


@dataclass
class SoundscapeParams:
    rhythm: str = "cr"              # cr = strikes follow the aCR pattern, free = random
    free_rate_per_min: float = 24.0 # strikes per minute at incidence 1 (free rhythm)
    evolution: float = 0.7          # 0..1 how strongly instruments come and go
    evolution_period_s: float = 180.0
    scale: str = "none"             # musical scale rooted on the tinnitus tone (none = exact CR pitches)
    just_intonation: bool = False   # pure ratios instead of equal temperament when a scale is set
    velocity_var_db: float = 4.0    # random level variation per strike
    tone_level_db: Optional[float] = None   # blend in the pure aCR tones (None = off)
    instruments: List[InstrumentParams] = field(default_factory=lambda: [
        InstrumentParams.for_kind("bowl"),
        InstrumentParams.for_kind("crystal"),
        InstrumentParams.for_kind("bell", incidence=0.05),
        InstrumentParams.for_kind("chime", incidence=0.35, level_db=-8.0, wind_follow=0.8),
    ])
    noise: NoiseParams = field(default_factory=NoiseParams)
    reverb: ReverbParams = field(default_factory=ReverbParams)

    def validate(self) -> None:
        if self.rhythm not in RHYTHMS:
            raise ValueError(f"rhythm must be one of {RHYTHMS}")
        if self.free_rate_per_min <= 0:
            raise ValueError("free_rate_per_min must be positive")
        if not 0 <= self.evolution <= 1:
            raise ValueError("evolution must be between 0 and 1")
        if self.evolution_period_s <= 0:
            raise ValueError("evolution_period_s must be positive")
        if self.velocity_var_db < 0:
            raise ValueError("velocity_var_db must be >= 0")
        if self.scale not in SCALES:
            raise ValueError(f"scale must be one of {list(SCALES)}")
        for inst in self.instruments:
            inst.validate()
        self.noise.validate()
        self.reverb.validate()

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "SoundscapeParams":
        d = dict(d or {})
        if "snap_to_scale" in d:                     # settings written by version 0.2.0
            d["scale"] = "pentatonic_major" if d.pop("snap_to_scale") else "none"
        known = {f.name for f in fields(cls)}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"unknown soundscape settings: {sorted(unknown)}")
        insts_raw = d.pop("instruments", None)
        noise = _from_dict(NoiseParams, d.pop("noise", None) or {})
        reverb = _from_dict(ReverbParams, d.pop("reverb", None) or {})
        p = cls(**d)
        if insts_raw is not None:
            p.instruments = [_from_dict(InstrumentParams, x) for x in insts_raw]
        p.noise = noise
        p.reverb = reverb
        return p


def _from_dict(cls, d: dict):
    known = {f.name for f in fields(cls)}
    unknown = set(d) - known
    if unknown:
        raise ValueError(f"unknown {cls.__name__} settings: {sorted(unknown)}")
    return cls(**d)


# ---------------------------------------------------------------------------
# Built-in presets
# ---------------------------------------------------------------------------
def _preset_zen() -> SoundscapeParams:
    """Singing bowls over a slow ocean swell - the default."""
    return SoundscapeParams()


def _preset_chimes() -> SoundscapeParams:
    """Pentatonic wind chimes in gusts of wind, with a bell now and then."""
    return SoundscapeParams(
        rhythm="cr",
        scale="pentatonic_minor",           # real wind chimes are tuned pentatonic
        evolution=0.5, evolution_period_s=120.0,
        instruments=[
            InstrumentParams.for_kind("chime", incidence=0.7, level_db=0.0, wind_follow=1.0, spread=1.0),
            InstrumentParams.for_kind("chime", incidence=0.25, level_db=-6.0, octave=-1, wind_follow=1.0, spread=1.0),
            InstrumentParams.for_kind("bell", incidence=0.04, level_db=-6.0),
        ],
        noise=NoiseParams(color="pink", level_db=-16.0, band="band", width_oct=2.5,
                          swell_db=9.0, swell_oct=0.5, swell_period_s=9.0),
        reverb=ReverbParams(mix=0.3, time_s=2.5, damping=0.6),
    )


def _preset_temple() -> SoundscapeParams:
    """Sparse temple bells and a bowl in a large, quiet hall."""
    return SoundscapeParams(
        rhythm="free", free_rate_per_min=18.0,
        evolution=0.8, evolution_period_s=240.0,
        instruments=[
            InstrumentParams.for_kind("bell", incidence=0.5, level_db=0.0),
            InstrumentParams.for_kind("bell", incidence=0.2, level_db=-5.0, octave=-2),
            InstrumentParams.for_kind("bowl", incidence=0.4, level_db=-3.0),
        ],
        noise=NoiseParams(color="pink", level_db=-24.0, band="notch", width_oct=1.0,
                          swell_db=3.0, swell_oct=0.0, swell_period_s=20.0),
        reverb=ReverbParams(mix=0.5, time_s=5.5, damping=0.4, predelay_ms=30.0),
    )


def _preset_ocean() -> SoundscapeParams:
    """Deep brown-noise waves with rare crystal bowls."""
    return SoundscapeParams(
        rhythm="free", free_rate_per_min=10.0,
        evolution=0.9, evolution_period_s=200.0,
        instruments=[
            InstrumentParams.for_kind("crystal", incidence=0.6, level_db=-2.0),
            InstrumentParams.for_kind("bowl", incidence=0.3, level_db=-6.0, octave=-3),
        ],
        noise=NoiseParams(color="brown", level_db=-8.0, band="band", width_oct=2.5,
                          swell_db=10.0, swell_oct=0.6, swell_period_s=11.0),
        reverb=ReverbParams(mix=0.4, time_s=4.0, damping=0.5),
    )


def _preset_still() -> SoundscapeParams:
    """No instruments - only band-shaped noise breathing around the tinnitus frequency."""
    return SoundscapeParams(
        instruments=[],
        noise=NoiseParams(color="pink", level_db=-6.0, band="band", width_oct=1.0,
                          swell_db=5.0, swell_oct=0.2, swell_period_s=16.0),
        reverb=ReverbParams(mix=0.0),
    )


def _preset_protocol() -> SoundscapeParams:
    """Closest to the clinical protocol: soft pure aCR tones under a crystal bowl."""
    return SoundscapeParams(
        rhythm="cr",
        evolution=0.3, evolution_period_s=240.0,
        velocity_var_db=2.0,
        tone_level_db=-10.0,
        instruments=[
            InstrumentParams.for_kind("crystal", incidence=0.15, level_db=0.0, octave=-1, spread=0.5),
        ],
        noise=NoiseParams(color="pink", level_db=-26.0, band="band", width_oct=2.0,
                          swell_db=2.0, swell_oct=0.0, swell_period_s=20.0),
        reverb=ReverbParams(mix=0.15, time_s=2.0, damping=0.6),
    )


def _preset_japan() -> SoundscapeParams:
    """Bells and wind chimes on the Japanese in-sen scale, in gusts of pink-noise wind."""
    return SoundscapeParams(
        rhythm="cr",
        scale="in_sen", just_intonation=True,
        evolution=0.6, evolution_period_s=150.0,
        instruments=[
            InstrumentParams.for_kind("bell", incidence=0.12, level_db=0.0),
            InstrumentParams.for_kind("chime", incidence=0.4, level_db=-6.0, wind_follow=0.9, spread=1.0),
            InstrumentParams.for_kind("crystal", incidence=0.05, level_db=-4.0),
        ],
        noise=NoiseParams(color="pink", level_db=-20.0, band="band", width_oct=2.0,
                          swell_db=7.0, swell_oct=0.4, swell_period_s=10.0),
        reverb=ReverbParams(mix=0.4, time_s=4.0, damping=0.5, predelay_ms=25.0),
    )


def _preset_raga() -> SoundscapeParams:
    """Singing bowls on raga yaman over a slow, deep brown-noise drone."""
    return SoundscapeParams(
        rhythm="cr",
        scale="raga_yaman", just_intonation=True,
        evolution=0.7, evolution_period_s=240.0,
        instruments=[
            InstrumentParams.for_kind("bowl", incidence=0.15, level_db=0.0),
            InstrumentParams.for_kind("bowl", incidence=0.06, level_db=-4.0, octave=-3),
            InstrumentParams.for_kind("crystal", incidence=0.06, level_db=-3.0),
        ],
        noise=NoiseParams(color="brown", level_db=-18.0, band="band", width_oct=2.0,
                          swell_db=3.0, swell_oct=0.1, swell_period_s=25.0),
        reverb=ReverbParams(mix=0.45, time_s=5.0, damping=0.5, predelay_ms=25.0),
    )


def _preset_night() -> SoundscapeParams:
    """Very sparse and calm for long listening or falling asleep: a deep bowl over soft brown noise."""
    return SoundscapeParams(
        rhythm="cr",
        evolution=0.5, evolution_period_s=300.0,
        velocity_var_db=2.0,
        instruments=[
            InstrumentParams.for_kind("bowl", incidence=0.06, level_db=0.0, octave=-3, brightness=0.6),
        ],
        noise=NoiseParams(color="brown", level_db=-16.0, band="band", width_oct=3.0,
                          swell_db=2.0, swell_oct=0.05, swell_period_s=30.0),
        reverb=ReverbParams(mix=0.4, time_s=5.0, damping=0.7),
    )


PRESETS: Dict[str, callable] = {
    "zen": _preset_zen,
    "protocol": _preset_protocol,
    "chimes": _preset_chimes,
    "japan": _preset_japan,
    "raga": _preset_raga,
    "temple": _preset_temple,
    "ocean": _preset_ocean,
    "night": _preset_night,
    "still": _preset_still,
}

PRESET_DESCRIPTIONS = {name: (fn.__doc__ or "").strip() for name, fn in PRESETS.items()}


def preset(name: str) -> SoundscapeParams:
    try:
        return PRESETS[name]()
    except KeyError:
        raise ValueError(f"unknown soundscape preset {name!r}, choose from {list(PRESETS)}")
