# Luminance Beacons (ALS video watermark)

> Full reference of all schemes and decoders: [docs/MODULATION_AND_DECODING.md](../docs/MODULATION_AND_DECODING.md)

An ID is hidden in a video as a slow, low-amplitude modulation of the global
luminance, and read back by a phone's ambient light sensor (ALS) lying in
front of the screen. This package holds everything shared by the emitter
(`generators/beacon_video.py`), the real-time receiver
(`receivers/decoders/beacon_decoder.py`) and the web app's **Beacon Lab**.

## Frame protocol (`protocol.py`)

```
| lead | LOCK preamble | gap | unit 0 | unit 1 | ... | checksum | tail |   (x repeats)
  flat   sin @ lock_freq  flat   FSK symbol or PN-spread bit
```

| Element  | Role |
|----------|------|
| lead     | flat noise reference |
| LOCK     | stronger tone (default 1 Hz, 3 x amplitude): lets the receiver find the frame alone and calibrate lux per % |
| gap      | flat: the LOCK tone must vanish (rejects false locks), noise floor |
| payload  | `fsk`: one of `freqs` per `slot_s` slot (log2(M) bits/slot) · `pn`: each bit = ±PN m-sequence of `pn_length` half-sine chips at `chip_rate` |
| checksum | `fsk`: sum of symbols mod M · `pn`: popcount mod 4 on 2 bits |

`amplitude` is a **relative gain in linear light**: a pixel of luminance L is
rendered as `L * (1 + g(t))`. This is not the same unit as the first
experiments (`make_id.py`, additive `eq brightness` in the gamma domain); use
`BeaconConfig.legacy()` to decode those captures.

## Rendering (`embed.py`)

* Y plane of a yuv444p stream, `L = ((Y-16)/219)^2.2`, gain applied, then
  dithered back to 8 bits. Chroma is untouched.
* Dither modes: `block` (default: one random threshold per 16x16 tile),
  `static` (per pixel, fixed), `random` (per pixel, per frame), `none`.
  On flat content x264 smooths per-pixel noise away (only ~15-40 % of the
  amplitude survived in a first test); block dithering keeps ~100 %.
* x264 runs with `deadzone-inter=0:deadzone-intra=0:no-dct-decimate=1`.
* An unmodulated **reference** (same pipeline, zero gain) is rendered for
  A/B comparisons, and the encoded files are decoded back to measure the
  **realized amplitude** (what survives encoding, before any display).
* The JSON sidecar stores the config, the luminance traces per frame and the
  scene statistics, including the **content interference**: how much the
  scene itself fluctuates at the beacon frequencies, relative to the beacon
  amplitude (> 1 means the scene is louder than the beacon).

## Demodulation (`dsp.py`, `demod.py`, `analysis.py`)

Least squares on raw timestamps (no resampling), with offset + linear drift.
FSK decisions use best / second-best amplitude (threshold 2); PN decisions
use |coef| / sigma (threshold 3). The LOCK start is refined from the tone
phase and therefore includes the display + sensor latency. Repeated frames
are soft-combined.

Every trial is analyzed twice: **known start** (player start time) and
**autonomous LOCK** (what a real receiver would do).

## Measured baseline (`baseline.py`, improvement A1)

The informed decoder subtracts a *theoretical* scene response (full-frame or
per-tile luma, gain, mild nonlinearity). On real footage ~6 % of residual is
left (E7): capture gamma, sensor nonlinearity and the real footprint of a
phone 5 cm from the screen are not in the model. The measured baseline
subtracts a **recorded** scene response instead:

1. **Baseline pass**: a trial with `variant="reference"` plays the
   unmodulated twin of the video (the A/B reference) with the same setup. It
   is not decoded, only saved.
2. Every beacon trial looks up the baseline passes with the same **content**
   (hash of the original luma trace: all IDs / amplitudes rendered from the
   same footage share it) and the same **setup** (distance, angle, ambient,
   brightness, display, phone, input source; keys missing on either side are
   not compared). They are averaged on video time.
