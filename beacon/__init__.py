"""Luminance beacons read by a phone ambient light sensor (ALS).

A beacon is a slow, low-amplitude modulation of the *global* luminance of a
video. The phone's ALS only sees the average luminance of the screen, so the
identifier is carried by the temporal waveform of a gain applied in linear
light to every pixel.

Modules:
    protocol  -- frame layout (lead / LOCK preamble / gap / payload / tail),
                 ID encoding with checksum, and the gain waveform g(t).
    dsp       -- least-squares tone and template fitting on raw timestamps.
    demod     -- offline demodulation (known start or automatic LOCK search).
    analysis  -- full analysis of a recorded capture against a beacon video.
    embed     -- video rendering (linear-light gain modulation + dithering).
    cli       -- `als-beacon` command-line tool (embed / decode / info).
"""

from beacon.protocol import SCHEMES, BeaconConfig

__all__ = ["SCHEMES", "BeaconConfig"]
