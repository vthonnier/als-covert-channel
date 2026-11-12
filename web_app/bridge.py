"""Fully asynchronous ALS stream bridge for hardware acquisition and mock simulation."""

import asyncio
import collections
import math
import os
import random
import subprocess
import sys
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager, suppress
from typing import Any

from receivers.pipeline import ReceiverPipeline

from .config import (
    ALS_STREAMER_DIR,
    DEX_REMOTE,
    MAX_BUFFER_POINTS,
    MOCK_BASE_LUX,
)


def _get_dex_builder():
    """Dynamically resolves the build_dex helper from als_streamer."""
    try:
        from als_streamer.helpers.build_dex import build

        return build
    except ImportError:
        import importlib

        helpers_dir = ALS_STREAMER_DIR / "helpers"
        if str(helpers_dir) not in sys.path:
            sys.path.insert(0, str(helpers_dir))
        try:
            mod = importlib.import_module("build_dex")
            return getattr(mod, "build", None)
        except ImportError:
            return None


class ALSStreamBridge:
    """Asynchronous stream manager, non-blocking broadcaster, and online statistics engine."""

    def __init__(self, serial: str | None = None, default_source: str = "device"):
        self.serial = serial
        self.source = default_source  # 'device' or 'mock'
        self.paused = False
        self.running = False
        self._task: asyncio.Task | None = None
        self._proc: asyncio.subprocess.Process | None = None

        # Asynchronous subscriber queues (no thread locks needed in single-threaded event loop)
        self._subscribers: set[asyncio.Queue] = set()

        # Rolling history buffer (max points)
        self.history = collections.deque(maxlen=MAX_BUFFER_POINTS)

        # Session metrics state
        self.session_count = 0
        self.session_sum = 0.0
        self.session_sum_sq = 0.0
        self.session_min = float("inf")
        self.session_max = float("-inf")
        self.session_start_time: float | None = None
        self.latest_sample: dict | None = None

        # Device & Hardware status
        self.sensor_name = "Detecting sensor..."
        self.status_message = "Initializing"

        # Signal processing pipeline (preprocessing & decoding)
        self.pipeline = ReceiverPipeline()

        # Extension points (used by the Beacon Lab service)
        # hooks called as hook(host_ts, dev_ts, lux, processed_sample)
        self.sample_hooks: list[Callable[[float, int, float, Any], None]] = []
        # returns simulated screen lux for the mock source (None = ambient only)
        self.mock_screen_provider: Callable[[float], float | None] | None = None

    @asynccontextmanager
    async def subscribe(self) -> AsyncGenerator[asyncio.Queue, None]:
        """Asynchronous context manager for SSE client subscriptions."""
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._subscribers.add(q)
        try:
            yield q
        finally:
            self._subscribers.discard(q)

    def broadcast(self, message: dict) -> None:
        """Non-blocking delivery to all active async subscribers."""
        for q in self._subscribers:
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:
                # Discard oldest sample if slow client queue overflows
                with suppress(asyncio.QueueEmpty, asyncio.QueueFull):
                    q.get_nowait()
                    q.put_nowait(message)

    def record_sample(
        self, host_ts: float, lux: float, dev_ts: int | None = None
    ) -> None:
        """Record sample, run receiver pipeline, update metrics, and broadcast to SSE subscribers."""
        if self.paused:
            return

        if self.session_start_time is None:
            self.session_start_time = host_ts

        # Execute receiver pipeline (preprocessing + decoding)
        proc = self.pipeline.process(host_ts, lux, dev_ts)

        self.session_count += 1
        self.session_sum += lux
        self.session_sum_sq += lux * lux
        self.session_min = min(self.session_min, lux)
        self.session_max = max(self.session_max, lux)

        sample = {
            "ts": round(proc.ts, 3),
            "dev_ts": proc.dev_ts,
            "lux": round(proc.raw_lux, 2),
            "processed": round(proc.value, 4),
            "mean": round(proc.mean, 2),
            "std": round(proc.std, 2),
            "preprocessor": self.pipeline.preprocessor.id,
            "decoder": self.pipeline.decoder.id,
            "decoded": proc.decoded.to_dict() if proc.decoded else None,
        }
        self.latest_sample = sample
        self.history.append(sample)

        self.broadcast({"type": "point", "data": sample})

        for hook in list(self.sample_hooks):
            try:
                hook(proc.ts, proc.dev_ts, proc.raw_lux, proc)
            except Exception as exc:  # a faulty hook must never stop acquisition
                print(f"[!] sample hook failed: {exc}")

        if self.pipeline.decoder.id != "none":
            self.broadcast({"type": "decoder_state", "data": self.pipeline.decoder.get_info()})

    def clear(self) -> None:
        """Reset history buffer, pipeline states, and session statistics."""
        self.pipeline.reset()
        self.history.clear()
        self.session_count = 0
        self.session_sum = 0.0
        self.session_sum_sq = 0.0
        self.session_min = float("inf")
        self.session_max = float("-inf")
        self.session_start_time = time.time()
        self.latest_sample = None
        self.broadcast({"type": "cleared"})

    def _reprocess_history(self) -> None:
        """Re-run active pipeline across buffered history so UI switches apply immediately."""
        if not self.history:
            return

        self.pipeline.reset()
        updated_samples: list[dict] = []
        prep_id = self.pipeline.preprocessor.id
        dec_id = self.pipeline.decoder.id

        for item in list(self.history):
            proc = self.pipeline.process(item["ts"], item["lux"], item.get("dev_ts"))
            updated_samples.append(
                {
                    "ts": round(proc.ts, 3),
                    "dev_ts": proc.dev_ts,
                    "lux": round(proc.raw_lux, 2),
                    "processed": round(proc.value, 4),
                    "mean": round(proc.mean, 2),
                    "std": round(proc.std, 2),
                    "preprocessor": prep_id,
                    "decoder": dec_id,
                    "decoded": proc.decoded.to_dict() if proc.decoded else None,
                }
            )

        self.history.clear()
        self.history.extend(updated_samples)
        self.latest_sample = updated_samples[-1]

    def set_preprocessor(self, preprocessor_id: str, **params) -> dict:
        """Dynamically switch active preprocessor and recompute buffered history."""
        self.pipeline.set_preprocessor(preprocessor_id, **params)
        self._reprocess_history()
        info = self.pipeline.preprocessor.get_info()
        self.broadcast(
            {
                "type": "history_sync",
                "history": self.get_history_snapshot(),
                "preprocessor": self.pipeline.preprocessor.id,
                "decoder": self.pipeline.decoder.id,
            }
        )
        return info

    def set_decoder(self, decoder_id: str, **params) -> dict:
        """Dynamically switch active decoder and recompute buffered history."""
        self.pipeline.set_decoder(decoder_id, **params)
        self._reprocess_history()
        info = self.pipeline.decoder.get_info()
        self.broadcast(
            {
                "type": "history_sync",
                "history": self.get_history_snapshot(),
                "preprocessor": self.pipeline.preprocessor.id,
                "decoder": self.pipeline.decoder.id,
            }
        )
        return info

    def arm_decoder(self, decoder_id: str, params: dict | None = None) -> dict:
        """Switch decoder WITHOUT reprocessing history (fresh state for a trial)."""
        self.pipeline.set_decoder(decoder_id, **(params or {}))
        info = self.pipeline.decoder.get_info()
        self.broadcast({"type": "decoder_state", "data": info})
        return info

    def get_pipeline_status(self) -> dict:
        """Return diagnostic status of active receiver pipeline."""
        return self.pipeline.get_status()

    def set_source(self, source: str) -> None:
        """Switch source between 'device' and 'mock'."""
        if source in ("device", "mock") and source != self.source:
            self.source = source
            # If switching away from device, terminate active adb process immediately
            if self._proc and self._proc.returncode is None:
                with suppress(ProcessLookupError, OSError):
                    self._proc.terminate()

            if source == "mock":
                self.sensor_name = "Simulated ALS (Mock)"
                self.status_message = "Streaming (Mock)"
            else:
                self.sensor_name = "Detecting sensor..."
                self.status_message = "Connecting to device..."

            self._broadcast_status("info")

    def set_paused(self, paused: bool) -> None:
        self.paused = paused

    def get_stats(self) -> dict:
        """Calculate and return aggregate statistical metrics."""
        count = self.session_count
        if count == 0:
            return {
                "count": 0,
                "current": None,
                "mean": 0.0,
                "std": 0.0,
                "min": 0.0,
                "max": 0.0,
                "range": 0.0,
                "sensor_name": self.sensor_name,
                "source": self.source,
                "paused": self.paused,
                "status": self.status_message,
                "preprocessor": self.pipeline.preprocessor.id,
                "decoder": self.pipeline.decoder.id,
            }

        mean = self.session_sum / count
        variance = (self.session_sum_sq / count) - (mean * mean)
        std = math.sqrt(max(0.0, variance))

        return {
            "count": count,
            "current": self.latest_sample["lux"] if self.latest_sample else None,
            "mean": round(mean, 2),
            "std": round(std, 2),
            "min": round(self.session_min, 2),
            "max": round(self.session_max, 2),
            "range": round(self.session_max - self.session_min, 2),
            "sensor_name": self.sensor_name,
            "source": self.source,
            "paused": self.paused,
            "status": self.status_message,
            "preprocessor": self.pipeline.preprocessor.id,
            "decoder": self.pipeline.decoder.id,
        }

    def get_history_snapshot(self) -> list[dict]:
        return list(self.history)

    async def start(self) -> None:
        """Starts the background asynchronous worker task."""
        if self.running:
            return
        self.running = True
        self._task = asyncio.create_task(self._worker_loop())

    async def stop(self) -> None:
        """Gracefully stops background ingestion and terminates child processes."""
        self.running = False
        if self._proc and self._proc.returncode is None:
            with suppress(ProcessLookupError, OSError, TimeoutError):
                self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), timeout=2.0)
            if self._proc.returncode is None:
                with suppress(ProcessLookupError, OSError):
                    self._proc.kill()

        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task

    def _adb_cmd(self, *args) -> list[str]:
        return ["adb", *(["-s", self.serial] if self.serial else []), *args]

    @staticmethod
    def _adb_env() -> dict[str, str]:
        """Return environment for ADB subprocesses (disables buggy libusb backend on Windows)."""
        env = os.environ.copy()
        if sys.platform == "win32":
            # Platform-Tools 35-37 libusb backend on Windows crashes (0xc0000409) with
            # Samsung USB composite interfaces; native WinUSB (ADB_LIBUSB=0) is stable.
            env.setdefault("ADB_LIBUSB", "0")
        return env

    def _run_adb_daemon_init(self, restart: bool = False) -> None:
        """Start (or restart) the ADB server without pipe inheritance hangs on Windows."""
        env = self._adb_env()
        if restart:
            subprocess.run(
                ["adb", "kill-server"],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
        subprocess.run(
            ["adb", "start-server"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )

    def _broadcast_status(self, level: str = "info") -> None:
        """Broadcast current status, backend mode, and sensor info to all SSE subscribers."""
        self.broadcast(
            {
                "type": "status",
                "data": {
                    "status": self.status_message,
                    "level": level,
                    "sensor_name": self.sensor_name,
                    "source": self.source,
                },
            }
        )

    async def _check_adb_device(self) -> tuple[bool, str]:
        """Check if target Android device is connected and online in ADB."""
        env = self._adb_env()
        try:
            # Ensure daemon is started cleanly with DEVNULL so fork-server never holds stdout pipes
            await asyncio.to_thread(self._run_adb_daemon_init, False)

            res = await asyncio.to_thread(
                subprocess.run,
                self._adb_cmd("devices"),
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=8,
            )
            if res.returncode != 0 and (
                "protocol fault" in res.stderr.lower()
                or "connection reset" in res.stderr.lower()
            ):
                # Recover from a crashed libusb ADB daemon by restarting with ADB_LIBUSB=0
                await asyncio.to_thread(self._run_adb_daemon_init, True)
                res = await asyncio.to_thread(
                    subprocess.run,
                    self._adb_cmd("devices"),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=8,
                )

            if res.returncode != 0:
                return False, f"ADB error: {res.stderr.strip()}"
            lines = [ln.strip() for ln in res.stdout.strip().splitlines() if ln.strip()]
            devices = []
            for ln in lines[1:]:  # skip header
                parts = ln.split()
                if len(parts) >= 2:
                    devices.append((parts[0], parts[1]))
            if not devices:
                return (
                    False,
                    "No Android device detected on ADB. Unplug/replug USB cable or switch to Mock mode.",
                )
            if self.serial:
                matching = [d for d in devices if d[0] == self.serial]
                if not matching:
                    return False, f"Device {self.serial} not found in ADB."
                serial, state = matching[0]
            else:
                serial, state = devices[0]

            if state != "device":
                return (
                    False,
                    f"Android device {serial} is {state}. Unplug & replug USB cable (with screen unlocked).",
                )
            return True, serial
        except (subprocess.SubprocessError, OSError, TimeoutError) as e:
            return False, f"ADB check failed: {e!s}"

    async def _run_mock(self) -> None:
        """Simulate realistic ambient light fluctuation asynchronously."""
        self.sensor_name = "Simulated Light Sensor (Mock)"
        self.status_message = "Streaming (Mock)"
        self._broadcast_status("success")
        base_lux = MOCK_BASE_LUX

        while self.running and self.source == "mock":
            t = time.time()
            screen = self.mock_screen_provider(t) if self.mock_screen_provider else None
            if screen is not None:
                # phone lying on a playing screen: the screen dominates the light
                lux = screen
            else:
                drift = 25.0 * math.sin(t * 0.15) + 10.0 * math.cos(t * 0.6)
                noise = random.gauss(0, 1.5)
                lux = max(0.0, base_lux + drift + noise)
            self.record_sample(t, lux, int(t * 1000))
            await asyncio.sleep(0.18 + random.uniform(0.01, 0.03))  # ~5 Hz non-blocking

    async def _run_device(self) -> None:
        """Stream sensor readings from connected Android device via adb asynchronously."""
        device_ok, msg = await self._check_adb_device()
        if not device_ok:
            self.status_message = msg
            self._broadcast_status("warning")
            await asyncio.sleep(2.0)
            return

        self.status_message = "Building DEX and checking ADB..."
        self._broadcast_status("info")
        try:
            builder = _get_dex_builder()
            if builder:
                # Offload blocking Java compilation to threadpool so event loop never blocks
                dex = await asyncio.to_thread(builder)
            else:
                dex = ALS_STREAMER_DIR / "build" / "light_streamer.dex"

            if not dex.exists():
                raise FileNotFoundError(f"DEX not found at {dex}")

            # Non-blocking ADB push
            env = self._adb_env()
            push_res = await asyncio.to_thread(
                subprocess.run,
                self._adb_cmd("push", str(dex), DEX_REMOTE),
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if push_res.returncode != 0:
                raise RuntimeError(f"ADB push failed: {push_res.stderr.strip()}")

            self.status_message = "Starting app_process on device..."
            self._broadcast_status("info")
            cmd = self._adb_cmd(
                "shell",
                f"CLASSPATH={DEX_REMOTE} exec app_process /data/local/tmp LightStreamer",
            )

            # Asynchronous subprocess with non-blocking stdout reading
            self._proc = await asyncio.create_subprocess_exec(
                *cmd,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )

            stdout = self._proc.stdout
            if stdout is None:
                raise RuntimeError("Process stdout stream is not available")

            try:
                while self.running and self.source == "device":
                    line_bytes = await stdout.readline()
                    if not line_bytes:
                        break
                    line = line_bytes.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue

                    if line.startswith("DATA:"):
                        try:
                            parts = line[5:].split(",")
                            if len(parts) >= 2:
                                dev_ts = int(parts[0].strip())
                                lux = float(parts[1].strip())
                                if self.status_message != "Streaming live":
                                    self.status_message = "Streaming live"
                                    self._broadcast_status("success")
                                self.record_sample(time.time(), lux, dev_ts)
                        except (ValueError, IndexError):
                            continue
                    elif "[INFO] Found sensor:" in line:
                        self.sensor_name = line.split("Found sensor:", 1)[1].strip()
                        self._broadcast_status("info")
                    elif "[ERROR]" in line or "error:" in line.lower():
                        self.status_message = f"Device error: {line}"
                        self._broadcast_status("danger")
                    elif "[READY]" in line:
                        self.status_message = "Device ready & streaming"
                        self._broadcast_status("success")
            finally:
                if self._proc and self._proc.returncode is None:
                    with suppress(ProcessLookupError, OSError, TimeoutError):
                        self._proc.terminate()
                        await asyncio.wait_for(self._proc.wait(), timeout=2.0)
                    if self._proc.returncode is None:
                        with suppress(ProcessLookupError, OSError):
                            self._proc.kill()
                self._proc = None

        except (subprocess.SubprocessError, OSError, RuntimeError, ValueError) as e:
            self.status_message = f"Device connection error: {e!s}"
            self._broadcast_status("danger")
            await asyncio.sleep(2.0)

    async def _worker_loop(self) -> None:
        """Top-level supervisor loop managing active ingestion mode."""
        while self.running:
            try:
                if self.source == "mock":
                    await self._run_mock()
                else:
                    await self._run_device()
            except asyncio.CancelledError:
                break
            except (subprocess.SubprocessError, OSError, RuntimeError, ValueError) as e:
                self.status_message = f"Loop error: {e!s}"
            await asyncio.sleep(0.5)
