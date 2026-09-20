"""Graphical interface (tkinter, part of the Python standard library).

    acr gui              or        acr-gui

Left to right, top to bottom: tinnitus frequency and mode, play/stop, the
master level, then one tab per topic.  In soundscape mode every slider is
live: the playing sound follows it immediately.  Classic-mode settings are
applied by restarting playback (this happens automatically, a moment after
the last change).
"""
from __future__ import annotations

import queue
import sys
import threading
from pathlib import Path
from typing import Callable, List, Optional

from .params import Params, Audiogram, parse_audiogram, format_audiogram, METHODS, CHANNEL_MODES
from .soundscape_params import (InstrumentParams, PRESETS, PRESET_DESCRIPTIONS, RHYTHMS,
                                preset as soundscape_preset)
from .instruments import INSTRUMENT_KINDS
from .noise import NOISE_COLORS, NOISE_BANDS
from .scales import SCALES
from .cli import parse_duration, format_duration, default_filename, generate

DISCLAIMER = ("Not a medical device and not medical advice. Keep the volume low and "
              "comfortable; stop if the sound is unpleasant or your tinnitus gets worse.")


def run_gui(p: Optional[Params] = None) -> int:
    try:
        import tkinter as tk  # noqa: F401
        from tkinter import ttk  # noqa: F401
    except ImportError:
        print("The GUI needs tkinter, which is part of Python but missing on this system.\n"
              "  Debian/Ubuntu: sudo apt install python3-tk\n"
              "  Fedora: sudo dnf install python3-tkinter\n"
              "  macOS (python.org / Homebrew): brew install python-tk\n"
              "The text menu (acr) and the command line (acr generate ...) work without it.",
              file=sys.stderr)
        return 1
    import tkinter as tk
    root = tk.Tk()
    App(root, p or Params())
    root.mainloop()
    return 0


