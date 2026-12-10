# Screens that talk to your glasses

A covert channel from any screen to the ambient light sensor of a phone or a pair of smart glasses.

The screen hides an 8-bit ID in its own picture by changing its overall brightness by a few percent, slowly enough that nobody notices. The ambient light sensor, the one used for auto-brightness, picks up that ripple. On Android any app can read this sensor without asking for a permission, so any app can decode the ID.

We built the full chain (embedding the ID into real films, recording the sensor on a real phone, decoding) and measured it over about 500 recordings. On five open films played on a laptop, the ID comes back in 70 of 100 trials at 35 and 55 cm, in about one minute.

KAIST IS593 IoT Security, Fall 2026. Team 4: Virgile Thonnier and Enzo Mathy. Supervisor: 윤종혁.

![From an 8-bit ID to a decoded ID: the ID becomes a slow ±3 % brightness ripple, every pixel of the film is multiplied by it, the light sensor records film plus beacon, and the server removes the film and reads the ID back.](docs/figures/readme/pipeline.png)

## Why it matters

Ultrasound went through the same story. In 2016 SilverPush hid inaudible beacons in TV ads so that apps on nearby phones could link the viewer to the ad. The FTC sent warning letters, and since then the microphone needs a permission and shows an indicator when it is in use. Light carries the same kind of signal, and the light sensor still has neither.

The tracking scenario follows directly. Each ad panel at a bus stop or in the metro hides its own ID in its video. An app on your glasses (any app shipping an ad SDK) reads the sensor, decodes the IDs it sees and uploads them with a timestamp. Glasses make this easier than a phone: the apps that make them useful (assistant, live captions, translation, navigation) are meant to run all day while you look at the world, so the foreground/background split that limits sensor access on phones does not really protect anyone there. The ad network knows where each panel is, so a handful of IDs is enough to rebuild a daily route, and the same beacon on a household TV links the glasses to a home. Nothing is filmed, no permission is asked, and no camera or microphone indicator lights up.

The same channel is also useful when people agree to it, which is why it is worth understanding rather than only blocking. Cameras on smart glasses are being banned in museums, clubs, schools and courts. A museum spotlight could carry the ID of the painting it lights, and a TV or a cinema could tell the glasses which scene is playing for synced subtitles or audio description. Neither needs a camera or a microphone.

## How it works

**The sensor.** The phone's ambient light sensor (a TMD49xx on our device) reports one value in whole lux about 5.6 times per second. It has no spatial resolution, so only the average brightness of the screen over time matters, and every waveform has to stay below the 2.8 Hz Nyquist limit. With a few lux of signal and about half a lux of noise, a symbol needs several seconds of integration.

**The beacon.** Every pixel is multiplied by `1 + a·s(t)` in linear light, where `s(t)` is the symbol waveform and `a` is about 3 %. We use either 4-FSK (one of four tones between 1.1 and 2.3 Hz per 10 s slot, 2 bits per slot) or PN-BPSK (each bit spread over a 15-chip pseudo-random code). One frame holds the 8-bit ID and a checksum and lasts 63 to 73 s. The video is re-encoded with dithering so that the compressor keeps the small gain.

**The decoder.** A blind receiver that treats the film as noise does not work on real content: scene changes move the light by 5 to 11 %, more than the beacon and in the same band. The advertiser knows the film, though. Our decoder predicts the screen's light from the video frames, aligns that prediction with the sensor trace by correlation (which also finds where the frame starts), subtracts it, and only then fits each slot. On a 3 % beacon in Big Buck Bunny this takes the success rate from 0/20 to 17/20.

