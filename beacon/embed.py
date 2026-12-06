"""Render beacon videos: linear-light gain modulation with dithering.

Unlike the first experiments (ffmpeg ``eq brightness``, additive in the gamma
domain), every pixel of linear luminance L is rendered as ``L * (1 + g(t))``:

* the modulation is proportional to the brightness of each pixel, so it is
  masked where the image is bright and vanishes in black areas;
* fractional code values are rendered with random dithering, so an
  amplitude of 0.5 % is not crushed by 8-bit rounding.

Processing happens on the Y plane of a yuv444p stream (chroma untouched):
``v = (Y - 16) / 219``, ``L = v ** 2.2``. The encoded result is decoded back to
measure the amplitude that really survives x264 ("realized amplitude"), and
the luminance traces are saved in a JSON sidecar (used for analysis, scene
statistics and the mock screen simulator of the web app).
"""

from __future__ import annotations

import json
import logging
import math
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from beacon.dsp import fit_template, fit_tone
from beacon.protocol import BeaconConfig

GAMMA = 2.2
TILE_GRID = (5, 8)  # rows x cols of the per-frame luma fingerprint (informed decoding)
Y_BLACK, Y_WHITE = 16.0, 235.0
GRAY_SOURCE = "__gray__"
# Keep tiny residuals: no dead zones, no decimation of near-empty blocks.
DEFAULT_X264_PARAMS = "deadzone-inter=0:deadzone-intra=0:no-dct-decimate=1"

ProgressFn = Callable[[float, str], None]
CancelFn = Callable[[], bool]


class EmbedCancelled(RuntimeError):
    """Raised when a render is cancelled through the cancel callback."""


logging.getLogger("imageio_ffmpeg").setLevel(logging.ERROR)


def ffmpeg_exe() -> str:
    """Path to an ffmpeg binary (bundled by imageio-ffmpeg, or on PATH)."""
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover - environment dependent
        import shutil

        exe = shutil.which("ffmpeg")
        if exe:
            return exe
        raise RuntimeError(
            "ffmpeg not found: install the 'imageio-ffmpeg' package"
        ) from exc


def probe_video(path: str | Path) -> dict[str, Any]:
    """Return size, fps and duration of a video file."""
    import imageio_ffmpeg

    gen = imageio_ffmpeg.read_frames(str(path))
    try:
        meta = next(gen)
    finally:
        gen.close()
    w, h = meta.get("size", (0, 0))
    return {
        "width": int(w),
        "height": int(h),
        "fps": float(meta.get("fps") or 0.0),
        "duration": float(meta.get("duration") or 0.0),
        "codec": meta.get("codec"),
    }


def _y_to_linear_lut() -> np.ndarray:
    y = np.arange(256, dtype=np.float64)
    v = np.clip((y - Y_BLACK) / (Y_WHITE - Y_BLACK), 0.0, 1.0)
    return v**GAMMA


_LIN = _y_to_linear_lut()
_ACTIVE = (np.arange(256) >= Y_BLACK) & (np.arange(256) <= Y_WHITE)


def gain_lut(gain: float) -> np.ndarray:
    """Float LUT Y -> modulated Y (in code values) for a relative linear gain."""
    out = np.arange(256, dtype=np.float64)
    if gain == 0.0:
        return out.astype(np.float32)
    lin = np.clip(_LIN * (1.0 + gain), 0.0, 1.0)
    mod = Y_BLACK + (Y_WHITE - Y_BLACK) * lin ** (1.0 / GAMMA)
    out[_ACTIVE] = mod[_ACTIVE]
    # keep floor(out + U[0,1)) inside the legal range
    out = np.minimum(out, np.where(_ACTIVE, Y_WHITE + 0.999, 255.0))
    return out.astype(np.float32)


