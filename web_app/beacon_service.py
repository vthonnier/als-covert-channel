"""Beacon Lab service: video library, render queue, trials, campaigns, results.

Scientific workflow supported by the web app:

1. **Render** beacon videos (one per parameter set) -- queued, in a worker
   thread, with progress. Each video has an unmodulated reference (A/B) and
   a JSON sidecar (config, luminance traces, scene statistics).
2. **Campaign** -- a parameter grid (up to 3 swept parameters on top of base
   parameters) x N trials per point. The browser plays the videos in turn,
   fullscreen, one trial per playback. A campaign can also sweep **physical
   conditions** (distance, angle, ambient light...): those points are played
   in blocks and the browser asks the operator to change the setup between
   blocks.
3. **Trial** -- ALS samples captured during one playback, the live decoder
   events, and the offline analysis (known start + autonomous LOCK), saved
   under ``experiments/results/trials/<trial_id>/``. A trial can also play the
   unmodulated **reference** video (``variant="reference"``): such *baseline
   passes* are not decoded; they are averaged and subtracted from the beacon
   trials of the same content and setup (measured-baseline decoding, A1).
4. **Results** -- every trial flattened into one row (parameters, conditions,
   outcome); aggregated by a parameter (x axis) and a series parameter to
   draw curves (ID success rate, unit error rate, margins, lux/% ...).

In mock mode the bridge asks this service for a simulated screen: the
measured luminance trace of the playing video drives the simulated lux.
"""

from __future__ import annotations

import csv
import hashlib
import io
import itertools
import json
import math
import random
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from beacon.analysis import analyze_capture, load_capture_csv
from beacon.baseline import build_baseline
from beacon.embed import GRAY_SOURCE, EmbedCancelled, probe_video
from beacon.protocol import BeaconConfig
from generators.beacon_video import split_params
from generators.registry import get_registry
from web_app.config import (
    CAMPAIGNS_DIR,
    GENERATED_VIDEOS_DIR,
    TRIALS_DIR,
    VIDEOS_DIR,
)

if TYPE_CHECKING:
    from web_app.bridge import ALSStreamBridge

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
MOCK_SCREEN_LUX_PER_LUMA = 550.0  # gray 0xA0 (luma ~0.35) -> ~195 lux
MOCK_SENSOR_LAG_S = 0.15
# Physical conditions understood by the mock sensor (and swept by campaigns)
CONDITION_KEYS = ("distance_cm", "angle_deg", "flashlight_level", "room_light",
                  "screen_brightness_pct", "ambient_lux")
MAX_CONDITION_SWEEPS = 2
# A baseline pass is reused for a beacon trial when these conditions agree
# (a key missing on either side is not compared: older trials, mock runs)
BASELINE_MATCH_KEYS = (*CONDITION_KEYS, "screen_diag_in", "display", "phone", "ambient")
VARIANTS = ("beacon", "reference")
LUX_QUANT_NOISE = 1.0 / math.sqrt(12.0)  # std of a 1-lux rounding step


def mock_condition_model(conditions: dict[str, Any] | None) -> tuple[float, float, float]:
    """(screen gain, ambient lux, extra noise sigma) of a rough phone/screen geometry.

    Only used by the simulated sensor so the physical-sweep workflow and plots
    can be exercised without a phone; real trials are tagged ``input_source``.
    """
    c = conditions or {}

    def f(key: str, default: float) -> float:
        try:
            return float(c.get(key, default))
        except (TypeError, ValueError):
            return default

    d = max(0.0, f("distance_cm", 3.0))
    angle = math.radians(min(89.0, abs(f("angle_deg", 0.0))))
    gain = (1.0 / (1.0 + (d / 8.0) ** 2)) * math.cos(angle) * f("screen_brightness_pct", 100.0) / 100.0
    ambient = 60.0 * max(0.0, f("flashlight_level", 0.0)) + max(0.0, f("ambient_lux", 0.0))
    return gain, ambient, 0.01 * ambient


def mock_room_lamp(ts: float) -> float:
    """Dorm ceiling LED lamp as measured on 2026-11-13 (TMD49xx ALS, 5.56 Hz):
    ~120 lux whose PWM flicker aliases to ~1.43 Hz (9 lux) and ~0.49 Hz (3.7 lux)."""
    return (120.0 + 9.0 * math.sin(2 * math.pi * 1.43 * ts)
            + 3.7 * math.sin(2 * math.pi * 0.49 * ts + 1.0))