3. Fit `lux ≈ a + b·B(t−s) + c·t`, residual / (b·B) = beacon gain in %, then
   the regular demodulator (frame start = `s` + the baseline's own delay,
   measured against the original luma). Uniform content (gray) falls back to
   the normalized decoding, as there is nothing to subtract.

Results gain a `measured` method next to `known_start`, `lock` and
`informed` (`measured_correct`, `measured_residual_pct`, `baseline_passes`...).
Baseline passes are kept out of the result rows and campaign counts. Trials
recorded before their baseline existed pick it up with ↻ (reanalyze).

**Cross-setup** (`measured_cross`): the same decoding with passes recorded in
ANOTHER setup (the campaign's `baseline_setup`, or else the closest other
setup). Rows carry `baseline_cross_diff` (e.g. `distance_cm 5->35`). This is
what tells whether a baseline recorded once survives a viewer at another
distance / under another light. On synthetic data, gain and ambient changes
are absorbed by the fit, but a different footprint (farther = the sensor sees
more of the screen) is not: residual ~2 % same setup, ~10 % with a 4x wider
footprint.

Assumptions: same physical setup for baseline and beacon passes (for `measured`) (a moved
phone breaks it); all baseline light is attributed to the screen, so a strong
ambient lamp biases the recovered amplitude low (decisions are ratio-based and
unaffected); baseline sensor noise adds to the residual (average several
passes: noise / sqrt(N)).

## Scientific workflow in the web app (Beacon Lab)

1. **Build**: set parameters (or a preset), check the frame layout and
   waveform, render. Renders are queued and cached by parameter hash.
2. **Player & Trials**: load a video, compare A/B side by side, record the
   conditions (distance, brightness, display, phone, ambient), run a
   fullscreen trial, or a **baseline pass** (📏, reference video, no beacon)
   for the measured-baseline decoding. The ALS stream is captured, decoded live and analyzed
   offline, then saved under `experiments/results/trials/<id>/`
   (`trial.json` + `samples.csv`).
3. **Campaigns**: base parameters + up to 3 swept parameters (cartesian
   product) x N trials per point (+ optional baseline passes per content and
   setup, recorded before the trials of that setup). All videos are rendered, then the browser
   plays them in a loop, fullscreen, one trial per playback.
   **Physical sweeps**: a campaign can also sweep up to 2 *physical
   conditions* (`distance_cm`, `angle_deg`, `flashlight_level`,
   `screen_brightness_pct`, `ambient_lux`). Conditions are the outer loop:
   every trial of one setup runs back to back, then the fullscreen player
   shows a "Change the setup: distance_cm = 10" prompt with the live lux, and
   waits for Space / Enter. Rows get `signal_lux`, `snr` and `snr_db` (noise
   from the flat lead/gap segments, floored at the 1-lux quantization).
   `experiments/code/plot_conditions.py` turns a campaign into slide figures.
4. **Results**: choose X axis, series and metric (ID success rate per
   method, unit error rate, decision margin, lux/%, noise, latency, realized
   amplitude, content interference). `Results CSV` exports every trial row
   for pandas / notebooks.

In **mock** mode, the simulated sensor follows the measured luminance trace
of the playing video (about 195 lux on gray 0xA0, integer lux, sigma 0.4 lux,
0.15 s lag), so the whole chain can be tested without a phone. Mock and
device trials are tagged (`input_source`) and can be filtered.

## CLI

```powershell
als-beacon info --scheme pn --amp 1
als-beacon embed --id 228 --amp 1 --source experiments/videos/bbb_3min.mp4 --start 30 --out out.mp4
als-beacon decode capture.csv --meta out.json
als-beacon decode experiments/measurements/228_05_1.csv --legacy --amp 0.5 --expect 228
```
