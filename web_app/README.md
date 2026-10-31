# Ambient Light Sensor (ALS) Real-Time Web Visualizer (FastAPI)

A modern, high-performance real-time web application to stream, visualize, and statistically analyze illuminance (lux) data from an Android device's ambient light sensor or an offline mock simulator.

Powered by **FastAPI**, **Uvicorn**, and **Chart.js**.

---

## Architecture & Layout

```
IS593_IoT_Security/
├── als_streamer/               # Core hardware streamer & Android bridge
│   ├── als_sdk_streamer.py     # Command-line SDK streamer
│   ├── als_sysfs_streamer.py   # Direct sysfs driver streamer
│   ├── helpers/                # Build tools and Android Java source
│   │   ├── build_dex.py        # Compiles LightStreamer.java to Dalvik bytecode
│   │   └── java/
│   │       └── LightStreamer.java # Public SensorManager API listener
│   ├── api/                    # Re-exports build interface
│   └── build/                  # Generated DEX and stub jars
│
└── web_app/                    # FastAPI Web Application
    ├── app.py                  # FastAPI application, route definitions, & CLI
    ├── bridge.py               # ALSStreamBridge: multi-threaded streamer & statistics
    ├── config.py               # Application settings & constants
    └── static/                 # Frontend assets
        ├── index.html          # Semantic dashboard layout
        ├── favicon.svg         # SVG icon
        ├── css/
        │   └── style.css       # Responsive dark-theme styling
        └── js/
            ├── chart_manager.js# Chart.js time-series & rolling window controller
            └── app.js          # App controller & SSE consumer
```

---

## Quickstart

### 1. Launch with Physical Device (Default)
Ensure your Android device is connected via USB with USB debugging enabled:
```powershell
python web_app/app.py
```

### 2. Launch in Simulation Mode (Mock)
```powershell
python web_app/app.py --mock
```

### 3. Automatically Open in Browser
```powershell
python web_app/app.py --mock --open
```

### 4. Run Directly with Uvicorn
```powershell
uvicorn web_app.app:app --port 8080 --reload
```

- **Dashboard UI**: [http://127.0.0.1:8080](http://127.0.0.1:8080)
- **Interactive OpenAPI Docs**: [http://127.0.0.1:8080/docs](http://127.0.0.1:8080/docs)

---

## Key Features

- **FastAPI Core**: Minimal, readable, and idiomatic Python with automatic async lifespan management and Pydantic validation.
- **Server-Sent Events (SSE)**: Non-blocking async event generator streaming at $\approx 5\text{ Hz}$ with keepalive heartbeats and automatic disconnect cleanup.
- **Online Statistical Metrics**:
  - Current Illuminance (lux) with qualitative tag (e.g. *Office/Workspace*, *Dim Indoor*, *Direct Sunlight*)
  - Rolling Mean ($\mu$)
  - Standard Deviation ($\sigma$) & Relative Noise ($\%$)
  - Dynamic span and extrema ($\min$, $\max$, $\Delta$)
  - Sample counter & session uptime
- **Interactive Chart.js Dashboard**:
  - Configurable rolling time windows: `10s`, `30s`, `60s`, `2m`, or `All`
  - Instant blank canvas clearing without ghost traces
- **CSV Data Export**: One-click download of the complete recorded session via `/api/export`.

---

## API Endpoints

| Endpoint | Method | Description |
|---|---|---|
| `/` | `GET` | Dashboard Web Interface |
| `/docs` | `GET` | Interactive Swagger / OpenAPI documentation |
| `/api/stream` | `GET` | Server-Sent Events (SSE) live data stream |
| `/api/status` | `GET` | Current system statistics and sensor metadata |
| `/api/control` | `POST` | Execute control action: `clear`, `pause`, `resume`, `set_source` |
| `/api/export` | `GET` | Download recorded samples as CSV |