def _json_safe(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        return _json_safe(float(obj))
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return _json_safe(obj.tolist())
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    return obj


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(_json_safe(data), indent=1, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _num(v: Any) -> Any:
    """Normalize numeric-looking values so grouping is stable."""
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        f = float(v)
        return int(f) if f.is_integer() else round(f, 6)
    return v


class BeaconLab:
    def __init__(self, bridge: ALSStreamBridge) -> None:
        self.bridge = bridge
        self.generator = get_registry().get("beacon_video")
        self._lock = threading.RLock()

        self._sidecar_cache: dict[str, dict[str, Any]] = {}
        self._reference_cache: dict[str, dict[str, Any] | None] = {}
        self._content_keys: dict[str, str | None] = {}
        self._source_cache: dict[str, dict[str, Any]] = {}

        # render queue
        self.jobs: dict[str, dict[str, Any]] = {}
        self._queue: list[str] = []
        self._worker: threading.Thread | None = None
        self._cancel_flags: set[str] = set()

        # playback & trials
        self.playback: dict[str, Any] = {"playing": False}
        self._playback_trace: dict[str, Any] | None = None
        self.active_trial: dict[str, Any] | None = None
        # image transmitter (Optical Code Transmitter section) playing a beacon preview
        self.tx_playback: dict[str, Any] | None = None
        # rendered beacon video played live by the transmitter (no trial)
        self.tx_video_id: str | None = None

        bridge.sample_hooks.append(self._on_sample)
        bridge.mock_screen_provider = self.mock_screen_lux

    # ================================================================ sources

    def list_sources(self) -> list[dict[str, Any]]:
        sources = [{"id": GRAY_SOURCE, "name": "Uniform gray (ideal case)", "kind": "gray"}]
        if VIDEOS_DIR.exists():
            for p in sorted(VIDEOS_DIR.iterdir()):
                if p.is_file() and p.suffix.lower() in VIDEO_EXTS:
                    key = f"{p.name}:{p.stat().st_mtime_ns}"
                    if key not in self._source_cache:
                        try:
                            self._source_cache[key] = probe_video(p)
                        except Exception as exc:  # unreadable file
                            self._source_cache[key] = {"error": str(exc)}
                    sources.append({"id": p.name, "name": p.name, "kind": "file",
                                    "url": f"/media/videos/{p.name}", **self._source_cache[key]})
        return sources

    def _resolve_source(self, source: str | None) -> str | None:
        if source in (None, "", GRAY_SOURCE):
            return None
        path = (VIDEOS_DIR / source).resolve()
        if VIDEOS_DIR.resolve() not in path.parents or not path.is_file():
            raise ValueError(f"Unknown source video: {source}")
        return str(path)

    # ================================================================ videos

    @staticmethod
    def video_id_for(params: dict[str, Any], beacon_id: int) -> str:
        cfg, render = split_params(params)
        key = json.dumps({"cfg": cfg.to_dict(), "render": render, "id": beacon_id},
                         sort_keys=True, default=str)
        digest = hashlib.sha1(key.encode()).hexdigest()[:8]
        src = str(render.get("source") or GRAY_SOURCE).replace(GRAY_SOURCE, "gray")
        src = Path(src).stem.replace(" ", "_")[:16]
        amp = f"{cfg.amplitude * 100:g}".replace(".", "p")
        return f"{cfg.scheme}_id{beacon_id}_a{amp}_{src}_{digest}"

    def _sidecar_path(self, video_id: str) -> Path:
        return GENERATED_VIDEOS_DIR / f"{video_id}.json"

    def get_video(self, video_id: str, full: bool = False) -> dict[str, Any] | None:
        path = self._sidecar_path(video_id)
        if not path.exists():
            return None
        if full:
            return _read_json(path)
        mtime = path.stat().st_mtime_ns
        cached = self._sidecar_cache.get(video_id)
        if cached and cached.get("_mtime") == mtime:
            return cached
        meta = _read_json(path)
        analysis = meta.setdefault("analysis", {})
        if "lock_pred_snr" not in analysis and meta.get("traces"):
            # videos rendered before this metric existed: compute it once, in memory
            try:
                from beacon.embed import lock_detectability

                tr = meta["traces"]
                analysis.update(lock_detectability(
                    BeaconConfig.from_dict(meta["config"]), float(tr["fps"]),
                    np.asarray(tr.get("out_luma") or tr["orig_luma"], dtype=float)))
            except Exception as exc:  # never break the video list
                analysis["lock_pred_error"] = str(exc)
        meta.pop("traces", None)
        meta.setdefault("analysis", {}).pop("units", None)
        meta["_mtime"] = mtime
        meta["video_id"] = video_id
        meta["url"] = f"/media/videos/generated/{meta['video']['file']}"
        ref = meta["video"].get("reference_file")
        meta["reference_url"] = f"/media/videos/generated/{ref}" if ref else None
        self._sidecar_cache[video_id] = meta
        return meta

    def reference_for(self, video_id: str) -> dict[str, Any] | None:
        """Luma fingerprint of the ORIGINAL content (no beacon) for informed decoding.

        Full-frame trace from the sidecar, plus per-tile luma (``_tiles.npz``).
        Videos rendered before tiles existed are backfilled once by decoding
        their reference video.
        """
        if video_id in self._reference_cache:
            return self._reference_cache[video_id]
        meta = self.get_video(video_id, full=True)
        if not meta or not (meta.get("traces") or {}).get("orig_luma"):
            return None
        fps = float(meta["traces"]["fps"])
        env = meta["traces"].get("envelope")
        ref: dict[str, Any] = {"luma": np.asarray(meta["traces"]["orig_luma"], dtype=float),
                               "fps": fps, "tiles": None, "grid": None,
                               "envelope": np.asarray(env, dtype=float) if env else None}
        tiles_path = GENERATED_VIDEOS_DIR / (meta.get("tiles_file") or f"{video_id}_tiles.npz")
        try:
            if not tiles_path.exists():
                ref_file = (meta.get("video") or {}).get("reference_file")
                if ref_file and (GENERATED_VIDEOS_DIR / ref_file).exists():
                    from beacon.embed import TILE_GRID, measure_tiles

                    tiles = measure_tiles(GENERATED_VIDEOS_DIR / ref_file, fps)
                    np.savez_compressed(tiles_path, orig_tiles=tiles, fps=fps, grid=np.array(TILE_GRID))
            if tiles_path.exists():
                data = np.load(tiles_path)
                ref["tiles"] = data["orig_tiles"].astype(float)
                ref["grid"] = tuple(int(v) for v in data["grid"])
        except Exception as exc:  # tiles are optional
            ref["tiles_error"] = str(exc)
        self._reference_cache[video_id] = ref
        return ref

    def content_key(self, video_id: str) -> str | None:
        """Fingerprint of the ORIGINAL content (hash of its luma trace).

        Videos that only differ by the beacon (ID, amplitude...) but play the
        same footage share their reference video, hence their baseline passes.
        """
        if video_id not in self._content_keys:
            meta = self.get_video(video_id, full=True)
            tr = (meta or {}).get("traces") or {}
            if not tr.get("orig_luma"):
                self._content_keys[video_id] = None
            else:
                luma = np.round(np.asarray(tr["orig_luma"], dtype=float), 4)
                h = hashlib.sha1(f"{float(tr['fps']):g}:".encode() + luma.tobytes())
                self._content_keys[video_id] = h.hexdigest()[:12]
        return self._content_keys[video_id]

    @staticmethod
    def _same_setup(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
        a, b = a or {}, b or {}
        for k in BASELINE_MATCH_KEYS:
            va, vb = a.get(k), b.get(k)
            if va in (None, "") or vb in (None, ""):
                continue
            if any(isinstance(v, float) and math.isnan(v) for v in (va, vb)):
                continue
            if _num(va) != _num(vb):
                return False
        return True

    @staticmethod
    def setup_diff(a: dict[str, Any] | None, b: dict[str, Any] | None) -> dict[str, list[Any]]:
        """Conditions that differ between two setups: ``{key: [a, b]}`` (keys
        missing on either side are not compared)."""
        a, b = a or {}, b or {}
        out = {}
        for k in BASELINE_MATCH_KEYS:
            va, vb = a.get(k), b.get(k)
            if va in (None, "") or vb in (None, ""):
                continue
            if any(isinstance(v, float) and math.isnan(v) for v in (va, vb)):
                continue
            if _num(va) != _num(vb):
                out[k] = [_num(va), _num(vb)]
        return out

    def _reference_passes(self, content_key: str | None,
                          input_source: str | None = None) -> list[dict[str, Any]]:
        if not content_key or not TRIALS_DIR.exists():
            return []
        out = []
        for p in TRIALS_DIR.glob("*/trial.json"):
            try:
                rec = _read_json(p)
            except Exception:
                continue
            if (rec.get("variant") != "reference" or rec.get("status") != "done"
                    or rec.get("start_ts") is None):
                continue
            key = rec.get("content_key") or self.content_key(rec.get("video_id", ""))
            if key != content_key:
                continue
            if input_source and rec.get("input_source") not in (None, input_source):
                continue
            out.append(rec)
        out.sort(key=lambda r: r.get("armed_ts") or 0)
        return out

    def baseline_trials(self, content_key: str | None, conditions: dict[str, Any] | None,
                        input_source: str | None = None) -> list[dict[str, Any]]:
        """Saved reference passes (``variant="reference"``, done) matching a
        content and a physical setup, oldest first."""
        return [r for r in self._reference_passes(content_key, input_source)
                if self._same_setup(r.get("conditions"), conditions)]

    def cross_baseline_trials(self, record: dict[str, Any]) -> list[dict[str, Any]]:
        """Reference passes of the same content recorded in a DIFFERENT setup.

        Tests whether a baseline survives a setup change (the attacker cannot
        record a baseline at every viewer's distance / lighting). The campaign's
        ``baseline_setup`` is used when the trial belongs to one; otherwise the
        closest other setup (fewest differing conditions, then most passes).
        """
        key = record.get("content_key") or self.content_key(record.get("video_id", ""))
        cond = record.get("conditions") or {}
        refs = [r for r in self._reference_passes(key, record.get("input_source"))
                if self.setup_diff(r.get("conditions"), cond)]
        if not refs:
            return []
        camp = self.get_campaign(record["campaign_id"]) if record.get("campaign_id") else None
        ref_setup = (camp or {}).get("baseline_setup")
        if ref_setup:
            ref_setup = {**(camp.get("fixed_conditions") or {}), **ref_setup}
            return [r for r in refs if self._same_setup(r.get("conditions"), ref_setup)]
        groups: list[list[dict[str, Any]]] = []
        for r in refs:
            for g in groups:
                if not self.setup_diff(g[0].get("conditions"), r.get("conditions")):
                    g.append(r)
                    break
            else:
                groups.append([r])
        groups.sort(key=lambda g: (len(self.setup_diff(g[0].get("conditions"), cond)), -len(g)))
        return groups[0]

    def baseline_for(self, record: dict[str, Any], cross: bool = False) -> dict[str, Any] | None:
        """Measured baseline of a beacon trial: its matching reference passes,
        averaged on video time (``None`` when none was recorded). ``cross``:
        passes from another setup instead (see :meth:`cross_baseline_trials`)."""
        key = record.get("content_key") or self.content_key(record.get("video_id", ""))
        refs = (self.cross_baseline_trials(record) if cross else
                self.baseline_trials(key, record.get("conditions"), record.get("input_source")))
        passes, ids = [], []
        for rec in refs:
            path = self.trial_samples_path(rec["trial_id"])
            if not path:
                continue
            try:
                t, x = load_capture_csv(path.read_text(encoding="utf-8"))
            except ValueError:
                continue
            passes.append((t, x, float(rec["start_ts"])))
            ids.append(rec["trial_id"])
        if not passes:
            return None
        ref = self.reference_for(record["video_id"]) or {}
        base = build_baseline(passes, ref.get("luma"), ref.get("fps"), ref.get("tiles"))
        if base is not None:
            base["trial_ids"] = ids
            base["setup_diff"] = self.setup_diff(refs[0].get("conditions"), record.get("conditions"))
        return base

    def list_videos(self) -> list[dict[str, Any]]:
        if not GENERATED_VIDEOS_DIR.exists():
            return []
        out = []
        for p in sorted(GENERATED_VIDEOS_DIR.glob("*.json"), key=lambda q: q.stat().st_mtime, reverse=True):
            try:
                meta = self.get_video(p.stem)
            except Exception:
                continue
            if meta:
                out.append({k: v for k, v in meta.items() if k != "_mtime"})
        return out

    def delete_video(self, video_id: str) -> bool:
        meta = self.get_video(video_id)
        if not meta:
            return False
        for name in (meta["video"]["file"], meta["video"].get("reference_file"), f"{video_id}.json",
                     f"{video_id}_tiles.npz"):
            if name:
                (GENERATED_VIDEOS_DIR / name).unlink(missing_ok=True)
        self._sidecar_cache.pop(video_id, None)
        self._reference_cache.pop(video_id, None)
        return True

    # ============================================================ render jobs

    def enqueue_render(self, params: dict[str, Any], beacon_id: int | str,
                       campaign_id: str | None = None, force: bool = False) -> dict[str, Any]:
        cfg, render = split_params(params)  # validates
        beacon_id = cfg.check_id(int(beacon_id))
        self._resolve_source(render.get("source"))
        video_id = self.video_id_for(params, beacon_id)
        with self._lock:
            for job in self.jobs.values():
                if job["video_id"] == video_id and job["status"] in ("queued", "running"):
                    return job
            job = {
                "job_id": uuid.uuid4().hex[:10], "video_id": video_id, "beacon_id": beacon_id,
                "params": dict(params), "campaign_id": campaign_id, "status": "queued",
                "progress": 0.0, "message": "Queued", "error": None,
                "created": time.time(), "started": None, "finished": None,
                "summary": cfg.summary(),
            }
            if not force and self.get_video(video_id):
                job.update(status="done", progress=1.0, message="Already rendered (cached)",
                           finished=time.time())
                self.jobs[job["job_id"]] = job
                return job
            self.jobs[job["job_id"]] = job
            self._queue.append(job["job_id"])
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._worker_loop, daemon=True)
                self._worker.start()
        return job

    def cancel_job(self, job_id: str) -> bool:
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                return False
            if job["status"] == "queued":
                job.update(status="cancelled", message="Cancelled")
                if job_id in self._queue:
                    self._queue.remove(job_id)
            elif job["status"] == "running":
                self._cancel_flags.add(job_id)
        return True

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            jobs = sorted(self.jobs.values(), key=lambda j: j["created"], reverse=True)
            return [dict(j) for j in jobs[:100]]

    def _worker_loop(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    return
                job_id = self._queue.pop(0)
                job = self.jobs[job_id]
                job.update(status="running", started=time.time(), message="Starting")
            try:
                params = dict(job["params"])
                params["source"] = self._resolve_source(params.get("source"))
                out = GENERATED_VIDEOS_DIR / f"{job['video_id']}.mp4"

                def progress(frac: float, msg: str, job=job) -> None:
                    job["progress"] = round(frac, 4)
                    job["message"] = msg

                meta = self.generator.render_video(
                    str(job["beacon_id"]), out, progress=progress,
                    cancel=lambda jid=job_id: jid in self._cancel_flags, **params,
                )
                meta["video_id"] = job["video_id"]
                meta["params"] = job["params"]
                meta["campaign_id"] = job.get("campaign_id")
                _write_json(self._sidecar_path(job["video_id"]), meta)
                job.update(status="done", progress=1.0, message="Done", finished=time.time())
            except EmbedCancelled:
                job.update(status="cancelled", message="Cancelled", finished=time.time())
            except Exception as exc:
                job.update(status="error", error=f"{exc}", message="Failed",
                           finished=time.time(), traceback=traceback.format_exc(limit=5))
            finally:
                self._cancel_flags.discard(job_id)

    # =============================================================== playback

    def report_playback(self, video_id: str | None, event: str, position: float = 0.0,
                        variant: str = "beacon") -> dict[str, Any]:
        now = time.time()
        event = event.lower()
        if event in ("playing", "play", "seeked") and video_id:
            if self.playback.get("video_id") != video_id or self.playback.get("variant") != variant:
                self._playback_trace = self._load_trace(video_id, variant)
            self.playback = {"video_id": video_id, "variant": variant, "playing": True,
                             "t0": now - float(position), "position": float(position),
                             "updated": now}
            trial = self.active_trial
            start = now - float(position)
            if trial and trial["video_id"] == video_id and variant == trial.get("variant", "beacon") and (
                    trial["start_ts"] is None or abs(start - trial["start_ts"]) > 0.25):
                if trial["start_ts"] is not None:
                    # the player stalled (buffering / decode hiccup): the video time
                    # origin moved, re-anchor so the known-start decoding stays aligned
                    trial.setdefault("stalls", []).append(round(start - trial["start_ts"], 3))
                trial["start_ts"] = start
                trial["status"] = "running"
                decoder = self.bridge.pipeline.decoder
                if hasattr(decoder, "set_start_ts"):
                    decoder.set_start_ts(trial["start_ts"])
            elif (not trial and self.tx_video_id == video_id and variant == "beacon"
                  and float(position) < 0.5):
                # live test from the transmitter: video t=0 (needed without preamble)
                decoder = self.bridge.pipeline.decoder
                if decoder.id == "beacon" and hasattr(decoder, "set_start_ts"):
                    decoder.set_start_ts(now - float(position))
        elif event in ("pause", "ended", "stop", "stopped"):
            self.playback.update(playing=False, position=float(position), updated=now,
                                 ended=event == "ended")
        self.bridge.broadcast({"type": "beacon_playback", "data": self.playback_public()})
        return self.playback_public()

    def playback_public(self) -> dict[str, Any]:
        return {k: v for k, v in self.playback.items()}

    def _load_trace(self, video_id: str, variant: str) -> dict[str, Any] | None:
        meta = self.get_video(video_id, full=True)
        if not meta or not meta.get("traces"):
            return None
        tr = meta["traces"]
        key = "orig_luma" if variant == "reference" else "out_luma"
        values = tr.get(key) or tr.get("orig_luma")
        return {"fps": float(tr["fps"]), "luma": np.asarray(values, dtype=float)}

    # ------------------------------------------------- image transmitter
    def transmitter_event(self, action: str, beacon_id: int | str | None = None,
                          params: dict[str, Any] | None = None,
                          position: float = 0.0,
                          schedule: list[dict[str, Any]] | None = None,
                          generator_id: str | None = None,
                          loop: bool = True,
                          video_id: str | None = None) -> dict[str, Any]:
        """Beacon preview played by the image transmitter.

        * ``start``   -- arm the live beacon decoder (fresh state) and start timing;
        * ``restart`` -- loop back to frame 0 (decoder kept, timing re-anchored);
        * ``resume``  -- resume at ``position`` seconds;
        * ``stop`` / ``pause`` -- stop the simulated screen.

        With a ``schedule`` (frame list of a non-beacon generator: OOK, PAM...)
        the generic level decoder is armed instead of the beacon decoder.
        """
        action = action.lower()
        now = time.time()
        if video_id is not None and action != "disarm":
            # rendered video: timing and mock come from the player events
            if action == "start":
                meta = self.get_video(video_id)
                if not meta:
                    raise ValueError(f"Unknown video: {video_id}")
                cfg = BeaconConfig.from_dict(meta["config"])
                self.tx_playback = None
                self.tx_video_id = video_id
                self.bridge.arm_decoder("beacon", {"config": cfg.to_dict(),
                                                   "expected_id": meta["beacon_id"]})
                return {"status": "ok", "action": action, "summary": cfg.summary(),
                        "expected_units": cfg.encode(meta["beacon_id"])}
            return {"status": "ok", "action": action}
        if action == "disarm":
            self.tx_video_id = None
            self.tx_playback = None
            if self.bridge.pipeline.decoder.id in ("beacon", "level") and not self.active_trial:
                self.bridge.arm_decoder("none")
            return {"status": "ok", "action": action}
        if action in ("stop", "pause"):
            if self.tx_playback:
                self.tx_playback["playing"] = False
            return {"status": "ok", "action": action}
        if schedule is not None and (action == "start" or self.tx_playback is None):
            self.tx_playback = {"kind": "level", "schedule": schedule,
                                "period": sum(float(f.get("d", 0.2)) for f in schedule),
                                "loop": loop}
            self.bridge.arm_decoder("level", {"schedule": schedule, "loop": loop,
                                              "generator_id": generator_id})
        elif action == "start" or self.tx_playback is None:
            cfg, render = split_params(params or {})
            bid = cfg.check_id(int(beacon_id or 0))
            self.tx_playback = {"cfg": cfg, "beacon_id": bid,
                                "gray_level": int(render.get("gray_level", 160))}
            self.bridge.arm_decoder("beacon", {"config": cfg.to_dict(), "expected_id": bid})
        self.tx_playback.update(t0=now - float(position), playing=True)
        decoder = self.bridge.pipeline.decoder
        is_level = self.tx_playback.get("kind") == "level"
        # the level decoder loops on its own period: only anchor on start / resume
        anchor = ("start", "resume") if is_level else ("start", "restart")
        if action in anchor and hasattr(decoder, "set_start_ts"):
            decoder.set_start_ts(self.tx_playback["t0"])
        if is_level:
            return {"status": "ok", "action": action, "decoder": "level",
                    "n_frames": len(self.tx_playback["schedule"])}
        cfg = self.tx_playback["cfg"]
        return {"status": "ok", "action": action, "summary": cfg.summary(),
                "expected_units": cfg.encode(self.tx_playback["beacon_id"])}

    def _tx_mock_lux(self, ts: float) -> float | None:
        tx = self.tx_playback
        if not tx or not tx.get("playing"):
            return None
        rel = ts - tx["t0"] - MOCK_SENSOR_LAG_S
        if tx.get("kind") == "level":
            return self._level_mock_lux(tx, rel)
        g = float(tx["cfg"].waveform(np.array([rel]), tx["beacon_id"])[0])
        luma = (tx["gray_level"] / 255.0) ** 2.2
        lux = 5.0 + MOCK_SCREEN_LUX_PER_LUMA * luma * (1.0 + g) + random.gauss(0.0, 0.4)
        return float(max(0.0, round(lux)))

    @staticmethod
    def _level_mock_lux(tx: dict[str, Any], rel: float) -> float | None:
        sched, period = tx["schedule"], tx["period"]
        if period <= 0 or rel < 0:
            level = float(sched[0].get("level", 0.0)) if sched else 0.0
        else:
            if tx.get("loop", True):
                rel = rel % period
            elif rel >= period:
                rel = period - 1e-6
            acc, level = 0.0, 0.0
            for f in sched:
                acc += float(f.get("d", 0.2))
                if rel < acc:
                    level = float(f.get("level", 0.0))
                    break
        # luminance_level is a normalized code value: light ~ level ** 2.2
        lux = 5.0 + MOCK_SCREEN_LUX_PER_LUMA * max(0.0, level) ** 2.2 + random.gauss(0.0, 0.8)
        return float(max(0.0, round(lux)))

    def mock_screen_lux(self, ts: float) -> float | None:
        """Simulated lux of a phone lying on the screen (mock source only)."""
        trace = self._playback_trace
        pb = self.playback
        if not trace or not pb.get("playing") or trace["luma"].size == 0:
            return self._tx_mock_lux(ts)
        pos = ts - pb["t0"] - MOCK_SENSOR_LAG_S
        idx = int(pos * trace["fps"])
        if idx < 0:
            idx = 0
        if idx >= trace["luma"].size:
            idx = trace["luma"].size - 1
        cond = (self.active_trial or {}).get("conditions")
        gain, ambient, extra = mock_condition_model(cond)
        lux = (5.0 + ambient + MOCK_SCREEN_LUX_PER_LUMA * gain * trace["luma"][idx]
               + random.gauss(0.0, 0.4 + extra))
        if (cond or {}).get("room_light") == "on":
            lux += mock_room_lamp(ts)
        return float(max(0.0, round(lux)))  # the ALS reports integer lux

    # ================================================================= trials

    def start_trial(self, video_id: str, conditions: dict[str, Any] | None = None,
                    campaign_id: str | None = None, point: dict[str, Any] | None = None,
                    point_index: int | None = None, variant: str = "beacon") -> dict[str, Any]:
        """Arm a trial. ``variant="reference"`` records a *baseline pass*: the
        unmodulated twin of the video, played with the same setup, whose sensor
        trace is later subtracted from the beacon trials (measured baseline)."""
        meta = self.get_video(video_id)
        if not meta:
            raise ValueError(f"Unknown video: {video_id}")
        if variant not in VARIANTS:
            raise ValueError(f"variant must be one of {VARIANTS}")
        if variant == "reference" and not (meta.get("video") or {}).get("reference_file"):
            raise ValueError("This video has no reference render (build_reference was off)")
        if self.active_trial:
            self.stop_trial(self.active_trial["trial_id"], aborted=True)
        cfg = BeaconConfig.from_dict(meta["config"])
        stamp = time.strftime("%Y%m%d-%H%M%S")
        trial = {
            "trial_id": f"{stamp}_{'ref_' if variant == 'reference' else ''}{video_id[:40]}_{uuid.uuid4().hex[:4]}",
            "video_id": video_id,
            "variant": variant,
            "content_key": self.content_key(video_id),
            "beacon_id": meta["beacon_id"],
            "campaign_id": campaign_id,
            "point": point,
            "point_index": point_index,
            "params": meta.get("params") or {},
            "config": cfg.to_dict(),
            "conditions": dict(conditions or {}),
            "input_source": self.bridge.source,
            "sensor_name": self.bridge.sensor_name,
            "status": "armed",
            "armed_ts": time.time(),
            "start_ts": None,
            "samples": [],
        }
        self.active_trial = trial
        if variant == "reference":
            # nothing to decode live: keep the decoder idle for the baseline pass
            self.bridge.arm_decoder("none")
        else:
            self.bridge.arm_decoder("beacon", {"config": cfg.to_dict(),
                                               "expected_id": meta["beacon_id"]})
        self.bridge.broadcast({"type": "beacon_trial", "data": self.trial_public(trial)})
        return self.trial_public(trial)

    def _on_sample(self, ts: float, dev_ts: int, lux: float, proc: Any) -> None:
        trial = self.active_trial
        if not trial:
            return
        trial["samples"].append((ts, dev_ts, lux))
        if proc is not None and getattr(proc, "decoded", None) is not None:
            trial.setdefault("live_events", []).append(proc.decoded.metadata)

    def trial_public(self, trial: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in trial.items() if k not in ("samples",)} | {
            "n_samples": len(trial.get("samples", [])),
        }

    def stop_trial(self, trial_id: str, aborted: bool = False) -> dict[str, Any]:
        trial = self.active_trial
        if not trial or trial["trial_id"] != trial_id:
            raise ValueError("This trial is not active")
        self.active_trial = None
        trial["stopped_ts"] = time.time()
        if aborted or trial["start_ts"] is None:
            trial["status"] = "aborted"
        else:
            trial["status"] = "done"
        decoder = self.bridge.pipeline.decoder
        live = (decoder.get_state()
                if decoder.id == "beacon" and trial.get("variant") != "reference" else None)
        record = self._finalize(trial, live)
        self.bridge.broadcast({"type": "beacon_trial", "data": self._row(record)})
        return record

    def _finalize(self, trial: dict[str, Any], live: dict[str, Any] | None) -> dict[str, Any]:
        samples = trial.pop("samples", [])
        t = np.array([s[0] for s in samples], dtype=float)
        x = np.array([s[2] for s in samples], dtype=float)
        cfg = BeaconConfig.from_dict(trial["config"])
        meta = self.get_video(trial["video_id"]) or {}
        analysis = None
        if trial["status"] == "done" and t.size >= 10:
            try:
                if trial.get("variant") == "reference":
                    analysis = self._baseline_pass_summary(t, x, trial["start_ts"])
                else:
                    base, base_x = self.baseline_for(trial), self.baseline_for(trial, cross=True)
                    analysis = analyze_capture(t, x, cfg, trial["beacon_id"], trial["start_ts"],
                                               meta, reference=self.reference_for(trial["video_id"]),
                                               baseline=base, baseline_cross=base_x)
                    self._tag_baseline(analysis, base, base_x)
            except Exception as exc:
                analysis = {"error": str(exc)}
        record = {
            **trial,
            "video": {k: meta.get(k) for k in ("video", "source", "summary", "analysis", "encoding")},
            "analysis": analysis,
            "live": live,
            "n_samples": int(t.size),
        }
        folder = TRIALS_DIR / trial["trial_id"]
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "samples.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["host_ts_s", "device_epoch_ms", "raw_lux", "t_rel_s"])
            t0 = trial["start_ts"] if trial["start_ts"] is not None else (t[0] if t.size else 0.0)
            for ts, dev_ts, lux in samples:
                w.writerow([f"{ts:.3f}", dev_ts, f"{lux:.2f}", f"{ts - t0:.3f}"])
        _write_json(folder / "trial.json", record)
        return _json_safe(record)

    @staticmethod
    def _baseline_pass_summary(t: np.ndarray, x: np.ndarray, start_ts: float | None) -> dict[str, Any]:
        """A baseline pass is not decoded: only its capture statistics are kept."""
        span = float(t.max() - t.min()) if t.size > 1 else 0.0
        return {
            "baseline_pass": True,
            "n_samples": int(t.size),
            "duration_s": round(span, 2),
            "sample_rate_hz": round((t.size - 1) / span, 3) if span > 0 else None,
            "lux_mean": round(float(np.mean(x)), 2),
            "lux_std": round(float(np.std(x)), 3),
            "start_ts": start_ts,
        }

    @staticmethod
    def _tag_baseline(analysis: dict[str, Any], base: dict[str, Any] | None,
                      base_x: dict[str, Any] | None = None) -> None:
        """Record which reference passes the measured decodings subtracted."""
        if not isinstance(analysis, dict):
            return
        for key, b in (("measured", base), ("measured_cross", base_x)):
            mea = analysis.get(key)
            if isinstance(mea, dict) and "error" not in mea and b:
                mea["baseline_trials"] = b.get("trial_ids")
                mea["setup_diff"] = b.get("setup_diff")

    def list_trials(self) -> list[dict[str, Any]]:
        rows = []
        if TRIALS_DIR.exists():
            for p in TRIALS_DIR.glob("*/trial.json"):
                try:
                    rows.append(self._row(_read_json(p)))
                except Exception:
                    continue
        rows.sort(key=lambda r: r.get("armed_ts") or 0, reverse=True)
        return rows

    def get_trial(self, trial_id: str) -> dict[str, Any] | None:
        p = TRIALS_DIR / trial_id / "trial.json"
        return _read_json(p) if p.exists() else None

    def trial_samples_path(self, trial_id: str) -> Path | None:
        p = TRIALS_DIR / trial_id / "samples.csv"
        return p if p.exists() else None

    def delete_trial(self, trial_id: str) -> bool:
        folder = TRIALS_DIR / trial_id
        if not folder.is_dir():
            return False
        for f in folder.iterdir():
            f.unlink()
        folder.rmdir()
        return True

    def reanalyze_trial(self, trial_id: str) -> dict[str, Any]:
        record = self.get_trial(trial_id)
        path = self.trial_samples_path(trial_id)
        if not record or not path:
            raise ValueError("Unknown trial")
        t, x = load_capture_csv(path.read_text(encoding="utf-8"))
        cfg = BeaconConfig.from_dict(record["config"])
        meta = self.get_video(record["video_id"]) or {}
        if record.get("variant") == "reference":
            record["analysis"] = self._baseline_pass_summary(t, x, record["start_ts"])
        else:
            base, base_x = self.baseline_for(record), self.baseline_for(record, cross=True)
            record["analysis"] = analyze_capture(
                t, x, cfg, record["beacon_id"], record["start_ts"], meta,
                reference=self.reference_for(record["video_id"]), baseline=base,
                baseline_cross=base_x)
            self._tag_baseline(record["analysis"], base, base_x)
        record["reanalyzed"] = time.time()
        _write_json(TRIALS_DIR / trial_id / "trial.json", record)
        return _json_safe(record)

    def analyze_csv(self, csv_text: str, config: dict[str, Any] | None, video_id: str | None,
                    beacon_id: int | None, start: str | float | None) -> dict[str, Any]:
        """Analyze an arbitrary capture CSV (e.g. the first manual experiments)."""
        t, x = load_capture_csv(csv_text)
        meta = self.get_video(video_id) if video_id else None
        if meta:
            cfg = BeaconConfig.from_dict(meta["config"])
            beacon_id = meta["beacon_id"] if beacon_id is None else beacon_id
        else:
            cfg, _ = split_params(config or {})  # accepts UI parameters
        if start in (None, "", "none", "auto"):
            start_ts = None
        elif start == "first":
            start_ts = float(t[0])
        else:
            start_ts = float(t[0]) + float(start)
        reference = self.reference_for(video_id) if meta else None
        return _json_safe(analyze_capture(t, x, cfg, beacon_id, start_ts, meta, reference=reference))

    # ================================================================= results

    @staticmethod
    def _row(rec: dict[str, Any]) -> dict[str, Any]:
        """Flatten a trial record into one table/plot row."""
        params = rec.get("params") or {}
        cfg = rec.get("config") or {}
        an = rec.get("analysis") or {}
        out = (an.get("outcome") or {}) if isinstance(an, dict) else {}
        cal = an.get("calibration") or {}
        scene = ((rec.get("video") or {}).get("analysis")) or {}
        live = rec.get("live") or {}
        live_best = live.get("combined") or live.get("last_frame") or {}
        ks, lk = out.get("known_start") or {}, out.get("lock") or {}
        amp_pct = (cfg.get("amplitude") or 0) * 100
        noise = cal.get("gap_noise_lux") or an.get("flat_noise_lux") or an.get("lead_noise_lux")
        lpp = cal.get("data_lux_per_pct") or cal.get("lock_lux_per_pct")
        signal = lpp * amp_pct if isinstance(lpp, (int, float)) and amp_pct else None
        # the ALS reports integer lux: never trust a noise below the quantization floor
        snr = (signal / max(float(noise), LUX_QUANT_NOISE)
               if signal is not None and isinstance(noise, (int, float)) else None)
        row = {
            "trial_id": rec.get("trial_id"),
            "created": rec.get("armed_ts"),
            "status": rec.get("status"),
            "campaign_id": rec.get("campaign_id"),
            "point_index": rec.get("point_index"),
            "video_id": rec.get("video_id"),
            "variant": rec.get("variant", "beacon"),
            "input_source": rec.get("input_source"),
            "expected_id": rec.get("beacon_id"),
            "n_samples": rec.get("n_samples"),
            # parameters (sweepable)
            "scheme": cfg.get("scheme"),
            "amplitude_pct": _num((cfg.get("amplitude") or 0) * 100),
            "slot_s": _num(cfg.get("slot_s")),
            "chip_rate": _num(cfg.get("chip_rate")),
            "pn_length": _num(cfg.get("pn_length")),
            "repeats": cfg.get("repeats"),
            "preamble": cfg.get("preamble"),
            "checksum": cfg.get("checksum"),
            "freqs": ",".join(f"{f:g}" for f in cfg.get("freqs") or []),
            "source": params.get("source") or GRAY_SOURCE,
            "source_start_s": _num(params.get("source_start_s", 0)),
            "crf": _num(params.get("crf", 12)),
            "dither": params.get("dither", "block"),
            "gray_level": _num(params.get("gray_level", 160)),
            # outcome
            "known_id": ks.get("decoded_id"),
            "known_correct": ks.get("correct"),
            "known_min_ratio": ks.get("min_ratio"),
            "known_unit_errors": ks.get("unit_errors"),
            "lock_found": (out.get("locks_found") or 0) > 0 if out else None,
            "lock_id": lk.get("decoded_id"),
            "lock_correct": lk.get("correct"),
            "lock_min_ratio": lk.get("min_ratio"),
            "lock_unit_errors": lk.get("unit_errors"),
            "informed_id": (out.get("informed") or {}).get("decoded_id"),
            "informed_correct": (out.get("informed") or {}).get("correct"),
            "informed_min_ratio": (out.get("informed") or {}).get("min_ratio"),
            "informed_unit_errors": (out.get("informed") or {}).get("unit_errors"),
            "informed_model": (out.get("informed") or {}).get("model"),
            "informed_r2": (out.get("informed") or {}).get("r2"),
            "informed_sync_peak": (out.get("informed") or {}).get("sync_peak"),
            "informed_sync_margin": (out.get("informed") or {}).get("sync_margin"),
            "informed_residual_pct": (out.get("informed") or {}).get("residual_pct"),
            "informed_recovered_pct": (out.get("informed") or {}).get("recovered_amplitude_pct"),
            # measured baseline (A1): reference passes of the same setup subtracted
            "measured_id": (out.get("measured") or {}).get("decoded_id"),
            "measured_correct": (out.get("measured") or {}).get("correct"),
            "measured_min_ratio": (out.get("measured") or {}).get("min_ratio"),
            "measured_unit_errors": (out.get("measured") or {}).get("unit_errors"),
            "measured_r2": (out.get("measured") or {}).get("r2"),
            "measured_residual_pct": (out.get("measured") or {}).get("residual_pct"),
            "measured_recovered_pct": (out.get("measured") or {}).get("recovered_amplitude_pct"),
            "baseline_passes": (out.get("measured") or {}).get("n_passes"),
            # cross-setup baseline: reference passes recorded in ANOTHER setup
            "measured_cross_id": (out.get("measured_cross") or {}).get("decoded_id"),
            "measured_cross_correct": (out.get("measured_cross") or {}).get("correct"),
            "measured_cross_min_ratio": (out.get("measured_cross") or {}).get("min_ratio"),
            "measured_cross_unit_errors": (out.get("measured_cross") or {}).get("unit_errors"),
            "measured_cross_r2": (out.get("measured_cross") or {}).get("r2"),
            "measured_cross_residual_pct": (out.get("measured_cross") or {}).get("residual_pct"),
            "baseline_cross_passes": (out.get("measured_cross") or {}).get("n_passes"),
            # e.g. "distance_cm 5->35; room_light off->on" (baseline setup -> trial setup)
            "baseline_cross_diff": "; ".join(
                f"{k} {a}->{b}" for k, (a, b) in
                ((an.get("measured_cross") or {}).get("setup_diff") or {}).items()) or None
            if isinstance(an, dict) else None,
            "units_total": ks.get("units_total") or lk.get("units_total"),
            "live_id": live_best.get("beacon_id"),
            "live_correct": live_best.get("correct"),
            "lux_mean": an.get("lux_mean"),
            "noise_lux": noise,
            "lux_per_pct": lpp,
            # beacon amplitude actually received (lux) and its ratio to the noise
            "signal_lux": _num(round(signal, 4)) if signal is not None else None,
            "snr": _num(round(snr, 3)) if snr is not None else None,
            "snr_db": _num(round(20 * math.log10(snr), 2)) if snr else None,
            "latency_s": cal.get("latency_s"),
            "sample_rate_hz": an.get("sample_rate_hz"),
            "realized_amplitude_pct": _num(scene["realized_amplitude"] * 100)
            if scene.get("realized_amplitude") is not None else None,
            "content_interference": scene.get("content_interference"),
            "mean_luma": scene.get("mean_luma"),
        }
        for k, v in (rec.get("conditions") or {}).items():
            row[f"cond_{k}"] = _num(v)
        for k, v in {**params, **(rec.get("point") or {})}.items():
            if isinstance(v, (str, int, float, bool)) or v is None:
                row.setdefault(k, _num(v))
        return row

    def results_rows(self, campaign_id: str | None = None, include_aborted: bool = False,
                     input_source: str | None = None,
                     include_reference: bool = False) -> list[dict[str, Any]]:
        rows = self.list_trials()
        if not include_reference:  # baseline passes carry no decoding outcome
            rows = [r for r in rows if r.get("variant", "beacon") != "reference"]
        if campaign_id:
            rows = [r for r in rows if r.get("campaign_id") == campaign_id]
        if input_source:
            rows = [r for r in rows if r.get("input_source") == input_source]
        if not include_aborted:
            rows = [r for r in rows if r.get("status") == "done"]
        return rows

    @staticmethod
    def aggregate(rows: list[dict[str, Any]], x: str, series: str | None = None) -> dict[str, Any]:
        """Group rows by (series, x) and compute success / error statistics."""
        groups: dict[tuple, list[dict[str, Any]]] = {}
        for r in rows:
            groups.setdefault((r.get(series) if series else None, r.get(x)), []).append(r)

        def rate(items, key):
            vals = [it.get(key) for it in items if it.get(key) is not None]
            return (sum(1 for v in vals if v) / len(vals)) if vals else None

        def mean(items, key):
            vals = [float(it[key]) for it in items if isinstance(it.get(key), (int, float))
                    and not isinstance(it.get(key), bool)]
            return (float(np.mean(vals)), float(np.std(vals))) if vals else (None, None)

        def uer(items, key):
            err = [it.get(key) for it in items if it.get(key) is not None and it.get("units_total")]
            tot = sum(it["units_total"] for it in items if it.get(key) is not None and it.get("units_total"))
            return (sum(err) / tot) if tot else None

        points = []
        for (s, xv), items in groups.items():
            p = {"series": s, "x": xv, "n": len(items),
                 "known_success": rate(items, "known_correct"),
                 "lock_success": rate(items, "lock_correct"),
                 "live_success": rate(items, "live_correct"),
                 "lock_detect": rate(items, "lock_found"),
                 "known_unit_error_rate": uer(items, "known_unit_errors"),
                 "lock_unit_error_rate": uer(items, "lock_unit_errors"),
                 "informed_success": rate(items, "informed_correct"),
                 "informed_unit_error_rate": uer(items, "informed_unit_errors"),
                 "measured_success": rate(items, "measured_correct"),
                 "measured_unit_error_rate": uer(items, "measured_unit_errors"),
                 "measured_cross_success": rate(items, "measured_cross_correct"),
                 "measured_cross_unit_error_rate": uer(items, "measured_cross_unit_errors")}
            for key in ("known_min_ratio", "lock_min_ratio", "informed_min_ratio",
                        "informed_sync_peak", "informed_sync_margin",
                        "informed_residual_pct", "informed_r2",
                        "measured_min_ratio", "measured_residual_pct", "measured_r2",
                        "measured_cross_min_ratio", "measured_cross_residual_pct",
                        "measured_cross_r2",
                        "lux_per_pct", "noise_lux",
                        "signal_lux", "snr", "snr_db", "lux_mean",
                        "latency_s", "realized_amplitude_pct", "content_interference"):
                m, sd = mean(items, key)
                p[key] = m
                p[f"{key}_std"] = sd
            points.append(p)

        def sort_key(p):
            v = p["x"]
            return (0, v) if isinstance(v, (int, float)) and not isinstance(v, bool) else (1, str(v))

        points.sort(key=sort_key)
        return {"x": x, "series": series, "n_rows": len(rows), "points": _json_safe(points)}

    @staticmethod
    def rows_to_csv(rows: list[dict[str, Any]]) -> str:
        keys: list[str] = []
        for r in rows:
            for k in r:
                if k not in keys:
                    keys.append(k)
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=keys)
        w.writeheader()
        for r in rows:
            w.writerow(r)
        return buf.getvalue()

    # =============================================================== campaigns

    def _campaign_path(self, campaign_id: str) -> Path:
        return CAMPAIGNS_DIR / f"{campaign_id}.json"

    def create_campaign(self, name: str, base_params: dict[str, Any],
                        sweep: dict[str, list[Any]], trials_per_point: int = 3,
                        beacon_ids: list[int] | None = None, random_ids: bool = False,
                        conditions: dict[str, Any] | None = None,
                        condition_sweep: dict[str, list[Any]] | None = None,
                        fixed_conditions: dict[str, Any] | None = None,
                        description: str = "", baseline_passes: int = 0,
                        baseline_setup: dict[str, Any] | None = None) -> dict[str, Any]:
        """Parameter grid x physical-condition grid x N trials per point.

        Condition combinations are the *outer* loop: all parameter points of one
        physical setup are consecutive, so the operator moves the phone only
        when the condition values change. With ``baseline_passes`` > 0, that
        many reference passes (video without beacon) are recorded for each
        content and setup before its beacon trials (measured baseline, A1).
        With ``baseline_setup`` (e.g. ``{"distance_cm": 5, "room_light": "off"}``)
        the same number of passes is ALSO recorded once per content in that
        reference setup, first: every trial is then decoded against its own
        setup's baseline (``measured``) and against the reference setup's one
        (``measured_cross``), which tests the baseline across setups.
        """
        if baseline_passes < 0 or baseline_passes > 10:
            raise ValueError("baseline_passes must be between 0 and 10")
        sweep = {k: list(v) for k, v in (sweep or {}).items() if v}
        if len(sweep) > 3:
            raise ValueError("At most 3 swept parameters")
        csweep = {k: list(v) for k, v in (condition_sweep or {}).items() if v}
        if len(csweep) > MAX_CONDITION_SWEEPS:
            raise ValueError(f"At most {MAX_CONDITION_SWEEPS} swept conditions")
        if set(csweep) & set(sweep):
            raise ValueError("A key cannot be both a parameter and a condition sweep")
        keys, ckeys = list(sweep), list(csweep)
        combos = list(itertools.product(*[sweep[k] for k in keys])) if keys else [()]
        ccombos = list(itertools.product(*[csweep[k] for k in ckeys])) if ckeys else [()]
        if len(combos) * len(ccombos) > 200:
            raise ValueError(f"Grid too large ({len(combos) * len(ccombos)} points, max 200)")
        campaign_id = time.strftime("%Y%m%d-%H%M%S") + "_" + uuid.uuid4().hex[:4]
        # one beacon ID per parameter point, shared by every physical setup
        ids: list[int] = []
        for i, combo in enumerate(combos):
            params = {**base_params, **dict(zip(keys, combo, strict=True))}
            cfg, _ = split_params(params)  # validate early
            if beacon_ids:
                ids.append(int(beacon_ids[i % len(beacon_ids)]))
            elif random_ids:
                ids.append(random.randint(0, cfg.max_id))
            else:
                ids.append(int(params.get("beacon_id", 0)) & cfg.max_id)
        points = []
        for ci, ccombo in enumerate(ccombos):
            cvals = dict(zip(ckeys, ccombo, strict=True))
            for i, combo in enumerate(combos):
                pvals = dict(zip(keys, combo, strict=True))
                params = {**base_params, **pvals}
                cfg, _ = split_params(params)
                points.append({"index": len(points), "setup": ci, "values": {**pvals, **cvals},
                               "conditions": cvals, "params": params, "beacon_id": ids[i],
                               "video_id": self.video_id_for(params, ids[i]),
                               "duration_s": cfg.total_s})
        campaign = {
            "campaign_id": campaign_id, "name": name or campaign_id, "created": time.time(),
            "base_params": base_params, "sweep": sweep, "condition_sweep": csweep,
            # physical conditions held constant for the whole campaign (e.g. 5 cm for
            # an angle sweep): applied to every trial, shown in the setup prompt
            "fixed_conditions": dict(fixed_conditions or {}), "description": description,
            "baseline_passes": int(baseline_passes),
            "baseline_setup": dict(baseline_setup or {}),
            "trials_per_point": int(trials_per_point),
            "conditions": conditions or {}, "points": points,
        }
        _write_json(self._campaign_path(campaign_id), campaign)
        queued: set[str] = set()
        for p in points:
            if p["video_id"] not in queued:
                queued.add(p["video_id"])
                self.enqueue_render(p["params"], p["beacon_id"], campaign_id)
        return self.campaign_status(campaign_id)

    def get_campaign(self, campaign_id: str) -> dict[str, Any] | None:
        p = self._campaign_path(campaign_id)
        return _read_json(p) if p.exists() else None

    def list_campaigns(self) -> list[dict[str, Any]]:
        if not CAMPAIGNS_DIR.exists():
            return []
        out = []
        for p in sorted(CAMPAIGNS_DIR.glob("*.json"), reverse=True):
            st = self.campaign_status(p.stem)
            if st:
                out.append({k: st.get(k) for k in ("campaign_id", "name", "created", "sweep",
                                                    "condition_sweep", "trials_per_point",
                                                    "n_points", "trials_done", "trials_total",
                                                    "videos_ready")})
        return out

    def delete_campaign(self, campaign_id: str) -> bool:
        p = self._campaign_path(campaign_id)
        if not p.exists():
            return False
        p.unlink()
        return True

    def campaign_status(self, campaign_id: str) -> dict[str, Any] | None:
        camp = self.get_campaign(campaign_id)
        if not camp:
            return None
        rows = self.results_rows(campaign_id=campaign_id)
        per_video: dict[str, int] = {}
        per_point: dict[int, int] = {}
        for r in rows:
            if r.get("point_index") is not None:
                per_point[int(r["point_index"])] = per_point.get(int(r["point_index"]), 0) + 1
            else:  # trials recorded before point indices existed
                per_video[r["video_id"]] = per_video.get(r["video_id"], 0) + 1
        jobs = {j["video_id"]: j for j in self.list_jobs()}
        ready = 0
        for p in camp["points"]:
            p["trials_done"] = per_point.get(p["index"], 0) + (
                0 if camp.get("condition_sweep") else per_video.get(p["video_id"], 0))
            p["ready"] = self.get_video(p["video_id"]) is not None
            job = jobs.get(p["video_id"])
            p["job"] = {k: job[k] for k in ("status", "progress", "message", "error")} if job else None
            ready += 1 if p["ready"] else 0
        n = camp["trials_per_point"]
        camp["n_points"] = len(camp["points"])
        camp["videos_ready"] = ready
        camp["trials_total"] = n * len(camp["points"])
        camp["trials_done"] = sum(min(n, p["trials_done"]) for p in camp["points"])
        return camp

    def next_campaign_point(self, campaign_id: str, only: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Next point to play: ready, with the fewest trials (< trials_per_point).

        ``only`` restricts to setups matching these conditions (e.g. one distance,
        so a batch can play every campaign at 35 cm before moving the phone);
        ``done`` then means "nothing left in that setup".
        """
        camp = self.campaign_status(campaign_id)
        if not camp:
            raise ValueError("Unknown campaign")
        fixed_all = camp.get("fixed_conditions") or {}

        def matches(setup: dict[str, Any]) -> bool:
            return all(str(setup.get(k)) == str(v) for k, v in (only or {}).items())

        todo = [p for p in camp["points"] if p["trials_done"] < camp["trials_per_point"]
                and matches({**fixed_all, **(p.get("conditions") or {})})]
        if camp.get("condition_sweep") and todo:
            # physical sweep: finish the current setup before asking for the next one
            setup = min(p.get("setup", 0) for p in todo)
            todo = [p for p in todo if p.get("setup", 0) == setup]
        ready = [p for p in todo if p["ready"]]
        if not ready:
            return {"done": not todo, "waiting_render": bool(todo), "point": None}
        ready.sort(key=lambda p: (p["trials_done"], p["index"]))
        point = ready[0]
        # measured baseline: reference passes still missing for this content, first
        # in the campaign's reference setup (cross-setup test), then in this setup
        need, bsetup = 0, None
        n_passes = int(camp.get("baseline_passes") or 0)
        if n_passes > 0:
            fixed = camp.get("fixed_conditions") or {}
            key = self.content_key(point["video_id"])
            candidates = []
            if camp.get("baseline_setup"):
                candidates.append({**fixed, **camp["baseline_setup"]})
            candidates.append({**fixed, **(point.get("conditions") or {})})
            for setup in candidates:
                if not matches(setup):  # reference setup elsewhere: done in its own phase
                    continue
                missing = n_passes - len(self.baseline_trials(key, setup))
                if missing > 0:
                    need, bsetup = missing, setup
                    break
        return {"done": False, "waiting_render": False, "point": point,
                "video": self.get_video(point["video_id"]), "baseline_needed": need,
                "baseline_conditions": bsetup}
