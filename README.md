# FreeTinnitusACR

A free, open-source generator for **acoustic coordinated reset (aCR)** tinnitus
stimulation patterns. It plays the pattern live and writes WAV or MP3 files
of any length, using the perceptually relevant, ERB-based tone spacing from

> Tass P.A., Silchenko A.N., Popelka G.R. (2019). *Acoustic coordinated reset
> therapy for tinnitus with perceptually relevant frequency spacing and
> levels.* Scientific Reports 9:13607.
> <https://www.nature.com/articles/s41598-019-49945-w>

> **This is not a medical device and not medical advice.** It is a research /
> self-experimentation tool. Talk to an audiologist or ENT doctor about
> tinnitus, get a proper audiogram and pitch match, and keep the volume low.
> Stop if the sounds are unpleasant or your tinnitus gets worse.

Two modes share the same CR tone plan:

* **Classic aCR** - the pure-tone protocol of the clinical studies.
* **Musical soundscape** - the same CR pitches played by singing bowls,
  crystal bowls, temple bells and wind chimes in a reverberant hall, over
  pink/brown noise that is shaped around your tinnitus frequency and slowly
  swells like waves or wind. Instruments come and go like an ever-evolving
  generative track, and every knob can be turned while it plays.

Both are available from a **GUI**, an interactive text menu and the command
line.

## Quick start

```bash
pip install .            # numpy + lameenc (MP3 encoder) are installed automatically
pip install sounddevice  # optional: live playback (Linux also: sudo apt install libportaudio2)

acr gui                  # graphical interface (or: acr-gui)
acr                      # interactive text menu - just enter your tinnitus frequency
```

Or straight from the command line:

```bash
acr generate -t 6000 -d 1h                 # 1 hour MP3, tinnitus at 6 kHz
acr generate -t 6000 -d 30m -o acr.wav     # WAV instead
acr play -t 6000                           # play live (Ctrl-C stops)
acr info -t 6000                           # just show the tone plan and levels

acr generate -t 6000 -d 1h --soundscape    # 1 hour musical soundscape ("zen" preset)
acr play -t 6000 -s chimes                 # wind chimes in gusts, live
acr info -t 6000 -s temple                 # show what the soundscape would do
```

`python -m tinnitus_acr ...` works the same if the `acr` command is not on
your PATH. The GUI needs tkinter, which ships with Python on Windows and
macOS; on Debian/Ubuntu install it with `sudo apt install python3-tk`.

## What it generates

The classic aCR protocol (Tass et al. 2012, used unchanged in the 2019 paper
and in later clinical studies):

| Parameter | Default |
|---|---|
| CR tones | 4 short pure tones around the tinnitus pitch |
| Cycle rate | 1.5 Hz (one cycle = 667 ms, one tone per 167 ms slot) |
| Tone length | 150 ms with 10 ms raised-cosine ramps |
| Pattern | 3 cycles ON, 2 cycles OFF, repeated |
| Order | random permutation of the tones in every ON cycle |

### Tone frequencies (the 2019 improvement)

The original therapy used fixed ratios of the tinnitus frequency *f<sub>T</sub>*:
0.766, 0.9, 1.1 and 1.4 × *f<sub>T</sub>*. The 2019 paper shows that on the
auditory filter (ERB) scale these tones overlap or leave gaps depending on
*f<sub>T</sub>* and hearing loss, and proposes placing the tones by their
**equivalent rectangular bandwidth** instead:

```
ERB_N(f)  = 24.7 (0.00437 f + 1)         normal auditory filter width (Hz)
ERB(f, h) = ERB_N(f) (1 + h / 50 dB)     widened by hearing loss h (dB HL)
band      = [f - ERB/2, f + ERB/2]
rdERB     = (b_j - a_k) / min(width_j, width_k)   relative overlap of neighbours
```

Three spacing methods are available:

* **enclosing** (default, 4 tones) - no tone sits on *f<sub>T</sub>*. Tone 2's
  upper band edge and tone 3's lower band edge are aligned to the tinnitus
  band (`--tinnitus-overlap`), tones 1 and 4 are placed outward
  (`--overlap`). Overlap 0 = bands touch, +0.25 = 25 % overlap, -0.25 = 25 % gap.
