import json
import math
import wave
from pathlib import Path

import numpy as np
import pytest

from tinnitus_acr.params import Params
from tinnitus_acr.instruments import INSTRUMENTS, SampleInstrument, get_instrument, load_wav_mono
from tinnitus_acr.scales import SCALES, snap_ratio, snap_ratios, degree_ratio, describe
from tinnitus_acr.reverb import synth_impulse_response, PartitionedConvolver
from tinnitus_acr.noise import SpectralNoise, SlowModulator, band_shape
from tinnitus_acr.soundscape_params import (SoundscapeParams, InstrumentParams, NoiseParams,
                                            PRESETS, preset)
from tinnitus_acr.soundscape import SoundscapeSynth, make_synth, soft_clip, BLOCK
from tinnitus_acr.synth import PatternSynth
from tinnitus_acr.cli import main, parse_instruments

SR = 44100


def _params(**kw) -> Params:
    p = Params(tinnitus_hz=6000, duration_s=6, seed=1, fade_s=0, mode="soundscape")
    for k, v in kw.items():
        setattr(p, k, v)
    return p


# ---------------------------------------------------------------------------
# instruments
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", list(INSTRUMENTS))
def test_modal_instruments_render(name):
    inst = INSTRUMENTS[name]
    w = inst.render(1500.0, SR, rng=np.random.default_rng(3))
    assert w.dtype == np.float32
    assert np.abs(w).max() == pytest.approx(1.0, abs=1e-3)
    assert not np.isnan(w).any()
    assert len(w) >= 0.05 * SR
    # rings out: the last 5 % is much quieter than the first 5 %
    n = len(w) // 20
    assert np.abs(w[-n:]).max() < 0.2 * np.abs(w[:n]).max()


