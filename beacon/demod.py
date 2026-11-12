"""Beacon demodulation primitives, shared by the offline analysis and the
real-time decoder (receivers/decoders/beacon_decoder.py).

All times are absolute (same clock as the samples, e.g. host epoch seconds).
``frame_start`` is the absolute time of the start of a frame (start of lead).
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from beacon.dsp import detrended_std, fit_template, fit_tone, window
from beacon.protocol import BeaconConfig

FSK_RATIO_THRESHOLD = 2.0  # best / second-best amplitude
PN_SNR_THRESHOLD = 3.0  # |coef| / sigma(coef)
LOCK_MIN_SNR = 8.0
LOCK_MIN_RATIO = 2.0
LOCK_GAP_MAX_RATIO = 0.45  # LOCK tone amplitude left in the gap / LOCK amplitude


@dataclass
class UnitDecision:
    index: int
    kind: str  # 'data' | 'check'
    value: int
    scores: list[float]  # FSK: amplitude per frequency (lux); PN: [coef]
    ratio: float  # FSK: best / second; PN: snr
    snr: float
    n: int
    reliable: bool
    window: tuple[float, float]
    expected: int | None = None

    @property
    def correct(self) -> bool | None:
        return None if self.expected is None else self.value == self.expected

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["correct"] = self.correct
        d["scores"] = [round(s, 4) for s in self.scores]
        d["ratio"] = _r(self.ratio)
        d["snr"] = _r(self.snr)
        d["window"] = [round(self.window[0], 3), round(self.window[1], 3)]
        return d


@dataclass
class FrameDecode:
    frame_start: float
    method: str  # 'known_start' | 'lock' | 'combined'
    units: list[UnitDecision]
    beacon_id: int
    checksum_ok: bool | None
    expected_id: int | None = None
    lock: dict[str, Any] | None = None
    time_offset: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def reliable(self) -> bool:
        return all(u.reliable for u in self.units) and self.checksum_ok is not False

    @property
    def correct(self) -> bool | None:
        return None if self.expected_id is None else self.beacon_id == self.expected_id

    @property
    def unit_errors(self) -> int | None:
        if any(u.expected is None for u in self.units):
            return None
        return sum(1 for u in self.units if u.value != u.expected)

    @property
    def min_ratio(self) -> float:
        return min((u.ratio for u in self.units), default=0.0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "frame_start": round(self.frame_start, 3),
            "method": self.method,
            "beacon_id": self.beacon_id,
            "expected_id": self.expected_id,
            "correct": self.correct,
            "checksum_ok": self.checksum_ok,
            "reliable": self.reliable,
            "unit_errors": self.unit_errors,
            "min_ratio": _r(self.min_ratio),
            "time_offset": round(self.time_offset, 3),
            "units": [u.to_dict() for u in self.units],
            "lock": self.lock,
            **self.extra,
        }


def _r(v: float, nd: int = 3) -> float | None:
    if v is None or not math.isfinite(v):
        return None
    return round(float(v), nd)


# ------------------------------------------------------------------ payload


def unit_scores(
    t: np.ndarray,
    x: np.ndarray,
    cfg: BeaconConfig,
    unit_start: float,
    win_start: float,
    win_end: float,
) -> tuple[list[float], float, int]:
    """Raw scores of one unit on [win_start, win_end).

    Returns (scores, noise_floor, n). FSK scores are tone amplitudes; PN score
    is the signed template coefficient.
    """
    m = window(t, win_start, win_end)
    tt, xx = t[m], x[m]
    if cfg.scheme == "fsk":
        fits = [fit_tone(tt, xx, f, t_ref=unit_start) for f in cfg.freqs]
        noise = float(np.median([f.sigma_amp for f in fits])) if fits else math.inf
        return [f.amplitude for f in fits], noise, int(tt.size)
    tpl = cfg.pn_template(tt - unit_start)
    fit = fit_template(tt, xx, tpl)
    return [fit.coef], fit.sigma_coef, int(tt.size)


def decide_unit(
    index: int,
    cfg: BeaconConfig,
    scores: list[float],
    noise: float,
    n: int,
    win: tuple[float, float],
    expected: int | None = None,
) -> UnitDecision:
    kind = "data" if index < cfg.n_data_units else "check"
    if cfg.scheme == "fsk":
        arr = np.asarray(scores, dtype=float)
        best = int(np.argmax(arr)) if arr.size else 0
        ordered = np.sort(arr)
        second = ordered[-2] if arr.size > 1 else 0.0
        ratio = float(arr[best] / second) if second > 0 else math.inf
        snr = float(arr[best] / noise) if noise > 0 else math.inf
        reliable = n >= 8 and ratio >= FSK_RATIO_THRESHOLD
        return UnitDecision(index, kind, best, list(map(float, arr)), ratio, snr, n,
                            reliable, win, expected)
    coef = float(scores[0]) if scores else 0.0
    snr = abs(coef) / noise if noise > 0 else math.inf
    reliable = n >= 8 and snr >= PN_SNR_THRESHOLD
    return UnitDecision(index, kind, 1 if coef > 0 else 0, [coef], snr, snr, n,
                        reliable, win, expected)


def decode_unit(
    t: np.ndarray,
    x: np.ndarray,
    cfg: BeaconConfig,
    frame_start: float,
    k: int,
    time_offset: float = 0.0,
    expected: int | None = None,
) -> UnitDecision:
    rel0, rel1 = cfg.unit_window(k)
    unit_start = frame_start + time_offset + cfg.data_start + k * cfg.unit_s
    w0, w1 = frame_start + time_offset + rel0, frame_start + time_offset + rel1
    scores, noise, n = unit_scores(t, x, cfg, unit_start, w0, w1)
    return decide_unit(k, cfg, scores, noise, n, (w0, w1), expected)


def estimate_pn_offset(
    t: np.ndarray,
    x: np.ndarray,
    cfg: BeaconConfig,
    frame_start: float,
    search_s: float = 0.6,
    step_s: float = 0.02,
) -> float:
    """Timing offset maximizing the total PN correlation energy of a frame."""
    best, best_energy = 0.0, -1.0
    for off in np.arange(-search_s, search_s + 1e-9, step_s):
        energy = 0.0
        for k in range(cfg.n_units):
            u0 = frame_start + off + cfg.data_start + k * cfg.unit_s
            scores, noise, _ = unit_scores(t, x, cfg, u0, u0, u0 + cfg.unit_s)
            if noise > 0 and math.isfinite(noise):
                energy += (scores[0] / noise) ** 2
        if energy > best_energy:
            best, best_energy = float(off), energy
    return best


def decode_frame(
    t: np.ndarray,
    x: np.ndarray,
    cfg: BeaconConfig,
    frame_start: float,
    method: str = "known_start",
    expected_id: int | None = None,
    time_offset: float | None = None,
    lock: dict[str, Any] | None = None,
) -> FrameDecode:
    """Decode the payload of one frame starting at ``frame_start``."""
    if time_offset is None:
        time_offset = (
            estimate_pn_offset(t, x, cfg, frame_start) if cfg.scheme == "pn" else 0.0
        )
    expected_units = cfg.encode(expected_id) if expected_id is not None else None
    units = [
        decode_unit(
            t, x, cfg, frame_start, k, time_offset,
            expected_units[k] if expected_units else None,
        )
        for k in range(cfg.n_units)
    ]
    beacon_id, checksum_ok = cfg.decode_units([u.value for u in units])
    return FrameDecode(frame_start, method, units, beacon_id, checksum_ok,
                       expected_id, lock, time_offset)


def combine_frames(
    frames: list[FrameDecode], cfg: BeaconConfig, expected_id: int | None = None
) -> FrameDecode | None:
    """Soft-combine repeated frames (sum of amplitudes / coefficients per unit)."""
    if not frames:
        return None
    expected_units = cfg.encode(expected_id) if expected_id is not None else None
    units = []
    for k in range(cfg.n_units):
        group = [f.units[k] for f in frames if k < len(f.units)]
        scores = np.sum([g.scores for g in group], axis=0).tolist()
        if cfg.scheme == "fsk":
            # amplitudes add coherently, noise floors add in quadrature
            noise = float(np.sqrt(np.sum([
                (g.scores[g.value] / g.snr) ** 2 if g.snr and math.isfinite(g.snr) and g.snr > 0 else 0.0
                for g in group
            ])))
        else:
            noise = float(np.sqrt(np.sum([
                (abs(g.scores[0]) / g.snr) ** 2 if g.snr and math.isfinite(g.snr) and g.snr > 0 else 0.0
                for g in group
            ])))
        n = int(sum(g.n for g in group))
        win = group[0].window
        units.append(decide_unit(k, cfg, scores, noise if noise > 0 else math.inf, n,
                                 win, expected_units[k] if expected_units else None))
    beacon_id, checksum_ok = cfg.decode_units([u.value for u in units])
    return FrameDecode(frames[0].frame_start, "combined", units, beacon_id, checksum_ok,
                       expected_id, extra={"n_frames": len(frames)})


# --------------------------------------------------------------------- LOCK


def lock_neighbors(cfg: BeaconConfig) -> list[float]:
    return [cfg.lock_freq * 0.6, cfg.lock_freq * 1.45]


def lock_score(
    t: np.ndarray, x: np.ndarray, cfg: BeaconConfig, win_start: float
) -> dict[str, float]:
    """LOCK detector on [win_start, win_start + lock_s)."""
    m = window(t, win_start, win_start + cfg.lock_s)
    tt, xx = t[m], x[m]
    fit = fit_tone(tt, xx, cfg.lock_freq, t_ref=win_start)
    neigh = [fit_tone(tt, xx, f, t_ref=win_start).amplitude for f in lock_neighbors(cfg)]
    worst = max(neigh) if neigh else 0.0
    ratio = fit.amplitude / worst if worst > 0 else math.inf
    return {
        "amp": fit.amplitude,
        "snr": fit.snr,
        "ratio": ratio,
        "phase": fit.phase,
        "n": fit.n,
    }


def lock_detected(score: dict[str, float]) -> bool:
    return (
        score["n"] >= 10
        and score["snr"] >= LOCK_MIN_SNR
        and score["ratio"] >= LOCK_MIN_RATIO
    )


def refine_lock_start(
    t: np.ndarray, x: np.ndarray, cfg: BeaconConfig, win_start: float
) -> float:
    """Refine the LOCK start from the phase of the fitted tone.

    With x ~ A sin(2 pi f (t - ts)) and a fit referenced at win_start,
    phase = 2 pi f (win_start - ts), hence ts = win_start - phase / (2 pi f).
    The result includes the sensor / display latency, which is exactly what
    the payload decoder needs.
    """
    m = window(t, win_start, win_start + cfg.lock_s)
    fit = fit_tone(t[m], x[m], cfg.lock_freq, t_ref=win_start)
    return win_start - fit.phase / (2 * np.pi * cfg.lock_freq)


def calibrate_lock(
    t: np.ndarray, x: np.ndarray, cfg: BeaconConfig, lock_start: float
) -> dict[str, Any]:
    """Validate a LOCK (tone must vanish in the gap) and measure the response."""
    m = window(t, lock_start, lock_start + cfg.lock_s)
    fit = fit_tone(t[m], x[m], cfg.lock_freq, t_ref=lock_start)
    lock_amp = fit.amplitude
    lux_mean = float(np.mean(x[m])) if m.any() else 0.0

    gap0 = lock_start + cfg.lock_s + 0.25
    gap1 = lock_start + cfg.lock_s + cfg.gap_s
    gm = window(t, gap0, gap1)
    gap_ratio = None
    noise = None
    valid = True
    if cfg.gap_s >= 1.0 and gm.sum() >= 5:
        gap_fit = fit_tone(t[gm], x[gm], cfg.lock_freq, t_ref=gap0)
        gap_ratio = gap_fit.amplitude / lock_amp if lock_amp > 0 else math.inf
        noise = detrended_std(t[gm], x[gm])
        valid = gap_ratio <= LOCK_GAP_MAX_RATIO
    lock_pct = cfg.effective_lock_amplitude * 100
    lux_per_pct = lock_amp / lock_pct if lock_pct > 0 else None
    return {
        "lock_start": round(float(lock_start), 3),
        "lock_amp_lux": _r(lock_amp, 4),
        "lock_snr": _r(fit.snr, 2),
        "lux_mean": _r(lux_mean, 2),
        "lux_per_pct": _r(lux_per_pct, 4) if lux_per_pct is not None else None,
        "rel_response": _r(lux_per_pct / lux_mean * 100, 4)
        if lux_per_pct and lux_mean > 0
        else None,
        "expected_data_amp_lux": _r(lux_per_pct * cfg.amplitude * 100, 4)
        if lux_per_pct is not None
        else None,
        "gap_ratio": _r(gap_ratio, 3) if gap_ratio is not None else None,
        "gap_noise_lux": _r(noise, 4) if noise is not None else None,
        "valid": bool(valid),
    }


def find_locks(
    t: np.ndarray,
    x: np.ndarray,
    cfg: BeaconConfig,
    step_s: float = 0.1,
) -> list[dict[str, Any]]:
    """Search every LOCK preamble in a capture. Returns validated locks."""
    if not cfg.preamble or t.size < 10:
        return []
    starts = np.arange(t.min(), t.max() - cfg.lock_s + 1e-9, step_s)
    if starts.size == 0:
        return []
    scores = [lock_score(t, x, cfg, ws) for ws in starts]
    amps = np.array([s["amp"] if lock_detected(s) else 0.0 for s in scores])
    exclusion = max(cfg.lock_s, 0.5 * cfg.frame_s)
    order = np.argsort(amps)[::-1]
    taken: list[float] = []
    locks = []
    for i in order:
        if amps[i] <= 0:
            break
        ws = float(starts[i])
        if any(abs(ws - other) < exclusion for other in taken):
            continue
        taken.append(ws)
        ts = refine_lock_start(t, x, cfg, ws)
        cal = calibrate_lock(t, x, cfg, ts)
        cal.update({
            "coarse_start": round(ws, 3),
            "detector_snr": _r(scores[i]["snr"], 2),
            "detector_ratio": _r(scores[i]["ratio"], 2),
        })
        if cal["valid"]:
            locks.append(cal)
    return sorted(locks, key=lambda c: c["lock_start"])