* **centered** (5 tones) - tone 3 equals *f<sub>T</sub>*, two tones on each side.
* **original** - the fixed 0.766 / 0.9 / 1.1 / 1.4 ratios.
* **custom** - your own ratios (`--ratios 0.8,0.9,1.1,1.25`).

If you enter an audiogram, the hearing loss at each tone frequency
(interpolated on a log-frequency axis) widens the bands and therefore the
spacing, exactly as in the paper. Example for 6 kHz:

```
$ acr info -t 6000 --audiogram "2000:10,4000:30,6000:45,8000:50"
tone   freq Hz   ratio  HL dB   ERB Hz             band Hz ovl->next
   1    4029.0   0.672     30    737.8    3660.1-4397.9        +0.00
   2    4879.6   0.813     37    963.3    4397.9-5361.3        +0.00
   T    6000.0   1.000     45   1277.4    5361.3-6638.7        +0.00
   3    7458.4   1.243     49   1639.3    6638.7-8278.0        +0.00
   4    9307.3   1.551     50   2058.6    8278.0-10336.6           -
  (T = tinnitus tone, not played)
```

### Levels

A file cannot know your headphones or thresholds, so the tool controls the
*relative* levels between tones and lets you set the overall peak level in
dBFS (`-l -20` by default). Relative levels combine:

1. **Hearing-loss compensation** (`--hl-compensation 0..1`): each tone is
   raised by its dB HL so every tone sits the same number of dB above its own
   threshold. The clinical protocol sets the lowest tone at threshold + 20 dB
   and matches the others for equal loudness.
2. **Equal-loudness correction** (ISO 226:2003, `--phon 40`, `--no-equal-loudness`
   to disable): for a normal-hearing listener the tones sound equally loud.
3. **Manual trim** (`--trim -2,0,0,1`).

Set your player volume so the tones are soft but clearly audible, roughly as
loud as your tinnitus or a little quieter.

## Graphical interface

`acr gui` opens a window with the tinnitus frequency, the mode switch, a
Play/Stop button and the master level at the top, and three tabs:

* **Soundscape** - preset chooser, rhythm and evolution, background noise,
  reverb, and one live row per instrument (on/off, level, incidence, octave,
  decay, brightness, stereo spread, gusts). Everything in this tab changes the
  sound *while it plays*.
* **Classic aCR** - the tone spacing, audiogram, timing and level settings of
  the classic protocol, and the tone plan table. Changes restart playback a
  moment after the last edit.
* **Export file** - duration, file name, bitrate and fade; renders the current
  mode in the background with a progress bar.

`File > Save/Load settings` stores everything (both modes) as a JSON preset,
the same format as the command line `--preset` / `--save-preset`.

![GUI, soundscape tab](docs/gui_soundscape.png)

## Musical soundscape mode

The soundscape keeps the *therapeutic skeleton* of aCR - the four (or five)
ERB-spaced CR pitches around the tinnitus frequency and, by default, the
1.5 Hz / 3 ON / 2 OFF timing with random tone order - but replaces the pure
tones with pleasant, physically modelled instruments:

| Instrument | Model | Default octave | Character |
|---|---|---|---|
| `bowl` | Tibetan singing bowl: partials 1 : 2.68 : 4.9 : 7.8 : 11.2, each a beating doublet, 28 s decay | -2 | warm, shimmering |
| `crystal` | quartz singing bowl: almost pure fundamental, 32 s decay, soft attack | -2 | glassy, meditative |
| `bell` | temple/hand bell: hum ½, prime 1, tierce 1.2, quint 1.5, nominal 2 ... | -1 | clear, bright |
| `chime` | wind-chime tube: free-free bar modes 1 : 2.76 : 5.40 : 8.93 | 0 | sparkling, short |
| `sample` | your own one-shot WAV, pitched by resampling | -2 | anything you like |

Each instrument has

* **incidence** (0-1): with the `cr` rhythm the probability that a CR tone
  event triggers it; with the `free` rhythm its share of `--rate` strikes per
  minute. Pitches always cycle through random permutations of the CR tones.
* **level**, **octave** (transposition of the CR pitch - a bowl two octaves
  below a 6 kHz tinnitus rings at 1.5 kHz, and its partials still populate the
  tinnitus region; use octave 0 to put the fundamental exactly on the CR tone),
  **decay**, **brightness**, stereo **spread**,
* **gusts** (`wind_follow`): how much its strike rate follows the swell of
  the noise, so chimes ring when the wind blows.

