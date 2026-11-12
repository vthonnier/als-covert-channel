# Modulation & Decoding Reference

This document describes every optical modulation scheme and every receiver
stage in the project: what each one does, how it works, its parameters,
its defaults and its known limits. It is the reference to read before
running experiments or adding a new scheme.

- [1. The channel: screen → ambient light sensor](#1-the-channel-screen--ambient-light-sensor)
- [2. End-to-end architecture](#2-end-to-end-architecture)
- [3. Emitters (generators)](#3-emitters-generators)
  - [3.1 Binary OOK](#31-binary-ook-binary_ook)
  - [3.2 PAM-4](#32-pam-4-multilevel_pam)
  - [3.3 RGBW color keying](#33-rgbw-color-keying-rgbw_color)
  - [3.4 Luminance beacon (FSK / PN-BPSK)](#34-luminance-beacon-fsk--pn-bpsk-beacon_video)
- [4. Receivers](#4-receivers)
  - [4.1 Preprocessors](#41-preprocessors)
  - [4.2 Beacon decoder](#42-beacon-decoder-beacon)
  - [4.3 Level decoder](#43-level-decoder-level)
  - [4.4 Offline analysis](#44-offline-analysis)
- [5. Which decoder for which emitter](#5-which-decoder-for-which-emitter)
- [6. Experiment workflow and metrics](#6-experiment-workflow-and-metrics)
- [7. Mock sensor model](#7-mock-sensor-model)
- [8. Known limits and open questions](#8-known-limits-and-open-questions)
- [9. Code map](#9-code-map)

---

## 1. The channel: screen → ambient light sensor

The receiver is the **ambient light sensor (ALS)** of an Android phone placed
2–5 cm in front of the screen. Everything in the project is shaped by its
characteristics, measured with a uniform-gray characterization video:

| Property | Value | Consequence |
|---|---|---|
| Field of view | wide, no spatial resolution | only the **average luminance** of the screen matters; spatial patterns are useless |
| Sample rate | ~5.6 Hz, irregular (one point every ~0.18 s) | Nyquist ≈ 2.8 Hz: every waveform must stay well below; never resample, fit on raw timestamps |
| Resolution | integer lux | small modulations need integration over many samples |
| Noise (flat screen) | ~0.5 lux | noise of an estimate drops as 1/√T: integrating longer compensates a smaller amplitude |
| Linearity | yes (10 % → 5 % halves the response) | amplitudes and lux/% calibrations are meaningful |
| Latency | ~0.1–0.5 s (display + sensor + transport) | decoders estimate it (beacon: LOCK phase; level: blind search) |

Two families of schemes follow from this:

- **Visible, high-contrast frame codes** (OOK, PAM, RGBW): one symbol per
  displayed frame, large luminance steps, symbol rate limited by the sensor
  (≤ ~2.5 frames/s for ≥ 2 samples per frame).
- **Invisible beacon** (FSK, PN): a slow, ±0.5–3 % gain applied to a normal
  video, identified by integrating tens of seconds of signal.

---

## 2. End-to-end architecture

```mermaid
flowchart LR
    subgraph Emitter["Emitter (PC)"]
        G["Generator<br/>generators/*.py"] -->|PNG frames| TX["Image transmitter<br/>(web page)"]
        G -->|MP4 + sidecar| VP["Video player<br/>(Beacon Lab)"]
        EMB["beacon/embed.py<br/>gain + dithering + x264"] --> VP
    end
    TX --> SCREEN[("Screen")]
    VP --> SCREEN
    SCREEN -. light .-> ALS[("Phone ALS")]
    ALS -->|adb: LightStreamer.dex| BR["Bridge<br/>web_app/bridge.py"]
    MOCK["Mock sensor<br/>(simulated screen)"] -.->|mock mode| BR
    subgraph Receiver["Receiver pipeline (receivers/)"]
        BR --> PRE["Preprocessor<br/>(display only)"]
        PRE --> DEC["Decoder<br/>none | beacon | level"]
    end
    DEC -->|SSE decoder_state| UI["Dashboard<br/>Live receiver / Beacon Lab"]
    BR -->|trial samples| AN["Offline analysis<br/>beacon/analysis.py"]
    AN --> RES[("experiments/results/")]
```

- The **preprocessor** only changes what is displayed (z-score, min-max…).
  Decoders always read the **raw lux** of each sample (`ProcessedSample.raw_lux`):
  the absolute amplitude is what carries information.
- The **transmitter** reports when it starts, loops, pauses or resumes, and
  the **video player** reports its events (`playing`, `ended`…). From these
  the server knows the host time of frame 0 / video t=0, which is used to arm
  the decoders, time the trials and drive the mock sensor.

---

## 3. Emitters (generators)

All generators derive from `BaseLuminanceGenerator` (`generators/base.py`),
are auto-discovered, and return a list of frames (`FrameData`: image,
duration, symbol label, normalized `luminance_level`, `metadata.tag`). The
`tag` marks the role of each frame (`guard`, `preamble`, `calibration`,
`sync_start`, `payload`…), which the level decoder uses to resolve latency.

Common parameters (all frame generators):

| Parameter | Default | Meaning |
|---|---|---|
| `fps` (transmitter slider) | generator-specific | frames per second; **keep ≤ 2.5** for ≥ 2 sensor samples per frame |
| `mode` | `fullscreen` | `fullscreen` solid frame, or `patch` (centered 60 % square) |
| `width`, `height` | 640 | frame size in pixels (irrelevant to the ALS) |

> Use the **Full Page Mode** for real tests: in the embedded preview the
> modulated area covers only a small part of the screen.

### 3.1 Binary OOK (`binary_ook`)

On-off keying: bit `1` = `high_level`, bit `0` = `low_level`.

```
frame:   G  G  1  0  1  0  1  b0 b1 b2 ... bn  G  G
tag:     guard  preamble 10101  payload ...     guard
```

| Parameter | Default | Meaning |
|---|---|---|
| `high_level` / `low_level` | 255 / 0 | gray level (0–255) of bits 1 / 0 |
| `include_preamble` | true | prepend `10101` (sync, and latency reference for the level decoder) |
| `guard_frames` | 2 | dark frames before and after |
| default fps | 5.0 | ⚠ above the safe ~2.5 fps for the ALS |
| code | random 16 bits | any `0`/`1` string |

Throughput: 1 bit per frame. Decoded live by the [level decoder](#43-level-decoder-level).

### 3.2 PAM-4 (`multilevel_pam`)

Four luminance levels, 2 bits per frame.

| Symbol | Gray level | Label |
|---|---|---|
| `0` | 0 | L0 (0 %) |
| `1` | 85 | L1 (33 %) |
| `2` | 170 | L2 (66 %) |
| `3` | 255 | L3 (100 %) |

```
frame:   G  G  0  1  2  3  s0 s1 ... sn  G  G
tag:     guard  calibration  payload     guard
```

The `0 1 2 3` staircase is a known calibration sequence. Note that levels are
equally spaced in **code values**, not in light: emitted light grows as
`level^2.2`, so L0/L1 are much closer in lux than L2/L3.

| Parameter | Default | Meaning |
|---|---|---|
| `guard_frames` | 2 | L0 frames before and after |
| default fps | 4.0 | ⚠ above the safe ~2.5 fps |
| code | random 12 symbols | any string of `0123` |

### 3.3 RGBW color keying (`rgbw_color`)

One color per frame among `R G B W K`, designed for multi-channel (RGBW)
sensors read through sysfs.

```
frame:   K  W  c0 c1 ... cn  K
tag:     sync  payload       idle
```

| Color | RGB | `luminance_level` (Rec.709 weight) |
|---|---|---|
| `R` | 255,0,0 | 0.2126 |
| `G` | 0,255,0 | 0.7152 |
| `B` | 0,0,255 | 0.0722 |
| `W` | 255,255,255 | 1.0 |
| `K` | 0,0,0 | 0.0 |

Default fps 3.0. A single-channel ALS only sees a luminance per color, so
the level decoder treats it as a 5-level code (see the limits in §8).

### 3.4 Luminance beacon (FSK / PN-BPSK) (`beacon_video`)

**Goal:** hide an ID in a normal-looking video, so that two visually
identical videos can be told apart by the ALS alone.

#### Principle: linear-light gain

Every pixel of linear luminance `L` is rendered as

```
L'(t) = L · (1 + g(t))        g(t) = beacon waveform, |g| ≈ 0.5–3 %
```

The ALS integrates the whole screen, so it receives `ΣL · (1 + g(t))`: the
beacon is a small relative modulation of the received lux, proportional to
the scene brightness. The ID is carried by the **shape** of `g(t)`.

> **Units.** `amplitude` is a relative gain in **linear light**. The first
> experiments (`experiments/code/make_id.py`) used ffmpeg `eq brightness`,
> additive in the gamma domain: their "0.5 %" is roughly 1.7 % here.
> `BeaconConfig.legacy()` decodes those captures.

#### Frame layout

```
 0        lead_s   +lock_s        +gap_s
 |--lead--|=====LOCK=====|--gap--|== unit 0 ==|== unit 1 ==| ... |= check =|--tail--|
   flat     sin @ lock_freq  flat   payload units (FSK slot / PN bit)          flat
            amp = lock_amplitude                amp = amplitude
 \_____________________________________ frame_s ________________________________/
                                    (repeated `repeats` times)
```

| Segment | Role |
|---|---|
| lead | flat reference (noise floor before the frame) |
| LOCK | stronger tone so the receiver can find the frame **on its own**, estimate the latency (tone phase) and calibrate the sensor response (lux per %) |
| gap | flat: the LOCK tone must vanish there, otherwise the lock is rejected (false alarm); also measures the noise |
| payload | the ID as FSK symbols or PN-spread bits |
| check | checksum unit(s) |
| tail | flat, so player latency does not cut the last unit |

Default frame: 3 + 6 + 2 + 5 × 20 + 2 = **113 s** (FSK, 8-bit ID + checksum),
3 + 6 + 2 + 10 × 7.5 + 2 = **88 s** (PN).

#### Scheme A: M-FSK

One frequency among `freqs` per slot of `slot_s` seconds; each slot carries
log2(M) bits, MSB first. Checksum unit = `sum(data symbols) mod M` (detects
any single wrong symbol).

```
g(t) = amplitude · sin(2π f_symbol (t − t_slot))      inside each slot
```

Example, ID 228 = `11 10 01 00` → slots at 1.4, 1.1, 0.8, 0.5 Hz, then
checksum (3+2+1+0) mod 4 = 2 → 1.1 Hz.

Frequency choice: all below Nyquist (2.8 Hz) with ≥ 4 samples per period,
no harmonic of one onto another, spacing 0.3 Hz ≫ resolution of an 18 s
window (~0.05 Hz).

#### Scheme B: PN-spread BPSK

Each bit is spread over a maximal-length PN sequence of `pn_length` chips at
`chip_rate` chips/s: bit 1 → +PN, bit 0 → −PN. Chips are shaped by a
half-sine so the waveform is continuous (no hard steps, less visible
flicker). Checksum = popcount(ID) mod 4 on 2 extra bits.

```
g(t) = amplitude · (±1) · c_k · sin(π (t − t_k) / Tc)      chip k of the bit
```

PN generators (Fibonacci LFSR): 7 → taps (3,2), 15 → (4,3), 31 → (5,3),
63 → (6,5). The correlation over many chips gives a processing gain:
expected to need less amplitude than FSK for the same reliability, at the
cost of tighter timing.

#### Parameters

| Parameter | Default | Applies to | Meaning |
|---|---|---|---|
| `scheme` | `fsk` | all | `fsk` or `pn` |
| `amplitude_pct` | 1.0 | all | payload gain amplitude, ±% of linear light |
| `id_bits` | 8 | all | ID size (0 … 2^bits − 1) |
| `checksum` | true | all | append checksum unit(s) |
| `repeats` | 1 | all | consecutive frames (soft-combined by receivers) |
| `preamble` | true | all | LOCK + gap; without it the receiver needs the known start time |
| `lock_freq` | 1.0 Hz | LOCK | LOCK tone frequency |
| `lock_s` | 6 s | LOCK | LOCK duration |
| `lock_amplitude_pct` | 0 (auto) | LOCK | 0 = 3 × amplitude, capped at 5 % |
| `gap_s` | 2 s | LOCK | flat gap after LOCK (≥ 1 s needed for lock validation) |
| `lead_s` / `tail_s` | 3 / 2 s | all | flat margins |
| `freqs` | 0.5, 0.8, 1.1, 1.4 Hz | FSK | power-of-two count |
| `slot_s` | 20 s | FSK | slot duration |
| `margin_s` | 1 s | FSK | ignored at each slot edge by the decoder |
| `chip_rate` | 2 chips/s | PN | chip rate (keep half-sine content < Nyquist) |
| `pn_length` | 15 | PN | 7, 15, 31 or 63 chips per bit |

Rendering options (video only):

| Parameter | Default | Meaning |
|---|---|---|
| `source` | `__gray__` | uniform gray, or a file of `experiments/videos/` |
| `source_start_s` | 0 | offset in the source (pick bright / dark / fast scenes) |
| `gray_level` | 160 | level of the uniform-gray source |
| `width`, `fps` | 1280, 30 | output video size / frame rate |
| `crf`, `preset` | 12, `fast` | x264 quality / speed |
| `dither` | `block` | `block`, `static`, `random`, `none` (see below) |
| `dither_block` | 16 px | tile size of block dithering |
| `build_reference` | true | also render the unmodulated reference (A/B) |

#### Rendering pipeline (`beacon/embed.py`)

```mermaid
flowchart LR
    SRC["Source<br/>(video or gray)"] -->|ffmpeg decode<br/>scale + fps, yuv444p| Y["Y plane"]
    Y --> LIN["L = ((Y−16)/219)^2.2"]
    LIN --> GAIN["L · (1 + g(t))"]
    GAIN --> BACK["Y' = 16 + 219 · L'^(1/2.2)"]
    BACK --> DITH["dither:<br/>floor(Y' + threshold)"]
    DITH -->|chroma untouched| ENC["x264 yuv420p<br/>deadzones 0, no decimate"]
    ENC --> MP4[("beacon.mp4")]
    SRC --> REF["same pipeline, g = 0"] --> RMP4[("beacon_ref.mp4")]
    MP4 --> MEAS["decode back → mean linear luma / frame"]
    RMP4 --> MEAS
    MEAS --> SIDE[("sidecar .json<br/>config, traces, scene stats,<br/>realized amplitude")]
```

- **Why dithering.** At 1 % of linear light a mid-gray pixel changes by
  ~0.7 code value: plain rounding would erase it. Dithering renders the
  fraction statistically.
- **Why block dithering.** x264 smooths per-pixel noise away on flat content.
  Measured on a short gray beacon at 0.5 %: realized amplitude 15 % with
  `random`, 41 % with `static`, **100 %** with `block` (16 px or 8 px); on
  Big Buck Bunny 69 % (`random`) vs 98 % (`block`, CRF 12) and 94 % (`block`,
  CRF 18). `none` gives 0 %.
- **Realized amplitude.** The encoded beacon and its reference are decoded
  back; the ratio of their mean linear luminance gives the gain that really
  survives encoding (before any display).
- **Content interference.** From the source luminance trace, the scene's own
  fluctuation at the beacon frequencies, relative to the beacon amplitude.
  > 1 means the scene is "louder" than the beacon at the decoder's
  frequencies. First measurement: ~33× for a 0.5 % beacon on Big Buck Bunny
  with 4 s windows.

#### Live preview in the image transmitter

`generate_frames` renders the beacon on a 32 × 32 block-dithered gray patch
(default 10 fps), so it can be played by the image transmitter for quick
tests. The preview always uses the gray source; the amplitude can be changed
live from the transmitter (synced with Beacon Lab › Build).

---

## 4. Receivers

```mermaid
flowchart LR
    S["sample (ts, lux)"] --> P["Preprocessor"] --> D["Decoder"]
    P -->|value, mean, std| UI["chart"]
    D -->|DecodingResult events| T["trial recorder"]
    D -->|get_state| UI2["Live receiver / monitor"]
```

### 4.1 Preprocessors

Display-oriented transforms over a rolling window (`window_size` = 50 samples).

| ID | Output |
|---|---|
| `standard_scaler` | z-score `(x − μ) / σ` |
| `minmax_scaler` | `(x − min) / (max − min)` in [0, 1] |
| `passthrough` | raw lux |

Decoders ignore them and use raw lux.

### 4.2 Beacon decoder (`beacon`)

`receivers/decoders/beacon_decoder.py`, real time, for FSK and PN beacons.

```mermaid
stateDiagram-v2
    [*] --> LOCKING: preamble = true
    [*] --> WAITING: preamble = false
    WAITING --> DECODING: known start time set<br/>(player / transmitter)
    LOCKING --> CALIBRATING: LOCK detected<br/>(peak passed + 0.8 s)
    CALIBRATING --> LOCKING: tone still present in gap<br/>(rejected lock)
    CALIBRATING --> DECODING: gap flat → lock validated
    DECODING --> DECODING: unit decided
    DECODING --> LOCKING: frame complete (preamble)
    DECODING --> DONE: last repeat (no preamble)
```

**Least squares on raw timestamps.** Every estimate fits, on the irregular
samples of a window, a model with an offset and a linear drift (ambient light
drifts slowly):

```
lux(t) ≈ a·sin(2πf(t − t_ref)) + b·cos(2πf(t − t_ref)) + c + d·t
amplitude = √(a² + b²)     phase = atan2(b, a)     σ_A = σ_residual · √(2/N)
```

**LOCKING.** Every sample, the tone at `lock_freq` is fitted on the last
`lock_s` seconds, plus two neighbor frequencies (0.6 × and 1.45 × `lock_freq`).
Detection when:

| Test | Threshold |
|---|---|
| samples in window | ≥ 10 |
| SNR = amplitude / σ_A | ≥ 8 |
| ratio = amplitude / max(neighbors) (rejects broadband changes, scene cuts) | ≥ 2 |

The detector peaks when the window is aligned with the LOCK. 0.8 s after the
peak, the start is refined from the phase: `t_start = t_window − φ / (2π f)`.
This start includes the display + sensor latency, which is what the payload
decoder needs.

**CALIBRATING** (at the end of the gap):

- the LOCK tone measured in the gap must be ≤ 0.45 × the LOCK amplitude,
  otherwise the lock is rejected (typical cause: a 1.1 Hz FSK slot mistaken
  for the 1 Hz LOCK);
- calibration: `lux_per_pct = LOCK amplitude (lux) / LOCK amplitude (%)`,
  expected payload amplitude, noise in the gap.

**DECODING.** At the end of each unit window:

| Scheme | Window | Score | Decision | Reliable if |
|---|---|---|---|---|
| FSK | slot minus `margin_s` at each edge | tone amplitude at each of the M frequencies | best frequency | best / second ≥ 2 |
| PN | whole bit (`pn_length / chip_rate` s) | projection on the PN template (signed coefficient) | sign | \|coef\| / σ ≥ 3 |

Then `ID + checksum`. With `repeats > 1`, frames are **soft-combined**:
amplitudes (FSK) or coefficients (PN) are summed per unit before deciding.

**Live state** (sent to the UI): state, LOCK detector values and the best
score since start (including the relative amplitude actually seen, to compare
with the LOCK sent), calibration, live scores of the current unit, decided
units, last frame, combined result, rejected locks.

### 4.3 Level decoder (`level`)

`receivers/decoders/level_decoder.py`, real time, for every frame-based code
(OOK, PAM, RGBW). Armed by the image transmitter with its **frame schedule**
(duration, nominal level, symbol label, tag of every frame) and the start
time. It knows timing and codebook, not which symbol each frame carries.

```mermaid
flowchart TD
    A["frame k finished<br/>(now > end + 0.9 s)"] --> B["mean lux of samples in the<br/>middle 60 % of the frame,<br/>shifted by latency"]
    B --> C{"≥ 2K+2 frames?"}
    C -- yes --> D["latency search 0–0.8 s:<br/>maximize level separation"]
    D --> E["among near-best shifts,<br/>pick the one matching known frames<br/>(guard / preamble / calibration)"]
    C -- no --> F
    E --> F["1-D k-means of frame means<br/>K = number of levels"]
    F --> G["clusters sorted by lux →<br/>levels sorted → symbols"]
    G --> H{"calibrated?<br/>≥ max(2K+2, 8) frames,<br/>separation ≥ 0.6"}
    H -- no --> I["provisional decisions<br/>(re-decided later)"]
    H -- yes --> J["final decision<br/>(frozen)"]
```

| Element | Value |
|---|---|
| frame mean | samples in `[start + 20 %, end − 20 %]` shifted by latency; if none, nearest sample to the frame center (within max(frame, 0.25 s)) |
| latency grid | 0 to 0.8 s, step 0.04 s |
| near-best tolerance | separation within 0.02 of the best |
| separation | between-cluster variance / total variance (1 = perfect) |
| calibration | ≥ max(2K + 2, 8) frames and separation ≥ 0.6; afterwards decisions are frozen as soon as they are made |
| warning | frame shorter than 0.36 s (< 2 sensor periods) |

**Why the known frames.** Clustering is blind: shifting all decisions by one
whole frame separates the levels just as well. The guard/preamble/calibration
frames, whose content is fixed by the protocol (not the payload), break this
ambiguity.

Simulated performance (irregular 5.6 Hz sampling, sensor smoothing τ = 80 ms,
σ = 0.8 lux, integer lux): 0–3 symbol errors out of ~80 for OOK at 1–5 fps
and latencies 0.15–0.5 s; PAM-4 error-free at 2–4 fps.

### 4.4 Offline analysis

`beacon/analysis.py` runs on every saved beacon trial (and on any CSV with
`host_ts_s` / `raw_lux` columns):

| Method | Timing source | Meaning |
|---|---|---|
| `known_start` | player start time (video t = 0) | equivalent to the manual CSV cut of the first experiments |
| `lock` | LOCK preambles found in the capture | what an autonomous receiver achieves |
| `combined` | soft combination of repeated frames | gain from repetition |

PN frames with a known start get a timing search (±0.6 s, step 0.02 s) that
maximizes the total correlation energy. Calibration outputs: noise (lead or
gap), lux per % from the LOCK and from the payload, latency
(`lock start − known start`).

Regression check: the first manual capture (`228_05_1.csv`, ID 228 at 0.5 %
legacy units) still decodes to 228 with the same decision ratios
(2.0 / 2.3 / 5.6 / 1.6).

---

## 5. Which decoder for which emitter

| Emitter | Where | Live decoder | Offline analysis |
|---|---|---|---|
| OOK, PAM, RGBW | Optical Code Transmitter | `level` (armed on Start Transmission) | — |
| Beacon preview (gray patch) | Optical Code Transmitter, "Play on" = Gray preview | `beacon` (armed on Start Transmission) | — |
| Rendered beacon video, quick test | Optical Code Transmitter, "Play on" = a rendered video | `beacon` (armed on Start Transmission, video config) | — (not saved) |
| Beacon video | Beacon Lab › Player & Trials / Campaigns | `beacon` (armed with the trial) | `known_start` + `lock` + `combined` |

Selecting another generator releases the live decoder (unless a Beacon Lab
trial is running). Live results are listed in the transmitter's **History**
(kept in the browser).

---

## 6. Experiment workflow and metrics

```mermaid
sequenceDiagram
    participant U as Browser (Beacon Lab)
    participant S as Server
    participant P as Phone ALS
    U->>S: POST /api/beacon/trials (video, conditions)
    S->>S: arm beacon decoder, start capturing samples
    U->>U: fullscreen, settle N s on frame 0
    U->>S: playback "playing" (position 0) → start_ts
    loop during playback
        P->>S: lux samples (~5.6 Hz)
        S-->>U: decoder_state (SSE)
    end
    U->>S: playback "ended", wait 2.5 s
    U->>S: POST /trials/{id}/stop
    S->>S: offline analysis, save trial.json + samples.csv
    S-->>U: result row
```

A **campaign** is a grid of up to 3 swept parameters (cartesian product) on
top of base parameters, × N trials per point. Videos are rendered first
(queued, cached by parameter hash), then the browser plays them in a loop.

Each trial becomes one result row; the Results tab groups rows by an X
parameter and a series parameter:

| Metric | Definition |
|---|---|
| `known_success`, `lock_success`, `live_success` | fraction of trials whose decoded ID is correct, per method |
| `lock_detect` | fraction of trials with at least one validated LOCK |
| `*_unit_error_rate` | wrong units / total units |
| `*_min_ratio` | smallest decision margin of the frame (FSK ratio or PN SNR) |
| `lux_per_pct` | sensor response (payload, else LOCK) |
| `noise_lux` | noise in the gap / lead |
| `latency_s` | display + sensor latency from the LOCK phase |
| `realized_amplitude_pct` | amplitude that survived x264 |
| `content_interference` | scene fluctuation at the beacon frequencies / beacon amplitude |

All rows can be exported with **Results CSV** (`/api/beacon/results.csv`).

---

## 7. Mock sensor model

In mock mode (`python web_app/app.py --mock`) the simulated ALS follows what
is on screen, so the whole chain runs without a phone:

| Situation | Simulated lux |
|---|---|
| beacon video playing | `5 + 550 · L(t − 0.15 s) + N(0, 0.4)`, `L` = measured mean linear luma of the encoded frame |
| beacon preview in the transmitter | same, with the analytic `g(t)` on gray 160 |
| OOK / PAM / RGBW in the transmitter | `5 + 550 · level^2.2 + N(0, 0.8)` |
| nothing playing | ~180 lux with slow drifts |

Values are rounded to integers like the real sensor. Trials are tagged
`input_source = mock | device` so they can be filtered in the results.

---

## 8. Known limits and open questions

- **Real video content.** The scene's own luminance fluctuates at the beacon
  frequencies, possibly far more than the beacon (≈ 33× measured on one
  sample). Content interference is measured per video; mitigations (zonal
  weighting, amplitude floor in dark scenes, choosing frequencies away from
  the scene spectrum) are still to be evaluated.
- **Dark scenes.** The gain is multiplicative: black pixels carry nothing,
  dark scenes give fewer lux per %.
- **Highlights.** Pixels at the legal white (Y = 235) cannot go up: slight
  asymmetric clipping.
- **Display processing.** Content-adaptive backlight (Intel DPST, AMD
  Vari-Bright, Windows content adaptive brightness) flattens slow luminance
  changes and can kill the beacon while OOK still works. Disable it.
- **Encoder dependence.** Realized amplitude depends on CRF / preset /
  dithering; always check `realized_amplitude` in the sidecar.
- **RGBW on a single-channel ALS.** The level decoder maps clusters to colors
  by sorted Rec.709 luminance, but the sensor's spectral response may order
  R and B differently. The mock also treats RGBW levels as code values.
- **Frame codes above ~2.5 fps** have fewer than 2 samples per frame: expect
  errors on real hardware even if the simulation copes.
- **Throughput.** Beacon: 8 bits in 88–113 s. Shorter slots, more frequencies
  or PN with shorter sequences trade throughput for reliability: this is
  exactly what campaigns are meant to measure.

---

## 9. Code map

| Path | Content |
|---|---|
| `beacon/protocol.py` | `BeaconConfig`: layout, ID encoding, checksum, `g(t)` |
| `beacon/dsp.py` | least-squares tone / template fits |
| `beacon/demod.py` | unit decisions, LOCK search & calibration, frame decode, soft combining |
| `beacon/analysis.py` | full analysis of a capture |
| `beacon/embed.py` | video rendering, dithering, realized amplitude, scene statistics |
| `beacon/cli.py` | `als-beacon info / embed / decode` |
| `generators/binary_ook.py`, `multilevel_pam.py`, `rgbw_stealth.py`, `beacon_video.py` | emitters |
| `receivers/decoders/beacon_decoder.py` | live beacon decoder |
| `receivers/decoders/level_decoder.py` | live level decoder |
| `receivers/preprocessors/` | display preprocessors |
| `web_app/beacon_service.py`, `beacon_routes.py` | render queue, trials, campaigns, results, transmitter arming, mock screen |
| `web_app/static/js/transmitter.js` | image transmitter + Live receiver + history |
| `web_app/static/js/beacon.js` | Beacon Lab UI |
| `tests/test_beacon.py` | protocol, demodulation, decoders, embedding, workflow tests |
