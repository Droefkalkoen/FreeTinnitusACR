"""FreeTinnitusACR - acoustic coordinated reset (aCR) pattern generator.

Implements the tone-selection model of

    Tass, P.A., Silchenko, A.N. & Popelka, G.R. (2019).
    Acoustic coordinated reset therapy for tinnitus with perceptually
    relevant frequency spacing and levels. Sci Rep 9, 13607.
    https://doi.org/10.1038/s41598-019-49945-w

together with the classic aCR timing protocol (150 ms tones, 1.5 Hz cycles,
3 cycles ON / 2 cycles OFF, random tone order per cycle).

This software is not a medical device.  See README.md.
"""

__version__ = "0.1.0"

from .params import Params, Audiogram  # noqa: F401
from .erb import erb_n, erb_width, plan_tones, TonePlan  # noqa: F401
from .synth import PatternSynth  # noqa: F401
from .export import write_wav, write_mp3  # noqa: F401
