"""Ambient light streamer #2: read the sensor driver's sysfs files directly.

The Galaxy S7 (TMD49xx) exposes the raw channels in
/sys/class/sensors/light_sensor/raw_data (R,G,B,W/clear,...) and `lux`.
This polls those files over adb in one persistent shell, bypassing the
Android sensor framework.

NOTE: on a stock, non-rooted S7 (Android 8, SELinux enforcing) the adb
shell user is denied access to these files (label sysfs_sensor_writable).
This script does not try to bypass that: it needs a device where the
shell can read them (root via `su`, or a permissive build). Use --su to
read through `su -c` on a rooted phone.

Usage:
    python als_sysfs_streamer.py [--serial SERIAL] [--su] [--interval 0.2] [--csv out.csv]
"""

import argparse
import os
import subprocess
import sys
import time
from contextlib import contextmanager

if sys.platform == "win32":
    os.environ.setdefault("ADB_LIBUSB", "0")

SYSFS_DIR = "/sys/class/sensors/light_sensor"
# Channel names for raw_data of the TMD49xx driver (extra fields kept as ch<N>).
CHANNELS = ["r", "g", "b", "w"]


def adb_cmd(serial, *args):
    return ["adb", *(["-s", serial] if serial else []), *args]


def parse_raw(text):
    """'r,g,b,w[,...]' -> list of ints (tolerates spaces and trailing junk)."""
    parts = [p for p in text.replace(" ", ",").split(",") if p.strip()]
    return [int(p) for p in parts]


def stream(serial=None, interval=0.2, use_su=False, duration=None):
    """Yield (host_ts_s, lux, channels_dict)."""
    loop = (
        f'while true; do echo "$(cat {SYSFS_DIR}/raw_data 2>&1)|'
        f'$(cat {SYSFS_DIR}/lux 2>&1)"; sleep {interval}; done'
    )
    shell = f"su -c '{loop}'" if use_su else loop
    cmd = adb_cmd(serial, "shell", shell)
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    ) as proc:
        start = time.time()
        if proc.stdout is None:
            return
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            raw, _, lux = line.partition("|")
            if (
                "denied" in line.lower()
                or "no such" in line.lower()
                or "not found" in line.lower()
            ):
                sys.exit(
                    f"Cannot read {SYSFS_DIR}: {line}\n"
                    "The adb shell user lacks permission (SELinux). "
                    "Needs a rooted phone (try --su)."
                )
            vals = parse_raw(raw)
            chans = {
                (CHANNELS[i] if i < len(CHANNELS) else f"ch{i}"): v
                for i, v in enumerate(vals)
            }
            yield time.time(), lux.strip(), chans
            if duration and time.time() - start >= duration:
                break


@contextmanager
def open_csv_sink(path):
    """Context manager for safely handling optional CSV recording sink."""
    if not path:
        yield None
        return
    with open(path, "a", buffering=1) as f:
        if f.tell() == 0:
            f.write("host_ts_s,lux,r,g,b,w\n")
        yield f


def main():
    doc_desc = (__doc__ or "").strip().split("\n")[0]
    ap = argparse.ArgumentParser(description=doc_desc)
    ap.add_argument("--serial")
    ap.add_argument("--su", action="store_true", help="read via su -c (rooted phone)")
    ap.add_argument("--interval", type=float, default=0.2, help="poll period in s")
    ap.add_argument("--csv")
    ap.add_argument("--duration", type=float)
    args = ap.parse_args()

    with open_csv_sink(args.csv) as csv:
        try:
            for ts, lux, ch in stream(
                args.serial, args.interval, args.su, args.duration
            ):
                print(
                    f"{ts:.3f}  lux={lux:>6}  "
                    + " ".join(f"{k}={v}" for k, v in ch.items())
                )
                if csv:
                    csv.write(
                        f"{ts:.3f},{lux},"
                        + ",".join(str(ch.get(k, "")) for k in CHANNELS)
                        + "\n"
                    )
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
