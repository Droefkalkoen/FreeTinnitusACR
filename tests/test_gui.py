"""Smoke test of the tkinter GUI.  Skipped when no display / tkinter is available."""
import os
import time

import pytest

from tinnitus_acr.params import Params


def _tk_root():
    try:
        import tkinter as tk
    except ImportError:
        pytest.skip("tkinter not available")
    try:
        root = tk.Tk()
    except Exception as e:  # no display
        pytest.skip(f"no display for tkinter: {e}")
    return root


def test_gui_builds_and_drives_controls(tmp_path):
    root = _tk_root()
    from tinnitus_acr.gui import App
    p = Params(tinnitus_hz=6000, mode="soundscape", duration_s=1, seed=1, fade_s=0)
    app = App(root, p)
    root.update()
    # built-in preset
    app.preset_var.set("chimes")
    app.load_builtin_preset()
    assert app.p.soundscape.instruments[0].kind == "chime"
    # top bar
    app.freq_var.set("4500")
    app.apply_freq()
    assert app.p.tinnitus_hz == 4500
    app.level_var.set(-15)
    root.update()
    assert app.p.level_dbfs == -15
    # instruments
    app.add_kind.set("bowl")
    app.add_instrument()
    assert app.p.soundscape.instruments[-1].kind == "bowl"
    app.remove_instrument(app.p.soundscape.instruments[-1])
    assert len(app.p.soundscape.instruments) == 3
    app.blend_var.set(True)
    app._apply_blend()
    assert app.p.soundscape.tone_level_db == -12.0
    # classic tab
    app.mode_var.set("classic")
    app.apply_mode()
    root.update()
    assert "Tinnitus tone" in app.plan_text.get("1.0", "end")
    app.mode_var.set("soundscape")
    app.apply_mode()
    # export through the GUI (runs in a worker thread, progress via the event queue)
    out = tmp_path / "gui.wav"
    app.dur_var.set("1s")
    app.out_var.set(str(out))
    app.toggle_generate()
    t0 = time.time()
    while app.gen_thread.is_alive() and time.time() - t0 < 60:
        root.update()
        time.sleep(0.02)
    for _ in range(30):
        root.update()
        time.sleep(0.01)
    assert out.exists() and out.stat().st_size > 100000
    assert "Written" in app.status.cget("text")
    # settings roundtrip
    f = tmp_path / "settings.json"
    app.p.save(f)
    assert Params.load(f).mode == "soundscape"
    app.on_close()


def test_run_gui_without_tk(monkeypatch, capsys):
    import builtins
    import tinnitus_acr.gui as gui
    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name.startswith("tkinter"):
            raise ImportError("no tkinter")
        return real_import(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert gui.run_gui(Params()) == 1
    assert "python3-tk" in capsys.readouterr().err
