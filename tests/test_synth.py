import math
import wave
from pathlib import Path

import numpy as np
import pytest

from tinnitus_acr.params import Params, Audiogram, parse_audiogram
from tinnitus_acr.synth import PatternSynth, build_ear_setups
from tinnitus_acr.export import write_wav, write_mp3
from tinnitus_acr.levels import iso226_spl, tone_gains_db
from tinnitus_acr.cli import main, parse_duration, format_duration


def _params(**kw):
    p = Params(tinnitus_hz=6000, duration_s=10, seed=1, fade_s=0)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def test_timing_structure():
    p = _params()
    s = PatternSynth(p)
    assert s.cycle_samples == round(44100 / 1.5)
    assert s.block_samples == 5 * s.cycle_samples
    events = s.schedule_block(0)
    # 3 ON cycles x 4 tones x 2 channels
    assert len(events) == 3 * 4 * 2
    for c in range(3):
        left = sorted(e["tone"] for e in events if e["cycle"] == c and e["channel"] == 0)
        assert left == [0, 1, 2, 3]  # every tone exactly once per cycle
    # OFF cycles are silent
    block = next(s.blocks(None))
    off = block[3 * s.cycle_samples:]
    assert np.abs(off).max() == 0
    assert np.abs(block[: 3 * s.cycle_samples]).max() > 0


def test_peak_level_and_duration():
    p = _params(level_dbfs=-12, duration_s=7.0)
    s = PatternSynth(p)
    blocks = list(s.blocks(7.0))
    audio = np.concatenate(blocks)
    assert len(audio) == round(7.0 * 44100)
    peak = np.abs(audio).max()
    assert 20 * math.log10(peak) == pytest.approx(-12, abs=0.3)


def test_random_order_changes_between_cycles():
    s = PatternSynth(_params(seed=3))
    ev = s.schedule_block(0) + s.schedule_block(1)
    orders = []
    for c in range(6):
        orders.append(tuple(e["tone"] for e in ev if e["cycle"] == c % 3 and e["channel"] == 0
                            and ev.index(e) // 24 == c // 3))
    assert len(set(orders)) > 1
    for a, b in zip(orders, orders[1:]):
        assert a != b  # no_repeat_order


def test_fixed_order():
    s = PatternSynth(_params(randomize=False))
    ev = s.schedule_block(0)
    assert [e["tone"] for e in ev if e["cycle"] == 0 and e["channel"] == 0] == [0, 1, 2, 3]


def test_mono_and_asymmetric_audiogram():
    p = _params(channels="mono")
    assert PatternSynth(p).n_channels == 1
    p = _params(audiogram=Audiogram({}, {4000: 30, 8000: 40}))
    setups = build_ear_setups(p)
    assert setups["left"].plan.frequencies != setups["right"].plan.frequencies
    assert max(setups["right"].amplitudes) == pytest.approx(10 ** (-20 / 20))


def test_validation_errors():
    assert _params().effective_tone_ms() == pytest.approx(150.0)
    assert _params(method="centered").effective_tone_ms() == pytest.approx(120.0)
    with pytest.raises(ValueError):
        _params(tone_ms=500).validate()          # longer than the 166 ms slot
    with pytest.raises(ValueError):
        _params(tinnitus_hz=15000).validate()    # beyond Nyquist at 44.1 kHz
    _params(tinnitus_hz=15000, sample_rate=96000).validate()
    with pytest.raises(ValueError):
        _params(tone_trim_db=[0, 0]).validate()


def test_levels():
    # ISO 226: at 40 phon, 4 kHz needs less SPL than 1 kHz, 100 Hz needs more
    assert iso226_spl(1000, 40) == pytest.approx(40, abs=0.5)
    assert iso226_spl(4000, 40) < 40 < iso226_spl(100, 40)
    g = tone_gains_db([1000, 4000], lambda f: 20.0 if f > 2000 else 0.0,
                      hl_compensation=1.0, equal_loudness=False)
    assert g == [0.0, 20.0]
    g = tone_gains_db([1000, 4000], None, equal_loudness=False, trim_db=[-3, 2])
    assert g == [-3, 2]


def test_wav_and_mp3_export(tmp_path: Path):
    p = _params(duration_s=3)
    s = PatternSynth(p)
    wav = write_wav(tmp_path / "t.wav", s.blocks(3), 44100, 2)
    with wave.open(str(wav)) as w:
        assert w.getnchannels() == 2 and w.getframerate() == 44100
        assert w.getnframes() == 3 * 44100
    s = PatternSynth(p)
    mp3 = write_mp3(tmp_path / "t.mp3", s.blocks(3), 44100, 2, bitrate=128)
    data = mp3.read_bytes()
    assert len(data) > 20000
    assert data[:3] == b"ID3" or data[0] == 0xFF


def test_params_roundtrip(tmp_path: Path):
    p = _params(audiogram=Audiogram({1000: 5, 4000: 30}, {1000: 5, 4000: 30}))
    f = tmp_path / "p.json"
    p.save(f)
    q = Params.load(f)
    assert q == p
    assert parse_audiogram("1000:5, 4000:30") == {1000: 5, 4000: 30}


def test_cli(tmp_path: Path, capsys):
    assert parse_duration("1h30m") == 5400 and parse_duration("2:30") == 150
    assert format_duration(5400) == "1h30m"
    out = tmp_path / "x.wav"
    rc = main(["generate", "-t", "5000", "-d", "2s", "-o", str(out), "-q", "--seed", "1",
               "--audiogram", "4000:20,8000:40", "--method", "centered"])
    assert rc == 0 and out.exists()
    rc = main(["info", "-t", "5000", "--overlap", "0.25"])
    assert rc == 0
    assert "enclosing" in capsys.readouterr().out
    assert main(["info", "-t", "5000", "--tone-ms", "999"]) == 2
