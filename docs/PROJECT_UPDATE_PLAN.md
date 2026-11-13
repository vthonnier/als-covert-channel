# Project Update: experiment day plan + slide template

Team 4 (IS593 IoT Security, Fall 2026): *Can a permissionless ambient light sensor be abused for privacy-invasive tracking?*

The deck is graded on 20 points: problem statement 2, progress 5, roadblocks 5, changes 2, timeline 2, next steps 2, references 2. Progress and roadblocks are half the grade, so the new graphs go there.

---

## Part 1: Before the experiments (morning, ~45 min)

These come first. Without them the graphs are not comparable from one point to the next.

1. **Freeze the display.** Laptop plugged in. Turn off auto-brightness, Night Light / True Tone and adaptive contrast (Intel/AMD "display power saving"). Set brightness to 100 % and disable screen sleep. Every one of these silently changes the lux level mid-campaign.
2. **Freeze the room.** Use the same lamp, blinds closed, nobody walking between the lamp and the setup. Note the ambient level (phone face-down vs. face-up lux) in the *Ambient* field.
3. **Build the jig.** You need a ruler or tape, a printed protractor, and a book stack or phone stand. Mark the screen spot that the ALS faces (tape cross) and always re-center on it. Find where the ALS is on the phone (usually next to the front camera).
4. **Check the real sensor** with `als-web` and the phone connected:
   - sample rate ≈ 5.6 Hz on the dashboard;
   - lux on the gray video at 1–2 cm is not saturated (no flat clipping);
   - lux at 30 cm is still above a few lux (otherwise drop the far points).
