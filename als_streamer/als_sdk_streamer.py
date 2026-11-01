"""Ambient light streamer #1: Android SDK API (SensorManager / TYPE_LIGHT).

Mimics an app using the ambient light sensor. A small dex program
(built from java/LightStreamer.java by build_dex.py) is pushed to the phone and run with `app_process`
as the adb shell user. It registers a SensorEventListener on
Sensor.TYPE_LIGHT through the real SensorManager API, and prints lines
`DATA:<device_epoch_ms>,<lux>`. The sensor is therefore subject to the
same Android sensor service behaviour (rate, rounding) an app sees.

Usage:
    python als_sdk_streamer.py [--serial SERIAL] [--csv out.csv] [--duration SEC]
"""

import argparse
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

if sys.platform == "win32":
    os.environ.setdefault("ADB_LIBUSB", "0")

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

try:
    from als_streamer.helpers.build_dex import build
except ImportError:
    from helpers.build_dex import build

DEX_REMOTE = "/data/local/tmp/light_streamer.dex"


def adb_cmd(serial, *args):
    return ["adb", *(["-s", serial] if serial else []), *args]


def stream(serial=None, duration=None):
    """Yield (device_ts_ms, host_ts_s, lux) tuples until stopped."""
    dex = build()  # compiles java/LightStreamer.java if it changed
    subprocess.run(
        ["adb", "start-server"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    subprocess.run(
        adb_cmd(serial, "push", str(dex), DEX_REMOTE),
        stdin=subprocess.DEVNULL,
        check=True,
        capture_output=True,
    )
    cmd = adb_cmd(
        serial,
        "shell",
        f"CLASSPATH={DEX_REMOTE} exec app_process /data/local/tmp LightStreamer",
    )
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    ) as proc:
        start = time.time()
        if proc.stdout is None:
            return
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("DATA:"):
                ts, lux = line[5:].split(",")
                yield int(ts), time.time(), float(lux)
                if duration and time.time() - start >= duration:
                    break
            elif line:
                print(line, file=sys.stderr)


@contextmanager
def open_csv_sink(path):
    """Context manager for safely handling optional CSV recording sink."""
    if not path:
        yield None
        return
    with open(path, "a", buffering=1) as f:
        if f.tell() == 0:
            f.write("device_ts_ms,host_ts_s,lux\n")
        yield f


def main():
    doc_desc = (__doc__ or "").strip().split("\n")[0]
    ap = argparse.ArgumentParser(description=doc_desc)
    ap.add_argument("--serial")
    ap.add_argument("--csv", help="also append samples to this CSV file")
    ap.add_argument("--duration", type=float, help="stop after N seconds")
    args = ap.parse_args()

    with open_csv_sink(args.csv) as csv:
        try:
            for dev_ts, host_ts, lux in stream(args.serial, args.duration):
                print(f"{host_ts:.3f}  lux={lux:8.1f}")
                if csv:
                    csv.write(f"{dev_ts},{host_ts:.3f},{lux}\n")
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
