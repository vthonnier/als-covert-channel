"""Measured-baseline decoding (improvement A1).

The informed decoder (:mod:`beacon.informed`) removes the scene with a
*theoretical* model of the sensor response: the full-frame (or per-tile) luma
of the original video, a gain, a mild quadratic nonlinearity and a box
smoothing. On real footage about 6 % of beacon-equivalent residual is left
(E7), because the model misses the capture gamma, the real sensor
nonlinearity / spectral response and the real footprint of the sensor on the
screen.

Here the scene is removed with a **measured** trace instead: the same setup
(phone, distance, screen brightness, ambient) records one or more passes of
the *reference* video (same content, no beacon). That trace already contains
everything the model misses, so:

1. **Baseline**: every reference pass is put on video time
   (``tau = t - start_ts``), resampled on a common grid and averaged
   (averaging N passes divides its sensor noise by sqrt(N)).
2. **Align**: find the shift ``s`` that best explains the beacon capture with
   the baseline, ``lux(t) ≈ a + b·B(t−s) + c·t`` (gain and offset absorb small
   brightness / ambient changes between passes, ``c`` the slow drift).
3. **Compensate**: the beacon multiplies the screen light, so
   ``ĝ(t) ≈ residual / (b·B(t−s))`` in %. Samples on very dark frames are
   dropped (little light, hence little beacon).
4. **Decode** ``ĝ(t)`` with the regular demodulator. The frame start is
   ``s + latency``: ``s`` maps the capture onto the baseline timeline (which
   already carries the display + sensor delay), and the beacon itself sits in
   *video* time, so the baseline's own delay is added back. That delay is
   measured once, by aligning the baseline with the original luma trace
   (:func:`beacon.informed.align`).

Assumptions (see the PR / docs):

* the reference passes are recorded with the **same physical setup** as the
  beacon trial (distance, angle, screen brightness, ambient). Small gain /
  offset changes are fitted; a different footprint (moved phone) is not;
* all of the baseline light is attributed to the screen when converting the
  residual to %, so under a strong ambient lamp the recovered amplitude is
  biased low (the FSK / PN decisions are ratio-based and not affected);
* the reference video is the beacon video's own unmodulated twin (same
  source, start, duration, encoding): it is what the A/B player already plays.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from beacon.demod import combine_frames, decode_frame, find_locks
from beacon.protocol import BeaconConfig

GRID_RATE = 20.0  # Hz, common video-time grid of the averaged baseline
DARK_FRACTION = 0.2  # drop samples whose baseline light < 20 % of the median
MIN_COVERAGE = 0.5  # a grid point needs at least half of the passes
FLAT_LUX = 1.5  # baseline std below this (lux): the content is uniform


def build_baseline(
    passes: list[tuple[np.ndarray, np.ndarray, float]],
    ref_luma: np.ndarray | None = None,
    ref_fps: float | None = None,
    ref_tiles: np.ndarray | None = None,
) -> dict[str, Any] | None:
    """Average reference passes ``[(t, lux, start_ts), ...]`` on video time.

    Returns ``{"tau", "lux", "std", "n_passes", "latency_s", "latency_r2"}``
    or ``None`` when no usable pass is given. With the original luma trace
    (``ref_luma`` at ``ref_fps``) the display + sensor delay of the baseline
    is measured, otherwise it is left at ``None`` (the decoder then assumes 0).
    With ``ref_tiles`` (per-tile luma) the delay is refined with the footprint
    model, as the full-frame alignment is biased when the sensor sees a local
    area of the screen.
    """
    usable = []
    for t, x, start in passes:
        t = np.asarray(t, dtype=float)
        x = np.asarray(x, dtype=float)
        if t.size < 10 or start is None:
            continue
        order = np.argsort(t)
        usable.append((t[order], x[order], float(start)))
    if not usable:
        return None
    tau_max = max(float(t.max()) - s for t, _, s in usable)
    tau_min = min(float(t.min()) - s for t, _, s in usable)
    tau = np.arange(math.floor(tau_min * GRID_RATE), math.ceil(tau_max * GRID_RATE) + 1) / GRID_RATE
    stack = np.full((len(usable), tau.size), np.nan)
    for i, (t, x, s) in enumerate(usable):
        rel = t - s
        inside = (tau >= rel.min()) & (tau <= rel.max())
        stack[i, inside] = np.interp(tau[inside], rel, x)
    count = np.sum(np.isfinite(stack), axis=0)
    keep = count >= max(1, math.ceil(MIN_COVERAGE * len(usable)))
    if keep.sum() < 10:
        return None
    kept = stack[:, keep]
    base: dict[str, Any] = {
        "tau": tau[keep],
        "lux": np.nanmean(kept, axis=0),
        # spread between passes: sensor noise + whatever changed between them
        "std": np.nanstd(kept, axis=0) if len(usable) > 1 else None,
        "n_passes": len(usable),
        "latency_s": None,
        "latency_r2": None,
        # uniform content (gray): nothing to subtract or align on, see measured_decode
        "flat": bool(float(np.std(np.nanmean(kept, axis=0))) < FLAT_LUX),
    }
    if ref_luma is not None and np.std(ref_luma) <= 1e-3 * max(1e-9, float(np.mean(ref_luma))):
        base["flat"] = True
    if ref_luma is not None and ref_fps and np.std(ref_luma) > 1e-3 * max(1e-9, float(np.mean(ref_luma))):
        base.update(_baseline_latency(base, np.asarray(ref_luma, dtype=float), float(ref_fps),
                                      ref_tiles))
    return base


def _baseline_latency(base: dict[str, Any], ref: np.ndarray, fps: float,
                      tiles: np.ndarray | None) -> dict[str, Any]:
    """Effective delay of the baseline against the original luma (the latency
    to add to the frame starts), like :func:`beacon.informed.informed_decode`."""
    from beacon.informed import SMOOTHING_S, align, compensate_tiles

    # the baseline as a capture whose video t=0 is at tau=0
    t, x = base["tau"], base["lux"]
    al = align(t, x, ref, fps, 0.0)
    if al is None:
        return {}
    shift, w, r2 = al["shift_ts"], al["smoothing_s"], al["r2"]
    if tiles is not None and len(tiles) and tiles.shape[0] >= ref.size - 2:
        tiles = np.asarray(tiles, dtype=float)
        for ww in SMOOTHING_S:
            for sh in np.arange(al["shift_ts"] - 0.6, al["shift_ts"] + 0.6 + 1e-9, 0.02):
                c = compensate_tiles(t, x, tiles, fps, float(sh), ww)
                if c["r2"] > r2:
                    shift, w, r2 = float(sh), ww, c["r2"]
    return {"latency_s": float(shift + 0.5 * w), "latency_r2": float(r2)}


def _baseline_at(base: dict[str, Any], tau: np.ndarray) -> np.ndarray:
    bt, bl = base["tau"], base["lux"]
    out = np.full(tau.shape, np.nan)
    ok = (tau >= bt[0]) & (tau <= bt[-1])
    out[ok] = np.interp(tau[ok], bt, bl)
    return out


def _fit(t: np.ndarray, x: np.ndarray, B: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """Least squares lux ~ a + b B + c t. Returns (coef, residual, r2)."""
    tc = (t - t.mean()) / max(1e-9, float(t.max() - t.min()))
    design = np.column_stack([np.ones_like(B), B, tc])
    coef, *_ = np.linalg.lstsq(design, x, rcond=None)
    resid = x - design @ coef
    var = float(np.var(x))
    return coef, resid, (1.0 - float(np.var(resid)) / var if var > 0 else 0.0)


def align_to_baseline(
    t: np.ndarray, x: np.ndarray, base: dict[str, Any], start_ts: float | None = None,
) -> dict[str, Any] | None:
    """Shift ``s`` (capture time of baseline tau=0) maximizing the fit r²."""
    if start_ts is None:
        from beacon.informed import correlation_sync

        sync = correlation_sync(t, x, base["lux"], GRID_RATE, None)
        if sync is None:
            return None
        # the baseline grid starts at tau[0], not 0
        center = sync["shift_ts"] - float(base["tau"][0])
        coarse = np.arange(center - 1.0, center + 1.0 + 1e-9, 0.05)
    else:
        sync = None
        coarse = np.arange(start_ts - 0.5, start_ts + 0.5 + 1e-9, 0.05)
    duration = float(base["tau"][-1] - base["tau"][0])
    rate = (t.size - 1) / max(1e-9, float(t.max() - t.min()))
    min_samples = max(30, int(0.7 * min(t.size, duration * rate)))

    def score(s: float) -> float:
        B = _baseline_at(base, t - s)
        m = np.isfinite(B)
        if m.sum() < min_samples:
            return -1.0
        return _fit(t[m], x[m], B[m])[2]

    best_s = float(max(coarse, key=lambda s: score(float(s))))
    fine = np.arange(best_s - 0.06, best_s + 0.06 + 1e-9, 0.01)
    r2, s = max((score(float(v)), float(v)) for v in fine)
    if r2 <= 0:
        return None
    return {"shift_ts": s, "r2": r2, "sync": sync}


def compensate_baseline(
    t: np.ndarray, x: np.ndarray, base: dict[str, Any], shift_ts: float,
) -> dict[str, Any]:
    """Content-compensated beacon estimate ĝ(t) (in %) against the measured baseline."""
    B = _baseline_at(base, t - shift_ts)
    m = np.isfinite(B)
    coef, resid, r2 = _fit(t[m], x[m], B[m])
    _, b, _ = coef
    Bm = B[m]
    slope = b * Bm  # screen light seen in the beacon capture = d(lux)/d(g)
    keep = (slope > 1e-9) & (Bm >= DARK_FRACTION * float(np.median(Bm)))
    g = 100.0 * resid[keep] / slope[keep]
    return {
        "t": t[m][keep],
        "g_pct": g,
        "r2": r2,
        "gain": float(b),
        "offset_lux": float(coef[0]),
        "residual_lux": float(np.std(resid)),
        "residual_pct": float(np.std(g)) if g.size else None,
        "kept_fraction": float(keep.mean()) if keep.size else 0.0,
    }


def _flat_decode(t, x, cfg, base, beacon_id, start_ts):
    """Uniform content: the baseline is a constant, subtracting it would only
    add its sensor noise. Same normalization as the informed flat fallback
    (relative to the mean, drift removed), frames from the known start or LOCK."""
    from beacon.informed import _flat_content_decode

    out = _flat_content_decode(t, x, cfg, beacon_id, start_ts)
    for f in out["frames"]:
        f["method"] = "measured"
    out["fit"] = {"model": "flat", "n_passes": base.get("n_passes"),
                  "residual_pct": out["fit"].get("residual_pct")}
    out["alignment"]["shift_vs_start_s"] = None
    return out


def _r(v, nd=4):
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return None
    return round(float(v), nd)


def measured_decode(
    t: np.ndarray,
    x: np.ndarray,
    cfg: BeaconConfig,
    base: dict[str, Any],
    beacon_id: int | None = None,
    start_ts: float | None = None,
) -> dict[str, Any]:
    """Decode a beacon capture after subtracting the measured baseline."""
    t = np.asarray(t, dtype=float)
    x = np.asarray(x, dtype=float)
    if base.get("flat"):
        return _flat_decode(t, x, cfg, base, beacon_id, start_ts)
    al = align_to_baseline(t, x, base, start_ts)
    if al is None:
        return {"error": "could not align the capture with the measured baseline"}
    comp = compensate_baseline(t, x, base, al["shift_ts"])
    tt, gg = comp["t"], comp["g_pct"]
    # ASSUMPTION: without a latency measurement (flat content, no original
    # luma) the frames are decoded at the aligned video t=0, like the blind
    # known-start decoder (the FSK unit margins absorb a few 100 ms)
    latency = base.get("latency_s") or 0.0
    effective = al["shift_ts"] + latency
    frames = []
    for r in range(cfg.repeats):
        fs = effective + r * cfg.frame_s
        if fs + cfg.data_start + cfg.n_units * cfg.unit_s > (tt.max() if tt.size else 0) + 0.5:
            break
        frames.append(decode_frame(tt, gg, cfg, fs, "measured", beacon_id))
    locks = find_locks(tt, gg, cfg) if cfg.preamble and tt.size else []
    comb = combine_frames(frames, cfg, beacon_id) if len(frames) > 1 else None
    amp_rec = None
    if frames and beacon_id is not None:
        vals = [u.scores[u.expected] if cfg.scheme == "fsk" else abs(u.scores[0])
                for f in frames for u in f.units if u.expected is not None]
        amp_rec = float(np.mean(vals)) if vals else None
    sync = al.get("sync")
    return {
        "alignment": {
            "shift_ts": _r(al["shift_ts"], 3),
            "effective_ts": _r(effective, 3),
            "baseline_latency_s": _r(base.get("latency_s"), 3),
            # the beacon pass vs the reference passes: ~0 unless the player stalled
            "shift_vs_start_s": _r(al["shift_ts"] - start_ts, 3) if start_ts is not None else None,
            "r2": _r(al["r2"], 5),
            "video_sync": {"shift_ts": _r(sync["shift_ts"], 3), "peak": _r(sync["peak"], 3),
                           "margin": _r(sync["margin"], 2)} if sync else None,
        },
        "fit": {
            "model": "measured",
            "n_passes": base.get("n_passes"),
            "r2": _r(comp["r2"], 5),
            "gain": _r(comp["gain"], 4),
            "offset_lux": _r(comp["offset_lux"], 3),
            "residual_lux": _r(comp["residual_lux"], 4),
            "residual_pct": _r(comp["residual_pct"], 4),
            "kept_fraction": _r(comp["kept_fraction"], 3),
            "recovered_amplitude_pct": _r(amp_rec, 4),
        },
        "frames": [f.to_dict() for f in frames],
        "combined": comb.to_dict() if comb else None,
        "locks": locks,
    }
