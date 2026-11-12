# KAIST IS593 - IoT Security: Ambient Light Sensor (ALS) Toolkit

A toolkit for streaming, visualizing, and analyzing real-time ambient light sensor (ALS) data from Android devices, designed for side-channel and sensor covert-channel security experiments.

---

## Architecture Overview

```
IS593_IoT_Security/
├── pyproject.toml             # Project metadata, dependencies, and CLI script entry points
├── requirements.txt           # Standard pip requirements file
├── README.md                  # This file
│
├── generators/                # Optical Code & Video Generators (Scientific Experiments)
│   ├── base.py                # BaseLuminanceGenerator ABC, FrameData, GenerationResult
│   ├── registry.py            # Dynamic auto-discovery of generator scripts
│   ├── cli.py                 # Standalone CLI for testing & GIF/PNG export
│   ├── binary_ook.py          # Binary On-Off Keying (High/Low luminance pulses)
│   ├── multilevel_pam.py      # 4-Level Pulse Amplitude Modulation (grayscale)
│   ├── rgbw_stealth.py        # RGBW Multi-Channel Color Shift Keying
│   ├── beacon_video.py        # Luminance beacon video watermark (FSK / PN-BPSK)
│   └── README.md              # Documentation on writing new custom generators
│
├── beacon/                    # Luminance beacon protocol, rendering & demodulation (see beacon/README.md)
│   ├── protocol.py            # Frame layout (LOCK preamble, payload, checksum) and gain waveform
│   ├── embed.py               # Linear-light gain modulation + dithering via ffmpeg (imageio-ffmpeg)
│   ├── dsp.py / demod.py      # Least-squares tone / PN fits, LOCK search, unit decisions
│   ├── analysis.py            # Full analysis of a capture (known start + autonomous LOCK)
│   └── cli.py                 # `als-beacon` CLI (info / embed / decode)
│
├── receivers/                 # Receiver Signal Processing Pipeline (Preprocessors & Decoders)
│   ├── base.py                # BasePreprocessor, BaseDecoder, RawSample, ProcessedSample
│   ├── pipeline.py            # ReceiverPipeline orchestrator (Preprocess -> Decode)
│   ├── registry.py            # Dynamic auto-discovery of preprocessors and decoders
│   ├── preprocessors/         # Signal conditioning & normalization
│   │   ├── standard_scaler.py # Rolling z-score normalization: z = (x - μ) / σ
│   │   ├── minmax_scaler.py   # Rolling min-max scaling to [0.0, 1.0]
│   │   └── passthrough.py     # Unmodified raw signal with statistical tracking
│   ├── decoders/              # Demodulation & symbol decoding
│   │   ├── null_decoder.py    # Baseline pass-through decoder
│   │   └── beacon_decoder.py  # Live beacon decoder: LOCKING -> CALIBRATING -> DECODING
│   └── README.md              # Documentation on writing preprocessors and decoders
│
├── als_streamer/              # Hardware acquisition tools
│   ├── als_sdk_streamer.py    # Public Android SensorManager API streamer (via app_process)
│   ├── als_sysfs_streamer.py  # Direct kernel sysfs driver streamer (RGBW raw channels)
│   ├── helpers/               # Java source & build utilities
│   │   ├── build_dex.py       # Automated javac + R8/D8 Dalvik bytecode compiler
│   │   └── java/
│   │       └── LightStreamer.java # Public SensorEventListener Java source
│   ├── api/                   # Build helper interface
│   └── build/                 # Compiled Dalvik bytecode (light_streamer.dex)
│
└── web_app/                   # Real-Time FastAPI Web Dashboard & Optical Transmitter
    ├── app.py                 # FastAPI app, REST endpoints, and CLI launcher
    ├── bridge.py              # Async ALS ingestion bridge & statistical engine
    ├── beacon_service.py      # Beacon Lab: render queue, trials, campaigns, results
    ├── beacon_routes.py       # /api/beacon/* REST endpoints
    ├── config.py              # Server defaults and paths
    └── static/                # Frontend dashboard assets
        ├── index.html         # Live monitoring dashboard & optical screen
        ├── favicon.svg        # Browser icon
        ├── css/style.css      # Dark-mode responsive styling
        └── js/
            ├── chart_manager.js # Chart.js rolling window controller
            ├── app.js         # SSE client & statistical calculations
            └── transmitter.js # Optical transmitter client & fullscreen controller
```

---

## Documentation

