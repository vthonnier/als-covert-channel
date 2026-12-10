# Levers to raise the bit rate of the ALS beacon (2026-12-06)

Where we are: an 8-bit ID in a **113 s** frame (4-FSK, 20 s slots, ~0.07 bit/s) decodes
on real video (Big Buck Bunny) at 35–55 cm with the content-sync decoder (4/5 and 3/5 at
3 %, E9). Fast 8-FSK (5 s slots) fails on real video (E10). Repetition helps (E11).
Question: how do we get many more bits per second, mainly by working on the video?

This note (1) measures what actually limits us, from the reference passes already
recorded, (2) estimates the capacity left on the table, (3) ranks the levers by gain
vs effort and (4) gives the batch of campaigns that tests the first ones on several
clips. Scripts: `experiments/code/capacity_analysis.py`, `experiments/code/simulate_schemes.py`,
`experiments/code/fetch_clips.py`.

## 1. What limits us (measured)

`capacity_analysis.py` on the 8 reference passes of 2026-12-06 (BBB played without beacon,
steady ambient light), after the content-sync model is subtracted:

| Distance | Mean lux | Raw content in the 0.2–2.7 Hz band | Residual after content model (in band) | Integer-lux quantization floor |
|---|---|---|---|---|
| 5 cm | 167 | 19 % | **17.8 %** | 0.17 % |
| 35 cm | 35–72 | 5–11 % | **4.0–6.8 %** | 0.4–0.8 % |
| 55 cm | 25–45 | 4–11 % | **4.1–5.0 %** | 0.6–1.2 % |
| 75 cm | 19–30 | 4–10 % | **4.9–6.5 %** | 1.0–1.5 % |

On uniform gray (E6, lamp on, 75 cm) the sensor fluctuates by only **~0.3 %**.

Findings:

1. **The noise is the content model, not the sensor.** At 35–75 cm the residual is about
   10× (20 dB) above the quantization floor and the gray noise. Every dB we take off the
   model error is worth as much as a dB of beacon amplitude, without being visible.
2. **The residual is red.** Its PSD is 5–10× higher at 0.3–0.5 Hz than at 1–2.5 Hz
   (35 cm: 33 → 2.4 %²/Hz from 0.3 Hz to 1 Hz). Our tones (0.5–1.4 Hz) sit in the worst
   part of the band.
3. **It is mostly a per-scene gain error.** Fitting one gain per scene (34 cuts in 3 min)
   gives a scene-to-scene spread of **6–10 %**: the screen→lux gain changes from scene to
   scene. A colour (RGB) model, a learned 0.4 s FIR sensor kernel and exact timestamps
   (180 ms ± 1 ms) do **not** reduce it (3.0 → 2.9 %). Suspects: the laptop's
   *content-adaptive brightness* (Windows CABC / Intel DPST / AMD Vari-Bright change the
   backlight with the picture), and the sensor's spatial footprint.
4. Scene cuts matter but are not everything: the 20 % of samples within 0.4 s of a fast
   luminance change hold 30–50 % of the residual energy.

## 2. Capacity left on the table

Water-filling Shannon capacity against the measured residual spectrum (`capacity_analysis.py`):

| Beacon amplitude | 35 cm | 55 cm | 75 cm |
|---|---|---|---|
| 3 % | 1.8 bit/s | 1.2–2.4 bit/s | 0.7–2.7 bit/s |
| 6 % | 3.5–4.0 bit/s | 3.0–4.3 bit/s | 1.9–4.7 bit/s |
| 10 % | 5.4–6.6 bit/s | 5.1–6.4 bit/s | 3.5–7.0 bit/s |

With the residual at the gray floor (0.3 %), 3 % would give ~14 bit/s.

We run at **0.07 bit/s**: 20–40× below capacity with today's noise, ~200× below the
sensor floor. Both gaps are levers: a better **waveform/decoder** (closes the first gap),
a better **content model / display** (closes the second).

What that means for an ID: with coherent detection of one of M orthogonal codewords,
P_err ≈ M·Q(√(E/N₀)). With the measured 1–2.7 Hz noise (N₀ ≈ 4.6 %²/Hz at 35–55 cm),
an 8-bit ID at 1 % error needs **≈ 16 s at 3 %** (≈ 4 s at 6 %), a 16-bit ID ≈ 27 s at 3 %.
Today: 113 s. Halving the residual RMS divides these times by 4.