def test_partials_above_nyquist_are_dropped():
    # 19 kHz fundamental: only the fundamental stays below 0.45 * sr
    w = INSTRUMENTS["chime"].render(19000.0, SR)
    spec = np.abs(np.fft.rfft(w[: SR // 2]))
    f = np.fft.rfftfreq(SR // 2, 1 / SR)
    assert spec[f > 20500].max() < 0.02 * spec.max()


def test_decay_and_brightness_change_the_note():
    inst = INSTRUMENTS["bell"]
    short = inst.render(1000.0, SR, decay=0.5)
    long = inst.render(1000.0, SR, decay=1.0)
    assert len(short) < len(long)
    dark = inst.render(1000.0, SR, brightness=0.5)
    bright = inst.render(1000.0, SR, brightness=2.0)

    def hf_ratio(w):
        spec = np.abs(np.fft.rfft(w[: SR // 4])) ** 2
        f = np.fft.rfftfreq(SR // 4, 1 / SR)
        return spec[f > 2500].sum() / spec.sum()
    assert hf_ratio(bright) > hf_ratio(dark)


def test_sample_instrument(tmp_path: Path):
    # a 440 Hz decaying sine, 24-bit stereo WAV
    t = np.arange(SR) / SR
    sig = np.sin(2 * math.pi * 440 * t) * np.exp(-t * 3)
    ints = (sig * (2 ** 23 - 1)).astype(np.int32)
    b = np.zeros((SR, 2, 3), dtype=np.uint8)
    for ch in range(2):
        b[:, ch, 0] = ints & 0xFF
        b[:, ch, 1] = (ints >> 8) & 0xFF
        b[:, ch, 2] = (ints >> 16) & 0xFF
    path = tmp_path / "bowl.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(3)
        w.setframerate(SR)
        w.writeframes(b.tobytes())
    data, sr = load_wav_mono(path)
    assert sr == SR and len(data) == SR
    assert np.abs(data - sig).max() < 1e-5
    inst = get_instrument("sample", str(path), 440.0)
    assert isinstance(inst, SampleInstrument)
    w = inst.render(880.0, SR)            # one octave up -> half as long
    assert len(w) == pytest.approx(SR / 2, abs=2)
    spec = np.abs(np.fft.rfft(w))
    peak_hz = np.fft.rfftfreq(len(w), 1 / SR)[np.argmax(spec)]
    assert peak_hz == pytest.approx(880, abs=5)
    with pytest.raises(ValueError):
        get_instrument("sample")
    with pytest.raises(ValueError):
        get_instrument("banjo")


def test_scales():
    assert snap_ratio(1.0, "pentatonic_major") == pytest.approx(1.0)
    assert snap_ratio(2.0, "pentatonic_major") == pytest.approx(2.0)
    assert snap_ratio(1.49, "pentatonic_major") == pytest.approx(2 ** (7 / 12))     # fifth
    assert snap_ratio(0.51, "major") == pytest.approx(0.5)
    assert snap_ratio(1.49, "major", just=True) == pytest.approx(1.5)
    assert snap_ratio(1.22, "dorian") == pytest.approx(2 ** (3 / 12))              # minor third
    assert snap_ratio(1.26, "major") == pytest.approx(2 ** (4 / 12))               # major third
    # collisions are spread to neighbouring degrees, order and count are kept
    r = snap_ratios([0.79, 0.81, 1.19, 1.21], "hirajoshi")
    assert len(set(r)) == 4 and r == sorted(r)
    assert snap_ratios([0.8, 1.25], "none") == [0.8, 1.25]
    for name in SCALES:
        rs = snap_ratios([0.672, 0.813, 1.243, 1.551], name, just=(name == "minor"))
        assert len(rs) == 4 and rs == sorted(rs)
        assert "root" in describe(name) or name == "none"
    assert degree_ratio(12) == 2.0 and degree_ratio(-12, just=True) == 0.5
    with pytest.raises(ValueError):
        snap_ratios([1.0], "klingon")


# ---------------------------------------------------------------------------
# reverb and noise
# ---------------------------------------------------------------------------
def test_convolver_reproduces_impulse_response():
    ir = synth_impulse_response(SR, rt60=1.0, damping=0.5, seed=1)
    assert ir.shape[1] == 2
    assert np.sum(ir[:, 0] ** 2) == pytest.approx(1.0, rel=1e-3)
    conv = PartitionedConvolver(ir, 1024)
    x = np.zeros((1024, 2), np.float32)
    x[0] = 1.0
    out = [conv.process(x)]
    for _ in range(len(ir) // 1024 + 2):
        out.append(conv.process(np.zeros((1024, 2), np.float32)))
    y = np.concatenate(out)
    assert np.abs(y[: len(ir)] - ir).max() < 1e-5
    assert np.abs(y[len(ir):]).max() < 1e-6


def test_reverb_damping_shortens_highs():
    bright = synth_impulse_response(SR, rt60=2.0, damping=0.0, seed=1)[:, 0]
    damped = synth_impulse_response(SR, rt60=2.0, damping=1.0, seed=1)[:, 0]

    def hf_energy_late(ir):
        seg = ir[SR: SR + SR // 2]
        spec = np.abs(np.fft.rfft(seg)) ** 2
        f = np.fft.rfftfreq(len(seg), 1 / SR)
        return spec[f > 4000].sum() / spec.sum()
    assert hf_energy_late(damped) < hf_energy_late(bright)


def test_noise_level_band_and_notch():
    sn = SpectralNoise(SR, 4096, seed=1)
    x = np.concatenate([sn.next_block("pink", 0.1, "band", 6000, 1.0) for _ in range(30)])[4096 * 3:]
    assert x.shape[1] == 2
    assert np.sqrt(np.mean(x ** 2)) == pytest.approx(0.1, rel=0.1)
    spec = np.abs(np.fft.rfft(x[:, 0])) ** 2
    f = np.fft.rfftfreq(len(x), 1 / SR)
    inside = spec[(f > 4243) & (f < 8485)].sum()
    assert inside / spec.sum() > 0.7
    sn = SpectralNoise(SR, 4096, seed=1)
    x = np.concatenate([sn.next_block("pink", 0.1, "notch", 6000, 1.0) for _ in range(30)])[4096 * 3:]
    spec = np.abs(np.fft.rfft(x[:, 0])) ** 2
    assert spec[(f > 5800) & (f < 6200)].sum() < 0.01 * spec[(f > 2000) & (f < 3000)].sum()
    silent = SpectralNoise(SR, 4096).next_block("none", 0.1)
    assert np.abs(silent).max() == 0
    assert band_shape(np.array([6000.0]), "band", 6000, 1.0)[0] == pytest.approx(1.0)


def test_slow_modulator_bounded_and_deterministic():
    a = SlowModulator(10.0, seed=5)
    b = SlowModulator(10.0, seed=5)
    vals = [a.value(t * 0.7) for t in range(200)]
    assert all(-1.0 <= v <= 1.0 for v in vals)
    assert max(vals) > 0.5 and min(vals) < -0.5
    assert [b.value(t * 0.7) for t in range(200)] == vals
    assert 0.0 <= a.unipolar(3.0) <= 1.0


def test_soft_clip_limits_peaks():
    x = np.linspace(-3, 3, 1001, dtype=np.float32)
    y = soft_clip(x)
    assert np.abs(y).max() < 0.99
    assert np.allclose(y[np.abs(x) <= 0.6], x[np.abs(x) <= 0.6])
    assert np.all(np.diff(y) >= 0)


# ---------------------------------------------------------------------------
# soundscape engine
# ---------------------------------------------------------------------------
def test_soundscape_blocks_and_determinism():
    p = _params()
    s = SoundscapeSynth(p)
    audio = np.concatenate(list(s.blocks(6.0)))
    assert audio.shape == (6 * SR, 2)
    assert audio.dtype == np.float32
    assert not np.isnan(audio).any()
    assert 0.01 < np.abs(audio).max() < 1.0
    assert len(s.recent) > 0
    kinds = {k.kind for k in s.recent}
    assert kinds & {"bowl", "crystal", "bell", "chime"}
    again = np.concatenate(list(SoundscapeSynth(_params()).blocks(6.0)))
    assert np.array_equal(audio, again)
    assert not np.array_equal(audio, np.concatenate(list(SoundscapeSynth(_params(seed=2)).blocks(6.0))))


def test_cr_rhythm_strikes_follow_pattern_timing():
    p = _params(cycles_off=0)
    p.soundscape.evolution = 0.0
    p.soundscape.instruments = [InstrumentParams.for_kind("chime", incidence=1.0, wind_follow=0.0)]
    p.soundscape.noise.color = "none"
    s = SoundscapeSynth(p)
    list(s.blocks(4.0))
    pat = PatternSynth(_params(cycles_off=0, mode="classic"))
    slot = pat.slot_samples / SR
    times = [k.time_s for k in s.recent]
    # one strike per CR slot (every 166.7 ms) with incidence 1
    assert len(times) >= 3.5 / slot - 2
    for t in times:
        assert abs(t / slot - round(t / slot)) < 0.02
    assert {round(k.freq_hz) for k in s.recent} == {round(f) for f in s.pitches}


def test_free_rhythm_rate_and_permutation():
    p = _params(duration_s=60)
    p.soundscape.rhythm = "free"
    p.soundscape.free_rate_per_min = 120
    p.soundscape.evolution = 0.0
    p.soundscape.instruments = [InstrumentParams.for_kind("chime", incidence=1.0, wind_follow=0.0)]
    p.soundscape.noise.color = "none"
    s = SoundscapeSynth(p)
    for _ in range(int(60 * SR / BLOCK)):
        s._render_block()
    n = len([r for r in s.recent])           # recent keeps the last 64 only
    assert n == 64
    # every 4 consecutive strikes cover all 4 pitches (random permutations)
    freqs = [round(r.freq_hz) for r in s.recent]
    first_full = next(i for i in range(4) if len(set(freqs[i:i + 4])) == 4)
    for i in range(first_full, 60, 4):
        assert len(set(freqs[i:i + 4])) == 4


def test_incidence_zero_and_disabled_instruments_are_silent():
    p = _params()
    p.soundscape.noise.color = "none"
    p.soundscape.reverb.mix = 0.0
    for ip in p.soundscape.instruments:
        ip.incidence = 0.0
    audio = np.concatenate(list(SoundscapeSynth(p).blocks(3.0)))
    assert np.abs(audio).max() == 0
    p = _params()
    p.soundscape.noise.color = "none"
    for ip in p.soundscape.instruments:
        ip.enabled = False
    audio = np.concatenate(list(SoundscapeSynth(p).blocks(3.0)))
    assert np.abs(audio).max() == 0


def test_evolution_changes_presence_over_time():
    p = _params()
    p.soundscape.evolution = 1.0
    p.soundscape.evolution_period_s = 60
    s = SoundscapeSynth(p)
    vals = [s.presence(0, t) for t in range(0, 300, 5)]
    assert min(vals) < 0.2 and max(vals) > 0.8
    p.soundscape.evolution = 0.0
    assert s.presence(0, 42.0) == 1.0


def test_live_parameter_changes_are_picked_up():
    p = _params()
    s = SoundscapeSynth(p)
    list(s.blocks(1.0))
    old = list(s.pitches)
    p.tinnitus_hz = 4000
    p.soundscape.reverb.time_s = 1.0
    s._render_block()
    assert s.pitches != old
    assert s.conv is not None and s.conv.n_part < 20
    assert s.instrument_pitch(0, s.pitches[0]) == pytest.approx(s.pitches[0] / 4)
    p.soundscape.scale = "pentatonic_major"
    s._render_block()
    f = s.instrument_pitch(0, s.pitches[2])
    cents = 1200 * math.log2(f / (4000 / 4))
    assert abs(cents % 100) < 1e-6
    assert "pentatonic_major" in s.summary()
    # old settings files with snap_to_scale still load
    d = p.to_dict()
    d["soundscape"].pop("scale")
    d["soundscape"]["snap_to_scale"] = True
    assert Params.from_dict(d).soundscape.scale == "pentatonic_major"


def test_low_tinnitus_keeps_fundamentals_audible():
    p = _params(tinnitus_hz=300)
    s = SoundscapeSynth(p)
    for i in range(len(p.soundscape.instruments)):
        fs = [s.instrument_pitch(i, f) for f in s.pitches]
        assert min(fs) >= 80.0 and fs == sorted(fs) and len(set(fs)) == 4
        # intervals are those of the CR pitches (same octave shift for all)
        assert fs[1] / fs[0] == pytest.approx(s.pitches[1] / s.pitches[0])
    audio = np.concatenate(list(s.blocks(2.0)))
    assert not np.isnan(audio).any() and np.abs(audio).max() > 0.01


def test_tone_blend_and_noise_only():
    p = _params()
    p.soundscape = preset("still")
    p.soundscape.tone_level_db = -6.0
    s = SoundscapeSynth(p)
    audio = np.concatenate(list(s.blocks(3.0)))
    assert np.abs(audio).max() > 0.01
    p = _params()
    p.soundscape = preset("still")
    audio = np.concatenate(list(SoundscapeSynth(p).blocks(3.0)))
    rms = np.sqrt(np.mean(audio ** 2))
    # -6 dB noise below a -20 dBFS master, swelling +-5 dB
    assert -40 < 20 * math.log10(rms) < -18


def test_noise_band_follows_tinnitus_frequency():
    p = _params(tinnitus_hz=3000)
    p.soundscape = preset("still")
    p.soundscape.noise.swell_oct = 0.0
    p.soundscape.noise.swell_db = 0.0
    p.soundscape.noise.width_oct = 0.5
    audio = np.concatenate(list(SoundscapeSynth(p).blocks(4.0)))[SR:]
    spec = np.abs(np.fft.rfft(audio[:, 0])) ** 2
    f = np.fft.rfftfreq(len(audio), 1 / SR)
    peak = f[np.argmax(spec)]
    assert 2500 < peak < 3600


@pytest.mark.parametrize("name", list(PRESETS))
def test_presets_render(name):
    p = _params()
    p.soundscape = preset(name)
    p.validate()
    s = SoundscapeSynth(p)
    audio = np.concatenate(list(s.blocks(2.0)))
    assert not np.isnan(audio).any()
    assert "Soundscape" in s.summary()
    with pytest.raises(ValueError):
        preset("nope")


@pytest.mark.parametrize("name", list(PRESETS))
@pytest.mark.parametrize("tinnitus_hz", [500, 2000, 6000, 10000])
def test_preset_scales_stay_near_cr_pitches(name, tinnitus_hz):
    # a scale may move a CR pitch by less than a whole tone, but never onto the tinnitus tone
    p = _params(tinnitus_hz=tinnitus_hz)
    p.soundscape = preset(name)
    s = SoundscapeSynth(p)
    for f in s.pitches:
        g = s.scaled_pitch(f)
        assert abs(1200 * math.log2(g / f)) < 200
        assert abs(1200 * math.log2(g / tinnitus_hz)) > 50


def test_soundscape_validation():
    p = _params()
    p.soundscape.instruments[0].incidence = 2.0
    with pytest.raises(ValueError):
        p.validate()
    p = _params()
    p.soundscape.noise.color = "purple"
    with pytest.raises(ValueError):
        p.validate()
    p = _params()
    p.soundscape.reverb.mix = 1.5
    with pytest.raises(ValueError):
        p.validate()
    p = _params(mode="dance")
    with pytest.raises(ValueError):
        p.validate()


def test_params_json_roundtrip_with_soundscape(tmp_path: Path):
    p = _params()
    p.soundscape = preset("chimes")
    p.soundscape.instruments.append(InstrumentParams.for_kind("sample", sample_path="x.wav",
                                                              sample_root_hz=220))
    f = tmp_path / "s.json"
    p.save(f)
    q = Params.load(f)
    assert q == p
    d = json.loads(f.read_text())
    assert d["mode"] == "soundscape" and d["soundscape"]["noise"]["color"] == "pink"
    # old presets without a soundscape section still load
    del d["soundscape"]
    del d["mode"]
    r = Params.from_dict(d)
    assert r.mode == "classic" and isinstance(r.soundscape, SoundscapeParams)
    d["soundscape"] = {"noise": {"colour": "pink"}}
    with pytest.raises(ValueError):
        Params.from_dict(d)


def test_make_synth_and_cli(tmp_path: Path, capsys):
    assert isinstance(make_synth(_params(mode="classic")), PatternSynth)
    assert isinstance(make_synth(_params()), SoundscapeSynth)
    out = tmp_path / "s.wav"
    rc = main(["generate", "-t", "5000", "-d", "2s", "-o", str(out), "-q", "--seed", "1",
               "--soundscape", "temple", "--noise", "pink", "--reverb", "0.2",
               "--instruments", "bowl:0.3:-3:-2,chime:0.5", "--rhythm", "free", "--rate", "60"])
    assert rc == 0 and out.exists()
    with wave.open(str(out)) as w:
        assert w.getnchannels() == 2 and w.getnframes() == 2 * SR
    rc = main(["info", "-t", "5000", "-s"])
    assert rc == 0
    text = capsys.readouterr().out
    assert "Soundscape" in text and "bowl" in text
    insts = parse_instruments("bell:0.2:-6:-1, crystal")
    assert insts[0].kind == "bell" and insts[0].incidence == 0.2 and insts[0].octave == -1
    assert insts[1].kind == "crystal"
    # soundscape flags alone switch the mode on
    rc = main(["info", "-t", "5000", "--noise-level", "-20"])
    assert rc == 0 and "Soundscape" in capsys.readouterr().out