**Evolution** gives every instrument a slow, random *presence* curve (period
`evolution_period_s`, typically minutes) that scales its incidence and level:
instruments drift in and out and the track never repeats. `tone_level_db`
blends the pure aCR tones back in underneath the instruments.

### Musical scales

By default the instruments play the exact ERB-spaced CR frequencies. With
`--scale` (GUI: *Scale*) every CR pitch is moved to the nearest note of a
scale whose **root is the tinnitus tone**; tones that would collide are
spread to neighbouring degrees so there are always as many distinct pitches
as CR tones. This moves the pitches off the exact CR frequencies (up to about a
semitone for seven-note scales, up to a whole tone for five-note scales) in
exchange for a consonant, style-specific sound.

Because the root is the tinnitus tone, some scales pull a CR tone *onto* the
tinnitus frequency, which the default `enclosing` spacing deliberately
avoids: `pentatonic_major`, `hirajoshi`, `yo`, `ryukyu` and `chinese_gong`
do so for many tinnitus frequencies, `fifths` and `octaves` always. The
seven-note scales and `whole_tone` never do; `pentatonic_minor` and `in_sen`
only at extreme settings (very high tinnitus and wide overlap).
`acr info -t <freq> -s --scale <name>` shows the resulting pitches.

| Group | Scales |
|---|---|
| western | `major`, `minor`, `dorian`, `phrygian`, `lydian`, `mixolydian`, `harmonic_minor` |
| pentatonic | `pentatonic_major`, `pentatonic_minor` |
| eastern | `hirajoshi`, `in_sen`, `yo`, `ryukyu` (Japanese), `chinese_gong`, `raga_bhairav`, `raga_yaman` (Indian), `hijaz`, `bayati` (Arabic) |
| other | `chromatic`, `whole_tone`, `fifths`, `octaves`, `none` (exact CR) |

`--just` (GUI: *just intonation*) uses pure frequency ratios (3/2, 5/4, ...)
instead of equal temperament, which makes long ringing bowls beat less
against each other. `acr info -t 6000 -s --scale dorian --just` prints the
resulting pitches.

For low tinnitus frequencies the octave setting of an instrument is raised
automatically, for all its pitches together, so that no fundamental falls
below 80 Hz.

**Reverb**: a convolution reverb with a synthetic hall impulse response
(`mix`, `time_s`, high-frequency `damping`, `predelay_ms`).

**Background noise**: white, pink or brown noise, either full-band, a
**band** centred on the tinnitus frequency (or any `center_hz`), or a
**notch** that leaves the tinnitus region empty; width in octaves. Its level
(`swell_db`) and band centre (`swell_oct`) are animated by slow, never
repeating modulators around your set point (`swell_period_s`), which gives
the swelling of waves (brown, band) or wind (pink, drifting centre).

### Presets

| Preset | Rhythm | Scale | Description |
|---|---|---|---|
| `zen` (default) | aCR | exact | singing bowls and a crystal bowl over a slow brown-noise ocean swell, chimes in the gusts |
| `protocol` | aCR | exact | closest to the clinical protocol: soft pure aCR tones under a crystal bowl, little reverb |
| `chimes` | aCR | `pentatonic_minor` | wind chimes in gusts of pink-noise wind, a bell now and then |
| `japan` | aCR | `in_sen`, just | bells and wind chimes in gusts of wind |
| `raga` | aCR | `raga_yaman`, just | singing bowls over a slow, deep brown-noise drone |
| `temple` | free | exact | sparse temple bells and a bowl in a large hall, quiet notched noise |
| `ocean` | free | exact | deep brown-noise waves with rare crystal bowls |
| `night` | aCR | exact | very sparse and calm for long listening or sleep: one deep bowl over soft brown noise |
| `still` | - | - | no instruments, only band-shaped noise breathing around the tinnitus frequency |

Presets with the **aCR** rhythm keep the timing of the therapy (1.5 Hz,
3 cycles ON / 2 OFF). With the **free** rhythm the instruments strike at
random moments: a pleasant soundscape on the CR pitches, but no longer
coordinated reset stimulation. For long sessions, combine `night` with a
long fade (`--fade 30`).