def _frame_source(
    source: str | Path | None,
    width: int,
    height: int,
    fps: float,
    duration: float,
    start_s: float,
    gray_level: int,
):
    """Yield yuv444p frames as (Y, rest_bytes) tuples."""
    n_frames = round(duration * fps)
    plane = width * height
    if source in (None, "", GRAY_SOURCE):
        y_val = round(Y_BLACK + (Y_WHITE - Y_BLACK) * gray_level / 255.0)
        y = np.full((height, width), y_val, dtype=np.uint8)
        uv = bytes([128]) * (2 * plane)
        for _ in range(n_frames):
            yield y, uv
        return

    import imageio_ffmpeg

    info = probe_video(source)
    loop = info["duration"] > 0 and start_s + duration > info["duration"] - 0.05
    input_params = (["-stream_loop", "-1"] if loop else []) + (
        ["-ss", f"{start_s:.3f}"] if start_s > 0 else []
    )
    gen = imageio_ffmpeg.read_frames(
        str(source),
        pix_fmt="yuv444p",
        bits_per_pixel=24,
        input_params=input_params,
        output_params=[
            "-vf", f"fps={fps},scale={width}:{height}:flags=bicubic",
            "-frames:v", str(n_frames),
        ],
    )
    try:
        next(gen)  # metadata
        count = 0
        for raw in gen:
            if len(raw) < 3 * plane:
                break
            y = np.frombuffer(raw, dtype=np.uint8, count=plane).reshape(height, width)
            yield y, raw[plane : 3 * plane]
            count += 1
            if count >= n_frames:
                break
    finally:
        gen.close()


DITHER_MODES = ("block", "static", "random", "none")