- [docs/MODULATION_AND_DECODING.md](docs/MODULATION_AND_DECODING.md) — every modulation scheme and decoder: principles, parameters, diagrams, limits.
- [beacon/README.md](beacon/README.md) — luminance beacon package and Beacon Lab workflow.
- [receivers/README.md](receivers/README.md), [generators/README.md](generators/README.md) — writing new decoders / generators.

---

## Teammate Quickstart

### Prerequisites
1. **Python**: Python `>= 3.10` (Python 3.11, 3.12, or 3.13 recommended)
2. **Android Debug Bridge (ADB)**: Available on `PATH` (`adb devices`)
3. **Java JDK** *(optional, only needed if modifying `LightStreamer.java`)*: JDK 8+ with `javac` and `java` on `PATH`

---

### Step 1: Clone & Environment Setup

#### Option A: Using `uv` (Recommended - Ultra Fast)
If you have [`uv`](https://docs.astral.sh/uv/) installed:
```powershell
# Clone the repository
git clone <REPO_URL>
cd IS593_IoT_Security

# Install all dependencies and project CLI tools automatically
uv sync
```

#### Option B: Using Standard Python & `pip`
```powershell
# Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1    # On Windows PowerShell
# source .venv/bin/activate     # On Linux / macOS

# Install dependencies
pip install -r requirements.txt
pip install -e .
```

---

### Step 2: Running the Applications

#### 1. Real-Time Web Dashboard

* **With Physical Phone Connected** (USB debugging enabled):
  ```powershell
  python web_app/app.py
  # or using the CLI command:
  als-web
  ```

* **In Simulation Mode** (No phone needed, generates realistic ambient fluctuations & noise):
  ```powershell
  python web_app/app.py --mock
  # or with automatic browser opening:
  python web_app/app.py --mock --open
  ```

* **Access the Dashboard & API**:
  - **Live Web Interface**: [http://127.0.0.1:8080](http://127.0.0.1:8080)
  - **Interactive OpenAPI/Swagger Docs**: [http://127.0.0.1:8080/docs](http://127.0.0.1:8080/docs)

---

#### 2. Command-Line Streamers

* **Stream via Android SensorManager SDK (standard app behaviour)**:
  ```powershell
  python als_streamer/als_sdk_streamer.py --csv session.csv
  # or using CLI command:
  als-stream --csv session.csv
  ```

* **Stream via Sysfs Driver Directly (RGBW raw channels, requires root/su)**:
  ```powershell
  python als_streamer/als_sysfs_streamer.py --su --interval 0.2 --csv raw_channels.csv
  # or using CLI command:
  als-sysfs --su --interval 0.2
  ```

---

#### 3. Optical Code Generators & Experiments (CLI)

* **List available optical generators**:
  ```powershell
  als-gen --list
  # or
  python -m generators.cli --list
  ```

* **Generate a new random code and export animated GIF**:
  ```powershell
  als-gen --gen binary_ook --new-code --fps 5.0 --export-gif ook_test.gif
  ```

* **Export individual frames to directory**:
  ```powershell
  als-gen --gen rgbw_color --code RGBWRWGB --export-dir ./experiment_frames
  ```

---

## Features & Capabilities

- **Beacon Lab**: render luminance-beacon videos (gray or real footage), A/B compare, run fullscreen trials and parameter-sweep campaigns, monitor the live decoder, and plot aggregated results (success rate, error rate, margins vs any parameter). Trials are saved in `experiments/results/`. See [beacon/README.md](beacon/README.md).
- **Optical Code Transmitter**: Selectable image/video code generators for covert channel experiments with dynamic auto-discovery.
- **Receiver Processing Pipeline**: Modular preprocessor & decoder pipeline (`receivers/`) supporting live z-score normalization ($z = \frac{x - \mu}{\sigma}$), min-max scaling, and real-time visualization toggles.
- **Dual Display Modes**: Embedded live preview directly alongside sensor metrics, or instant Full Page / Fullscreen mode to project maximum luminance onto the sensor.
- **FastAPI Backend**: Native async event generator streaming Server-Sent Events (SSE) at $\approx 5\text{ Hz}$.
- **Online Statistical Metrics**: Mean ($\mu$), sample standard deviation ($\sigma$), min/max span, relative variation ($\%$), dynamic Hz rate.
- **Configurable Time-Series Visualizer**: Live rolling window toggles (`10s`, `30s`, `60s`, `2m`, `All`).
- **Data Export**: Immediate CSV recording download via UI or `GET /api/export`, and animated GIF export for optical transmissions.
- **Zero-Config Teammate Onboarding**: Clean dependency manifests (`pyproject.toml`, `requirements.txt`).

