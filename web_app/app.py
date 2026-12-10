#!/usr/bin/env python3
"""Ambient Light Sensor (ALS) Web Visualizer - FastAPI Application."""

import argparse
import asyncio
import io
import json
import socket
import sys
import time
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path

# Ensure project imports resolve
BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from generators.registry import get_registry
from receivers.registry import get_decoder_registry, get_preprocessor_registry
from web_app.beacon_routes import create_beacon_router
from web_app.beacon_service import BeaconLab
from web_app.bridge import ALSStreamBridge
from web_app.config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    FALLBACK_PORTS,
    GENERATED_VIDEOS_DIR,
    STATIC_DIR,
    VIDEOS_DIR,
)

# uvicorn server instance (set by main) so long-lived streams can see Ctrl+C
_server: uvicorn.Server | None = None


def server_exiting() -> bool:
    """True once uvicorn received Ctrl+C / SIGTERM."""
    return _server is not None and _server.should_exit


# Global bridge instance (configured at startup or via CLI)
bridge = ALSStreamBridge(default_source="device")

# Beacon Lab (video beacons, trials, campaigns, results)
beacon_lab = BeaconLab(bridge)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI lifespan context: starts background ALS ingestion on startup, stops on shutdown."""
    await bridge.start()
    yield
    await bridge.stop()


# Create FastAPI application
app = FastAPI(
    title="Ambient Light Sensor (ALS) Live Monitor",
    description="Real-time web visualizer and metrics engine for ALS sensor data.",
    version="1.0.0",
    lifespan=lifespan,
)

# Allow CORS for flexible local development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def disable_static_cache(request: Request, call_next):
    """Prevent browsers from serving stale HTML/JS/CSS assets across updates."""
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith(("/js/", "/css/")) or path.endswith(".html"):
        response.headers["Cache-Control"] = (
            "no-store, no-cache, must-revalidate, max-age=0"
        )
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


# Mount static asset folders
app.mount("/css", StaticFiles(directory=STATIC_DIR / "css"), name="css")
app.mount("/js", StaticFiles(directory=STATIC_DIR / "js"), name="js")
app.mount("/fonts", StaticFiles(directory=STATIC_DIR / "fonts"), name="fonts")
GENERATED_VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/media/videos", StaticFiles(directory=VIDEOS_DIR), name="videos")
app.include_router(create_beacon_router(beacon_lab))


# --- Static & Favicon Routes ---


@app.get("/", summary="Dashboard UI", include_in_schema=False)
async def get_index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.svg", include_in_schema=False)
@app.get("/favicon.ico", include_in_schema=False)
async def get_favicon():
    return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")


# --- API Routes ---


@app.get("/api/status", summary="Get Current Sensor Statistics & System Status")
async def get_status():
    """Returns a snapshot of current illuminance metrics and hardware status."""
    return bridge.get_stats()


class ControlRequest(BaseModel):
    action: str  # 'clear', 'pause', 'resume', 'set_source'
    source: str | None = None  # 'device' or 'mock'


@app.post("/api/control", summary="Control Stream Execution")
async def control_stream(req: ControlRequest):
    """Controls stream state: clearing buffer, toggling pause, or switching source."""
    action = req.action.lower()

    if action == "clear":
        bridge.clear()
    elif action == "pause":
        bridge.set_paused(True)
    elif action == "resume":
        bridge.set_paused(False)
    elif action == "set_source":
        if req.source in ("device", "mock"):
            bridge.set_source(req.source)
        else:
            raise HTTPException(
                status_code=400, detail="Source must be 'device' or 'mock'"
            )
    else:
        raise HTTPException(status_code=400, detail=f"Unknown action: {req.action}")

    return {"status": "ok", "action": action}


@app.get("/api/stream", summary="Real-Time Server-Sent Events (SSE) Stream")
async def stream_lux(request: Request):
    """Streams real-time lux readings to connected clients via Server-Sent Events."""

    async def event_generator():
        # Initial state handshake with recent history snapshot
        init_payload = {
            "type": "init",
            "history": bridge.get_history_snapshot(),
            "sensor_name": bridge.sensor_name,
            "source": bridge.source,
            "status": bridge.status_message,
            "preprocessor": bridge.pipeline.preprocessor.id,
            "decoder": bridge.pipeline.decoder.id,
        }
        yield f"data: {json.dumps(init_payload)}\n\n"

        # Subscription lifecycle managed via async context handler
        async with bridge.subscribe() as subscriber_q:
            idle_s = 0.0
            # Stop when the client disconnects or the server is shutting down
            # (otherwise uvicorn waits for this stream forever on Ctrl+C)
            while not server_exiting():
                if await request.is_disconnected():
                    break

                try:
                    # Short timeout so a shutdown is noticed within ~1 s
                    item = await asyncio.wait_for(subscriber_q.get(), timeout=1.0)
                    idle_s = 0.0
                    yield f"data: {json.dumps(item)}\n\n"
                except TimeoutError:
                    idle_s += 1.0
                    if idle_s >= 5.0:
                        # Heartbeat keepalive ping to prevent connection drops
                        idle_s = 0.0
                        yield ": keepalive\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/export", summary="Export Recorded Stream as CSV")
async def export_csv():
    """Generates and downloads a CSV of all recorded illuminance samples."""
    with io.StringIO() as buffer:
        buffer.write("host_ts_s,device_epoch_ms,raw_lux,processed_val,mean,std\n")
        for sample in bridge.get_history_snapshot():
            raw_lux = sample.get("lux", 0.0)
            proc_val = sample.get("processed", raw_lux)
            m = sample.get("mean", raw_lux)
            s = sample.get("std", 0.0)
            buffer.write(
                f"{sample['ts']:.3f},{sample['dev_ts']},{raw_lux:.2f},{proc_val:.4f},{m:.2f},{s:.2f}\n"
            )
        csv_content = buffer.getvalue()

    filename = f"als_lux_{int(time.time())}.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --- Receiver Pipeline Routes (Preprocessing & Decoding) ---


class SwitchPipelineRequest(BaseModel):
    id: str
    params: dict = {}


@app.get("/api/receivers/preprocessors", summary="List Available Signal Preprocessors")
async def list_preprocessors():
    """Returns all dynamically discovered time-series preprocessors."""
    reg = get_preprocessor_registry()
    return {
        "preprocessors": reg.list_info(),
        "active": bridge.pipeline.preprocessor.id,
    }


@app.get("/api/receivers/decoders", summary="List Available Signal Decoders")
async def list_decoders():
    """Returns all dynamically discovered optical decoders."""
    reg = get_decoder_registry()
    return {
        "decoders": reg.list_info(),
        "active": bridge.pipeline.decoder.id,
    }


@app.post("/api/receivers/preprocessor", summary="Switch Active Signal Preprocessor")
async def switch_preprocessor(req: SwitchPipelineRequest):
    """Dynamically activates a preprocessor in the receiver pipeline."""
    try:
        info = bridge.set_preprocessor(req.id, **req.params)
        return {
            "status": "ok",
            "active": info,
            "history": bridge.get_history_snapshot(),
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/receivers/decoder", summary="Switch Active Signal Decoder")
async def switch_decoder(req: SwitchPipelineRequest):
    """Dynamically activates a decoder in the receiver pipeline."""
    try:
        info = bridge.set_decoder(req.id, **req.params)
        return {
            "status": "ok",
            "active": info,
            "history": bridge.get_history_snapshot(),
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/receivers/status", summary="Get Receiver Pipeline Status")
async def get_receiver_status():
    """Returns the current state and configuration of active receiver stages."""
    return bridge.get_pipeline_status()


# --- Code Generator Routes ---


class CodeGenerateRequest(BaseModel):
    length: int | None = None
    params: dict = {}


class RenderFramesRequest(BaseModel):
    code: str
    fps: float | None = None
    params: dict = {}


@app.get("/api/generators", summary="List Available Luminance Code Generators")
async def list_generators():
    """Returns metadata for all dynamically discovered optical code generators."""
    registry = get_registry()
    return {"generators": registry.list_info()}


@app.post(
    "/api/generators/{generator_id}/code", summary="Generate New Code for a Generator"
)
async def generate_code_endpoint(
    generator_id: str, req: CodeGenerateRequest | None = None
):
    """Invokes the generator's code generation function to produce a valid payload."""
    registry = get_registry()
    gen = registry.get(generator_id)
    if not gen:
        raise HTTPException(
            status_code=404, detail=f"Generator '{generator_id}' not found"
        )

    length = req.length if req else None
    params = req.params if req else {}
    code = gen.generate_code(length=length, **params)
    return {
        "generator_id": generator_id,
        "name": gen.name,
        "code": code,
    }