Literature for comparison: Dalla Preda et al. (screen → Android ALS, 24" monitor) reach
2.3–4 bit/s at 5–40 cm, but with **full black/white levels** (fully visible); everything
stealthy that we know of is far slower. Screen-camera hidden channels (InFrame, HiLight,
TextureCode, Uber-in-Light) reach kbit/s by using the camera's pixels and >60 Hz
complementary frames, which an ALS at 5.6 Hz cannot see.

## 3. Levers, ranked by gain / effort

| # | Lever | Expected gain | Effort | Status |
|---|---|---|---|---|
| L1 | **Turn off the display's content-adaptive brightness** (CABC/DPST): it is the prime suspect for the 6–10 % per-scene gain error | unknown, possibly the largest (residual → floor = up to 20 dB) | none (a setting) + 1 short campaign | **E15** |
| L2 | **Noise-aware decoding**: whiten by the measured residual spectrum, down-weight samples near scene cuts, fit one gain per scene | 2–5 dB, i.e. 1.5–3× shorter frames | low (decoder only, re-run on all recorded trials) | to code |
| L3 | **Move the tones up** to 1.1–2.3 Hz (where the residual is 5–10× lower) and **halve the slots** (10 s, 63 s frame) | ~1.8× faster at equal reliability (simulation: 11/12 vs 2/12 for low tones at 10 s) | none (parameters) | **E13** |
| L4 | **Coherent spread-spectrum codewords**: the content sync gives the phase, so use BPSK/PN (first step, exists) then one long codeword per ID decoded by maximum likelihood over all IDs, shaped to 1–2.7 Hz | 4–8× (16 s instead of 113 s for 8 bits at 3 %) | PN: none (**E14**); codebook decoder: medium | E14 + to code |
| L5 | **Real error detection + sequential decoding**: CRC-8 instead of the 1-symbol checksum (fixes the ~9 % false IDs) and stop as soon as the ID posterior is confident (accumulate repeats until then) | reliability; average time ↓ 2–3× in good conditions | low–medium | to code |
| L6 | **Content-adaptive amplitude** (temporal water-filling + perceptual masking): more beacon on bright/busy scenes and right after cuts, less on dark scenes (a gain on a dark scene carries few lux anyway) | 2–3 dB at equal visibility | medium + perception test (B5) | to code |
| L7 | **Fewer bits needed**: the content sync already tells *which* clip and *when* it played; the beacon only has to separate screens showing the same clip at the same time (4–6 bits, not 8+) | 25–50 % shorter | none (threat-model argument) | write-up |
| L8 | **Precoding against the known content** (pre-cancel the content's in-band luminance with the same gain) | small for us: BBB needs a median 6.8 % swing (p90 28 %); capped at 10 % it removes only 35 % of the in-band content. Research value: gain-invariant QIM (rational dither modulation, Pérez-González 2005) / dirty-paper coding (Costa 1983) would allow a **blind** receiver | high | research track |
| L9 | **Sensor side**: higher ALS rate, raw counts, RGB(W) channels (sysfs, root, or smart-glasses ALS) | up to 2–4× (bandwidth / parallel channels) | out of the attacker's control on stock Android | discussion |
| L10 | Scene-cut keying (one symbol per cut, hidden by temporal masking) | **not viable now**: per-scene gain is only known to ±6–10 % | n/a | negative result |

Recommended order: **L1 → L3 → L2 → L4 → L5**, then L6 with the perception test.
L1, L3 and the first step of L4 need no code and are in the batch below; L2 and the
codebook decoder can then be re-run offline on every trial of that batch.

## 4. Test clips (real video only)

`experiments/code/fetch_clips.py` downloads Blender open movies (CC BY: Tears of Steel,
Sintel, Big Buck Bunny full, Elephants Dream) and cuts four 3-minute clips chosen
automatically from the luminance of each film: **bright** (highest mean light),
**dark** (lowest mean light, not black), **fastcut** (most cuts per minute) and
**static** (fewest cuts and least in-band change, closest to an ad panel), each from a
different film when possible. Credits are written to `experiments/videos/CLIPS.md`.
With `bbb_3min.mp4` that makes 5 clips; every campaign below runs on all of them.

Clips cut on 2026-12-06 (Sintel and BBB are only served as .zip now; the script unzips them):

| Clip | Film @ start | Mean linear luma | Cuts/min | In-band luma change |
|---|---|---|---|---|
| `clip_bright_big_buck_bunny.mp4` | Big Buck Bunny @ 56 s | 0.411 | 15.0 | 13.9 % |
| `clip_dark_tears_of_steel.mp4` | Tears of Steel @ 479 s | 0.100 | 5.7 | 34.3 % |
| `clip_fastcut_elephants_dream.mp4` | Elephants Dream @ 304 s | 0.107 | 9.3 | 65.9 % |
| `clip_static_sintel.mp4` | Sintel @ 618 s | 0.115 | 4.3 | 19.4 % |
| `bbb_3min.mp4` | Big Buck Bunny @ 0 s | 0.327 | 11 | 16.5 % |

Caveat: one film per profile means "fastcut" is Elephants Dream (fewer cuts than Tears of
Steel's 16/min window at 284 s, but by far the largest in-band luminance change: the
hardest content). The bright clip is ~4× brighter than the three others.

## 5. Batch (Beacon Lab → Batch), ~3.4 h

All: real clips only, steady ambient light, 0°, 14" laptop at 100 %, distances 35–55 cm
(~1–1.5× the diagonal).

| Campaign | Question | Grid | ≈ time |
|---|---|---|---|
| **E15** display adaptive brightness | Is the per-scene gain error the display (L1)? | BBB, 4-FSK 20 s, 3 %, 35 cm, CABC on → off, 3 trials + 1 reference pass each | 16 min |
| **E12** multi-clip, current pipeline | Does E9 hold on other content? | 4-FSK 20 s, 3 %, 5 clips × 35/55 cm × 3 + reference passes (noise per clip) | 80 min |
| **E13** tone placement | High tones + 10 s slots (L3) | 4-FSK 10 s, 3 %, low vs high tones × 5 clips × 35/55 cm × 2 | 47 min |
| **E14** PN/BPSK vs FSK | Coherent spread spectrum (L4 step 1) | 3 %, FSK high 10 s vs PN 15 chips @ 2.5 Hz × 5 clips, 55 cm × 3 | 38 min |
| **E16** fast 8-FSK × 3 on every clip | E11's repetition gain on other content | 6 %, 3 repeats, 5 clips, 55 cm × 3 | 23 min |

E15 runs first and ends with adaptive brightness **off**; the other campaigns ask to keep
it off. If E15 shows no difference, that suspect is cleared and the spatial footprint is
next (L2/L7).

Simulation used to choose E13/E14 (`simulate_schemes.py`, BBB, residual of the measured
red shape at 5 % RMS, 12 starts through the clip, start known):

| 3 % | Frame | ID + checksum |
|---|---|---|
| 4-FSK 20 s, low tones (current) | 113 s | 10/12 |
| 4-FSK 10 s, low tones | 63 s | 2/12 |
| 4-FSK 10 s, high tones | 63 s | 11/12 |
| PN/BPSK 15 chips @ 2.5 Hz | 73 s | 12/12 |

## 6. After the batch

1. `capacity_analysis.py` on the E12/E15 reference passes: residual and capacity per
   clip and with CABC on/off.
2. Code L2 (whitened, cut-weighted decoder) and the L4 codebook decoder; re-decode all
   trials offline, no new recording needed.
3. Code L5 (CRC-8 + sequential decoding) and L6 (adaptive amplitude), then B5 perception
   A/B at the chosen amplitudes.
4. Next batch: shortest frame that keeps ≥ 4/5 at 55 cm on every clip.

## References

- M. Dalla Preda, C. Greco, M. Ianni, F. Lupia, A. Pugliese, "Light sensor based covert channels on mobile devices", *Information Sciences* 690 (2025). Screen → Android ALS, 4 luminance levels, up to 4 bit/s at 5–40 cm. <https://iris.univr.it/retrieve/7a1a9b1c-ae15-4c6f-9ad0-92eda8408784/2025-light.pdf>
- R. Spreitzer, "PIN Skimming: Exploiting the Ambient-Light Sensor in Mobile Devices", SPSM 2014. <https://arxiv.org/abs/1405.3760>
- Y. Liu, G. Wornell, W. Freeman, F. Durand, "Imaging privacy threats from an ambient light sensor", *Science Advances* (2024): the screen as a modulated light source read back by the ALS. <https://sia.mit.edu/wp-content/uploads/2024/07/2024-liu-wornell-freeman-durand-sciadv.pdf>
- A. Wang et al., "InFrame++: Achieve Simultaneous Screen-Human Viewing and Hidden Screen-Camera Communication", MobiSys 2015. <https://www.cs.purdue.edu/homes/chunyi/pubs/mobisys15-inframe++.pdf>
- V. Nguyen et al., "TextureCode: Practical and Unobtrusive Screen-Camera Communication", INFOCOM 2016. <https://winlab.rutgers.edu/~vietnh/docs/infocom16-texturecode-vietnguyen-final.pdf>
- Uber-in-Light: unobtrusive VLC with complementary colour channels. <https://www.winlab.rutgers.edu/~yychen/papers/Uber-in-Light%20Unobtrusive%20Visible%20Light%20Communication%20Leveraging%20Complementary%20Color%20Channel.pdf>
- C. Shepherd et al., "A Side-channel Analysis of Sensor Multiplexing for Covert Channels and Application Fingerprinting on Mobile Devices" (2021). <https://arxiv.org/abs/2110.06363>
- D. Noever, "Visible-Spectrum Optical Covert Channels in Commodity Smart Lighting" (2026): 0.2–0.4 bit/s with ΔE 0.5 colour keying, Hamming + CRC. <https://arxiv.org/abs/2610.08868>
- M. Costa, "Writing on dirty paper", IEEE Trans. IT 1983; B. Chen, G. Wornell, "Quantization index modulation", IEEE Trans. IT 2001; F. Pérez-González et al., "Rational dither modulation", IEEE Trans. SP 2005; I. Cox et al., "Secure spread spectrum watermarking for multimedia", IEEE Trans. IP 1997.

## 7. Update 2026-12-07: content-adaptive beacon (L6) and batch E17–E19

The 2026-12-06 evening batch (`docs/results/2026-12-06b.md`) showed that light level is
the first-order factor: nothing decodes on the three darker films. The content-model
residual there is about the same **in lux** on every clip (≈ 3 lux RMS at 35 cm, ≈ 2 lux
at 55 cm), so what matters is the beacon swing in lux, i.e. amplitude × content luma.

`beacon/adaptive.py` (render options `adaptive`, `adaptive_target_luma`,
`adaptive_max_pct`, `adaptive_window_s`, `start_mode`):

- **boost**: gain × `b(t) = clip(0.3 / L̄(t), 1, 12 % / amplitude)` (L̄ = content luma
  smoothed over 2 s, centred), so the swing in lux stays near that of a 3 % beacon on
  BBB; the whole waveform is capped at ±12 %.
- **brightest start**: the frame is placed on the stretch of the clip whose content sends
  the most usable light (mean of min(L, 0.3)).
- The informed decoder divides the recovered gain by `b(t)` (stored in the sidecar as
  `traces.envelope`), so symbols are decoded at the nominal amplitude.

Simulation calibrated on the 06/12 batch (`experiments/code/simulate_adaptive.py`:
measured lux per luma, additive red residual of 3 / 2 lux, integer lux), 55 cm, 3 %:

| Clip | Scheme | Fixed | Boost + brightest |
|---|---|---|---|
| Tears of Steel (dark) | 4-FSK 20 s | 0/6 | 6/6 |
| Tears of Steel (dark) | 4-FSK 10 s high | 0/6 | 5/6 |
| Tears of Steel (dark) | PN 2.5 Hz | 0/6 | 5–6/6 |
| bbb_3min | 4-FSK 10 s high | 1/6 | 6/6 |

(The simulation reproduces the real 0/3 on dark content and the 1/3 on bbb at 55 cm with
a fixed gain.) Dropping the LOCK preamble (-8 s) made PN worse in simulation, so it stays.

New presets: `pn_adaptive` (recommended) and `fsk_hi10_adaptive`. Batch (all 35 cm, then
all 55 cm): **E17** PN + adaptive, 5 clips × 2 distances × 5 trials (≈ 68 min); **E18**
high-tone FSK 10 s + adaptive, same grid (≈ 59 min); **E19** control, PN fixed 3 % from the
start of the clip, 3 trials (≈ 41 min). ≈ 2.8 h in total.

Perception caveat: the boost reaches 12 % on dark scenes. Contrast sensitivity is lower at
low luminance, but this must be checked with the A/B perception test (B5) before claiming
stealth.
