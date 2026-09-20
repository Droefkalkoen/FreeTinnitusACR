"""Command line interface.

    acr                       interactive menu (easy mode + advanced menu)
    acr generate -t 6000 -d 1h -o acr.mp3
    acr play -t 6000
    acr info -t 6000 --audiogram "2000:10,4000:30,8000:45"
    acr generate -t 6000 -d 1h --soundscape zen      musical soundscape mode
    acr gui                                          graphical interface
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path
from typing import List, Optional

from . import __version__
from .params import Params, Audiogram, parse_audiogram, METHODS, CHANNEL_MODES
from .soundscape_params import PRESET_DESCRIPTIONS, RHYTHMS, preset as soundscape_preset
from .instruments import INSTRUMENT_KINDS
from .noise import NOISE_COLORS, NOISE_BANDS
from .scales import SCALES


# ---------------------------------------------------------------------------
def parse_duration(text: str) -> float:
    """'90' -> 90 s, '90s', '10m', '1.5h', '1h30m', '2:30' (mm:ss)."""
    text = str(text).strip().lower()
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return float(text)
    if ":" in text:
        parts = [float(x) for x in text.split(":")]
        while len(parts) < 3:
            parts.insert(0, 0.0)
        h, m, s = parts
        return h * 3600 + m * 60 + s
    total = 0.0
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(h|m|s)", text):
        total += float(num) * {"h": 3600, "m": 60, "s": 1}[unit]
    if total <= 0:
        raise argparse.ArgumentTypeError(f"cannot parse duration {text!r} (try 30m, 1h, 90s)")
    return total


def format_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    out = []
    if h:
        out.append(f"{h}h")
    if m:
        out.append(f"{m}m")
    if s or not out:
        out.append(f"{s}s")
    return "".join(out)


def default_filename(p: Params, ext: str = "mp3") -> str:
    if p.mode == "soundscape":
        return f"soundscape_{p.tinnitus_hz:g}Hz_{format_duration(p.duration_s)}.{ext}"
    return f"acr_{p.tinnitus_hz:g}Hz_{p.method}_{format_duration(p.duration_s)}.{ext}"


# ---------------------------------------------------------------------------
def add_common_args(ap: argparse.ArgumentParser, need_duration: bool = True) -> None:
    g = ap.add_argument_group("basic")
    g.add_argument("-t", "--tinnitus", type=float, metavar="HZ",
                   help="tinnitus pitch-match frequency in Hz (e.g. 6000)")
    if need_duration:
        g.add_argument("-d", "--duration", type=parse_duration, metavar="TIME",
                       help="length, e.g. 30m, 1h, 90s (default 1h)")
    g.add_argument("-l", "--level", type=float, metavar="DBFS",
                   help="peak level of the loudest tone in dBFS (default -20)")
    g.add_argument("-p", "--preset", metavar="FILE", help="load settings from a JSON preset")
    g.add_argument("--save-preset", metavar="FILE", help="save the effective settings as JSON")

    a = ap.add_argument_group("advanced: frequency spacing (Tass et al. 2019)")
    a.add_argument("--method", choices=METHODS,
                   help="enclosing (4 ERB tones, default), centered (5 ERB tones), "
                        "original (0.766/0.9/1.1/1.4 ratios), custom (--ratios)")
    a.add_argument("--overlap", type=float, metavar="R",
                   help="rdERB between neighbouring CR tones: 0 = touching bands, "
                        "0.25 = 25%% overlap, -0.25 = 25%% gap (default 0)")
    a.add_argument("--tinnitus-overlap", type=float, metavar="R",
                   help="rdERB between tones 2/3 and the tinnitus band, enclosing only (default 0)")
    a.add_argument("--ratios", metavar="R1,R2,..", help="custom f/fT ratios (sets --method custom)")
    a.add_argument("--audiogram", metavar="HZ:DB,..",
                   help='hearing loss for both ears, e.g. "1000:5,2000:15,4000:35,8000:50" '
                        "(or a JSON file)")
    a.add_argument("--audiogram-left", metavar="HZ:DB,..", help="hearing loss, left ear")
    a.add_argument("--audiogram-right", metavar="HZ:DB,..", help="hearing loss, right ear")

    tm = ap.add_argument_group("advanced: timing")
    tm.add_argument("--cycle-rate", type=float, metavar="HZ", help="CR cycles per second (default 1.5)")
    tm.add_argument("--tone-ms", type=float,
                    help="tone duration in ms (default: 90%% of the slot, i.e. 150 ms for 4 tones at 1.5 Hz)")
    tm.add_argument("--ramp-ms", type=float, help="on/off ramp in ms (default 10)")
    tm.add_argument("--cycles-on", type=int, help="stimulation cycles per block (default 3)")
    tm.add_argument("--cycles-off", type=int, help="silent cycles per block (default 2)")
    tm.add_argument("--fixed-order", action="store_true", help="do not randomise tone order")
    tm.add_argument("--allow-repeat-order", action="store_true",
                    help="allow the same order in consecutive cycles")
    tm.add_argument("--jitter-ms", type=float, help="random onset jitter per tone in ms (default 0)")
    tm.add_argument("--seed", type=int, help="random seed for reproducible files")

    lv = ap.add_argument_group("advanced: levels")
    lv.add_argument("--hl-compensation", type=float, metavar="0-1",
                    help="raise tones by their hearing loss so every tone sits at the same "
                         "level above its own threshold: 1 = full, 0 = off (default 1)")
    lv.add_argument("--no-equal-loudness", action="store_true",
                    help="disable the ISO 226 equal-loudness correction")
    lv.add_argument("--phon", type=float, help="loudness contour for the correction (default 40)")
    lv.add_argument("--trim", metavar="DB,DB,..", help="manual per-tone trim in dB")

    o = ap.add_argument_group("advanced: output")
    o.add_argument("--sample-rate", type=int, help="sample rate in Hz (default 44100)")
    o.add_argument("--channels", choices=CHANNEL_MODES, help="stereo (default), mono, left, right")
    o.add_argument("--independent-ears", action="store_true",
                   help="use a different random order in each ear")
    o.add_argument("--bitrate", type=int, help="MP3 bitrate in kbit/s (default 192)")
    o.add_argument("--fade", type=float, metavar="S", help="fade in/out in seconds (default 1)")

    sc = ap.add_argument_group("soundscape mode (bowls, bells, chimes and shaped noise)")
    sc.add_argument("-s", "--soundscape", nargs="?", const="zen", metavar="PRESET",
                    help="musical soundscape instead of pure tones; optional preset: "
                         + "; ".join(f"{k}: {v.rstrip('.').lower()}" for k, v in PRESET_DESCRIPTIONS.items()))
    sc.add_argument("--rhythm", choices=RHYTHMS,
                    help="cr = strikes follow the aCR pattern (default), free = random strikes")
    sc.add_argument("--rate", type=float, metavar="PER_MIN",
                    help="strikes per minute at incidence 1 (free rhythm, default 24)")
    sc.add_argument("--evolution", type=float, metavar="0-1",
                    help="how strongly instruments come and go over time (default 0.7)")
    sc.add_argument("--evolution-period", type=float, metavar="S",
                    help="typical time in seconds of the coming and going (default 180)")
    sc.add_argument("--scale", choices=list(SCALES), metavar="NAME",
                    help="snap instrument pitches to a musical scale rooted on the tinnitus tone: "
                         + ", ".join(SCALES) + " (default none = exact CR frequencies)")
    sc.add_argument("--just", action="store_true",
                    help="just intonation (pure ratios) instead of equal temperament for --scale")
    sc.add_argument("--tone-blend", type=float, metavar="DB",
                    help="blend in the pure aCR tones at this relative level (e.g. -12)")
    sc.add_argument("--instruments", metavar="KIND[:INCIDENCE[:LEVEL_DB[:OCTAVE]]],..",
                    help="replace the preset's instruments, e.g. bowl:0.2:0:-2,chime:0.5:-6:0 "
                         f"(kinds: {', '.join(INSTRUMENT_KINDS)})")
    sc.add_argument("--sample", metavar="FILE:ROOT_HZ",
                    help="use your own one-shot WAV as a 'sample' instrument (root pitch in Hz)")
    sc.add_argument("--noise", choices=NOISE_COLORS, help="noise colour (default per preset)")
    sc.add_argument("--noise-level", type=float, metavar="DB", help="noise RMS level relative to master")
    sc.add_argument("--noise-band", choices=NOISE_BANDS,
                    help="full, band (around the tinnitus frequency) or notch")
    sc.add_argument("--noise-center", type=float, metavar="HZ",
                    help="band/notch centre (default: tinnitus frequency)")
    sc.add_argument("--noise-width", type=float, metavar="OCT", help="band/notch width in octaves")
    sc.add_argument("--swell", type=float, metavar="DB", help="noise level swell depth in +- dB")
    sc.add_argument("--swell-oct", type=float, metavar="OCT", help="band-centre swell depth in +- octaves")
    sc.add_argument("--swell-period", type=float, metavar="S", help="typical swell period in seconds")
    sc.add_argument("--reverb", type=float, metavar="MIX", help="reverb mix 0..1")
    sc.add_argument("--reverb-time", type=float, metavar="S", help="reverb time (RT60) in seconds")
    sc.add_argument("--reverb-damping", type=float, metavar="0-1", help="high-frequency damping")


def params_from_args(args: argparse.Namespace) -> Params:
    p = Params.load(args.preset) if getattr(args, "preset", None) else Params()
    m = {
        "tinnitus": "tinnitus_hz", "duration": "duration_s", "level": "level_dbfs",
        "method": "method", "overlap": "overlap", "tinnitus_overlap": "tinnitus_overlap",
        "cycle_rate": "cycle_rate_hz", "tone_ms": "tone_ms", "ramp_ms": "ramp_ms",
        "cycles_on": "cycles_on", "cycles_off": "cycles_off", "jitter_ms": "jitter_ms",
        "seed": "seed", "hl_compensation": "hl_compensation", "phon": "phon",
        "sample_rate": "sample_rate", "channels": "channels", "bitrate": "mp3_bitrate",
        "fade": "fade_s",
    }
    for arg, attr in m.items():
        v = getattr(args, arg, None)
        if v is not None:
            setattr(p, attr, v)
    if getattr(args, "ratios", None):
        p.custom_ratios = [float(x) for x in args.ratios.split(",")]
        p.method = "custom"
    if getattr(args, "audiogram", None):
        both = parse_audiogram(args.audiogram)
        p.audiogram = Audiogram(dict(both), dict(both))
    if getattr(args, "audiogram_left", None):
        p.audiogram.left = parse_audiogram(args.audiogram_left)
    if getattr(args, "audiogram_right", None):
        p.audiogram.right = parse_audiogram(args.audiogram_right)
    if getattr(args, "fixed_order", False):
        p.randomize = False
    if getattr(args, "allow_repeat_order", False):
        p.no_repeat_order = False
    if getattr(args, "no_equal_loudness", False):
        p.equal_loudness = False
    if getattr(args, "trim", None):
        p.tone_trim_db = [float(x) for x in args.trim.split(",")]
    if getattr(args, "independent_ears", False):
        p.independent_ears = True
    apply_soundscape_args(p, args)
    return p


def parse_instruments(text: str):
    """``bowl:0.2:0:-2,chime:0.5:-6`` -> list of InstrumentParams."""
    from .soundscape_params import InstrumentParams
    out = []
    for item in text.split(","):
        item = item.strip()
        if not item:
            continue
        parts = item.split(":")
        ip = InstrumentParams.for_kind(parts[0].strip())
        if len(parts) > 1 and parts[1]:
            ip.incidence = float(parts[1])
        if len(parts) > 2 and parts[2]:
            ip.level_db = float(parts[2])
        if len(parts) > 3 and parts[3]:
            ip.octave = int(parts[3])
        out.append(ip)
    return out


def apply_soundscape_args(p: Params, args: argparse.Namespace) -> None:
    from .soundscape_params import InstrumentParams
    sc_preset = getattr(args, "soundscape", None)
    if sc_preset:
        p.mode = "soundscape"
        p.soundscape = soundscape_preset(sc_preset)
    s = p.soundscape
    simple = {"rhythm": "rhythm", "rate": "free_rate_per_min", "evolution": "evolution",
              "evolution_period": "evolution_period_s", "tone_blend": "tone_level_db"}
    for arg, attr in simple.items():
        v = getattr(args, arg, None)
        if v is not None:
            setattr(s, attr, v)
    if getattr(args, "scale", None):
        s.scale = args.scale
    if getattr(args, "just", False):
        s.just_intonation = True
    if getattr(args, "instruments", None):
        s.instruments = parse_instruments(args.instruments)
    if getattr(args, "sample", None):
        path, _, root = args.sample.rpartition(":")
        if not path:
            path, root = root, "440"
        s.instruments.append(InstrumentParams.for_kind("sample", sample_path=path,
                                                       sample_root_hz=float(root)))
    noise = {"noise": "color", "noise_level": "level_db", "noise_band": "band",
             "noise_center": "center_hz", "noise_width": "width_oct", "swell": "swell_db",
             "swell_oct": "swell_oct", "swell_period": "swell_period_s"}
    for arg, attr in noise.items():
        v = getattr(args, arg, None)
        if v is not None:
            setattr(s.noise, attr, v)
    rev = {"reverb": "mix", "reverb_time": "time_s", "reverb_damping": "damping"}
    for arg, attr in rev.items():
        v = getattr(args, arg, None)
        if v is not None:
            setattr(s.reverb, attr, v)
    if any(getattr(args, a, None) is not None for a in list(simple) + list(noise) + list(rev)
           + ["instruments", "sample", "scale"]) or getattr(args, "just", False):
        p.mode = "soundscape"


# ---------------------------------------------------------------------------
class _Progress:
    def __init__(self, label: str):
        self.label = label
        self.t0 = time.time()
        self.last = -1
        self.tty = sys.stderr.isatty()

    def __call__(self, done: int, total: int) -> None:
        pct = int(100 * done / total)
        if pct == self.last or (not self.tty and pct % 25):
            return
        self.last = pct
        el = time.time() - self.t0
        if self.tty:
            sys.stderr.write(f"\r{self.label} {pct:3d}%  ({el:.0f}s)")
            if pct >= 100:
                sys.stderr.write("\n")
        else:
            sys.stderr.write(f"{self.label} {pct:3d}%  ({el:.0f}s)\n")
        sys.stderr.flush()


def generate(p: Params, out: str | Path, quiet: bool = False, progress=None,
             stop_event=None) -> Path:
    from .soundscape import make_synth
    from .export import write_audio

    synth = make_synth(p)
    total = int(round(p.duration_s * p.sample_rate))
    prog = progress if progress is not None else (None if quiet else _Progress(f"Writing {Path(out).name}"))
    blocks = synth.blocks(p.duration_s)
    if stop_event is not None:
        blocks = _until_stopped(blocks, stop_event)
    path = write_audio(out, blocks, p.sample_rate, synth.n_channels,
                       p.mp3_bitrate, total, prog)
    if not quiet:
        size = path.stat().st_size / 1e6
        print(f"Done: {path}  ({size:.1f} MB, {format_duration(p.duration_s)})")
    return path


def _until_stopped(blocks, stop_event):
    for b in blocks:
        if stop_event.is_set():
            return
        yield b


def cmd_generate(args) -> int:
    p = params_from_args(args)
    p.validate()
    out = args.output or default_filename(p, "mp3")
    if args.save_preset:
        p.save(args.save_preset)
    from .soundscape import make_synth
    if not args.quiet:
        print(make_synth(p).summary())
        print()
    generate(p, out, quiet=args.quiet)
    return 0


def cmd_play(args) -> int:
    p = params_from_args(args)
    if args.duration is None:
        p.duration_s = 10 * 60.0
    p.validate()
    if args.save_preset:
        p.save(args.save_preset)
    from .soundscape import make_synth
    from .player import play
    synth = make_synth(p)
    print(synth.summary())
    print()
    print(f"Playing for {format_duration(p.duration_s)} - press Ctrl-C to stop.")
    play(synth, p.duration_s)
    return 0


def cmd_info(args) -> int:
    p = params_from_args(args)
    p.validate()
    from .soundscape import make_synth
    print(make_synth(p).summary())
    if args.save_preset:
        p.save(args.save_preset)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="acr",
        description="FreeTinnitusACR - acoustic coordinated reset pattern generator "
                    "(ERB-based tone spacing after Tass, Silchenko & Popelka 2019).",
        epilog="Run without arguments for the interactive menu.")
    ap.add_argument("--version", action="version", version=f"acr {__version__}")
    sub = ap.add_subparsers(dest="cmd")

    g = sub.add_parser("generate", help="write a WAV or MP3 file")
    add_common_args(g)
    g.add_argument("-o", "--output", metavar="FILE", help="output .wav or .mp3 (default: acr_<freq>...mp3)")
    g.add_argument("-q", "--quiet", action="store_true")
    g.set_defaults(func=cmd_generate)

    pl = sub.add_parser("play", help="play the pattern live")
    add_common_args(pl)
    pl.set_defaults(func=cmd_play)

    inf = sub.add_parser("info", help="print the tone plan and levels")
    add_common_args(inf)
    inf.set_defaults(func=cmd_info)

    sub.add_parser("menu", help="interactive text menu").set_defaults(func=None)

    gui = sub.add_parser("gui", help="graphical user interface")
    gui.add_argument("-p", "--preset", metavar="FILE", help="load settings from a JSON preset")
    gui.add_argument("-t", "--tinnitus", type=float, metavar="HZ", help="tinnitus frequency in Hz")
    gui.set_defaults(func=cmd_gui)
    return ap


def cmd_gui(args) -> int:
    from .gui import run_gui
    p = Params.load(args.preset) if args.preset else Params()
    if args.tinnitus:
        p.tinnitus_hz = args.tinnitus
    return run_gui(p)


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.cmd in (None, "menu"):
        from .menu import run_menu
        return run_menu()
    if args.cmd in ("generate", "play", "info") and args.tinnitus is None and not args.preset:
        ap.error("-t/--tinnitus HZ is required (or use --preset)")
    try:
        return args.func(args)
    except (ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print()
        return 130


def main_gui() -> int:
    """Entry point of the ``acr-gui`` command."""
    return main(["gui"] + sys.argv[1:])


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
