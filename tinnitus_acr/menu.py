"""Interactive text menu: an easy front page plus an advanced settings menu."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from .params import Params, Audiogram, parse_audiogram, format_audiogram, METHODS, CHANNEL_MODES
from .cli import parse_duration, format_duration, default_filename, generate
from .soundscape_params import PRESETS, PRESET_DESCRIPTIONS, preset as soundscape_preset


def _ask(prompt: str, default: Optional[str] = None) -> str:
    suffix = f" [{default}]" if default not in (None, "") else ""
    try:
        s = input(f"{prompt}{suffix}: ").strip()
    except EOFError:
        raise KeyboardInterrupt
    return s if s else (default or "")


def _ask_float(prompt: str, default: float, lo: float = None, hi: float = None) -> float:
    while True:
        s = _ask(prompt, f"{default:g}")
        try:
            v = float(s)
        except ValueError:
            print("  please enter a number")
            continue
        if lo is not None and v < lo or hi is not None and v > hi:
            print(f"  value must be between {lo} and {hi}")
            continue
        return v


def _ask_int(prompt: str, default: int, lo: int = None, hi: int = None) -> int:
    return int(_ask_float(prompt, default, lo, hi))


def _ask_bool(prompt: str, default: bool) -> bool:
    s = _ask(prompt + " (y/n)", "y" if default else "n").lower()
    return s.startswith("y")


def _ask_choice(prompt: str, choices, default: str) -> str:
    while True:
        s = _ask(f"{prompt} ({'/'.join(choices)})", default).lower()
        if s in choices:
            return s
        print(f"  choose one of {', '.join(choices)}")


def _clear():
    os.system("cls" if os.name == "nt" else "clear")


def _summary_line(p: Params) -> str:
    from .synth import build_ear_setups
    try:
        p.validate()
        s = build_ear_setups(p)["left"]
        freqs = ", ".join(f"{f:.0f}" for f in s.plan.frequencies)
        if p.mode == "soundscape":
            insts = ", ".join(i.kind for i in p.soundscape.instruments if i.enabled) or "no instruments"
            return f"Soundscape ({insts}; {p.soundscape.noise.color} noise) on CR pitches {freqs} Hz"
        return f"CR tones: {freqs} Hz  ({p.method})"
    except ValueError as e:
        return f"!! invalid settings: {e}"


# ---------------------------------------------------------------------------
def advanced_menu(p: Params) -> None:
    def set_method():
        p.method = _ask_choice("Spacing method", METHODS, p.method)
        if p.method == "custom":
            s = _ask("Custom ratios f/fT, comma separated",
                     ",".join(f"{r:g}" for r in p.custom_ratios) or "0.766,0.9,1.1,1.4")
            p.custom_ratios = [float(x) for x in s.split(",")]
        p.tone_trim_db = []

    def set_audiogram():
        print("  Enter hearing loss in dB HL as Hz:dB pairs, e.g. 1000:5,2000:15,4000:35,8000:50")
        print("  Leave empty for normal hearing. Values are interpolated between points.")
        both = _ask_bool("  Same audiogram for both ears?", p.audiogram.symmetric())
        if both:
            cur = format_audiogram(p.audiogram.left) if p.audiogram.left else ""
            v = parse_audiogram(_ask("  Audiogram", cur))
            p.audiogram = Audiogram(dict(v), dict(v))
        else:
            l = format_audiogram(p.audiogram.left) if p.audiogram.left else ""
            r = format_audiogram(p.audiogram.right) if p.audiogram.right else ""
            p.audiogram.left = parse_audiogram(_ask("  Left ear", l))
            p.audiogram.right = parse_audiogram(_ask("  Right ear", r))

    def set_trim():
        n = p.n_tones()
        cur = ",".join(f"{x:g}" for x in p.tone_trim_db) if p.tone_trim_db else ",".join(["0"] * n)
        s = _ask(f"  Per-tone trim in dB ({n} values)", cur)
        vals = [float(x) for x in s.split(",")]
        if len(vals) != n:
            print(f"  need exactly {n} values")
            return
        p.tone_trim_db = [] if all(v == 0 for v in vals) else vals

    items: List[Tuple[str, Callable[[], str], Callable[[], None]]] = [
        ("-- Frequency spacing (Tass et al. 2019) --", None, None),
        ("Spacing method", lambda: p.method + (" ratios=" + ",".join(f"{r:g}" for r in p.custom_ratios) if p.method == "custom" else ""), set_method),
        ("Neighbour overlap rdERB (0 touch, +0.25 overlap, -0.25 gap)", lambda: f"{p.overlap:+.2f}",
         lambda: setattr(p, "overlap", _ask_float("  Overlap", p.overlap, -0.9, 0.9))),
        ("Tinnitus-band overlap rdERB (enclosing only)", lambda: f"{p.tinnitus_overlap:+.2f}",
         lambda: setattr(p, "tinnitus_overlap", _ask_float("  Tinnitus overlap", p.tinnitus_overlap, -0.9, 0.9))),
        ("Audiogram / hearing loss", lambda: format_audiogram(p.audiogram.left) if p.audiogram.symmetric()
         else f"L: {format_audiogram(p.audiogram.left)} | R: {format_audiogram(p.audiogram.right)}", set_audiogram),
        ("-- Timing --", None, None),
        ("Cycle rate (Hz)", lambda: f"{p.cycle_rate_hz:g}",
         lambda: setattr(p, "cycle_rate_hz", _ask_float("  Cycle rate", p.cycle_rate_hz, 0.1, 20))),
        ("Tone duration (ms, blank = auto 90% of slot)", lambda: f"{p.effective_tone_ms():.1f}" + (" (auto)" if p.tone_ms is None else ""),
         lambda: setattr(p, "tone_ms", (lambda s: None if s in ("", "auto") else float(s))(_ask("  Tone ms (or 'auto')", "auto" if p.tone_ms is None else f"{p.tone_ms:g}")))),
        ("Ramp (ms)", lambda: f"{p.ramp_ms:g}",
         lambda: setattr(p, "ramp_ms", _ask_float("  Ramp ms", p.ramp_ms, 0, 500))),
        ("Cycles ON", lambda: str(p.cycles_on),
         lambda: setattr(p, "cycles_on", _ask_int("  Cycles ON", p.cycles_on, 1, 100))),
        ("Cycles OFF", lambda: str(p.cycles_off),
         lambda: setattr(p, "cycles_off", _ask_int("  Cycles OFF", p.cycles_off, 0, 100))),
        ("Randomise tone order", lambda: "yes" if p.randomize else "no",
         lambda: setattr(p, "randomize", _ask_bool("  Randomise", p.randomize))),
        ("Avoid repeating the same order twice", lambda: "yes" if p.no_repeat_order else "no",
         lambda: setattr(p, "no_repeat_order", _ask_bool("  Avoid repeats", p.no_repeat_order))),
        ("Onset jitter (ms)", lambda: f"{p.jitter_ms:g}",
         lambda: setattr(p, "jitter_ms", _ask_float("  Jitter ms", p.jitter_ms, 0, 200))),
        ("Random seed (blank = random)", lambda: "random" if p.seed is None else str(p.seed),
         lambda: setattr(p, "seed", (lambda s: None if s in ("", "random") else int(s))(_ask("  Seed", "" if p.seed is None else str(p.seed))))),
        ("-- Levels --", None, None),
        ("Peak level of loudest tone (dBFS)", lambda: f"{p.level_dbfs:g}",
         lambda: setattr(p, "level_dbfs", _ask_float("  Level dBFS", p.level_dbfs, -80, 0))),
        ("Hearing-loss compensation (0..1)", lambda: f"{p.hl_compensation:g}",
         lambda: setattr(p, "hl_compensation", _ask_float("  Compensation", p.hl_compensation, 0, 1))),
        ("Equal-loudness correction (ISO 226)", lambda: "on" if p.equal_loudness else "off",
         lambda: setattr(p, "equal_loudness", _ask_bool("  Equal loudness", p.equal_loudness))),
        ("Loudness contour (phon)", lambda: f"{p.phon:g}",
         lambda: setattr(p, "phon", _ask_float("  Phon", p.phon, 20, 90))),
        ("Per-tone trim (dB)", lambda: ",".join(f"{x:+g}" for x in p.tone_trim_db) if p.tone_trim_db else "none", set_trim),
        ("-- Output --", None, None),
        ("Sample rate (Hz)", lambda: str(p.sample_rate),
         lambda: setattr(p, "sample_rate", _ask_int("  Sample rate", p.sample_rate, 8000, 192000))),
        ("Channels", lambda: p.channels,
         lambda: setattr(p, "channels", _ask_choice("  Channels", CHANNEL_MODES, p.channels))),
        ("Independent random order per ear", lambda: "yes" if p.independent_ears else "no",
         lambda: setattr(p, "independent_ears", _ask_bool("  Independent ears", p.independent_ears))),
        ("MP3 bitrate (kbit/s)", lambda: str(p.mp3_bitrate),
         lambda: setattr(p, "mp3_bitrate", _ask_int("  Bitrate", p.mp3_bitrate, 32, 320))),
        ("Fade in/out (s)", lambda: f"{p.fade_s:g}",
         lambda: setattr(p, "fade_s", _ask_float("  Fade s", p.fade_s, 0, 60))),
    ]

    while True:
        print()
        print("ADVANCED SETTINGS")
        n = 0
        numbered = {}
        for label, getter, setter in items:
            if getter is None:
                print(f"   {label}")
                continue
            n += 1
            numbered[n] = (label, getter, setter)
            print(f"  {n:2d}. {label:<55} {getter()}")
        print("   r. Reset advanced settings to defaults")
        print("   b. Back")
        print(f"  {_summary_line(p)}")
        s = _ask("Change which").lower()
        if s in ("b", "q", ""):
            return
        if s == "r":
            d = Params()
            for k in ("method", "overlap", "tinnitus_overlap", "custom_ratios", "audiogram",
                      "cycle_rate_hz", "tone_ms", "ramp_ms", "cycles_on", "cycles_off",
                      "randomize", "no_repeat_order", "jitter_ms", "seed", "hl_compensation",
                      "equal_loudness", "phon", "tone_trim_db", "sample_rate", "channels",
                      "independent_ears", "mp3_bitrate", "fade_s"):
                setattr(p, k, getattr(d, k))
            continue
        try:
            k = int(s)
            label, getter, setter = numbered[k]
        except (ValueError, KeyError):
            print("  unknown option")
            continue
        try:
            setter()
        except ValueError as e:
            print(f"  error: {e}")


# ---------------------------------------------------------------------------
def run_menu() -> int:
    p = Params()
    out_ext = "mp3"
    out_name: Optional[str] = None
    try:
        from .player import have_sounddevice
        live = have_sounddevice()
    except Exception:
        live = False

    print("FreeTinnitusACR - acoustic coordinated reset pattern generator")
    print("Not a medical device. Keep the volume low and comfortable; stop if the sound is unpleasant.")
    print()
    try:
        p.tinnitus_hz = _ask_float("Your tinnitus frequency in Hz (pitch match)", p.tinnitus_hz, 100, 20000)
    except KeyboardInterrupt:
        print()
        return 130

    while True:
        try:
            out = out_name or default_filename(p, out_ext)
            print()
            print("=" * 72)
            print(f"  Tinnitus: {p.tinnitus_hz:g} Hz    Duration: {format_duration(p.duration_s)}    "
                  f"Level: {p.level_dbfs:g} dBFS")
            print(f"  Output:   {out}")
            print(f"  {_summary_line(p)}")
            print("=" * 72)
            print("  1. Tinnitus frequency")
            print("  2. Duration")
            print("  3. Output file name / format (wav or mp3)")
            print("  4. Volume (peak level)")
            print(f"  5. Play preview {'(live, Ctrl-C to stop)' if live else '(30 s via system player)'}")
            print("  6. Generate file")
            print("  7. Show tone plan and levels")
            print("  8. Advanced settings")
            print("  9. Save preset      0. Load preset")
            print(f"  m. Mode: {'musical soundscape' if p.mode == 'soundscape' else 'classic aCR tones'}"
                  f"{'' if p.mode == 'classic' else ' (choose a preset)'}")
            print("  g. Open the graphical interface")
            print("  q. Quit")
            c = _ask("Choose").lower()
            if c == "1":
                p.tinnitus_hz = _ask_float("Tinnitus frequency (Hz)", p.tinnitus_hz, 100, 20000)
                p.tone_trim_db = []
            elif c == "2":
                p.duration_s = parse_duration(_ask("Duration (e.g. 30m, 1h, 90s)", format_duration(p.duration_s)))
            elif c == "3":
                s = _ask("Output file (.wav or .mp3)", out)
                if not s.lower().endswith((".wav", ".mp3")):
                    s += "." + out_ext
                out_ext = s.rsplit(".", 1)[1].lower()
                out_name = s
            elif c == "4":
                print("  0 dBFS is digital full scale; -20 dBFS is a good starting point.")
                print("  Adjust your device volume so the tones are soft but clearly audible.")
                p.level_dbfs = _ask_float("Peak level (dBFS)", p.level_dbfs, -80, 0)
            elif c == "5":
                p.validate()
                from .soundscape import make_synth
                from .player import play
                synth = make_synth(p)
                print("Playing... press Ctrl-C to stop.")
                try:
                    play(synth, None if live else 30.0)
                except KeyboardInterrupt:
                    print()
            elif c == "6":
                p.validate()
                from .soundscape import make_synth
                print(make_synth(p).summary())
                generate(p, out)
            elif c == "7":
                p.validate()
                from .soundscape import make_synth
                print(make_synth(p).summary())
            elif c == "8":
                advanced_menu(p)
            elif c == "9":
                f = _ask("Preset file", "acr_preset.json")
                p.save(f)
                print(f"  saved {f}")
            elif c == "0":
                f = _ask("Preset file", "acr_preset.json")
                if Path(f).exists():
                    p = Params.load(f)
                    print(f"  loaded {f}")
                else:
                    print("  file not found")
            elif c == "m":
                print("  Modes: classic = the pure aCR tones; soundscape = the same CR pitches played")
                print("  by singing bowls, bells and wind chimes over shaped, breathing noise.")
                mode = _ask_choice("  Mode", ("classic", "soundscape"),
                                   "classic" if p.mode == "soundscape" else "soundscape")
                p.mode = mode
                if mode == "soundscape":
                    for name, desc in PRESET_DESCRIPTIONS.items():
                        print(f"    {name:<8} {desc}")
                    name = _ask_choice("  Preset", tuple(PRESETS), "zen")
                    p.soundscape = soundscape_preset(name)
                    print("  Every detail (instruments, noise, reverb) can be tuned live in the GUI (g)")
                    print("  or in the JSON preset file (option 9).")
                out_name = None
            elif c == "g":
                from .gui import run_gui
                run_gui(p)
            elif c in ("q", "quit", "exit"):
                return 0
        except ValueError as e:
            print(f"  error: {e}")
        except KeyboardInterrupt:
            print()
            return 130