@app.post(
    "/api/generators/{generator_id}/render", summary="Render Optical Frames from Code"
)
async def render_frames_endpoint(generator_id: str, req: RenderFramesRequest):
    """Renders the sequence of optical image frames from the given code."""
    registry = get_registry()
    gen = registry.get(generator_id)
    if not gen:
        raise HTTPException(
            status_code=404, detail=f"Generator '{generator_id}' not found"
        )

    # 'code' and 'fps' are explicit arguments: never let params override them
    params = {k: v for k, v in req.params.items() if k not in ("code", "fps")}
    try:
        result = gen.generate_frames(
            code=req.code,
            fps=req.fps,
            **params,
        )
        return result.to_dict()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Render failed: {exc}") from exc


@app.get(
    "/api/generators/{generator_id}/export-gif",
    summary="Export Code Sequence as Animated GIF",
)
async def export_gif_endpoint(
    generator_id: str,
    code: str,
    fps: float | None = None,
    mode: str = "fullscreen",
):
    """Generates and returns an animated GIF of the optical transmission sequence."""
    registry = get_registry()
    gen = registry.get(generator_id)
    if not gen:
        raise HTTPException(
            status_code=404, detail=f"Generator '{generator_id}' not found"
        )

    result = gen.generate_frames(code=code, fps=fps, mode=mode)

    # Render into in-memory GIF buffer
    import base64

    from PIL import Image

    pil_images: list[Image.Image] = []
    durations: list[int] = []

    for frame in result.frames:
        _, b64_data = frame.data_url.split(",", 1)
        raw_bytes = base64.b64decode(b64_data)
        img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        pil_images.append(img)
        durations.append(frame.duration_ms)

    gif_buffer = io.BytesIO()
    if pil_images:
        pil_images[0].save(
            gif_buffer,
            format="GIF",
            save_all=True,
            append_images=pil_images[1:],
            duration=durations,
            loop=0,
        )
    gif_bytes = gif_buffer.getvalue()

    filename = f"{generator_id}_{int(time.time())}.gif"
    return Response(
        content=gif_bytes,
        media_type="image/gif",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --- Helper & CLI Launcher ---


def is_port_in_use(port: int, host: str = DEFAULT_HOST) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex((host, port)) == 0


def find_available_port(preferred_port: int, host: str) -> int:
    if not is_port_in_use(preferred_port, host):
        return preferred_port
    for port in FALLBACK_PORTS:
        if not is_port_in_use(port, host):
            return port
    return preferred_port


def main():
    parser = argparse.ArgumentParser(
        description="Ambient Light Sensor (ALS) Real-Time Web Visualizer (FastAPI)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help="Host interface to bind")
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help="Port to listen on"
    )
    parser.add_argument("--serial", help="Target Android ADB device serial")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Start in mock simulation mode (no phone needed)",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Automatically open the dashboard in your default browser",
    )
    args = parser.parse_args()

    port = find_available_port(args.port, args.host)
    default_source = "mock" if args.mock else "device"

    # Configure global bridge before server startup
    bridge.serial = args.serial
    bridge.set_source(default_source)

    url = f"http://{args.host}:{port}"
    docs_url = f"{url}/docs"

    print("=" * 68)
    print("  [*] Ambient Light Sensor (ALS) Web Visualizer - FastAPI")
    print("=" * 68)
    print(f"  * Web Dashboard:  {url}")
    print(f"  * Interactive API: {docs_url}")
    print(f"  * Initial Source: {default_source.upper()}")
    if args.serial:
        print(f"  * ADB Target:     {args.serial}")
    print("=" * 68)
    print(f"  Open {url} in your browser. Press Ctrl+C to stop.")
    print("=" * 68)

    if args.open:
        webbrowser.open(url)

    global _server
    config = uvicorn.Config(
        app,
        host=args.host,
        port=port,
        log_level="info",
        # safety net: force-close remaining connections 2 s after Ctrl+C
        timeout_graceful_shutdown=2,
    )
    _server = uvicorn.Server(config)
    _server.run()


if __name__ == "__main__":
    main()