class App:
    def __init__(self, root, p: Params):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.root = root
        self.p = p
        if self.p.channels != "stereo":
            self.p.channels = "stereo"
        self.synth = None
        self.play_thread: Optional[threading.Thread] = None
        self.stop_event = threading.Event()
        self.gen_thread: Optional[threading.Thread] = None
        self.gen_stop = threading.Event()
        self._restart_job = None
        self._closing = False
        self._events: "queue.Queue[Callable[[], None]]" = queue.Queue()
        try:
            from .player import have_sounddevice
            self.can_play = have_sounddevice()
        except Exception:
            self.can_play = False

        root.title("FreeTinnitusACR")
        root.minsize(980, 640)
        try:
            root.geometry("1240x820")
        except Exception:
            pass
        try:
            ttk.Style().theme_use("clam")
        except Exception:
            pass
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._build_menu()
        self._build_top()
        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.tab_scape = ttk.Frame(self.nb)
        self.tab_classic = ttk.Frame(self.nb)
        self.tab_export = ttk.Frame(self.nb)
        self.nb.add(self.tab_scape, text="  Soundscape  ")
        self.nb.add(self.tab_classic, text="  Classic aCR  ")
        self.nb.add(self.tab_export, text="  Export file  ")
        self._build_soundscape_tab()
        self._build_classic_tab()
        self._build_export_tab()
        self.nb.select(self.tab_scape if p.mode == "soundscape" else self.tab_classic)
        self.status = ttk.Label(root, text=DISCLAIMER, wraplength=880, foreground="#555")
        self.status.pack(fill="x", padx=10, pady=(0, 6))
        if not self.can_play:
            self.set_status("Live playback needs the 'sounddevice' package (pip install sounddevice; "
                            "Linux also: sudo apt install libportaudio2). Generating files works without it.")
        root.after(300, self._tick)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def set_status(self, text: str) -> None:
        self.status.config(text=text)

    def post(self, fn: Callable[[], None]) -> None:
        """Run ``fn`` on the Tk thread (safe to call from worker threads)."""
        self._events.put(fn)

    def _scale(self, parent, row, label, lo, hi, getter, setter, fmt="{:.2f}", col=0,
               length=150, on_change: Optional[Callable] = None):
        tk, ttk = self.tk, self.ttk
        var = tk.DoubleVar(value=float(getter()))
        ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=(4, 6), pady=1)
        sc = ttk.Scale(parent, from_=lo, to=hi, variable=var, orient="horizontal", length=length)
        sc.grid(row=row, column=col + 1, sticky="ew", pady=1)
        val = ttk.Label(parent, text=fmt.format(float(getter())), width=7, anchor="e")
        val.grid(row=row, column=col + 2, sticky="e", padx=(4, 8))

        def cb(*_):
            v = float(var.get())
            val.config(text=fmt.format(v))
            try:
                setter(v)
            except ValueError as e:
                self.set_status(str(e))
                return
            if on_change:
                on_change()
        var.trace_add("write", cb)
        return var

    def _entry(self, parent, row, label, getter, setter, col=0, width=12, on_change=None):
        tk, ttk = self.tk, self.ttk
        var = tk.StringVar(value=str(getter()))
        ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=(4, 6), pady=1)
        e = ttk.Entry(parent, textvariable=var, width=width)
        e.grid(row=row, column=col + 1, sticky="w", pady=1)

        def commit(*_):
            try:
                setter(var.get())
            except (ValueError, TypeError) as e:
                self.set_status(f"{label}: {e}")
                return
            if on_change:
                on_change()
        e.bind("<Return>", commit)
        e.bind("<FocusOut>", commit)
        return var

    def _combo(self, parent, row, label, values, getter, setter, col=0, width=10, on_change=None):
        tk, ttk = self.tk, self.ttk
        var = tk.StringVar(value=str(getter()))
        ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=(4, 6), pady=1)
        c = ttk.Combobox(parent, textvariable=var, values=list(values), state="readonly", width=width)
        c.grid(row=row, column=col + 1, sticky="w", pady=1)

        def cb(*_):
            setter(var.get())
            if on_change:
                on_change()
        var.trace_add("write", cb)
        return var

    def _check(self, parent, row, label, getter, setter, col=0, on_change=None):
        tk, ttk = self.tk, self.ttk
        var = tk.BooleanVar(value=bool(getter()))
        c = ttk.Checkbutton(parent, text=label, variable=var)
        c.grid(row=row, column=col, columnspan=2, sticky="w", padx=4, pady=1)

        def cb(*_):
            setter(bool(var.get()))
            if on_change:
                on_change()
        var.trace_add("write", cb)
        return var

    @staticmethod
    def _clear(frame) -> None:
        for w in frame.winfo_children():
            w.destroy()

    # ------------------------------------------------------------------
    # menu and top bar
    # ------------------------------------------------------------------
    def _build_menu(self) -> None:
        tk = self.tk
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label="Load settings (JSON)...", command=self.load_preset)
        f.add_command(label="Save settings (JSON)...", command=self.save_preset)
        f.add_separator()
        f.add_command(label="Quit", command=self.on_close)
        m.add_cascade(label="File", menu=f)
        h = tk.Menu(m, tearoff=0)
        h.add_command(label="About", command=self.about)
        m.add_cascade(label="Help", menu=h)
        self.root.config(menu=m)

    def _build_top(self) -> None:
        tk, ttk = self.tk, self.ttk
        top = ttk.Frame(self.root, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="Tinnitus frequency (Hz)").grid(row=0, column=0, sticky="w")
        self.freq_var = tk.StringVar(value=f"{self.p.tinnitus_hz:g}")
        e = ttk.Entry(top, textvariable=self.freq_var, width=8)
        e.grid(row=0, column=1, padx=(6, 16))
        e.bind("<Return>", self.apply_freq)
        e.bind("<FocusOut>", self.apply_freq)

        ttk.Label(top, text="Mode").grid(row=0, column=2, sticky="w")
        self.mode_var = tk.StringVar(value=self.p.mode)
        ttk.Radiobutton(top, text="Classic aCR tones", variable=self.mode_var, value="classic",
                        command=self.apply_mode).grid(row=0, column=3, padx=4)
        ttk.Radiobutton(top, text="Musical soundscape", variable=self.mode_var, value="soundscape",
                        command=self.apply_mode).grid(row=0, column=4, padx=4)

        self.play_btn = ttk.Button(top, text="▶  Play", command=self.toggle_play, width=10)
        self.play_btn.grid(row=0, column=5, padx=(24, 4))
        if not self.can_play:
            self.play_btn.state(["disabled"])

        ttk.Label(top, text="Master level (dBFS)").grid(row=0, column=6, sticky="e", padx=(16, 4))
        self.level_var = tk.DoubleVar(value=self.p.level_dbfs)
        sc = ttk.Scale(top, from_=-60, to=0, variable=self.level_var, orient="horizontal", length=160)
        sc.grid(row=0, column=7)
        self.level_lbl = ttk.Label(top, text=f"{self.p.level_dbfs:.0f}", width=4, anchor="e")
        self.level_lbl.grid(row=0, column=8)
        self.level_var.trace_add("write", self.apply_level)

        self.activity = ttk.Label(top, text="", foreground="#3a6", width=70, anchor="w")
        self.activity.grid(row=1, column=0, columnspan=9, sticky="w", pady=(6, 0))

    # ------------------------------------------------------------------
    # soundscape tab
    # ------------------------------------------------------------------
    def _build_soundscape_tab(self) -> None:
        tk, ttk = self.tk, self.ttk
        f = self.tab_scape
        self._clear(f)
        s = self.p.soundscape

        # -- presets / rhythm --------------------------------------------
        head = ttk.Frame(f, padding=6)
        head.pack(fill="x")
        ttk.Label(head, text="Preset").grid(row=0, column=0, sticky="w")
        self.preset_var = tk.StringVar(value="")
        cb = ttk.Combobox(head, textvariable=self.preset_var, values=list(PRESETS), state="readonly", width=10)
        cb.grid(row=0, column=1, padx=4)
        ttk.Button(head, text="Load preset", command=self.load_builtin_preset).grid(row=0, column=2, padx=4)
        self.preset_desc = ttk.Label(head, text="", foreground="#555")
        self.preset_desc.grid(row=0, column=3, sticky="w", padx=8)
        self.preset_var.trace_add("write", lambda *_: self.preset_desc.config(
            text=PRESET_DESCRIPTIONS.get(self.preset_var.get(), "")))
        self.preset_var.set("zen")

        body = ttk.Frame(f)
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body)
        left.pack(side="left", fill="y", anchor="n")
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, anchor="n")

        rh = ttk.LabelFrame(left, text="Rhythm and evolution", padding=6)
        rh.pack(fill="x", padx=6, pady=4)
        self.rhythm_var = tk.StringVar(value=s.rhythm)
        ttk.Label(rh, text="Strikes").grid(row=0, column=0, sticky="w", padx=4)
        rf = ttk.Frame(rh)
        rf.grid(row=0, column=1, columnspan=2, sticky="w")
        ttk.Radiobutton(rf, text="follow the aCR pattern", variable=self.rhythm_var, value="cr",
                        command=lambda: setattr(s, "rhythm", self.rhythm_var.get())).pack(side="left")
        ttk.Radiobutton(rf, text="free", variable=self.rhythm_var, value="free",
                        command=lambda: setattr(s, "rhythm", self.rhythm_var.get())).pack(side="left", padx=6)
        self._scale(rh, 1, "Free rate (strikes/min)", 2, 120, lambda: s.free_rate_per_min,
                    lambda v: setattr(s, "free_rate_per_min", v), "{:.0f}")
        self._scale(rh, 2, "Evolution (come and go)", 0, 1, lambda: s.evolution,
                    lambda v: setattr(s, "evolution", v))
        self._scale(rh, 3, "Evolution period (s)", 20, 600, lambda: s.evolution_period_s,
                    lambda v: setattr(s, "evolution_period_s", v), "{:.0f}")
        self._scale(rh, 4, "Strike level variation (dB)", 0, 12, lambda: s.velocity_var_db,
                    lambda v: setattr(s, "velocity_var_db", v), "{:.1f}")
        self._combo(rh, 5, "Scale (root = tinnitus tone)", list(SCALES), lambda: s.scale,
                    lambda v: setattr(s, "scale", v), width=16)
        self._check(rh, 5, "just intonation", lambda: s.just_intonation,
                    lambda v: setattr(s, "just_intonation", v), col=2)
        self.blend_var = tk.BooleanVar(value=s.tone_level_db is not None)
        ttk.Checkbutton(rh, text="Blend in the pure aCR tones", variable=self.blend_var,
                        command=self._apply_blend).grid(row=6, column=0, columnspan=2, sticky="w", padx=4)
        self.blend_level = tk.DoubleVar(value=s.tone_level_db if s.tone_level_db is not None else -12.0)
        ttk.Scale(rh, from_=-40, to=0, variable=self.blend_level, orient="horizontal", length=150
                  ).grid(row=7, column=1, sticky="ew")
        self.blend_lbl = ttk.Label(rh, text=f"{self.blend_level.get():.0f} dB", width=7, anchor="e")
        self.blend_lbl.grid(row=7, column=2, sticky="e", padx=(4, 8))
        ttk.Label(rh, text="   tone level (dB)").grid(row=7, column=0, sticky="w")
        self.blend_level.trace_add("write", lambda *_: self._apply_blend())

        # -- noise -------------------------------------------------------
        nz = ttk.LabelFrame(left, text="Background noise (waves / wind)", padding=6)
        nz.pack(fill="x", padx=6, pady=4)
        n = s.noise
        self._combo(nz, 0, "Colour", NOISE_COLORS, lambda: n.color, lambda v: setattr(n, "color", v))
        self._scale(nz, 1, "Level (dB)", -50, 6, lambda: n.level_db, lambda v: setattr(n, "level_db", v), "{:.0f}")
        self._combo(nz, 2, "Shape", NOISE_BANDS, lambda: n.band, lambda v: setattr(n, "band", v))
        self._entry(nz, 3, "Centre (Hz, blank = tinnitus)", lambda: "" if n.center_hz is None else f"{n.center_hz:g}",
                    lambda v: setattr(n, "center_hz", None if not v.strip() else float(v)), width=10)
        self._scale(nz, 4, "Width (octaves)", 0.1, 4, lambda: n.width_oct, lambda v: setattr(n, "width_oct", v))
        self._scale(nz, 5, "Notch depth", 0, 1, lambda: n.notch_depth, lambda v: setattr(n, "notch_depth", v))
        self._scale(nz, 6, "Swell depth (± dB)", 0, 18, lambda: n.swell_db, lambda v: setattr(n, "swell_db", v), "{:.1f}")
        self._scale(nz, 7, "Centre drift (± octaves)", 0, 1.5, lambda: n.swell_oct, lambda v: setattr(n, "swell_oct", v))
        self._scale(nz, 8, "Swell period (s)", 3, 60, lambda: n.swell_period_s, lambda v: setattr(n, "swell_period_s", v), "{:.0f}")
        self._scale(nz, 9, "Stereo width", 0, 1, lambda: n.stereo_width, lambda v: setattr(n, "stereo_width", v))

        # -- instruments -------------------------------------------------
        self.inst_frame = ttk.LabelFrame(right, text="Instruments (each row is live)", padding=6)
        self.inst_frame.pack(fill="x", padx=6, pady=4, anchor="n")
        self._build_instrument_rows()

        # -- reverb ------------------------------------------------------
        rv = ttk.LabelFrame(right, text="Reverb (instruments)", padding=6)
        rv.pack(fill="x", padx=6, pady=4, anchor="n")
        r = s.reverb
        self._scale(rv, 0, "Mix", 0, 1, lambda: r.mix, lambda v: setattr(r, "mix", v), length=220)
        self._scale(rv, 1, "Time (s)", 0.3, 8, lambda: r.time_s, lambda v: setattr(r, "time_s", v), "{:.1f}", length=220)
        self._scale(rv, 2, "High damping", 0, 1, lambda: r.damping, lambda v: setattr(r, "damping", v), length=220)
        self._scale(rv, 3, "Pre-delay (ms)", 0, 120, lambda: r.predelay_ms, lambda v: setattr(r, "predelay_ms", v), "{:.0f}", length=220)
        ttk.Label(right, text="Every control in this tab changes the sound immediately while it plays. "
                              "Bowls and bells are transposed by 'oct' octaves below the CR tone; their "
                              "partials still reach the tinnitus region.",
                  foreground="#555", wraplength=560).pack(anchor="w", padx=10, pady=4)

    def _apply_blend(self) -> None:
        s = self.p.soundscape
        v = float(self.blend_level.get())
        self.blend_lbl.config(text=f"{v:.0f} dB")
        s.tone_level_db = v if self.blend_var.get() else None

    def _build_instrument_rows(self) -> None:
        tk, ttk = self.tk, self.ttk
        f = self.inst_frame
        self._clear(f)
        s = self.p.soundscape
        heads = ["on", "instrument", "level dB", "", "incidence", "", "oct", "decay", "", "bright", "",
                 "spread", "", "gusts", "", ""]
        for c, h in enumerate(heads):
            ttk.Label(f, text=h, foreground="#555").grid(row=0, column=c, padx=2)
        for i, ip in enumerate(s.instruments):
            self._instrument_row(f, i + 1, ip)
        btns = ttk.Frame(f)
        btns.grid(row=len(s.instruments) + 2, column=0, columnspan=16, sticky="w", pady=(8, 0))
        self.add_kind = tk.StringVar(value="bowl")
        ttk.Combobox(btns, textvariable=self.add_kind, values=list(INSTRUMENT_KINDS), state="readonly",
                     width=8).pack(side="left")
        ttk.Button(btns, text="Add instrument", command=self.add_instrument).pack(side="left", padx=6)
        ttk.Label(btns, text="incidence = how often it plays; oct = transposition of the CR pitch; "
                             "gusts = strike rate follows the noise swell",
                  foreground="#555", wraplength=380).pack(side="left", padx=8)

    def _instrument_row(self, f, row: int, ip: InstrumentParams) -> None:
        tk, ttk = self.tk, self.ttk

        def sc(col, lo, hi, attr, fmt="{:.2f}", length=64):
            var = tk.DoubleVar(value=float(getattr(ip, attr)))
            ttk.Scale(f, from_=lo, to=hi, variable=var, orient="horizontal", length=length
                      ).grid(row=row, column=col, padx=1)
            lbl = ttk.Label(f, text=fmt.format(getattr(ip, attr)), width=4, anchor="e")
            lbl.grid(row=row, column=col + 1, sticky="e")

            def cb(*_):
                v = float(var.get())
                setattr(ip, attr, v)
                lbl.config(text=fmt.format(v))
            var.trace_add("write", cb)

        on = tk.BooleanVar(value=ip.enabled)
        ttk.Checkbutton(f, variable=on, command=lambda: setattr(ip, "enabled", bool(on.get()))
                        ).grid(row=row, column=0)
        if ip.kind == "sample":
            name = Path(ip.sample_path).name if ip.sample_path else "(choose WAV)"
            ttk.Button(f, text=name[:10], width=9, command=lambda: self.pick_sample(ip)
                       ).grid(row=row, column=1, padx=2)
        else:
            kind = tk.StringVar(value=ip.kind)
            cbx = ttk.Combobox(f, textvariable=kind, values=[k for k in INSTRUMENT_KINDS if k != "sample"],
                               state="readonly", width=7)
            cbx.grid(row=row, column=1, padx=2)
            kind.trace_add("write", lambda *_: setattr(ip, "kind", kind.get()))
        sc(2, -40, 6, "level_db", "{:.0f}", 52)
        sc(4, 0, 1, "incidence", "{:.2f}", 52)
        oct_var = tk.IntVar(value=ip.octave)
        ttk.Spinbox(f, from_=-4, to=2, textvariable=oct_var, width=3,
                    command=lambda: setattr(ip, "octave", int(oct_var.get()))).grid(row=row, column=6, padx=2)
        oct_var.trace_add("write", lambda *_: self._safe_set(ip, "octave", oct_var))
        sc(7, 0.3, 3, "decay", "{:.1f}", 42)
        sc(9, 0.5, 2, "brightness", "{:.1f}", 42)
        sc(11, 0, 1, "spread", "{:.1f}", 36)
        sc(13, 0, 1, "wind_follow", "{:.1f}", 36)
        ttk.Button(f, text="✕", width=2, command=lambda: self.remove_instrument(ip)).grid(row=row, column=15, padx=2)

    @staticmethod
    def _safe_set(obj, attr, var) -> None:
        try:
            setattr(obj, attr, int(var.get()))
        except Exception:
            pass

    def add_instrument(self) -> None:
        kind = self.add_kind.get()
        ip = InstrumentParams.for_kind(kind)
        if kind == "sample":
            from tkinter import filedialog
            path = filedialog.askopenfilename(title="One-shot WAV sample", filetypes=[("WAV", "*.wav")])
            if not path:
                return
            ip.sample_path = path
            ip.sample_root_hz = self._ask_root_hz()
        self.p.soundscape.instruments.append(ip)
        self._build_instrument_rows()

    def _ask_root_hz(self) -> float:
        from tkinter import simpledialog
        v = simpledialog.askfloat("Sample pitch", "Pitch of the recording in Hz (e.g. 440 for A4):",
                                  initialvalue=440.0, minvalue=20.0, maxvalue=10000.0, parent=self.root)
        return v or 440.0

    def pick_sample(self, ip: InstrumentParams) -> None:
        from tkinter import filedialog
        path = filedialog.askopenfilename(title="One-shot WAV sample", filetypes=[("WAV", "*.wav")])
        if path:
            ip.sample_path = path
            ip.sample_root_hz = self._ask_root_hz()
            self._build_instrument_rows()

    def remove_instrument(self, ip: InstrumentParams) -> None:
        insts = self.p.soundscape.instruments
        if ip in insts:
            insts.remove(ip)
        self._build_instrument_rows()

    def load_builtin_preset(self) -> None:
        name = self.preset_var.get()
        if not name:
            return
        self.p.soundscape = soundscape_preset(name)
        self.p.mode = "soundscape"
        self.mode_var.set("soundscape")
        was_playing = self.is_playing()
        self._build_soundscape_tab()
        self.preset_var.set(name)
        if was_playing:
            self.restart()
        self.set_status(f"Loaded soundscape preset '{name}': {PRESET_DESCRIPTIONS[name]}")

    # ------------------------------------------------------------------
    # classic tab
    # ------------------------------------------------------------------
    def _build_classic_tab(self) -> None:
        tk, ttk = self.tk, self.ttk
        f = self.tab_classic
        self._clear(f)
        p = self.p
        ch = self.schedule_restart_if_classic

        left = ttk.Frame(f)
        left.pack(side="left", fill="y", anchor="n")
        right = ttk.Frame(f)
        right.pack(side="left", fill="both", expand=True, anchor="n")

        sp = ttk.LabelFrame(left, text="Tone spacing (Tass et al. 2019)", padding=6)
        sp.pack(fill="x", padx=6, pady=4)
        self._combo(sp, 0, "Method", METHODS, lambda: p.method, lambda v: setattr(p, "method", v), on_change=ch)
        self._entry(sp, 1, "Custom ratios (f/fT)", lambda: ",".join(f"{r:g}" for r in p.custom_ratios),
                    lambda v: setattr(p, "custom_ratios", [float(x) for x in v.split(",") if x.strip()]),
                    width=18, on_change=ch)
        self._scale(sp, 2, "Neighbour overlap (rdERB)", -0.5, 0.5, lambda: p.overlap,
                    lambda v: setattr(p, "overlap", v), on_change=ch)
        self._scale(sp, 3, "Tinnitus-band overlap", -0.5, 0.5, lambda: p.tinnitus_overlap,
                    lambda v: setattr(p, "tinnitus_overlap", v), on_change=ch)
        ttk.Label(sp, text="Audiogram (Hz:dB HL, e.g. 2000:10,4000:30,8000:45)").grid(
            row=4, column=0, columnspan=3, sticky="w", padx=4, pady=(6, 0))
        self._entry(sp, 5, "Both / left ear", lambda: format_audiogram(p.audiogram.left) if p.audiogram.left else "",
                    lambda v: self._set_audiogram("left", v), width=28, on_change=ch)
        self._entry(sp, 6, "Right ear (blank = same)", lambda: "" if p.audiogram.symmetric() else format_audiogram(p.audiogram.right),
                    lambda v: self._set_audiogram("right", v), width=28, on_change=ch)

        tm = ttk.LabelFrame(left, text="Timing", padding=6)
        tm.pack(fill="x", padx=6, pady=4)
        self._scale(tm, 0, "Cycle rate (Hz)", 0.5, 4, lambda: p.cycle_rate_hz,
                    lambda v: setattr(p, "cycle_rate_hz", v), on_change=ch)
        self._entry(tm, 1, "Tone length (ms, blank = auto)", lambda: "" if p.tone_ms is None else f"{p.tone_ms:g}",
                    lambda v: setattr(p, "tone_ms", None if not v.strip() else float(v)), width=8, on_change=ch)
        self._scale(tm, 2, "Ramp (ms)", 1, 50, lambda: p.ramp_ms, lambda v: setattr(p, "ramp_ms", v), "{:.0f}", on_change=ch)
        self._scale(tm, 3, "Cycles ON", 1, 10, lambda: p.cycles_on, lambda v: setattr(p, "cycles_on", int(round(v))), "{:.0f}", on_change=ch)
        self._scale(tm, 4, "Cycles OFF", 0, 10, lambda: p.cycles_off, lambda v: setattr(p, "cycles_off", int(round(v))), "{:.0f}", on_change=ch)
        self._scale(tm, 5, "Onset jitter (ms)", 0, 60, lambda: p.jitter_ms, lambda v: setattr(p, "jitter_ms", v), "{:.0f}", on_change=ch)
        self._check(tm, 6, "Randomise tone order", lambda: p.randomize, lambda v: setattr(p, "randomize", v), on_change=ch)
        self._check(tm, 7, "Avoid repeating the same order", lambda: p.no_repeat_order,
                    lambda v: setattr(p, "no_repeat_order", v), on_change=ch)
        self._check(tm, 8, "Independent random order per ear", lambda: p.independent_ears,
                    lambda v: setattr(p, "independent_ears", v), on_change=ch)

        lv = ttk.LabelFrame(right, text="Levels", padding=6)
        lv.pack(fill="x", padx=6, pady=4)
        self._scale(lv, 0, "Hearing-loss compensation", 0, 1, lambda: p.hl_compensation,
                    lambda v: setattr(p, "hl_compensation", v), on_change=ch)
        self._check(lv, 1, "Equal-loudness correction (ISO 226)", lambda: p.equal_loudness,
                    lambda v: setattr(p, "equal_loudness", v), on_change=ch)
        self._scale(lv, 2, "Loudness contour (phon)", 20, 80, lambda: p.phon, lambda v: setattr(p, "phon", v), "{:.0f}", on_change=ch)
        self._entry(lv, 3, "Per-tone trim (dB, comma separated)", lambda: ",".join(f"{x:g}" for x in p.tone_trim_db),
                    lambda v: setattr(p, "tone_trim_db", [float(x) for x in v.split(",") if x.strip()]),
                    width=18, on_change=ch)
        self._combo(lv, 4, "Channels", CHANNEL_MODES, lambda: p.channels, lambda v: setattr(p, "channels", v), on_change=ch)
        self._entry(lv, 5, "Random seed (blank = random)", lambda: "" if p.seed is None else str(p.seed),
                    lambda v: setattr(p, "seed", None if not v.strip() else int(v)), width=10, on_change=ch)

        pl = ttk.LabelFrame(right, text="Tone plan", padding=6)
        pl.pack(fill="both", expand=True, padx=6, pady=4)
        ttk.Button(pl, text="Show tone plan and levels", command=self.show_plan).pack(anchor="w")
        self.plan_text = tk.Text(pl, height=18, width=80, font=("TkFixedFont", 9))
        self.plan_text.pack(fill="both", expand=True, pady=4)
        self.show_plan()

    def _set_audiogram(self, ear: str, text: str) -> None:
        pts = parse_audiogram(text)
        if ear == "left":
            same = self.p.audiogram.symmetric()
            self.p.audiogram.left = dict(pts)
            if same:
                self.p.audiogram.right = dict(pts)
        else:
            self.p.audiogram.right = dict(pts) if pts else dict(self.p.audiogram.left)

    def show_plan(self) -> None:
        try:
            from .soundscape import make_synth
            self.p.validate()
            text = make_synth(self.p).summary()
        except (ValueError, RuntimeError) as e:
            text = f"error: {e}"
        self.plan_text.delete("1.0", "end")
        self.plan_text.insert("1.0", text)

    # ------------------------------------------------------------------
    # export tab
    # ------------------------------------------------------------------
    def _build_export_tab(self) -> None:
        tk, ttk = self.tk, self.ttk
        f = self.tab_export
        self._clear(f)
        p = self.p
        g = ttk.LabelFrame(f, text="Write a WAV or MP3 file", padding=8)
        g.pack(fill="x", padx=6, pady=6)
        self.dur_var = self._entry(g, 0, "Duration (e.g. 30m, 1h, 90s)", lambda: format_duration(p.duration_s),
                                   lambda v: setattr(p, "duration_s", parse_duration(v)), width=10)
        ttk.Label(g, text="Output file").grid(row=1, column=0, sticky="w", padx=4)
        self.out_var = tk.StringVar(value=default_filename(p, "mp3"))
        ttk.Entry(g, textvariable=self.out_var, width=48).grid(row=1, column=1, sticky="w")
        ttk.Button(g, text="Browse...", command=self.browse_out).grid(row=1, column=2, padx=4)
        self._scale(g, 2, "MP3 bitrate (kbit/s)", 64, 320, lambda: p.mp3_bitrate,
                    lambda v: setattr(p, "mp3_bitrate", int(round(v / 32) * 32)), "{:.0f}")
        self._scale(g, 3, "Fade in/out (s)", 0, 20, lambda: p.fade_s, lambda v: setattr(p, "fade_s", v), "{:.1f}")
        self._combo(g, 4, "Sample rate", ["44100", "48000", "96000"], lambda: str(p.sample_rate),
                    lambda v: setattr(p, "sample_rate", int(v)))
        b = ttk.Frame(g)
        b.grid(row=5, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.gen_btn = ttk.Button(b, text="Generate file", command=self.toggle_generate)
        self.gen_btn.pack(side="left")
        self.progress = ttk.Progressbar(b, length=360, mode="determinate", maximum=1000)
        self.progress.pack(side="left", padx=10)
        self.gen_lbl = ttk.Label(b, text="")
        self.gen_lbl.pack(side="left")
        ttk.Label(f, text="The file uses the current mode and all current settings. Long soundscapes "
                          "render at roughly 20-40x real time; a one hour file takes a few minutes.",
                  foreground="#555", wraplength=800).pack(anchor="w", padx=12)

    def browse_out(self) -> None:
        from tkinter import filedialog
        path = filedialog.asksaveasfilename(defaultextension=".mp3", initialfile=self.out_var.get(),
                                            filetypes=[("MP3", "*.mp3"), ("WAV", "*.wav")])
        if path:
            self.out_var.set(path)

    def toggle_generate(self) -> None:
        if self.gen_thread and self.gen_thread.is_alive():
            self.gen_stop.set()
            return
        try:
            self.p.duration_s = parse_duration(self.dur_var.get())
            self.p.validate()
        except (ValueError, Exception) as e:
            self.set_status(f"Cannot generate: {e}")
            return
        out = self.out_var.get().strip() or default_filename(self.p, "mp3")
        if not out.lower().endswith((".mp3", ".wav")):
            out += ".mp3"
        self.gen_stop.clear()
        self.progress["value"] = 0
        self.gen_btn.config(text="Cancel")
        self.gen_lbl.config(text="starting...")
        import copy
        p = copy.deepcopy(self.p)

        def worker():
            try:
                def prog(done, total):
                    self.post(lambda: self._gen_progress(done, total))
                generate(p, out, quiet=True, progress=prog, stop_event=self.gen_stop)
                msg = "Cancelled" if self.gen_stop.is_set() else f"Written: {out}"
            except Exception as e:  # pragma: no cover - shown in the GUI
                msg = f"Error: {e}"
            self.post(lambda: self._gen_done(msg))
        self.gen_thread = threading.Thread(target=worker, daemon=True)
        self.gen_thread.start()

    def _gen_progress(self, done: int, total: int) -> None:
        if self._closing:
            return
        self.progress["value"] = 1000 * done / max(1, total)
        self.gen_lbl.config(text=f"{100 * done / max(1, total):.0f}%")

    def _gen_done(self, msg: str) -> None:
        if self._closing:
            return
        self.gen_btn.config(text="Generate file")
        self.gen_lbl.config(text="")
        self.set_status(msg)

    # ------------------------------------------------------------------
    # top-bar actions
    # ------------------------------------------------------------------
    def apply_freq(self, *_) -> None:
        try:
            v = float(self.freq_var.get())
            if not 100 <= v <= 20000:
                raise ValueError("enter a frequency between 100 and 20000 Hz")
        except ValueError as e:
            self.set_status(f"Tinnitus frequency: {e}")
            return
        if v != self.p.tinnitus_hz:
            self.p.tinnitus_hz = v
            self.p.tone_trim_db = []
            self.out_var.set(default_filename(self.p, Path(self.out_var.get()).suffix.lstrip(".") or "mp3"))
            self.schedule_restart_if_classic()
            self.show_plan()

    def apply_mode(self) -> None:
        self.p.mode = self.mode_var.get()
        self.nb.select(self.tab_scape if self.p.mode == "soundscape" else self.tab_classic)
        self.out_var.set(default_filename(self.p, Path(self.out_var.get()).suffix.lstrip(".") or "mp3"))
        self.show_plan()
        if self.is_playing():
            self.restart()

    def apply_level(self, *_) -> None:
        v = float(self.level_var.get())
        self.p.level_dbfs = v
        self.level_lbl.config(text=f"{v:.0f}")
        self.schedule_restart_if_classic()

    def schedule_restart_if_classic(self) -> None:
        """Classic-mode settings are baked into the synthesizer: restart
        playback shortly after the last change."""
        if self.p.mode != "classic" or not self.is_playing():
            return
        if self._restart_job:
            self.root.after_cancel(self._restart_job)
        self._restart_job = self.root.after(700, self.restart)

    # ------------------------------------------------------------------
    # playback
    # ------------------------------------------------------------------
    def is_playing(self) -> bool:
        return bool(self.play_thread and self.play_thread.is_alive())

    def toggle_play(self) -> None:
        if self.is_playing():
            self.stop()
        else:
            self.start()

    def start(self) -> None:
        from .soundscape import make_synth
        from .player import play_stream
        try:
            self.p.validate()
            synth = make_synth(self.p)
        except (ValueError, RuntimeError) as e:
            self.set_status(f"Cannot play: {e}")
            return
        self.synth = synth
        self.stop_event = threading.Event()
        stop = self.stop_event
        self.play_btn.config(text="■  Stop")
        self.set_status("Preparing instruments..." if self.p.mode == "soundscape" else "Playing.")

        def worker():
            try:
                if hasattr(synth, "prewarm"):
                    synth.prewarm()
                self.post(lambda: self.set_status(
                    "Playing - every slider is live." if self.p.mode == "soundscape" else "Playing."))
                play_stream(synth, None, stop)
            except Exception as e:  # pragma: no cover
                self.post(lambda: self.set_status(f"Playback error: {e}"))
            finally:
                self.post(self._play_ended)
        self.play_thread = threading.Thread(target=worker, daemon=True)
        self.play_thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.play_thread:
            self.play_thread.join(timeout=2.0)
        self.play_thread = None
        self.play_btn.config(text="▶  Play")

    def restart(self) -> None:
        self._restart_job = None
        if self.is_playing():
            self.stop()
            self.start()

    def _play_ended(self) -> None:
        if self._closing:
            return
        if not self.is_playing():
            self.play_btn.config(text="▶  Play")
            self.activity.config(text="")

    def _tick(self) -> None:
        if self._closing:
            return
        while True:
            try:
                fn = self._events.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as e:  # pragma: no cover
                self.set_status(str(e))
        synth = self.synth
        if self.is_playing() and synth is not None and hasattr(synth, "recent"):
            recent = synth.recent[-6:]
            txt = "   ".join(f"{s.kind} {s.freq_hz:.0f} Hz" for s in recent)
            t = synth.now()
            self.activity.config(text=f"{int(t // 60):02d}:{int(t % 60):02d}   {txt}")
        elif self.is_playing() and synth is not None:
            self.activity.config(text="playing the classic aCR pattern")
        self.root.after(250, self._tick)

    # ------------------------------------------------------------------
    # files
    # ------------------------------------------------------------------
    def load_preset(self) -> None:
        from tkinter import filedialog
        path = filedialog.askopenfilename(title="Load settings", filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            p = Params.load(path)
        except Exception as e:
            self.set_status(f"Could not load {path}: {e}")
            return
        was_playing = self.is_playing()
        if was_playing:
            self.stop()
        self.p = p
        self.freq_var.set(f"{p.tinnitus_hz:g}")
        self.mode_var.set(p.mode)
        self.level_var.set(p.level_dbfs)
        self._build_soundscape_tab()
        self._build_classic_tab()
        self._build_export_tab()
        self.set_status(f"Loaded {path}")
        if was_playing:
            self.start()

    def save_preset(self) -> None:
        from tkinter import filedialog
        path = filedialog.asksaveasfilename(title="Save settings", defaultextension=".json",
                                            initialfile="acr_settings.json", filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            self.p.duration_s = parse_duration(self.dur_var.get())
        except ValueError:
            pass
        self.p.save(path)
        self.set_status(f"Saved {path}")

    def about(self) -> None:
        from tkinter import messagebox
        from . import __version__
        messagebox.showinfo("FreeTinnitusACR",
                            f"FreeTinnitusACR {__version__}\n\nAcoustic coordinated reset (aCR) pattern "
                            "generator with ERB-based tone spacing (Tass, Silchenko & Popelka 2019) and a "
                            "musical soundscape mode.\n\n" + DISCLAIMER + "\n\nMIT licence.")

    def on_close(self) -> None:
        self._closing = True
        try:
            self.gen_stop.set()
            if self.is_playing():
                self.stop()
        finally:
            self.root.destroy()
