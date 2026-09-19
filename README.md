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

## Quick start

```bash
pip install .            # numpy + lameenc (MP3 encoder) are installed automatically
pip install sounddevice  # optional: live playback (Linux also: sudo apt install libportaudio2)

acr                      # interactive menu - just enter your tinnitus frequency
```

Or straight from the command line:

```bash
acr generate -t 6000 -d 1h                 # 1 hour MP3, tinnitus at 6 kHz
acr generate -t 6000 -d 30m -o acr.wav     # WAV instead
acr play -t 6000                           # play live (Ctrl-C stops)
acr info -t 6000                           # just show the tone plan and levels
```

`python -m tinnitus_acr ...` works the same if the `acr` command is not on
your PATH.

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
`export.py` (WAV / MP3), `player.py` (live playback), `cli.py` and `menu.py`
(interfaces).

## License

MIT.
