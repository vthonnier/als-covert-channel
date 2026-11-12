"""Real-time luminance beacon decoder (FSK / PN-BPSK).

State machine::

    LOCKING ──LOCK tone detected──▶ CALIBRATING ──tone vanished in gap──▶ DECODING
       ▲                                │ (rejected)                       │
       └────────────────────────────────┴──────── frame complete ──────────┘

* LOCKING     -- sliding least-squares detector at ``lock_freq`` on the last
                 ``lock_s`` seconds; the peak of the detector gives a coarse
                 start, refined with the phase of the fitted tone.
* CALIBRATING -- during the flat gap: checks that the LOCK tone vanished
                 (otherwise the lock was a false alarm) and measures the
                 sensor response (lux per %) and the noise floor.
* DECODING    -- one decision per payload unit, then ID + checksum. Repeated
                 frames are soft-combined (``combined`` in the state).

Without preamble the decoder waits for a known start time (``start_ts``),
which the web app sets when the player starts the video.

The decoder always works on ``raw_lux`` (the passthrough stream), whatever
preprocessor is selected for display: the absolute amplitude is what matters.
"""

from __future__ import annotations

import collections
import math
from typing import Any, ClassVar

import numpy as np

from beacon.demod import (
    LOCK_GAP_MAX_RATIO,
    LOCK_MIN_RATIO,
    LOCK_MIN_SNR,
    FrameDecode,
    calibrate_lock,
    combine_frames,
    decide_unit,
    lock_detected,
    lock_score,
    refine_lock_start,
    unit_scores,
)
from beacon.dsp import detrended_std
from beacon.protocol import BeaconConfig
from receivers.base import BaseDecoder, DecodingResult, ProcessedSample

LOCKING, CALIBRATING, DECODING, WAITING, DONE = (
    "LOCKING", "CALIBRATING", "DECODING", "WAITING", "DONE",
)


def _clean(v: Any) -> Any:
    if isinstance(v, float):
        return round(v, 4) if math.isfinite(v) else None
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    return v


