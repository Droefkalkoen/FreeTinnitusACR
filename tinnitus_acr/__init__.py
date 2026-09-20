"""FreeTinnitusACR - acoustic coordinated reset (aCR) pattern generator.

Implements the tone-selection model of

    Tass, P.A., Silchenko, A.N. & Popelka, G.R. (2019).
    Acoustic coordinated reset therapy for tinnitus with perceptually
    relevant frequency spacing and levels. Sci Rep 9, 13607.
    https://doi.org/10.1038/s41598-019-49945-w

together with the classic aCR timing protocol (150 ms tones, 1.5 Hz cycles,
3 cycles ON / 2 cycles OFF, random tone order per cycle), a musical
"soundscape" mode (singing bowls, bells and wind chimes on the CR pitches
over shaped, breathing noise, see ``soundscape.py``) and a tkinter GUI
(``gui.py``).

This software is not a medical device.  See README.md.
"""

__version__ = "0.2.0"

from .params import Params, Audiogram  # noqa: F401
from .erb import erb_n, erb_width, plan_tones, TonePlan  # noqa: F401
from .synth import PatternSynth  # noqa: F401
from .export import write_wav, write_mp3  # noqa: F401
from .soundscape_params import SoundscapeParams, InstrumentParams, NoiseParams, ReverbParams  # noqa: F401
from .soundscape import SoundscapeSynth, make_synth  # noqa: F401