5. **Sanity trial.** Beacon Lab → Build → *FSK default*, amplitude 1 %, render. Then go to Player & Trials, set distance 2 cm and run one trial. It must decode (known start **and** LOCK). If it doesn't at 1 %, use 2 % as the base amplitude for the day.
6. **Flashlight rig (for E3).** Fix the iPhone with its flashlight pointing at the ALS phone from a fixed spot (e.g. 30 cm away, 45°, out of the screen's way). Levels 1–5 are the Control Center steps; level 0 = off. Don't move it between levels.

> Mock trials are tagged `input_source = mock`. The plot script ignores them by default (`--input device`). Delete any mock tests from the Results tab before the real runs anyway.

## Part 2: The experiments (priority order)

All of them are **ready-made buttons** in **Beacon Lab → 3 · Campaigns** (gray video, FSK default, ID 228, so only the physical setup changes). The app plays every trial of a setup back to back, then pauses fullscreen with step-by-step positioning instructions, the live lux and a "stable / moving" indicator, and waits for **Space/Enter**.

| Button | Question | Swept | Fixed | Trials | Playback |
|---|---|---|---|---|---|
| **E0** | Does it work at all today? | distance 2 cm | 0°, flashlight off | 1 | ≈ 2 min |
| **E1** | How far can the attacker's sensor be, and what does amplitude buy? | `distance_cm = 2,5,10,20,35,55,75` × `amplitude_pct = 1,3,5,10` | 0°, flashlight off | 1 / point | ≈ **59 min** |
| **E2** | Does the sensor need to face the screen? | `angle_deg = 0,15,30,45,60,75` | 5 cm, flashlight off | 2 / point | ≈ **24 min** |
| **E3** | Does ambient light kill the channel? | `flashlight_level = 0..5` | 5 cm, 0° | 2 / point | ≈ **24 min** |
| E4 *(optional)* | Does 2 Hz lose margin? | tone set `0.5–1.4 Hz` vs `1.1–2.0 Hz` | 5 cm, 0° | 2 / point | ≈ 8 min |

**Amplitudes.** 1–3 % is the stealthy range; 5–10 % is clearly visible flicker and serves as the upper bound (the best range an attacker could get if stealth did not matter). The LOCK preamble is 3 × the amplitude but capped at 5 %: at 5 % and 10 % the LOCK is no stronger than the data. In a mock run, far away, the **autonomous LOCK fails before the data does** (10 % still decodes with known start at 75 cm). Expect the same on the device, and plot known start vs. LOCK to show that synchronization is the range bottleneck.

**Distance ↔ real screens.** The light a screen sends to the sensor depends on its apparent size: roughly E ∝ R² / (R² + d²), with R the radius of a disk of the same area as the picture. Same d / R means the same fraction of the light. A real scenario at distance D with radius R_real is therefore reproduced on the laptop at **d_lab = D × R_laptop / R_real**. With a 14" laptop (R ≈ 13 cm): a 27" monitor at 70 cm ≈ **36 cm**, a 65" TV at 2.5 m ≈ **54 cm**, a 55" TV at 2.5 m ≈ **64 cm**. That is why E1 goes to 75 cm. The prompt prints these equivalents for each distance, from the *Screen diagonal* field. Assumptions: same luminance, disk approximation, ideal (cosine) sensor.

Core set E1–E3 ≈ 1 h 50 of playback (E1 alone ≈ 1 h). The operator stays next to the setup but only acts at the prompts. For **angle**, tilt around the ALS (keep the sensor on the tape cross) and measure the angle between the phone's face and the screen. Write it down if a tilt makes the phone touch the screen.

Why these metrics: ID success is binary and needs many trials to get a smooth curve. **SNR (dB)** = received beacon amplitude (lux) / noise floor (lux) is continuous, so 2 trials per point already give a clear trend. The decoder margin follows SNR. Show both: SNR is the physics, success rate is the attack outcome.

What to expect (hypotheses to state on the slide, then confirm or refute):
- **Distance:** signal drops roughly like the screen's solid angle. The noise floor stays ~0.5 lux (integer-lux quantization), so there is a cliff distance where SNR crosses ~0 dB. A 3 % amplitude moves the cliff farther (+9.5 dB).
- **Angle:** roughly cos(θ) on the signal, so a small loss up to ~45° and a fast drop after. Off-axis room light may add noise.
- **Flashlight:** the beacon amplitude in lux does *not* depend on ambient light (it's additive), but noise grows with the total lux. The ALS may also switch range or saturate. The interesting result is whether SNR drops or stays flat. The *Mean light level* metric shows how much light each step adds.

## Part 3: Running it in the web app

```bash
uv run als-web
```

1. **Player & Trials** tab → fill in *Display*, *Phone*, *Ambient*, *Screen brightness* and *Screen diagonal* (copied into every trial). Distance / angle / flashlight are set by the experiment.
2. **Campaigns** tab → click the experiment button (E0 first) → confirm. The first time, the gray video renders (~1 min); after that it is cached.
3. When the point table says **ready**, click **▶ Run campaign** yourself (fullscreen needs a real click).
4. At each prompt: follow the highlighted (yellow) line, wait for **stable**, press **Space**. Esc stops the campaign; finished trials are kept and *Run* resumes where it stopped.
5. **Results** tab → Campaign = yours, X = `distance_cm`, Series = `amplitude_pct`, Metric = *SNR (dB)* or *ID success rate*. Use *Results CSV* if you need the raw table.

Figures for the slides (PNG, 200 dpi, in `experiments/results/figures/`); the campaign id is shown in the Results dropdown and in `experiments/results/campaigns/`:

```bash
uv run python experiments/code/plot_conditions.py --campaign <E1 id> --x distance_cm --series amplitude_pct
```

```bash
uv run python experiments/code/plot_conditions.py --campaign <E2 id> --x angle_deg
```

```bash
uv run python experiments/code/plot_conditions.py --campaign <E3 id> --x flashlight_level
```

```bash
uv run python experiments/code/plot_conditions.py --trace <trial id>
```

The last one is the raw lux trace of one trial, with the LOCK, gap, data and checksum segments shaded. It makes a good "what the sensor sees" figure for the progress slide.

---

## Part 4: Slide template (only your part needs the graphs)

| # | Slide | Content | Rubric |
|---|---|---|---|
| 1 | Title | Team 4 · question · names | – |
| 2 | Problem recap | A display hides an ID in tiny brightness changes. A **permissionless** ALS (no Android permission) on a phone or smart glasses receives it. The server links ID + device + time → cross-device tracking without consent. Goal: show it works, and measure under which conditions. | 2 |
| 3 | Progress 1: sensor characterization | ~5.6 Hz sampling (Nyquist 2.8 Hz), ~1 lux per % of modulation on ~195 lux, linear, noise ~0.5 lux, detection ~2 % over 3 s, noise falls as 1/√T. | 5 |
| 4 | Progress 2: protocol + toolkit | Frame = lead · LOCK (1 Hz, 3×) · gap · 4-FSK slots (0.5/0.8/1.1/1.4 Hz) or PN-BPSK · checksum. Linear-light gain + block dithering survives x264. Receiver: LOCK search → calibration → least-squares decoding on raw timestamps. Web app Beacon Lab: render → trials → campaigns → results. + **trace figure** | 5 |
| 5 | Progress 3: first results | ID recovered on gray down to 0.5 % amplitude (with little margin); 1–1.5 % gives a comfortable margin. | 5 |
| 6–7 | Progress 4: new results | **E1 distance**, **E2 angle**, **E3 ambient light** figures, each with one takeaway sentence (cliff distance, max angle, SNR vs. flashlight). | 5 |
| 8 | Roadblocks | see below | 5 |
| 9 | Changes to proposal | see below | 2 |
| 10 | Timeline | done / now / remaining weeks | 2 |
| 11 | Next steps | see below | 2 |
| 12 | References | see below | 2 |

### Roadblocks and challenges (slide 8)

- **Very low sensor rate (~5.6 Hz, Nyquist ≈ 2.8 Hz).** 3 Hz is above Nyquist and aliases to ~2.6 Hz. 2 Hz works (our characterization tone was 2 Hz) but with only ~2.8 samples per period and ~20 % loss from the sensor's ~0.18 s averaging, so we moved to 0.5–1.4 Hz for margin. With long slots, the bitrate is ~0.07–0.09 bit/s (8-bit ID in ~90–110 s).
- **Invisibility vs. detectability.** The amplitude must stay ~1 % to be invisible, which puts the signal at ~1 lux against ~0.5 lux of noise plus integer-lux quantization.
- **Real video content.** The scene's own brightness changes are often louder than the beacon at its frequencies ("content interference" > 1). Additive `eq brightness` made it worse. Fixed partly with linear-light *multiplicative* gain and content-informed decoding (still in progress).
- **Video compression.** x264 smooths low-amplitude per-pixel changes (only 15–40 % survived). Block dithering and tuned deadzones keep ~100 %.
- **Synchronization.** Early tests cut the CSV by hand, which an attacker can't do. Added the LOCK preamble so the receiver finds the frame on its own.
- **Experimental noise.** Display auto-brightness, browser playback stalls (the app now re-anchors the timing) and ambient light changes all needed controlled conditions.
- *(after tomorrow)* Physical limits measured: distance cliff, angle, ambient light.

### Changes to the initial proposal (slide 9)

- Frequencies 2–3 Hz → **0.5–1.4 Hz**: 3 Hz aliases (above Nyquist), 2 Hz works but with little margin; 4 lower tones give 2 bits per slot.
- Started on a **uniform gray** background to isolate the channel; real videos come second.
- Brightness filter → **linear-light gain + dithering**.
- Added **LOCK preamble + checksum**, and a **PN/BPSK** variant for better sensitivity.
- Receiver: Android phone over ADB. Smart glasses are kept as motivation, not tested.

### Next steps (slide 11)

1. Real-video robustness: scene types (bright/dark/fast cuts), content-informed decoding.
2. Repeat the key points with more trials (error bars, success rate with ≥10 trials).
3. Human perception check (A/B: can people see the beacon at 1 %, 2 %, 3 %?).
4. Second display and second phone.
5. End-to-end tracking demo: app with no permission → server links ID + device + time.
6. Countermeasures discussion: ALS rate limiting / quantization, OS permission for ALS.

### References (slide 12): check each against your pitch's "state of the art" slide before using it

- L. Spreitzer, "PIN Skimming: Exploiting the Ambient-Light Sensor in Mobile Devices," ACM SPSM 2014.
- L. Olejnik, A. Janc, "Stealing sensitive browser data with the W3C Ambient Light Sensor API," 2017 (blog / W3C discussion).
- Y. Liu, G. W. Wornell, W. T. Freeman, F. Durand, "Imaging privacy threats from an ambient light sensor," *Science Advances*, 2024.
- R. Schwittmann et al., "Video recognition using ambient light sensors," IEEE PerCom 2016.
- D. Arp et al., "Privacy Threats through Ultrasonic Side Channels on Mobile Devices," IEEE EuroS&P 2017.
- V. Mavroudis et al., "On the Privacy and Security of the Ultrasound Ecosystem," PETS 2017.
- T. Li et al., "HiLight: Real-time Screen-Camera Communication Behind Any Scene," ACM MobiSys 2015.
- Android Developers, *Sensors Overview* / `Sensor.TYPE_LIGHT` (no runtime permission required).
