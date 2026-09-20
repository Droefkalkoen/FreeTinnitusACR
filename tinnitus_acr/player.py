"""Live playback.

Preferred backend: ``sounddevice`` (PortAudio) - streams endlessly from the
synthesizer.  Fallback: render to a temporary WAV and hand it to the system
player (aplay/paplay on Linux, afplay on macOS, PowerShell on Windows).
"""
from __future__ import annotations

import os
import platform
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

import numpy as np

from .export import write_wav
from .synth import PatternSynth


def have_sounddevice() -> bool:
    try:
        import sounddevice  # noqa: F401
        return True
    except Exception:
        return False


def play_stream(synth, seconds: Optional[float] = None,
                stop_event: Optional[threading.Event] = None) -> None:
    """Stream the pattern to the default output device until ``seconds``
    elapse, ``stop_event`` is set, or Ctrl-C."""
    import sounddevice as sd

    q: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=8)
    stop_event = stop_event or threading.Event()
    finished = threading.Event()

    def producer():
        try:
            for block in synth.blocks(seconds):
                # split into ~100 ms pieces so the stream reacts quickly
                step = max(1024, synth.sr // 10)
                for i in range(0, len(block), step):
                    if stop_event.is_set():
                        return
                    q.put(block[i:i + step])
        finally:
            finished.set()

    threading.Thread(target=producer, daemon=True).start()
    pending = np.zeros((0, synth.n_channels), dtype=np.float32)

    def callback(outdata, frames, time_info, status):
        nonlocal pending
        while len(pending) < frames:
            try:
                pending = np.concatenate([pending, q.get(timeout=0.5)])
            except queue.Empty:
                if finished.is_set() or stop_event.is_set():
                    outdata[:] = 0
                    outdata[: len(pending)] = pending
                    pending = pending[:0]
                    raise sd.CallbackStop
                break
        n = min(frames, len(pending))
        outdata[:n] = pending[:n]
        if n < frames:
            outdata[n:] = 0
        pending = pending[n:]

    done = threading.Event()
    with sd.OutputStream(samplerate=synth.sr, channels=synth.n_channels,
                         dtype="float32", callback=callback, finished_callback=done.set):
        try:
            while not done.is_set() and not stop_event.is_set():
                time.sleep(0.1)
        except KeyboardInterrupt:
            stop_event.set()


def _system_player_cmd(path: Path) -> Optional[list]:
    system = platform.system()
    if system == "Darwin" and shutil.which("afplay"):
        return ["afplay", str(path)]
    if system == "Windows":
        return ["powershell", "-c",
                f"(New-Object Media.SoundPlayer '{path}').PlaySync();"]
    for cand in ("paplay", "aplay", "ffplay", "play", "mpv"):
        if shutil.which(cand):
            if cand == "ffplay":
                return ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(path)]
            if cand == "mpv":
                return ["mpv", "--no-video", "--really-quiet", str(path)]
            return [cand, str(path)]
    return None


def play_fallback(synth, seconds: float) -> None:
    """Render ``seconds`` of audio to a temp WAV and play it with the OS."""
    tmp = Path(tempfile.mkdtemp(prefix="acr_")) / "acr_preview.wav"
    total = int(seconds * synth.sr)
    write_wav(tmp, synth.blocks(seconds), synth.sr, synth.n_channels, total)
    cmd = _system_player_cmd(tmp)
    if cmd is None:
        raise RuntimeError(
            "No audio backend found. Install live playback with\n"
            "    pip install sounddevice\n"
            "(on Debian/Ubuntu also: sudo apt install libportaudio2)\n"
            f"The preview file was written to {tmp}")
    try:
        subprocess.run(cmd, check=False)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def play(synth, seconds: Optional[float] = None,
         stop_event: Optional[threading.Event] = None) -> None:
    """Play any synthesizer that offers ``blocks()``, ``sr`` and ``n_channels``."""
    if hasattr(synth, "prewarm"):
        synth.prewarm()
    if have_sounddevice():
        play_stream(synth, seconds, stop_event)
        return
    if stop_event is None:
        print("sounddevice/PortAudio not available - using system player fallback "
              "(pip install sounddevice for endless live playback).", file=sys.stderr)
    play_fallback(synth, seconds or 60.0)