![Blind decoding: sensor trace, band-pass, fit each slot, 0 of 20. Content-aware decoding: predict the screen's light from the frames, subtract it from the sensor trace, fit each slot, 17 of 20.](docs/figures/readme/decoder.png)

**The adaptive beacon.** The second wall is darkness. The beacon is a gain on the picture, so on a dark scene that sends 20 lux to the sensor a 3 % ripple is smaller than the sensor's one-lux step and disappears. Below about 50 lux at the sensor a fixed 3 % beacon is lost. Since the advertiser knows the film, the beacon starts on the brightest stretch of the clip and its gain is raised on dark shots (`3 % × 0.3 / luma`, clipped between 3 and 12 %). The decoder divides the known envelope back out.

## Results

All numbers come from a real phone in front of a 14" laptop at full brightness, in a room with steady lamp light. Success means the decoded ID is right and its checksum passes.

![Fixed 3 % beacon against the adaptive beacon on five films: bright scene 6/6 vs 20/20, Big Buck Bunny 1/6 vs 18/20, Sintel 0/6 vs 16/20, fast cuts 0/6 vs 10/20, Tears of Steel 0/6 vs 6/20. Overall 7/30 vs 70/100.](docs/figures/readme/adaptive_results.png)

| Finding | Measurement |
|---|---|
| The channel works on gray video at low amplitude | 3 % decodes up to 75 cm, 1 % up to 20–35 cm ([E1](docs/results/2026-11-13.md)) |
| Range in terms of real screens | 55 cm from a 14" laptop gives the sensor the same share of light as 2.6 m from a 65" TV or 10 m from a 6 × 3 m billboard (model, checked on gray video) |
| Blind decoding fails on real films | 0/100 on Big Buck Bunny ([E7b–E11](docs/results/2026-12-06.md)) |
| Knowing the film fixes it | 0/20 to 17/20 at 3 % |
| Light level matters more than the scheme | bright clips decode every time, clips under 30 lux almost never ([E12–E16](docs/results/2026-12-06b.md)) |
| The adaptive beacon works on every film | 70/100 against 7/30 for a fixed 3 % control; 40/50 at 35 cm, 30/50 at 55 cm ([E17–E19](docs/results/2026-12-07.md)) |
| Neither waveform wins | FSK 37/50, PN 34/50; FSK survives fast cuts (9/10 vs 2/10), PN holds better on dark and still scenes |
| Speed | 113 s per ID in November, 63 s now; a 5 s-slot 8-FSK failed on real video |
| Finding the position in a known film without any beacon | within 0.5 s in 98 of 100 recordings (offline) |

What we have not shown: whether viewers notice the 12 % boost on dark scenes (no perception test yet), anything on real smart glasses or with a second phone, range on films beyond 55 cm, and statistics beyond 3 to 10 trials per point. Lamps that flicker below 5 Hz land right on our tones (our dorm LED shows up at about 0.5 and 1.4 Hz), so all real-video runs used a steady light. Faster IDs (around 16 s with codebook decoding) are a calculation, not a measurement.

## Countermeasures

Three changes at the OS level would close the channel. Rounding the readings given to apps (the W3C Ambient Light Sensor API already rounds to 50 lux) removes a beacon that moves the reading by 1 to 3 lux. Low-pass filtering background readings below about 0.2 Hz removes our band, which sits between 1 and 2.5 Hz. Or continuous access could require a permission, as the microphone does. Android 9 already stops this sensor for apps in the background on phones, but on glasses the apps that matter run in the foreground or as services by design, so the protection has to come from the readings themselves. These effects are estimated from our measurements; replaying the recorded traces through each filter is the next step.

## Repository

```
beacon/          beacon protocol, video embedding, decoders (blind, content-aware, adaptive)
receivers/       real-time preprocessing and decoding pipeline used by the dashboard
generators/      generator registry used by the web app (beacon video)
als_streamer/    reads the light sensor from an Android phone over ADB (SDK or sysfs)
web_app/         FastAPI dashboard and Beacon Lab: render videos, run trials and campaigns, plot results
experiments/     analysis scripts, recorded campaigns and every raw trial (see experiments/README.md)
docs/            design notes, dated result reports, figures and the three presentations
tests/           pytest suite
```

Every recording is kept: one folder per trial in `experiments/results/trials/` with the raw sensor samples and the trial's metadata, grouped by the campaign files in `experiments/results/campaigns/`. [experiments/README.md](experiments/README.md) lists the experiments and where their results are.

## Running it

Python 3.10 or later. A phone is only needed for real measurements: ADB on the `PATH` and USB debugging enabled. ffmpeg comes with `imageio-ffmpeg`.

```bash
uv sync                      # or: pip install -r requirements.txt && pip install -e .
```

The dashboard and Beacon Lab, with a phone connected or with a simulated sensor:

```bash
python web_app/app.py        # http://127.0.0.1:8080
python web_app/app.py --mock --open
```

Beacon Lab is where the full pipeline lives: it renders adaptive beacons on real clips, plays them fullscreen, records the sensor and runs every decoder, including the content-aware one, on each trial. Campaigns (a list of trials over distances, clips and schemes) are defined there and can be queued as a batch.

The `als-beacon` command covers the basic steps without the dashboard: embed a fixed-amplitude beacon in a clip, record the sensor, decode the capture.

```bash
als-beacon embed --id 228 --amp 3 --slot 10 --freqs 1.1,1.5,1.9,2.3 \
    --source experiments/videos/bbb_3min.mp4 --start 30 \
    --out experiments/videos/generated/fsk_228_bbb.mp4
als-stream --csv capture.csv            # record the sensor while the video plays
als-beacon decode capture.csv --slot 10 --freqs 1.1,1.5,1.9,2.3 \
    --meta experiments/videos/generated/fsk_228_bbb.json --expect 228
```

Videos are not stored in the repository. `experiments/code/fetch_clips.py` downloads the four test films and cuts the clips, and `fetch_clips.py --bbb-3min` restores the Big Buck Bunny excerpt used in the examples above. Result tables and figures are regenerated from the raw trials with `experiments/code/summarize_campaigns.py` (the exact command is at the top of each results report).

## Documentation

- [docs/MODULATION_AND_DECODING.md](docs/MODULATION_AND_DECODING.md): every modulation scheme and decoder, with parameters and limits.
- [docs/BITRATE_LEVERS.md](docs/BITRATE_LEVERS.md): what limits the bit rate on real video and which levers we tried.
- [docs/results/](docs/results/): one report per measurement day, with tables and figures.
- [docs/presentations/](docs/presentations/): pitch, mid-term update and final presentation (PDF and speaker notes).
- [beacon/README.md](beacon/README.md), [receivers/README.md](receivers/README.md), [generators/README.md](generators/README.md), [web_app/README.md](web_app/README.md): package-level notes.

## Related work

- L. Spreitzer. PIN Skimming: Exploiting the Ambient-Light Sensor in Mobile Devices. SPSM 2014.
- R. Schwittmann et al. Video Recognition Using Ambient Light Sensors. PerCom 2016.
- L. Olejnik, A. Janc. Stealing Sensitive Browser Data with the W3C Ambient Light Sensor API. 2017.
- V. Mavroudis et al. On the Privacy and Security of the Ultrasound Ecosystem. PETS 2017.
- D. Arp et al. Privacy Threats through Ultrasonic Side Channels on Mobile Devices. EuroS&P 2017.
- T. Li et al. Real-Time Screen-Camera Communication Behind Any Scene. MobiSys 2015.
- Y. Liu et al. Imaging Privacy Threats from an Ambient Light Sensor. Science Advances, 2024.

The test films are Big Buck Bunny, Elephants Dream, Sintel and Tears of Steel, © Blender Foundation, CC BY.

## License

The code is under the MIT license. The presentations, reports, figures and recorded measurements are © 2026 Virgile Thonnier and Enzo Mathy and shared for reading and citation. See [LICENSE](LICENSE).
