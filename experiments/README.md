# Experiments

Every measurement in this project was taken with the same bench: an Android phone (TMD49xx ambient light sensor, about 5.6 samples per second, whole lux) facing a 14" laptop at full brightness, with the beacon ID 228. The web app's Beacon Lab plays each trial fullscreen, records the sensor and stores the result here.

## Layout

```
code/           analysis, simulation and figure scripts
measurements/   the very first captures (November, before Beacon Lab existed)
results/
  campaigns/    one JSON per campaign: what was swept, which trials belong to it
  trials/       one folder per recording: samples.csv (raw sensor) + trial.json (setup, video, decodes)
  figures/      figures used in the reports
  *.csv         per-point tables, one per batch
  ambient/      a recording of the room lamp alone (flicker measurement)
videos/         test clips (not tracked, see below)
```

Videos are not tracked. `code/fetch_clips.py` downloads the four open films and cuts the test clips; `code/fetch_clips.py --bbb-3min` restores `bbb_3min.mp4`, the Big Buck Bunny excerpt used by the runs up to E16, byte for byte from the git history. Rendered beacon videos (`videos/generated/`) are rebuilt by Beacon Lab from each trial's parameters. The gray beacon videos of the first November captures came from `code/make_id.py`.

## Experiments

| | Question | Content | Report |
|---|---|---|---|
| E0 | Sanity check of the bench | gray | [2026-11-13](../docs/results/2026-11-13.md) |
| E1 | Distance × amplitude (2–75 cm, 1–10 %) | gray | [2026-11-13](../docs/results/2026-11-13.md) |
| E2 | Horizontal angle (0–75°) | gray | [2026-11-13](../docs/results/2026-11-13.md) |
| E3 | Extra ambient light (phone flashlight) | gray | [2026-11-13](../docs/results/2026-11-13.md) |
| E6 | Fast 8-FSK, 5 s slots | gray | [2026-12-06](../docs/results/2026-12-06.md) (reference point) |
| E7 | First real film: blind vs content-aware decoder | Big Buck Bunny | [2026-12-06](../docs/results/2026-12-06.md) (reference point) |
| E7b | E7 with 10 trials per point, 3 and 6 % | Big Buck Bunny | [2026-12-06](../docs/results/2026-12-06.md) |
| E9 | Does a measured baseline survive a change of distance? | Big Buck Bunny | [2026-12-06](../docs/results/2026-12-06.md) |
| E10 | Fast 8-FSK on a film × amplitude | Big Buck Bunny | [2026-12-06](../docs/results/2026-12-06.md) |
| E11 | Fast 8-FSK × repetitions | Big Buck Bunny | [2026-12-06](../docs/results/2026-12-06.md) |
| E12 | Best pipeline on five films | five clips | [2026-12-06b](../docs/results/2026-12-06b.md) |
| E13 | Higher tones, shorter slots | five clips | [2026-12-06b](../docs/results/2026-12-06b.md) |
| E14 | PN-BPSK vs FSK on films | five clips | [2026-12-06b](../docs/results/2026-12-06b.md) |
| E15 | Display content-adaptive brightness on/off | Big Buck Bunny | [2026-12-06b](../docs/results/2026-12-06b.md) |
| E16 | Fast 8-FSK × 3 repetitions on every clip | five clips | [2026-12-06b](../docs/results/2026-12-06b.md) |
| E17 | Adaptive beacon, PN-BPSK | five clips | [2026-12-07](../docs/results/2026-12-07.md) |
| E18 | Adaptive beacon, high-tone 4-FSK | five clips | [2026-12-07](../docs/results/2026-12-07.md) |
| E19 | Control: fixed 3 % PN, no placement | five clips | [2026-12-07](../docs/results/2026-12-07.md) |

E4, E5 and E8 were planned but never run.

The five clips are a bright scene and a three-minute excerpt of Big Buck Bunny, a still scene from Sintel, fast cuts from Elephants Dream and a dark scene from Tears of Steel (all © Blender Foundation, CC BY). All real-film runs use steady room light; the dorm's LED ceiling lamp flickers right on the beacon tones and was only used to characterize that problem.

## Reproducing a report

Each report starts with the campaigns it covers. The tables and figures are rebuilt from the raw trials, for example:

```bash
uv run python experiments/code/summarize_campaigns.py --figures \
  --campaign 20261207-004317_7a97 --campaign 20261207-004326_aa54 \
  --campaign 20261207-004337_5c29
uv run python experiments/code/plot_e17_e19.py
```