class BeaconDecoder(BaseDecoder):
    """Autonomous decoder for luminance beacons (see beacon/protocol.py)."""

    parameters_schema: ClassVar[dict[str, Any]] = {
        "config": {"type": "dict", "default": None,
                   "description": "BeaconConfig as a dict (defaults if omitted)"},
        "expected_id": {"type": "int", "default": None,
                        "description": "Ground truth, only used to flag errors"},
        "start_ts": {"type": "float", "default": None,
                     "description": "Known beacon start (host epoch s), used without preamble"},
    }

    def __init__(
        self,
        config: dict[str, Any] | BeaconConfig | None = None,
        expected_id: int | None = None,
        start_ts: float | None = None,
    ) -> None:
        self.cfg = config if isinstance(config, BeaconConfig) else BeaconConfig.from_dict(config)
        self.expected_id = expected_id
        self.initial_start_ts = start_ts
        self.reset()

    @property
    def id(self) -> str:
        return "beacon"

    @property
    def name(self) -> str:
        return "Luminance Beacon (FSK / PN)"

    @property
    def description(self) -> str:
        return (
            "LOCKING -> CALIBRATING -> DECODING state machine on raw lux; "
            "least-squares tone / PN correlation per payload unit."
        )

    # ------------------------------------------------------------------ state

    def reset(self) -> None:
        horizon = max(self.cfg.frame_s, self.cfg.lock_s) + 30.0
        self._t: collections.deque[float] = collections.deque()
        self._x: collections.deque[float] = collections.deque()
        self._horizon = horizon
        self.state = LOCKING if self.cfg.preamble else WAITING
        self.start_ts: float | None = None
        self._candidate: dict[str, float] | None = None
        self.lock: dict[str, Any] | None = None
        self.calibration: dict[str, Any] | None = None
        self.frame_start: float | None = None
        self.frame_index = 0
        self.unit_index = 0
        self.units = []
        self.frames: list[FrameDecode] = []
        self.combined: FrameDecode | None = None
        self.live: dict[str, Any] | None = None
        self.last_score: dict[str, float] | None = None
        self.events: collections.deque[dict[str, Any]] = collections.deque(maxlen=40)
        self.rejected_locks = 0
        self.last_rejection: dict[str, Any] | None = None
        self.lock_best: dict[str, Any] | None = None
        self.now: float | None = None
        if self.initial_start_ts is not None:
            self.set_start_ts(self.initial_start_ts)

    def set_start_ts(self, start_ts: float | None) -> None:
        """Known beacon start (video t=0). Only drives timing without preamble."""
        self.start_ts = start_ts
        if not self.cfg.preamble and start_ts is not None:
            self.frame_start = float(start_ts)
            self.frame_index = 0
            self.unit_index = 0
            self.units = []
            self.state = DECODING

    def _arrays(self, since: float | None = None) -> tuple[np.ndarray, np.ndarray]:
        t = np.fromiter(self._t, dtype=float, count=len(self._t))
        x = np.fromiter(self._x, dtype=float, count=len(self._x))
        if since is not None:
            m = t >= since
            return t[m], x[m]
        return t, x

    def _event(self, kind: str, **data: Any) -> DecodingResult:
        payload = {"event": kind, "state": self.state, "ts": self.now, **data}
        self.events.append(_clean(payload))
        return DecodingResult(
            symbol=data.get("symbol"),
            confidence=float(data.get("confidence", 1.0)),
            bits=data.get("bits"),
            is_sync=kind in ("lock", "calibrated"),
            metadata=_clean(payload),
        )

    # --------------------------------------------------------------- process

    def process_sample(self, sample: ProcessedSample) -> DecodingResult | None:
        now = float(sample.ts)
        self.now = now
        self._t.append(now)
        self._x.append(float(sample.raw_lux))
        while self._t and self._t[0] < now - self._horizon:
            self._t.popleft()
            self._x.popleft()

        if self.state == LOCKING:
            return self._step_locking(now)
        if self.state == CALIBRATING:
            return self._step_calibrating(now)
        if self.state == DECODING:
            return self._step_decoding(now)
        return None

    def _step_locking(self, now: float) -> DecodingResult | None:
        cfg = self.cfg
        if not self._t or now - self._t[0] < cfg.lock_s:
            return None
        ws = now - cfg.lock_s
        t, x = self._arrays(since=ws - 0.5)
        score = lock_score(t, x, cfg, ws)
        m = t >= ws
        score["lux_mean"] = float(np.mean(x[m])) if m.any() else None
        score["lux_std"] = detrended_std(t[m], x[m]) if m.sum() >= 3 else None
        score["detected"] = lock_detected(score)
        if score["lux_mean"]:
            # relative amplitude actually seen by the sensor (compare to the LOCK gain)
            score["rel_amp_pct"] = 100.0 * score["amp"] / score["lux_mean"]
        self.last_score = score
        if score["n"] >= 10 and (self.lock_best is None or score["snr"] > self.lock_best["snr"]):
            self.lock_best = dict(score, at=now)
        if lock_detected(score) and (
            self._candidate is None or score["amp"] > self._candidate["amp"]
        ):
            self._candidate = {"amp": score["amp"], "ws": ws, "snr": score["snr"],
                               "ratio": score["ratio"]}
        cand = self._candidate
        if cand is None or now < cand["ws"] + cfg.lock_s + 0.8:
            return None
        # the detector peak is behind us: refine and move to calibration
        t, x = self._arrays(since=cand["ws"] - 1.0)
        lock_start = refine_lock_start(t, x, cfg, cand["ws"])
        self._candidate = None
        self.lock = {"lock_start": lock_start, "coarse_start": cand["ws"],
                     "detector_snr": cand["snr"], "detector_ratio": cand["ratio"]}
        self.state = CALIBRATING
        return self._event("lock", symbol="LOCK", lock=self.lock)

    def _step_calibrating(self, now: float) -> DecodingResult | None:
        cfg = self.cfg
        lock_start = self.lock["lock_start"]
        if now < lock_start + cfg.lock_s + cfg.gap_s:
            return None
        t, x = self._arrays(since=lock_start - 1.0)
        cal = calibrate_lock(t, x, cfg, lock_start)
        self.calibration = cal
        if not cal["valid"]:
            self.rejected_locks += 1
            self.last_rejection = cal
            self.state = LOCKING
            return self._event("lock_rejected", calibration=cal, confidence=0.0)
        self.frame_start = lock_start - cfg.lead_s
        self.unit_index = 0
        self.units = []
        self.state = DECODING
        return self._event("calibrated", symbol="CAL", calibration=cal)

    def _unit_geometry(self, k: int) -> tuple[float, float, float]:
        r0, r1 = self.cfg.unit_window(k)
        u0 = self.frame_start + self.cfg.data_start + k * self.cfg.unit_s
        return u0, self.frame_start + r0, self.frame_start + r1

    def _step_decoding(self, now: float) -> DecodingResult | None:
        cfg = self.cfg
        k = self.unit_index
        u0, w0, w1 = self._unit_geometry(k)
        lag = 0.0 if cfg.preamble else 0.3  # latency is inside the LOCK estimate
        if now < w1 + lag:
            if now > w0 + 2.0:
                t, x = self._arrays(since=w0 - 0.5)
                scores, noise, n = unit_scores(t, x, cfg, u0, w0, min(now, w1))
                self.live = {"unit": k, "scores": scores, "noise": noise, "n": n,
                             "elapsed": now - w0, "length": w1 - w0}
            return None

        expected_units = cfg.encode(self.expected_id) if self.expected_id is not None else None
        t, x = self._arrays(since=w0 - 0.5)
        scores, noise, n = unit_scores(t, x, cfg, u0, w0, w1)
        decision = decide_unit(k, cfg, scores, noise, n, (w0, w1),
                               expected_units[k] if expected_units else None)
        self.units.append(decision)
        self.unit_index += 1
        self.live = None
        result = self._event(
            "unit", symbol=str(decision.value), unit=decision.to_dict(),
            confidence=min(1.0, (decision.ratio or 0.0) / 4.0),
        )
        if self.unit_index < cfg.n_units:
            return result
        return self._finish_frame()

    def _finish_frame(self) -> DecodingResult:
        cfg = self.cfg
        beacon_id, checksum_ok = cfg.decode_units([u.value for u in self.units])
        frame = FrameDecode(self.frame_start, "lock" if cfg.preamble else "known_start",
                            list(self.units), beacon_id, checksum_ok, self.expected_id,
                            lock=self.calibration)
        self.frames.append(frame)
        self.combined = combine_frames(self.frames, cfg, self.expected_id) if len(self.frames) > 1 else None
        self.frame_index += 1
        bits = format(beacon_id, f"0{cfg.id_bits}b")
        if cfg.preamble:
            self.state = LOCKING
        elif self.frame_index < cfg.repeats:
            self.frame_start += cfg.frame_s
            self.state = DECODING
        else:
            self.state = DONE
        self.unit_index = 0
        self.units = []
        return self._event(
            "frame", symbol=str(beacon_id), bits=bits, frame=frame.to_dict(),
            combined=self.combined.to_dict() if self.combined else None,
            confidence=1.0 if frame.reliable else 0.3,
        )

    # ---------------------------------------------------------------- report

    def get_state(self) -> dict[str, Any]:
        cfg = self.cfg
        progress = None
        if self.frame_start is not None and self.now is not None and self.state == DECODING:
            progress = (self.now - self.frame_start) / cfg.frame_s
        last = self.frames[-1] if self.frames else None
        return _clean({
            "active": True,
            "state": self.state,
            "scheme": cfg.scheme,
            "summary": cfg.summary(),
            "freqs": cfg.freqs if cfg.scheme == "fsk" else None,
            "expected_id": self.expected_id,
            "expected_units": cfg.encode(self.expected_id) if self.expected_id is not None else None,
            "lock_score": self.last_score if self.state == LOCKING else None,
            "lock": self.lock,
            "calibration": self.calibration,
            "frame_index": self.frame_index,
            "unit_index": self.unit_index,
            "n_units": cfg.n_units,
            "progress": progress,
            "units": [u.to_dict() for u in self.units],
            "live": self.live,
            "last_frame": last.to_dict() if last else None,
            "combined": self.combined.to_dict() if self.combined else None,
            "frames": [{"beacon_id": f.beacon_id, "correct": f.correct,
                        "checksum_ok": f.checksum_ok, "min_ratio": f.min_ratio}
                       for f in self.frames[-10:]],
            "rejected_locks": self.rejected_locks,
            "last_rejection": self.last_rejection,
            "lock_best": self.lock_best,
            "lock_expected_pct": round(cfg.effective_lock_amplitude * 100, 3) if cfg.preamble else None,
            "thresholds": {"lock_snr": LOCK_MIN_SNR, "lock_ratio": LOCK_MIN_RATIO,
                           "gap_ratio": LOCK_GAP_MAX_RATIO},
            "events": list(self.events)[-10:],
        })
