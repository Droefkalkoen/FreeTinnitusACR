"""All user-tunable settings in one place, with JSON load/save and validation."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict, fields
from pathlib import Path
from typing import Dict, List, Optional

from .erb import interpolate_audiogram, HearingLossFn
from .soundscape_params import SoundscapeParams, preset as soundscape_preset

MODES = ("classic", "soundscape")
METHODS = ("enclosing", "centered", "original", "custom")
CHANNEL_MODES = ("stereo", "mono", "left", "right")
WAVEFORMS = ("sine",)


def parse_audiogram(text: str) -> Dict[float, float]:
    """Parse ``"1000:5, 2000:15, 4000:35"`` (Hz:dBHL) into a dict.
    Also accepts a path to a JSON file ``{"1000": 5, "2000": 15}``."""
    text = (text or "").strip()
    if not text:
        return {}
    p = Path(text)
    if p.suffix.lower() == ".json" and p.exists():
        data = json.loads(p.read_text())
        return {float(k): float(v) for k, v in data.items()}
    out: Dict[float, float] = {}
    for item in text.replace(";", ",").split(","):
        item = item.strip()
        if not item:
            continue
        if ":" in item:
            f, h = item.split(":", 1)
        elif "=" in item:
            f, h = item.split("=", 1)
        else:
            raise ValueError(f"bad audiogram entry {item!r}, expected Hz:dBHL")
        out[float(f)] = float(h)
    return out


def format_audiogram(points: Dict[float, float]) -> str:
    return ", ".join(f"{f:g}:{h:g}" for f, h in sorted(points.items())) or "(normal hearing)"


@dataclass
class Audiogram:
    left: Dict[float, float] = field(default_factory=dict)
    right: Dict[float, float] = field(default_factory=dict)

    def fn(self, ear: str) -> HearingLossFn:
        return interpolate_audiogram(self.left if ear == "left" else self.right)

    def symmetric(self) -> bool:
        return self.left == self.right


@dataclass
class Params:
    # ---- easy settings -------------------------------------------------
    tinnitus_hz: float = 6000.0          # pitch-matched tinnitus frequency
    duration_s: float = 3600.0           # length of generated file
    level_dbfs: float = -20.0            # peak digital level of the loudest tone

    # ---- frequency spacing (Tass et al. 2019) -------------------------
    method: str = "enclosing"            # enclosing | centered | original | custom
    overlap: float = 0.0                 # rdERB between neighbouring CR tones
    tinnitus_overlap: float = 0.0        # rdERB between tones 2/3 and tinnitus band
    custom_ratios: List[float] = field(default_factory=list)
    audiogram: Audiogram = field(default_factory=Audiogram)

    # ---- timing (classic aCR protocol) --------------------------------
    cycle_rate_hz: float = 1.5           # CR cycles per second
    tone_ms: Optional[float] = None      # tone duration in ms; None = auto (90 % of slot, 150 ms classic)
    ramp_ms: float = 10.0                # raised-cosine on/off ramp
    cycles_on: int = 3                   # stimulation cycles
    cycles_off: int = 2                  # silent cycles
    randomize: bool = True               # new random tone order every cycle
    no_repeat_order: bool = True         # avoid the same order twice in a row
    jitter_ms: float = 0.0               # random onset jitter per tone
    seed: Optional[int] = None

    # ---- levels --------------------------------------------------------
    hl_compensation: float = 1.0         # 1 = keep every tone at the same dB above its own threshold
    equal_loudness: bool = True          # ISO 226 correction so tones sound equally loud
    phon: float = 40.0                   # loudness contour used for the correction
    tone_trim_db: List[float] = field(default_factory=list)  # manual per-tone trim

    # ---- output --------------------------------------------------------
    sample_rate: int = 44100
    channels: str = "stereo"             # stereo | mono | left | right
    independent_ears: bool = False       # different random order per ear
    mp3_bitrate: int = 192
    fade_s: float = 1.0                  # fade in/out at file start/end

    # ---- musical soundscape mode ----------------------------------------
    mode: str = "classic"                # classic (pure aCR tones) | soundscape (instruments + noise)
    soundscape: SoundscapeParams = field(default_factory=SoundscapeParams)

    # -------------------------------------------------------------------
    def validate(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if self.mode == "soundscape":
            self.soundscape.validate()
        if self.tinnitus_hz <= 0:
            raise ValueError("tinnitus frequency must be positive")
        if self.tinnitus_hz * 1.6 > self.sample_rate / 2:
            raise ValueError(
                f"tinnitus frequency {self.tinnitus_hz:g} Hz is too high for a sample rate of "
                f"{self.sample_rate} Hz (tone 4 would exceed Nyquist); raise sample_rate")
        if self.method not in METHODS:
            raise ValueError(f"method must be one of {METHODS}")
        if self.method == "custom" and not self.custom_ratios:
            raise ValueError("custom method needs custom_ratios")
        if self.channels not in CHANNEL_MODES:
            raise ValueError(f"channels must be one of {CHANNEL_MODES}")
        if self.duration_s <= 0:
            raise ValueError("duration must be positive")
        if self.cycle_rate_hz <= 0:
            raise ValueError("cycle rate must be positive")
        if self.cycles_on < 1 or self.cycles_off < 0:
            raise ValueError("cycles_on >= 1 and cycles_off >= 0 required")
        n_tones = self.n_tones()
        slot_ms = self.slot_ms()
        if self.tone_ms is not None and (self.tone_ms <= 0 or self.tone_ms > slot_ms + 1e-9):
            raise ValueError(
                f"tone_ms must be between 0 and the tone slot length "
                f"({slot_ms:.1f} ms for {n_tones} tones at {self.cycle_rate_hz:g} Hz); "
                f"leave it empty for automatic ({0.9 * slot_ms:.1f} ms)")
        if self.ramp_ms < 0 or 2 * self.ramp_ms > self.effective_tone_ms():
            raise ValueError("ramp_ms must be >= 0 and at most half the tone length")
        if self.level_dbfs > 0:
            raise ValueError("level_dbfs must be <= 0 dBFS")
        if not 0 <= self.hl_compensation <= 1:
            raise ValueError("hl_compensation must be between 0 and 1")
        if self.tone_trim_db and len(self.tone_trim_db) != n_tones:
            raise ValueError(f"tone_trim_db needs {n_tones} values")
        if self.sample_rate < 8000:
            raise ValueError("sample_rate too low")

    def n_tones(self) -> int:
        if self.method == "centered":
            return 5
        if self.method == "custom":
            return len(self.custom_ratios)
        return 4

    def cycle_s(self) -> float:
        return 1.0 / self.cycle_rate_hz

    def slot_ms(self) -> float:
        return 1000.0 / self.cycle_rate_hz / self.n_tones()

    def effective_tone_ms(self) -> float:
        """Tone length actually used: explicit value, or 90 % of the slot
        (= 150 ms for four tones at 1.5 Hz, the classic protocol)."""
        return self.tone_ms if self.tone_ms is not None else 0.9 * self.slot_ms()

    # ---- persistence ---------------------------------------------------
    def to_dict(self) -> dict:
        d = asdict(self)
        d["audiogram"] = {
            "left": {str(k): v for k, v in self.audiogram.left.items()},
            "right": {str(k): v for k, v in self.audiogram.right.items()},
        }
        d["soundscape"] = self.soundscape.to_dict()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Params":
        d = dict(d)
        ag = d.pop("audiogram", {}) or {}
        sc = d.pop("soundscape", None)
        known = {f.name for f in fields(cls)}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"unknown settings: {sorted(unknown)}")
        p = cls(**d)
        if sc is not None:
            p.soundscape = SoundscapeParams.from_dict(sc)
        p.audiogram = Audiogram(
            left={float(k): float(v) for k, v in (ag.get("left") or {}).items()},
            right={float(k): float(v) for k, v in (ag.get("right") or {}).items()},
        )
        return p

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2) + "\n")

    @classmethod
    def load(cls, path: str | Path) -> "Params":
        return cls.from_dict(json.loads(Path(path).read_text()))