```bash
acr generate -t 6000 -d 1h -s zen -o zen.mp3
acr play -t 6000 -s temple --reverb 0.6 --noise-level -30
acr play -t 6000 --instruments bowl:0.2:0:-2,chime:0.5:-6:0 --noise pink --noise-band notch --noise-width 1
acr play -t 6000 -s ocean --rhythm free --rate 12 --evolution 0.9
acr play -t 6000 -s temple --scale in_sen --just                 # Japanese scale, pure ratios
acr play -t 6000 --sample my_bowl.wav:440 --instruments crystal:0.1   # your own sample (root pitch 440 Hz)
```

All soundscape settings live under `"soundscape"` in the JSON preset (see
`presets/example_soundscape.json`) and in the GUI.

### Using your own sounds (Reason or any DAW)

Export a single hit of your favourite bell or bowl as a mono or stereo WAV
(16/24/32-bit) and note its pitch. Add it as a `sample` instrument with that
root pitch (`--sample file.wav:440`, or *Add instrument > sample* in the
GUI). The engine resamples it to every CR pitch; `decay` < 1 shortens the
tail, and it goes through the same reverb, panning and evolution as the
built-in instruments.

### Levels

`-l/--level` is the peak level of a full-level strike (or the loudest classic
tone) in dBFS; instrument levels and the noise level are relative to it. A
soft limiter keeps the sum below full scale when many notes overlap. Start
around -20 dBFS and set your player volume so the sound is soft and
comfortable.

## Advanced menu

Running `acr` without arguments opens the easy menu. Option 8 opens the
advanced menu with every control:

```
ADVANCED SETTINGS
   -- Frequency spacing (Tass et al. 2019) --
   1. Spacing method                                          enclosing
   2. Neighbour overlap rdERB (0 touch, +0.25 overlap, -0.25 gap)  +0.00
   3. Tinnitus-band overlap rdERB (enclosing only)            +0.00
   4. Audiogram / hearing loss                                (normal hearing)
   -- Timing --
   5. Cycle rate (Hz)                                         1.5
   6. Tone duration (ms, blank = auto 90% of slot)            150.0 (auto)
   7. Ramp (ms)                                               10
   8. Cycles ON                                               3
   9. Cycles OFF                                              2
  10. Randomise tone order                                    yes
  11. Avoid repeating the same order twice                    yes
  12. Onset jitter (ms)                                       0
  13. Random seed (blank = random)                            random
   -- Levels --
  14. Peak level of loudest tone (dBFS)                       -20
  15. Hearing-loss compensation (0..1)                        1
  16. Equal-loudness correction (ISO 226)                     on
  17. Loudness contour (phon)                                 40
  18. Per-tone trim (dB)                                      none
   -- Output --
  19. Sample rate (Hz)                                        44100
  20. Channels                                                stereo
  21. Independent random order per ear                        no
  22. MP3 bitrate (kbit/s)                                    192
  23. Fade in/out (s)                                         1
```

Every option is also a command-line flag (`acr generate --help`). Settings can
be saved and loaded as JSON presets (`--save-preset my.json`, `--preset
my.json`, see `presets/example_hearing_loss.json`). Left and right ear can
have different audiograms (`--audiogram-left`, `--audiogram-right`); the tones
and levels are then computed per ear in the stereo file.

## Typical use

The clinical studies delivered the pattern for 4-6 hours per day over 12
weeks through headphones with a flat frequency response, at a low level. A
typical workflow:

1. Get a pitch match for your tinnitus (an audiologist, or a tone generator
   with careful A/B comparison; octave confusions are common).
2. Enter your audiogram if you have one.
3. `acr generate -t <freq> -d 1h` and put the file on your phone or player,
   or `acr play -t <freq>` on a computer.

## Development

```bash
pip install -e .[dev,play]
pytest
```

Package layout: `erb.py` (tone placement), `levels.py` (ISO 226 and
hearing-loss level model), `synth.py` (streaming pattern synthesis),
`instruments.py` (modal bowl / bell / chime models and WAV samples),
`scales.py` (musical scales rooted on the tinnitus tone),
`reverb.py` (synthetic impulse response + partitioned convolution),
`noise.py` (spectrally shaped noise and slow modulators), `soundscape.py`
and `soundscape_params.py` (the generative soundscape engine and its
settings/presets), `export.py` (WAV / MP3), `player.py` (live playback),
`cli.py`, `menu.py` and `gui.py` (interfaces).

The GUI test runs only when a display is available (e.g. `xvfb-run pytest`
on Linux).

## License

MIT.
