"""Configuration defaults for the Ambient Light Sensor web application."""
from pathlib import Path

# Paths
BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
ALS_STREAMER_DIR = PROJECT_ROOT / "als_streamer"
STATIC_DIR = BASE_DIR / "static"

# Server defaults
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
FALLBACK_PORTS = [8081, 8082, 8000, 8001, 8888]

# Stream defaults
MAX_BUFFER_POINTS = 3000
DEFAULT_WINDOW_SECONDS = 30
MOCK_BASE_LUX = 180.0
TARGET_HZ = 5.0

# ADB Remote Dex path
DEX_REMOTE = "/data/local/tmp/light_streamer.dex"

