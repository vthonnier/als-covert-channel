"""Informed (content-compensated) decoding.

Blind decoding treats the scene's own luminance changes as noise; on real
footage they can be several times larger than the beacon. When the receiver
knows **which** video is playing (the use case: telling two copies of the
same video apart), it can know the luminance of the *original* content frame
by frame (a luminance fingerprint, ``orig_luma`` in the video sidecar) and
remove it:

1. **Align**: find the time shift ``s`` (video t=0 + display/sensor latency)
   and the sensor integration (box smoothing ``w``) that best explain the
   capture with the reference trace ``L(t)``.
2. **Fit the sensor response**:
   ``lux(t) ≈ a + b1·L(t−s) + b2·L(t−s)² + c·t``  (ambient, gain, mild
   nonlinearity, drift).
3. **Compensate**: the beacon multiplies the light, so the residual is
   ``r ≈ (b1 + 2·b2·L)·L·g(t)``; dividing gives an estimate of the beacon
   gain ``ĝ(t)`` in %, independent of the scene. Samples on very dark frames
   (little light, hence little beacon) are dropped.
4. **Decode** ``ĝ(t)`` with the regular demodulator (frame start = ``s``,
   and also by LOCK search).

What is left is sensor noise, misalignment around scene cuts and the parts of
the scene response the model does not capture.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from beacon.demod import combine_frames, decode_frame, find_locks
from beacon.protocol import BeaconConfig

DARK_FRACTION = 0.2  # drop samples whose reference luma < 20 % of the median
SMOOTHING_S = (0.0, 0.1, 0.2, 0.3)  # candidate sensor integration windows


def _smooth(ref: np.ndarray, fps: float, smooth_s: float) -> np.ndarray:
    """Causal box filter: the sensor integrates the past ``smooth_s`` seconds."""
    if smooth_s <= 0:
        return ref
    k = max(1, int(round(smooth_s * fps)))
    sm = np.convolve(ref, np.ones(k) / k, mode="full")[: ref.size]
    if k > 1:
        sm[: k - 1] = np.cumsum(ref[: k - 1]) / np.arange(1, k)
    return sm


def _ref_at(ref: np.ndarray, fps: float, tau: np.ndarray, smooth_s: float) -> np.ndarray:
    """Reference luma at video times ``tau`` (frame hold, optional box smoothing)."""
    ref = _smooth(ref, fps, smooth_s)
    idx = np.floor(tau * fps).astype(int)
    out = np.full(tau.shape, np.nan)
    ok = (idx >= 0) & (idx < ref.size)
    out[ok] = ref[idx[ok]]
    return out


def _fit(t: np.ndarray, x: np.ndarray, L: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """Least squares lux ~ a + b1 L + b2 L^2 + c t. Returns (coef, residual, r2)."""
    tc = (t - t.mean()) / max(1e-9, float(t.max() - t.min()))
    design = np.column_stack([np.ones_like(L), L, L * L, tc])
    coef, *_ = np.linalg.lstsq(design, x, rcond=None)
    resid = x - design @ coef
    var = float(np.var(x))
    r2 = 1.0 - float(np.var(resid)) / var if var > 0 else 0.0
    return coef, resid, r2


def _detrend(y: np.ndarray) -> np.ndarray:
    """Remove the mean and a linear trend (slow ambient drift)."""
    n = y.size
    if n < 3:
        return y - (float(y.mean()) if n else 0.0)
    design = np.column_stack([np.ones(n), np.linspace(-1.0, 1.0, n)])
    coef, *_ = np.linalg.lstsq(design, y, rcond=None)
    return y - design @ coef


def correlation_sync(
    t: np.ndarray,
    x: np.ndarray,
    ref: np.ndarray,
    fps: float,
    start_ts: float | None = None,
    rate: float = 10.0,
    search_s: float = 1.5,
) -> dict[str, Any] | None:
    """Recover the beacon frame start by cross-correlating the known content
    luminance against the sensor trace (a normalized matched filter).

    This is the *video synchronization* that replaces the LOCK preamble on real
    footage: the attacker made the ad, so it knows its luminance ``L(t)`` and
    correlates the received lux with it to find where the frame begins. A
    cryptographic hash is useless here -- the sensor sees a noisy, ~5.6 Hz,
    integer-lux version of ``L(t)``, not the frames -- but their shapes still
    line up, which is what a correlation measures.

    Returns ``{shift_ts, peak, margin, n}`` -- ``peak`` in [-1, 1] is the best
    normalized correlation (the sync confidence, like the LOCK SNR), ``margin``
    is ``peak`` over the next-best correlation outside a guard band (like the
    FSK decision ratio) -- or ``None`` when it cannot run (flat content, too
    few samples).
    """
    t = np.asarray(t, dtype=float)
    x = np.asarray(x, dtype=float)
    ref = np.asarray(ref, dtype=float)
    if t.size < 10 or ref.size < 5 or float(np.std(ref)) <= 1e-9:
        return None
    dt = 1.0 / rate
    span = float(t.max() - t.min())
    n_s = int(span * rate) + 1
    nv = max(4, int(ref.size / fps * rate))
    if n_s < 8 or nv < 4:
        return None
    tg0 = float(t.min())
    xs = _detrend(np.interp(tg0 + np.arange(n_s) * dt, t, x))
    rr = _detrend(np.interp(np.arange(nv) / rate, np.arange(ref.size) / fps, ref))

    if start_ts is not None:
        lag0 = int(round((start_ts - tg0) / dt))
        lags = range(lag0 - int(search_s * rate), lag0 + int(search_s * rate) + 1)
    else:  # unknown start: slide the content across the whole capture
        lags = range(-nv // 2, n_s - nv // 2 + 1)
    min_overlap = 0.5 * min(n_s, nv)
    corr: list[tuple[int, float]] = []
    for lag in lags:
        j0, j1 = max(0, lag), min(n_s, lag + nv)
        if j1 - j0 < min_overlap:
            continue
        a, b = xs[j0:j1], rr[j0 - lag : j1 - lag]
        den = math.sqrt(float(a @ a) * float(b @ b))
        if den > 0:
            corr.append((lag, float(a @ b) / den))
    if not corr:
        return None
    best_lag, peak = max(corr, key=lambda c: c[1])
    guard = int(search_s * rate)
    others = [c for lag, c in corr if abs(lag - best_lag) > guard]
    second = max((abs(c) for c in others), default=0.0)
    margin = peak / second if second > 1e-9 else math.inf
    return {
        "shift_ts": float(tg0 + best_lag * dt),
        "peak": float(peak),
        "margin": float(margin) if math.isfinite(margin) else None,
        "n": int(nv),
    }


def align(
    t: np.ndarray,
    x: np.ndarray,
    ref: np.ndarray,
    fps: float,
    start_ts: float | None = None,
) -> dict[str, Any] | None:
    """Find the shift ``s`` (absolute time of video t=0 as seen by the sensor)
    and the smoothing that maximize the fit quality (r²).

    The coarse shift comes from :func:`correlation_sync` (video sync) when the
    start is unknown; the r² fit then refines it and picks the smoothing.
    """
    duration = ref.size / fps
    sync = correlation_sync(t, x, ref, fps, start_ts)
    if start_ts is not None:
        coarse = np.arange(start_ts - 0.5, start_ts + 1.5 + 1e-9, 0.05)
    else:
        # unknown start: the video must overlap the capture
        coarse = np.arange(t.min() - duration + 10.0, t.max() - 10.0, 0.25)
    if coarse.size == 0:
        return None

    cache: dict[float, np.ndarray] = {}

    def smoothed(w: float) -> np.ndarray:
        if w not in cache:
            cache[w] = _smooth(ref, fps, w)
        return cache[w]

    # the video must cover most of the capture (or the capture most of the video):
    # partial overlaps give spuriously good fits on few samples
    rate = (t.size - 1) / max(1e-9, float(t.max() - t.min()))
    min_samples = max(30, int(0.7 * min(t.size, duration * rate)))

    def score(s: float, w: float) -> float:
        L = _ref_at(smoothed(w), fps, t - s, 0.0)
        m = np.isfinite(L)
        if m.sum() < min_samples:
            return -1.0
        return _fit(t[m], x[m], L[m])[2]

    best_s = max(coarse, key=lambda s: score(float(s), 0.1))
    fine = np.arange(best_s - 0.3, best_s + 0.3 + 1e-9, 0.01)
    best = (-1.0, float(best_s), 0.1)
    for w in SMOOTHING_S:
        for s in fine:
            r2 = score(float(s), w)
            if r2 > best[0]:
                best = (r2, float(s), w)
    r2, s, w = best
    if r2 <= 0:
        return None
    # ``sync`` is the standalone content matched-filter start, reported as an
    # interpretable confidence (peak / margin). The r2 fit above is itself a
    # content correlation and remains the aligner of record.
    return {"shift_ts": s, "smoothing_s": w, "r2": r2, "sync": sync}


def compensate(
    t: np.ndarray, x: np.ndarray, ref: np.ndarray, fps: float, shift_ts: float, smoothing_s: float
) -> dict[str, Any]:
    """Return the content-compensated beacon estimate ĝ(t) (in %) and fit stats."""
    L = _ref_at(ref, fps, t - shift_ts, smoothing_s)
    m = np.isfinite(L)
    coef, resid, r2 = _fit(t[m], x[m], L[m])
    a, b1, b2, _ = coef
    Lm = L[m]
    slope = (b1 + 2 * b2 * Lm) * Lm  # d(lux)/d(g) at each sample
    keep = Lm >= DARK_FRACTION * float(np.median(Lm))
    keep &= slope > 1e-9
    g = np.full(Lm.shape, np.nan)
    g[keep] = 100.0 * resid[keep] / slope[keep]
    tt = t[m][keep]
    gg = g[keep]
    return {
        "t": tt,
        "g_pct": gg,
        "r2": r2,
        "gain_lux_per_luma": float(b1 + 2 * b2 * float(np.median(Lm))),
        "offset_lux": float(a),
        "residual_lux": float(np.std(resid)),
        "residual_pct": float(np.std(gg)) if gg.size else None,
        "kept_fraction": float(keep.mean()) if keep.size else 0.0,
    }


def compensate_tiles(
    t: np.ndarray, x: np.ndarray, tiles: np.ndarray, fps: float, shift_ts: float,
    smoothing_s: float, ridge: float = 1e-3,
) -> dict[str, Any]:
    """Like :func:`compensate`, but the sensor response is a weighted mix of
    screen tiles: ``lux ≈ a + Σ_k w_k·L_k(t−s) + c·t`` (ridge-regularized).

    A phone 2–5 cm from the screen mostly sees the area in front of it; the
    weights ``w_k`` learn that footprint from the capture itself.
    """
    n_tiles = tiles.shape[1]
    cols = [_ref_at(_smooth(tiles[:, k].astype(float), fps, smoothing_s), fps, t - shift_ts, 0.0)
            for k in range(n_tiles)]
    Ls = np.column_stack(cols)
    m = np.all(np.isfinite(Ls), axis=1)
    tt, xx, Ls = t[m], x[m], Ls[m]
    tc = (tt - tt.mean()) / max(1e-9, float(tt.max() - tt.min()))
    design = np.column_stack([np.ones_like(tt), Ls, tc])
    gram = design.T @ design
    reg = np.zeros(gram.shape[0])
    reg[1 : 1 + n_tiles] = ridge * np.trace(gram[1 : 1 + n_tiles, 1 : 1 + n_tiles]) / n_tiles
    coef = np.linalg.solve(gram + np.diag(reg), design.T @ xx)
    resid = xx - design @ coef
    weights = coef[1 : 1 + n_tiles]
    slope = Ls @ weights  # light reaching the sensor = d(lux)/d(g)
    keep = (slope > 1e-9) & (slope >= DARK_FRACTION * float(np.median(slope)))
    g = 100.0 * resid[keep] / slope[keep]
    var = float(np.var(xx))
    pos = np.clip(weights, 0, None)
    footprint = (pos / pos.sum()).tolist() if pos.sum() > 0 else None
    return {
        "t": tt[keep],
        "g_pct": g,
        "r2": 1.0 - float(np.var(resid)) / var if var > 0 else 0.0,
        "gain_lux_per_luma": float(np.median(slope) / max(1e-9, float(np.median(Ls.mean(axis=1))))),
        "offset_lux": float(coef[0]),
        "residual_lux": float(np.std(resid)),
        "residual_pct": float(np.std(g)) if g.size else None,
        "kept_fraction": float(keep.mean()) if keep.size else 0.0,
        "footprint": footprint,
    }


def _flat_content_decode(t, x, cfg, beacon_id, start_ts):
    """Uniform content (e.g. gray): nothing to align on, nothing to remove.

    The capture is only normalized (relative to its mean, drift removed) and
    decoded with the known start, or from the LOCK preambles otherwise.
    """
    tc = (t - t.mean()) / max(1e-9, float(t.max() - t.min()))
    design = np.column_stack([np.ones_like(t), tc])
    coef, *_ = np.linalg.lstsq(design, x, rcond=None)
    g = 100.0 * (x - design @ coef) / max(1e-9, float(coef[0]))
    locks = find_locks(t, g, cfg) if cfg.preamble else []
    starts = ([start_ts + r * cfg.frame_s for r in range(cfg.repeats)] if start_ts is not None
              else [lk["lock_start"] - cfg.lead_s for lk in locks])
    frames = [decode_frame(t, g, cfg, fs, "informed", beacon_id) for fs in starts
              if fs + cfg.data_start + cfg.n_units * cfg.unit_s <= t.max() + 0.5]
    comb = combine_frames(frames, cfg, beacon_id) if len(frames) > 1 else None
    return {
        "alignment": {"shift_ts": _r(start_ts, 3), "latency_s": None, "smoothing_s": None,
                      "r2": None, "note": "uniform content: no alignment possible, normalized only"},
        "fit": {"model": "flat", "residual_pct": _r(float(np.std(g)), 4)},
        "frames": [f.to_dict() for f in frames],
        "combined": comb.to_dict() if comb else None,
        "locks": locks,
    }


def _r(v, nd=4):
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return None
    return round(float(v), nd)


def informed_decode(
    t: np.ndarray,
    x: np.ndarray,
    cfg: BeaconConfig,
    ref: np.ndarray,
    ref_fps: float,
    beacon_id: int | None = None,
    start_ts: float | None = None,
    tiles: np.ndarray | None = None,
    tile_grid: tuple[int, int] | None = None,
    envelope: np.ndarray | None = None,
) -> dict[str, Any]:
    """Full informed decoding of a capture against the original luma trace.

    With ``envelope`` (content-adaptive beacon, beacon/adaptive.py), the
    recovered gain is divided by the per-frame boost the transmitter applied,
    so every symbol is decoded at the nominal amplitude.

    With ``tiles`` (per-frame luma of screen tiles), the sensor footprint is
    learned and used when it explains the capture better than the full-frame
    mean (higher r²).
    """
    t = np.asarray(t, dtype=float)
    x = np.asarray(x, dtype=float)
    ref = np.asarray(ref, dtype=float)
    if ref.size and float(np.std(ref)) <= 1e-3 * max(1e-9, float(np.mean(ref))):
        return _flat_content_decode(t, x, cfg, beacon_id, start_ts)
    al = align(t, x, ref, ref_fps, start_ts)
    if al is None:
        return {"error": "could not align the capture with the reference trace"}
    comp = compensate(t, x, ref, ref_fps, al["shift_ts"], al["smoothing_s"])
    comp["model"] = "full_frame"
    if tiles is not None and len(tiles) and tiles.shape[0] >= ref.size - 2:
        tiles = np.asarray(tiles, dtype=float)
        # the full-frame alignment is biased when the sensor sees a local area:
        # refine shift and smoothing with the tile model itself
        best_t = None
        for w in SMOOTHING_S:
            for sh in np.arange(al["shift_ts"] - 0.3, al["shift_ts"] + 0.3 + 1e-9, 0.02):
                c = compensate_tiles(t, x, tiles, ref_fps, float(sh), w)
                if best_t is None or c["r2"] > best_t["r2"]:
                    best_t = c
                    best_t["_shift"], best_t["_w"] = float(sh), w
        if best_t is not None and best_t["r2"] > comp["r2"]:
            comp = best_t
            comp["model"] = "tiles"
            al["shift_ts"], al["smoothing_s"], al["r2"] = comp["_shift"], comp["_w"], comp["r2"]

    tt, gg = comp["t"], comp["g_pct"]
    if envelope is not None and len(envelope):
        from beacon.adaptive import envelope_at

        gg = gg / envelope_at(envelope, ref_fps, tt - al["shift_ts"])
    # the sensor integration delays the beacon like the content: the effective
    # delay (shift + half the integration window) is the frame start to decode
    al["effective_ts"] = al["shift_ts"] + 0.5 * al["smoothing_s"]
    al["latency_s"] = (al["effective_ts"] - start_ts) if start_ts is not None else None
    frames = []
    for r in range(cfg.repeats):
        fs = al["effective_ts"] + r * cfg.frame_s
        if fs + cfg.data_start + cfg.n_units * cfg.unit_s > (tt.max() if tt.size else 0) + 0.5:
            break
        frames.append(decode_frame(tt, gg, cfg, fs, "informed", beacon_id))
    locks = find_locks(tt, gg, cfg) if cfg.preamble and tt.size else []
    comb = combine_frames(frames, cfg, beacon_id) if len(frames) > 1 else None
    # payload amplitude actually recovered at the true symbols (should be ~ amplitude)
    amp_rec = None
    if frames and beacon_id is not None:
        vals = [u.scores[u.expected] if cfg.scheme == "fsk" else abs(u.scores[0])
                for f in frames for u in f.units if u.expected is not None]
        amp_rec = float(np.mean(vals)) if vals else None
    return {
        "alignment": {
            "shift_ts": _r(al["shift_ts"], 3),
            "effective_ts": _r(al["effective_ts"], 3),
            "latency_s": _r(al["latency_s"], 3),
            "smoothing_s": al["smoothing_s"],
            "r2": _r(al["r2"], 5),
            # frame start found from the video's own luminance (no added signal,
            # unlike the LOCK tone): the sync confidence that replaces the LOCK
            "video_sync": {
                "shift_ts": _r(al["sync"]["shift_ts"], 3),
                "peak": _r(al["sync"]["peak"], 3),
                "margin": _r(al["sync"]["margin"], 2),
            } if al.get("sync") else None,
        },
        "fit": {
            "model": comp["model"],
            "r2": _r(comp["r2"], 5),
            "footprint": [round(v, 4) for v in comp["footprint"]] if comp.get("footprint") else None,
            "tile_grid": list(tile_grid) if tile_grid else None,
            "gain_lux_per_luma": _r(comp["gain_lux_per_luma"], 3),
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
