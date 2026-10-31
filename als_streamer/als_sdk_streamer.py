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
import subprocess
import sys
import time
from pathlib import Path

from build_dex import build

DEX_REMOTE = "/data/local/tmp/light_streamer.dex"


def adb_cmd(serial, *args):
    return ["adb", *(["-s", serial] if serial else []), *args]


def stream(serial=None, duration=None):
    """Yield (device_ts_ms, host_ts_s, lux) tuples until stopped."""
    dex = build()  # compiles java/LightStreamer.java if it changed
    subprocess.run(adb_cmd(serial, "push", str(dex), DEX_REMOTE),
                   check=True, capture_output=True)
    proc = subprocess.Popen(
        adb_cmd(serial, "shell",
                f"CLASSPATH={DEX_REMOTE} exec app_process /data/local/tmp LightStreamer"),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    start = time.time()
    try:
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("DATA:"):
                ts, lux = line[5:].split(",")
                yield int(ts), time.time(), float(lux)
                if duration and time.time() - start >= duration:
                    break
            elif line:
                print(line, file=sys.stderr)
    finally:
        proc.terminate()  # closing adb also ends the app_process on the phone


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--serial")
    ap.add_argument("--csv", help="also append samples to this CSV file")
    ap.add_argument("--duration", type=float, help="stop after N seconds")
    args = ap.parse_args()

    csv = open(args.csv, "a", buffering=1) if args.csv else None
    if csv and csv.tell() == 0:
        csv.write("device_ts_ms,host_ts_s,lux\n")
    try:
        for dev_ts, host_ts, lux in stream(args.serial, args.duration):
            print(f"{host_ts:.3f}  lux={lux:8.1f}")
            if csv:
                csv.write(f"{dev_ts},{host_ts:.3f},{lux}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

