"""Full analysis of a recorded ALS capture against a known beacon.

Two independent decodings are run on the same capture:

* ``known_start`` -- frame timing taken from the moment the player started
  the video (equivalent to the manual CSV cut of the first experiments).
* ``lock``        -- frame timing found by the receiver alone from the LOCK
  preamble (what a real, autonomous receiver would do).

With the original luma trace, the scene is also removed before decoding:
``informed`` (theoretical sensor model, :mod:`beacon.informed`) and, when
reference passes of the same setup were recorded, ``measured`` (the measured
baseline trace is subtracted, :mod:`beacon.baseline`).

Both are compared to the expected ID and summarized with per-unit errors,
decision margins, sensor calibration and scene statistics.
"""

from __future__ import annotations

import csv
import io
import math
from typing import Any

import numpy as np

from beacon.demod import combine_frames, decode_frame, find_locks
from beacon.dsp import detrended_std, fit_template, fit_tone, window
from beacon.protocol import BeaconConfig


def load_capture_csv(text: str) -> tuple[np.ndarray, np.ndarray]:
    """Parse a capture CSV (columns host_ts_s and raw_lux, or ts and lux)."""
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise ValueError("Empty CSV")
    names = [n.strip() for n in reader.fieldnames]
    ts_key = next((k for k in ("host_ts_s", "ts", "t", "time") if k in names), None)
    lux_key = next((k for k in ("raw_lux", "lux") if k in names), None)
    if ts_key is None or lux_key is None:
        raise ValueError(f"CSV needs host_ts_s/ts and raw_lux/lux columns, got {names}")
    t, x = [], []
    for row in reader:
        row = {k.strip(): v for k, v in row.items() if k is not None}
        try:
            t.append(float(row[ts_key]))
            x.append(float(row[lux_key]))
        except (TypeError, ValueError):
            continue
    if len(t) < 10:
        raise ValueError("CSV contains fewer than 10 valid samples")
    t_arr, x_arr = np.asarray(t), np.asarray(x)
    order = np.argsort(t_arr)
    return t_arr[order], x_arr[order]


def _fmt(v: float | None, nd: int = 4) -> float | None:
    if v is None or not math.isfinite(v):
        return None
    return round(float(v), nd)


def _data_response(
    t: np.ndarray, x: np.ndarray, cfg: BeaconConfig, frame_start: float,
    beacon_id: int, offset: float,
) -> dict[str, Any]:
    """Measured amplitude of the *true* unit waveform, per unit (lux and lux/%)."""
    units = cfg.encode(beacon_id)
    per_unit = []
    for k, value in enumerate(units):
        r0, r1 = cfg.unit_window(k)
        w0, w1 = frame_start + offset + r0, frame_start + offset + r1
        u0 = frame_start + offset + cfg.data_start + k * cfg.unit_s
        m = window(t, w0, w1)
        if m.sum() < 5:
            continue
        if cfg.scheme == "fsk":
            amp = fit_tone(t[m], x[m], cfg.freqs[value], t_ref=u0).amplitude
        else:

            amp = abs(fit_template(t[m], x[m], cfg.pn_template(t[m] - u0)).coef)
        per_unit.append(amp)
    if not per_unit or cfg.amplitude <= 0:
        return {"data_amp_lux": None, "data_lux_per_pct": None}
    mean_amp = float(np.mean(per_unit))
    return {
        "data_amp_lux": _fmt(mean_amp),
        "data_lux_per_pct": _fmt(mean_amp / (cfg.amplitude * 100)),
        "data_amp_per_unit_lux": [_fmt(a) for a in per_unit],
    }