def _threshold_map(
    mode: str, block: int, width: int, height: int, rng: np.random.Generator
) -> np.ndarray | None:
    """Static dither threshold map in [0, 1).

    * ``static`` -- one random threshold per pixel, fixed over time;
    * ``block``  -- one random threshold per ``block`` x ``block`` tile, so each
      tile is uniformly n or n+1: x264 keeps such DC steps much better than
      per-pixel noise, which it smooths away on flat content.
    """
    if mode not in DITHER_MODES:
        raise ValueError(f"dither must be one of {DITHER_MODES}")
    if mode == "static":
        return rng.random((height, width), dtype=np.float32)
    if mode == "block":
        b = max(1, int(block))
        by, bx = -(-height // b), -(-width // b)
        # stratified thresholds: every level of the fraction is equally represented
        levels = (rng.permutation(by * bx) + 0.5) / (by * bx)
        tiles = levels.reshape(by, bx).astype(np.float32)
        return np.kron(tiles, np.ones((b, b), dtype=np.float32))[:height, :width]
    return None


def _render(
    out_path: Path,
    gains: np.ndarray,
    source,
    width: int,
    height: int,
    fps: float,
    start_s: float,
    gray_level: int,
    crf: int,
    preset: str,
    tune: str | None,
    dither: str,
    dither_block: int,
    x264_params: str | None,
    seed: int,
    progress: Callable[[float], None] | None,
    cancel: CancelFn | None,
) -> dict[str, np.ndarray]:
    import imageio_ffmpeg

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_name(out_path.stem + ".part" + out_path.suffix)
    duration = gains.size / fps
    output_params = ["-crf", str(crf), "-preset", preset, "-movflags", "+faststart"]
    if tune:
        output_params += ["-tune", tune]
    if x264_params:
        output_params += ["-x264-params", x264_params]
    writer = imageio_ffmpeg.write_frames(
        str(tmp_path),
        (width, height),
        pix_fmt_in="yuv444p",
        pix_fmt_out="yuv420p",
        fps=fps,
        quality=None,
        codec="libx264",
        macro_block_size=2,
        output_params=output_params,
    )
    writer.send(None)
    rng = np.random.default_rng(seed)
    noise = np.empty((height, width), dtype=np.float32)
    threshold = _threshold_map(dither, dither_block, width, height, rng)
    orig_luma = np.zeros(gains.size)
    gy, gx = TILE_GRID
    orig_tiles = np.zeros((gains.size, gy * gx), dtype=np.float32)
    pre_luma = np.zeros(gains.size)
    n_done = 0
    try:
        for k, (y, uv) in enumerate(
            _frame_source(source, width, height, fps, duration, start_s, gray_level)
        ):
            if k >= gains.size:
                break
            if cancel and k % 15 == 0 and cancel():
                raise EmbedCancelled("Render cancelled")
            lut = gain_lut(float(gains[k]))
            if dither == "random":
                rng.random(dtype=np.float32, out=noise)
                y_out = (lut[y] + noise).astype(np.uint8)
            elif threshold is not None:
                y_out = (lut[y] + threshold).astype(np.uint8)
            else:
                y_out = np.rint(lut[y]).astype(np.uint8)
            sub_in, sub_out = y[::4, ::4], y_out[::4, ::4]
            lin_in = _LIN[sub_in]
            orig_luma[k] = lin_in.mean()
            bh, bw = lin_in.shape[0] // gy, lin_in.shape[1] // gx
            orig_tiles[k] = lin_in[: bh * gy, : bw * gx].reshape(gy, bh, gx, bw).mean(axis=(1, 3)).ravel()
            pre_luma[k] = _LIN[sub_out].mean()
            writer.send(y_out.tobytes() + uv)
            n_done = k + 1
            if progress and k % 30 == 0:
                progress(k / gains.size)
    finally:
        writer.close()
    if n_done == 0:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError("No frame could be read from the source video")
    tmp_path.replace(out_path)
    return {"orig_luma": orig_luma[:n_done], "pre_luma": pre_luma[:n_done],
            "orig_tiles": orig_tiles[:n_done]}


def measure_luma(path: str | Path, fps: float, w: int = 160) -> np.ndarray:
    """Decode a video at low resolution and return the mean linear luminance per frame."""
    import imageio_ffmpeg

    info = probe_video(path)
    h = max(2, round(w * info["height"] / max(1, info["width"]) / 2) * 2)
    plane = w * h
    gen = imageio_ffmpeg.read_frames(
        str(path),
        pix_fmt="yuv444p",
        bits_per_pixel=24,
        output_params=["-vf", f"fps={fps},scale={w}:{h}:flags=area"],
    )
    values = []
    try:
        next(gen)
        for raw in gen:
            y = np.frombuffer(raw, dtype=np.uint8, count=plane)
            values.append(_LIN[y].mean())
    finally:
        gen.close()
    return np.asarray(values)


def measure_tiles(path: str | Path, fps: float, grid: tuple[int, int] = TILE_GRID,
                  w: int = 160) -> np.ndarray:
    """Per-frame mean linear luma of each screen tile of a video (decoded at low res).

    Used to backfill the luma fingerprint of videos rendered before tiles were
    stored: decode the *reference* video (same content, no beacon).
    """
    import imageio_ffmpeg

    info = probe_video(path)
    gy, gx = grid
    h = max(gy, int(round(w * info["height"] / max(1, info["width"]) / gy)) * gy)
    w = (w // gx) * gx
    plane = w * h
    gen = imageio_ffmpeg.read_frames(
        str(path), pix_fmt="yuv444p", bits_per_pixel=24,
        output_params=["-vf", f"fps={fps},scale={w}:{h}:flags=area"],
    )
    rows = []
    try:
        next(gen)
        for raw in gen:
            y = np.frombuffer(raw, dtype=np.uint8, count=plane).reshape(h, w)
            lin = _LIN[y]
            rows.append(lin.reshape(gy, h // gy, gx, w // gx).mean(axis=(1, 3)).ravel())
    finally:
        gen.close()
    return np.asarray(rows, dtype=np.float32)


def _unit_fit(
    cfg: BeaconConfig, trace: np.ndarray, t: np.ndarray, frame_start: float, k: int,
    value: int | None = None,
) -> dict[str, float]:
    """Fit the beacon unit templates on a relative trace (regular frame times)."""
    r0, r1 = cfg.unit_window(k)
    u0 = frame_start + cfg.data_start + k * cfg.unit_s
    m = (t >= frame_start + r0) & (t < frame_start + r1)
    if m.sum() < 10:
        return {}
    if cfg.scheme == "fsk":
        amps = [fit_tone(t[m], trace[m], f, t_ref=u0).amplitude for f in cfg.freqs]
        return {"per_freq": amps, "true": amps[value] if value is not None else None}
    coef = fit_template(t[m], trace[m], cfg.pn_template(t[m] - u0)).coef
    return {"per_freq": [abs(coef)], "true": abs(coef), "coef": coef}


def lock_detectability(
    cfg: BeaconConfig, fps: float, out_luma: np.ndarray, sensor_hz: float = 5.6
) -> dict[str, Any]:
    """Predicted LOCK detector values for an ideal, noise-free sensor.

    The relative luminance of the rendered video is fitted at ``lock_freq`` on
    each LOCK window, like the receiver does. Scene fluctuations then act as
    the noise floor: ``snr = amp / (sigma_residual * sqrt(2 / N))`` with N the
    number of sensor samples in the window. Real sensor noise only lowers it,
    so this is an upper bound (the live detector needs SNR >= 8, ratio >= 2).
    """
    from beacon.demod import LOCK_MIN_RATIO, LOCK_MIN_SNR, lock_neighbors

    if not cfg.preamble or out_luma.size == 0:
        return {}
    t = np.arange(out_luma.size) / fps
    n_sensor = max(5, int(cfg.lock_s * sensor_hz))
    rows = []
    for r in range(cfg.repeats):
        w0 = r * cfg.frame_s + cfg.lock_start
        m = (t >= w0) & (t < w0 + cfg.lock_s)
        if m.sum() < 10:
            continue
        rel = out_luma[m] / out_luma[m].mean() * 100.0  # % of the local mean
        fit = fit_tone(t[m], rel, cfg.lock_freq, t_ref=w0)
        neigh = max(fit_tone(t[m], rel, f, t_ref=w0).amplitude for f in lock_neighbors(cfg))
        snr = fit.amplitude / (fit.sigma * math.sqrt(2.0 / n_sensor)) if fit.sigma > 0 else math.inf
        rows.append({"amp_pct": fit.amplitude, "scene_std_pct": fit.sigma,
                     "snr": snr, "ratio": fit.amplitude / neigh if neigh > 0 else math.inf})
    if not rows:
        return {}
    worst = min(rows, key=lambda r: r["snr"])

    def fin(v, nd):
        return round(float(v), nd) if math.isfinite(v) else None

    return {
        "lock_pred_amp_pct": fin(worst["amp_pct"], 3),
        "lock_pred_scene_std_pct": fin(worst["scene_std_pct"], 3),
        "lock_pred_snr": fin(worst["snr"], 2),
        "lock_pred_ratio": fin(worst["ratio"], 2),
        "lock_pred_ok": bool(worst["snr"] >= LOCK_MIN_SNR and worst["ratio"] >= LOCK_MIN_RATIO),
    }


def scene_analysis(
    cfg: BeaconConfig,
    beacon_id: int,
    fps: float,
    orig_luma: np.ndarray,
    realized_gain: np.ndarray | None,
) -> dict[str, Any]:
    """Scene statistics: luminance, content interference and realized amplitude."""
    t = np.arange(orig_luma.size) / fps
    units = cfg.encode(beacon_id)
    payload_mask = np.zeros(t.size, dtype=bool)
    interference, realized, unit_rows = [], [], []
    for r in range(cfg.repeats):
        fs = r * cfg.frame_s
        payload_mask |= (t >= fs + cfg.data_start) & (
            t < fs + cfg.data_start + cfg.n_units * cfg.unit_s
        )
        for k, value in enumerate(units):
            r0, r1 = cfg.unit_window(k)
            m = (t >= fs + r0) & (t < fs + r1)
            if m.sum() < 10:
                continue
            base = orig_luma[m].mean()
            rel = orig_luma / base - 1.0 if base > 0 else np.zeros_like(orig_luma)
            content = _unit_fit(cfg, rel, t, fs, k, value)
            row = {
                "frame": r,
                "unit": k,
                "value": value,
                "mean_luma": round(float(base), 5),
                "content_max": round(float(max(content.get("per_freq") or [0.0])), 6),
            }
            if cfg.amplitude > 0:
                ci = row["content_max"] / cfg.amplitude
                row["content_interference"] = round(ci, 4)
                interference.append(ci)
            if realized_gain is not None and realized_gain.size == orig_luma.size:
                fit = _unit_fit(cfg, realized_gain, t, fs, k, value)
                if fit.get("true") is not None:
                    row["realized_amplitude"] = round(float(fit["true"]), 6)
                    realized.append(float(fit["true"]))
            unit_rows.append(row)
    luma_payload = orig_luma[payload_mask] if payload_mask.any() else orig_luma
    return {
        "mean_luma": round(float(luma_payload.mean()), 5) if luma_payload.size else None,
        "min_luma": round(float(luma_payload.min()), 5) if luma_payload.size else None,
        "content_interference": round(float(np.mean(interference)), 4)
        if interference
        else None,
        "content_interference_max": round(float(np.max(interference)), 4)
        if interference
        else None,
        "realized_amplitude": round(float(np.mean(realized)), 6) if realized else None,
        "realized_ratio": round(float(np.mean(realized)) / cfg.amplitude, 4)
        if realized and cfg.amplitude > 0
        else None,
        "units": unit_rows,
    }


def _content_luma(source: str | Path, fps: float, duration: float, start_s: float) -> np.ndarray:
    """Mean linear luma per output frame of a source segment (low resolution)."""
    vals = [float(_LIN[y[::2, ::2]].mean())
            for y, _ in _frame_source(source, 160, 90, fps, duration, start_s, 0)]
    return np.asarray(vals)


def embed_beacon_video(
    out_path: str | Path,
    cfg: BeaconConfig,
    beacon_id: int,
    source: str | Path | None = None,
    *,
    width: int = 1280,
    height: int | None = None,
    fps: float = 30.0,
    source_start_s: float = 0.0,
    gray_level: int = 160,
    crf: int = 12,
    preset: str = "fast",
    tune: str | None = None,
    dither: str = "block",
    dither_block: int = 16,
    x264_params: str | None = DEFAULT_X264_PARAMS,
    seed: int = 0,
    build_reference: bool = True,
    verify: bool = True,
    adaptive: str = "off",
    adaptive_target_luma: float = 0.3,
    adaptive_max_pct: float = 12.0,
    adaptive_window_s: float = 2.0,
    start_mode: str = "fixed",
    progress: ProgressFn | None = None,
    cancel: CancelFn | None = None,
) -> dict[str, Any]:
    """Render a beacon video (and its unmodulated reference) and a JSON sidecar.

    Returns the sidecar dict, also written next to the video as ``<stem>.json``.
    The reference video ``<stem>_ref.mp4`` goes through exactly the same
    pipeline with a zero gain, for fair A/B comparisons.
    """
    cfg.validate()
    beacon_id = cfg.check_id(beacon_id)
    out_path = Path(out_path)
    t_begin = time.time()

    def report(frac: float, msg: str) -> None:
        if progress:
            progress(max(0.0, min(1.0, frac)), msg)

    is_gray = source in (None, "", GRAY_SOURCE)
    src_info = None if is_gray else probe_video(source)
    width = int(width)
    if height is None:
        if is_gray:
            height = round(width * 9 / 16 / 2) * 2
        else:
            ratio = src_info["height"] / max(1, src_info["width"])
            height = round(width * ratio / 2) * 2
    height = int(height)
    width -= width % 2

    n_frames = round(cfg.total_s * fps)
    t = np.arange(n_frames) / fps
    gains = cfg.waveform(t, beacon_id)

    # content-adaptive beacon (beacon/adaptive.py): place the frame on the
    # brightest stretch of the clip and/or boost the gain on dark content
    adaptive_info: dict[str, Any] = {"mode": adaptive, "start_mode": start_mode}
    envelope = None
    if not is_gray and (start_mode == "brightest" or adaptive == "boost"):
        from beacon.adaptive import boost_envelope, brightest_start, summary

        if start_mode == "brightest":
            report(0.0, "Finding the brightest stretch of the clip")
            whole = _content_luma(source, fps, float(src_info["duration"]), 0.0)
            source_start_s = brightest_start(whole, fps, cfg.total_s, adaptive_target_luma)
            adaptive_info["chosen_start_s"] = source_start_s
        if adaptive == "boost":
            report(0.0, "Measuring the content for the adaptive gain")
            content = _content_luma(source, fps, cfg.total_s, source_start_s)
            content = np.pad(content, (0, max(0, n_frames - content.size)), mode="edge")[:n_frames]
            envelope = boost_envelope(content, fps, cfg.amplitude, adaptive_target_luma,
                                      adaptive_max_pct / 100.0, adaptive_window_s)
            # the cap holds for the whole waveform (the LOCK preamble is 3x the data)
            cap = max(adaptive_max_pct / 100.0, cfg.amplitude)
            gains = np.clip(gains * envelope, -cap, cap)
            adaptive_info.update(target_luma=adaptive_target_luma, max_pct=adaptive_max_pct,
                                 window_s=adaptive_window_s, **summary(envelope, cfg.amplitude))

    phases = 1 + (1 if build_reference else 0) + (1 if verify else 0)
    span = 1.0 / phases
    render_kw = dict(
        source=None if is_gray else str(source), width=width, height=height, fps=fps,
        start_s=source_start_s, gray_level=gray_level, crf=crf, preset=preset,
        tune=tune, dither=dither, dither_block=dither_block, x264_params=x264_params,
        seed=seed, cancel=cancel,
    )

    report(0.0, "Rendering beacon video")
    traces = _render(out_path, gains, progress=lambda f: report(f * span, "Rendering beacon video"),
                     **render_kw)
    n_done = traces["orig_luma"].size

    ref_path = None
    phase = 1
    if build_reference:
        ref_path = out_path.with_name(out_path.stem + "_ref" + out_path.suffix)
        report(phase * span, "Rendering reference (no beacon)")
        _render(ref_path, np.zeros(n_frames),
                progress=lambda f, p=phase: report((p + f) * span, "Rendering reference (no beacon)"),
                **render_kw)
        phase += 1

    realized_gain = None
    out_luma = None
    if verify:
        report(phase * span, "Measuring realized modulation")
        out_luma = measure_luma(out_path, fps)[:n_done]
        if ref_path is not None:
            ref_luma = measure_luma(ref_path, fps)[:n_done]
        else:
            ref_luma = traces["orig_luma"]
        k = min(out_luma.size, ref_luma.size)
        with np.errstate(divide="ignore", invalid="ignore"):
            realized_gain = np.where(ref_luma[:k] > 1e-6, out_luma[:k] / ref_luma[:k] - 1.0, 0.0)
        if k < n_done:
            realized_gain = np.pad(realized_gain, (0, n_done - k))
            out_luma = np.pad(out_luma, (0, n_done - out_luma.size), mode="edge")

    analysis = scene_analysis(cfg, beacon_id, fps, traces["orig_luma"], realized_gain)
    if out_luma is None:
        out_luma = traces["orig_luma"] * (1.0 + gains[:n_done])
    analysis.update(lock_detectability(cfg, fps, out_luma))

    sidecar = {
        "version": 1,
        "beacon_id": beacon_id,
        "config": cfg.to_dict(),
        "summary": cfg.summary(),
        "units": cfg.encode(beacon_id),
        "segments": [s.to_dict() for s in cfg.segments(beacon_id)],
        "video": {
            "file": out_path.name,
            "reference_file": ref_path.name if ref_path else None,
            "width": width,
            "height": height,
            "fps": fps,
            "frames": int(n_done),
            "duration_s": round(n_done / fps, 3),
        },
        "source": {
            "kind": "gray" if is_gray else "file",
            "path": None if is_gray else str(source),
            "name": "Uniform gray" if is_gray else Path(source).name,
            "gray_level": gray_level if is_gray else None,
            "start_s": source_start_s,
            "info": src_info,
        },
        "encoding": {
            "codec": "libx264", "crf": crf, "preset": preset, "tune": tune,
            "dither": dither, "dither_block": dither_block, "x264_params": x264_params,
            "gamma": GAMMA, "modulation": "linear_gain",
        },
        "analysis": analysis,
        "adaptive": adaptive_info,
        "traces": {
            "fps": fps,
            "envelope": np.round(envelope[:n_done], 4).tolist() if envelope is not None else None,
            "gain": np.round(gains[:n_done], 6).tolist(),
            "orig_luma": np.round(traces["orig_luma"], 6).tolist(),
            "out_luma": np.round(out_luma, 6).tolist(),
            "realized_gain": np.round(realized_gain, 6).tolist()
            if realized_gain is not None
            else None,
        },
        "render_time_s": round(time.time() - t_begin, 2),
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    # Luma fingerprint of the ORIGINAL content per screen tile (no beacon):
    # what an informed receiver would know about the video being played.
    tiles_path = out_path.with_name(out_path.stem + "_tiles.npz")
    np.savez_compressed(tiles_path, orig_tiles=traces["orig_tiles"], fps=fps,
                        grid=np.array(TILE_GRID))
    sidecar["tiles_file"] = tiles_path.name
    meta_path = out_path.with_suffix(".json")
    meta_path.write_text(json.dumps(sidecar, allow_nan=False, default=_json_default))
    report(1.0, "Done")
    return sidecar


def _json_default(obj):
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    raise TypeError(f"Not JSON serializable: {type(obj)}")