def analyze_capture(
    t: np.ndarray,
    x: np.ndarray,
    cfg: BeaconConfig,
    beacon_id: int | None = None,
    start_ts: float | None = None,
    video_meta: dict[str, Any] | None = None,
    reference: dict[str, Any] | None = None,
    baseline: dict[str, Any] | None = None,
    baseline_cross: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Analyze a capture. ``start_ts`` is the absolute time of beacon t=0.

    ``reference`` (``{"luma", "fps", "tiles", "grid"}``: luma fingerprint of
    the original content) enables the informed, content-compensated decoding.
    ``baseline`` (from :func:`beacon.baseline.build_baseline`: averaged sensor
    trace of reference passes) enables the measured-baseline decoding, and
    ``baseline_cross`` (passes recorded in ANOTHER setup) the same decoding
    reported as ``measured_cross``.
    """
    t = np.asarray(t, dtype=float)
    x = np.asarray(x, dtype=float)
    result: dict[str, Any] = {
        "config": cfg.to_dict(),
        "summary_config": cfg.summary(),
        "expected_id": beacon_id,
        "n_samples": int(t.size),
        "duration_s": _fmt(float(t.max() - t.min()) if t.size else 0.0, 2),
        "sample_rate_hz": _fmt(
            (t.size - 1) / (t.max() - t.min()) if t.size > 1 and t.max() > t.min() else None,
            3,
        ),
        "median_dt_s": _fmt(float(np.median(np.diff(t))) if t.size > 1 else None, 4),
        "lux_mean": _fmt(float(np.mean(x)) if x.size else None, 2),
        "start_ts": start_ts,
    }

    # ---- noise floor on the lead segment (flat, before the first LOCK)
    if start_ts is not None and cfg.lead_s >= 1.0:
        m = window(t, start_ts + 0.3, start_ts + cfg.lead_s - 0.2)
        if m.sum() >= 5:
            result["lead_noise_lux"] = _fmt(detrended_std(t[m], x[m]))

    # ---- noise floor pooled over every flat segment (lead + gap) of every frame.
    # Works with the known start even when no LOCK is found (weak / far signal).
    if start_ts is not None:
        flats = [(0.3, cfg.lead_s - 0.2)]
        if cfg.preamble and cfg.gap_s > 0:
            g0 = cfg.lead_s + cfg.lock_s
            flats.append((g0 + 0.3, g0 + cfg.gap_s - 0.2))
        resid = []
        for r in range(cfg.repeats):
            fs = start_ts + r * cfg.frame_s
            for a, b in flats:
                m = window(t, fs + a, fs + b)
                if b - a >= 0.5 and m.sum() >= 3:
                    resid.append((detrended_std(t[m], x[m]) ** 2, int(m.sum())))
        if resid:
            n = sum(k for _, k in resid)
            result["flat_noise_lux"] = _fmt(float(np.sqrt(sum(v * k for v, k in resid) / n)))

    # ---- decoding with known start
    known_frames = []
    if start_ts is not None:
        for r in range(cfg.repeats):
            fs = start_ts + r * cfg.frame_s
            if fs + cfg.data_start + cfg.n_units * cfg.unit_s > t.max() + 0.5:
                break
            known_frames.append(decode_frame(t, x, cfg, fs, "known_start", beacon_id))
    result["known_start"] = {
        "frames": [f.to_dict() for f in known_frames],
        "combined": _combined(known_frames, cfg, beacon_id),
    }

    # ---- autonomous decoding from LOCK preambles
    locks = find_locks(t, x, cfg) if cfg.preamble else []
    lock_frames = []
    for lk in locks:
        fs = lk["lock_start"] - cfg.lead_s
        if fs + cfg.data_start + cfg.n_units * cfg.unit_s > t.max() + 0.5:
            continue
        fr = decode_frame(t, x, cfg, fs, "lock", beacon_id,
                          time_offset=0.0 if cfg.scheme == "pn" else None, lock=lk)
        if start_ts is not None:
            k = round((fs - start_ts) / cfg.frame_s)
            fr.extra["latency_s"] = _fmt(fs - (start_ts + k * cfg.frame_s), 3)
        lock_frames.append(fr)
    result["lock"] = {
        "locks": locks,
        "frames": [f.to_dict() for f in lock_frames],
        "combined": _combined(lock_frames, cfg, beacon_id),
    }

    # ---- informed (content-compensated) decoding
    if reference is not None and reference.get("luma") is not None:
        from beacon.informed import informed_decode

        try:
            result["informed"] = informed_decode(
                t, x, cfg, np.asarray(reference["luma"], dtype=float), float(reference["fps"]),
                beacon_id, start_ts, tiles=reference.get("tiles"), tile_grid=reference.get("grid"),
                envelope=reference.get("envelope"),
            )
        except Exception as exc:  # never lose the blind analysis
            result["informed"] = {"error": str(exc)}

    # ---- measured baseline (reference passes of the same setup subtracted)
    for key, base in (("measured", baseline), ("measured_cross", baseline_cross)):
        if base is not None and base.get("lux") is not None and len(base["lux"]):
            from beacon.baseline import measured_decode

            try:
                result[key] = measured_decode(t, x, cfg, base, beacon_id, start_ts)
            except Exception as exc:  # never lose the other analyses
                result[key] = {"error": str(exc)}

    # ---- calibration (sensor response)
    cal: dict[str, Any] = {}
    if locks:
        cal["lock_lux_per_pct"] = _fmt(float(np.mean([lk["lux_per_pct"] for lk in locks
                                                       if lk["lux_per_pct"]])))
        noises = [lk["gap_noise_lux"] for lk in locks if lk.get("gap_noise_lux")]
        if noises:
            cal["gap_noise_lux"] = _fmt(float(np.mean(noises)))
        lat = [f.extra.get("latency_s") for f in lock_frames if f.extra.get("latency_s") is not None]
        if lat:
            cal["latency_s"] = _fmt(float(np.median(lat)), 3)
    ref_frames = lock_frames or known_frames
    if ref_frames and beacon_id is not None:
        fr = ref_frames[0]
        cal.update(_data_response(t, x, cfg, fr.frame_start, beacon_id, fr.time_offset))
    result["calibration"] = cal

    # ---- scene statistics from the video sidecar
    if video_meta:
        result["scene"] = {
            k: video_meta.get("analysis", {}).get(k)
            for k in ("mean_luma", "min_luma", "content_interference", "realized_amplitude")
        }

    result["outcome"] = _outcome(result, cfg)
    return result


def _combined(frames, cfg, beacon_id):
    if len(frames) < 2:
        return None
    comb = combine_frames(frames, cfg, beacon_id)
    return comb.to_dict() if comb else None


def _outcome(res: dict[str, Any], cfg: BeaconConfig) -> dict[str, Any]:
    """Flat, table-friendly summary of an analysis."""
    out: dict[str, Any] = {}
    for method in ("known_start", "lock", "informed", "measured", "measured_cross"):
        block = res.get(method) or {}
        frames = block.get("frames") or []
        best = block.get("combined") or (frames[0] if frames else None)
        out[method] = {
            "n_frames": len(frames),
            "decoded_id": best["beacon_id"] if best else None,
            "correct": best["correct"] if best else None,
            "checksum_ok": best["checksum_ok"] if best else None,
            "reliable": best["reliable"] if best else None,
            "min_ratio": best["min_ratio"] if best else None,
            "unit_errors": sum(f["unit_errors"] or 0 for f in frames) if frames else None,
            "units_total": len(frames) * cfg.n_units if frames else 0,
            "frames_correct": sum(1 for f in frames if f["correct"]) if frames else 0,
        }
    inf = res.get("informed") or {}
    if inf and "error" not in inf:
        fit = inf.get("fit") or {}
        sync = (inf.get("alignment") or {}).get("video_sync") or {}
        out["informed"].update({
            "model": fit.get("model"),
            "r2": (inf.get("alignment") or {}).get("r2"),
            "residual_pct": fit.get("residual_pct"),
            "recovered_amplitude_pct": fit.get("recovered_amplitude_pct"),
            "latency_s": (inf.get("alignment") or {}).get("latency_s"),
            "sync_peak": sync.get("peak"),
            "sync_margin": sync.get("margin"),
        })
    elif inf:
        out["informed"]["error"] = inf.get("error")
    for method in ("measured", "measured_cross"):
        mea = res.get(method) or {}
        if mea and "error" not in mea:
            fit = mea.get("fit") or {}
            al = mea.get("alignment") or {}
            out[method].update({
                "n_passes": fit.get("n_passes"),
                "r2": al.get("r2"),
                "residual_pct": fit.get("residual_pct"),
                "recovered_amplitude_pct": fit.get("recovered_amplitude_pct"),
                "shift_vs_start_s": al.get("shift_vs_start_s"),
            })
        elif mea:
            out[method]["error"] = mea.get("error")
    out["locks_found"] = len((res.get("lock") or {}).get("locks") or [])
    return out
