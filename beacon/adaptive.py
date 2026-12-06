"""Content-adaptive beacon (lever L6 in docs/BITRATE_LEVERS.md).

The beacon is a gain on the picture, so the light swing it produces at the
sensor is ``amplitude × content luminance``. On dark content (mean linear luma
≈ 0.1, 15–30 lux at the sensor) a 3 % gain is 0.3–0.5 lux, under the 1 lux step
of the Android ALS: the 2026-12-06 batch decoded nothing on the three darker
films. The transmitter knows the video, so it can fix that two ways:

- **boost**: raise the gain where the content is dark so that the *absolute*
  swing stays near ``amplitude × target_luma``: ``g(t) = b(t)·s(t)`` with
  ``b(t) = clip(target / L̄(t), 1, max_amplitude / amplitude)``, ``L̄`` the
  content luma smoothed over ``window_s`` (centred: the future is known).
  ``b`` is smoothed again so it changes far slower than the beacon tones.
  Perceptually, contrast sensitivity drops at low luminance (DeVries–Rose
  regime), so a larger relative gain on a dark scene is less visible than the
  same gain on a bright one; to confirm with the perception test (B5).
- **brightest start**: choose where in the clip the frame is sent (the
  ``source_start_s`` offset) so it covers the brightest stretch.

The receiver knows the content and the rule, so it recomputes ``b(t)`` (also
stored in the video sidecar) and divides the recovered gain by it before
decoding: the symbols see a constant amplitude again.
"""

from __future__ import annotations

from typing import Any

import numpy as np

ADAPTIVE_MODES = ("off", "boost")
START_MODES = ("fixed", "brightest")


def _box(x: np.ndarray, k: int) -> np.ndarray:
    """Centred moving average with edge padding."""
    if k <= 1:
        return x.astype(float)
    pad = k // 2
    xp = np.pad(x.astype(float), (pad, k - 1 - pad), mode="edge")
    return np.convolve(xp, np.ones(k) / k, mode="valid")


def boost_envelope(
    luma: np.ndarray,
    fps: float,
    amplitude: float,
    target_luma: float = 0.3,
    max_amplitude: float = 0.12,
    window_s: float = 2.0,
) -> np.ndarray:
    """Per-frame gain multiplier ``b(t) ≥ 1`` (see module docstring)."""
    luma = np.asarray(luma, dtype=float)
    if luma.size == 0 or amplitude <= 0:
        return np.ones(luma.size)
    k = max(1, int(round(window_s * fps)))
    smooth = _box(luma, k)
    b_max = max(1.0, max_amplitude / amplitude)
    b = np.clip(target_luma / np.maximum(smooth, 1e-4), 1.0, b_max)
    return np.clip(_box(b, k), 1.0, b_max)


def brightest_start(luma: np.ndarray, fps: float, duration_s: float,
                    target_luma: float = 0.3, step_s: float = 1.0) -> float:
    """Offset (s) of the ``duration_s`` window whose content sends the most
    usable light: mean of ``min(L, target)`` (very bright frames do not make up
    for black ones)."""
    luma = np.asarray(luma, dtype=float)
    n = int(round(duration_s * fps))
    if luma.size <= n:
        return 0.0
    useful = np.minimum(luma, target_luma)
    csum = np.concatenate([[0.0], np.cumsum(useful)])
    step = max(1, int(round(step_s * fps)))
    starts = np.arange(0, luma.size - n + 1, step)
    means = (csum[starts + n] - csum[starts]) / n
    return float(starts[int(np.argmax(means))] / fps)


def envelope_at(envelope: np.ndarray | None, fps: float, tau: np.ndarray) -> np.ndarray:
    """Envelope at video times ``tau`` (1 outside the video or without envelope)."""
    out = np.ones(np.shape(tau))
    if envelope is None or len(envelope) == 0:
        return out
    env = np.asarray(envelope, dtype=float)
    idx = np.floor(np.asarray(tau) * fps).astype(int)
    ok = (idx >= 0) & (idx < env.size)
    out[ok] = env[idx[ok]]
    return out


def summary(envelope: np.ndarray, amplitude: float) -> dict[str, Any]:
    env = np.asarray(envelope, dtype=float)
    return {
        "boost_mean": round(float(env.mean()), 3),
        "boost_max": round(float(env.max()), 3),
        "amplitude_mean_pct": round(100 * amplitude * float(env.mean()), 3),
        "amplitude_max_pct": round(100 * amplitude * float(env.max()), 3),
        "boosted_fraction": round(float(np.mean(env > 1.05)), 3),
    }
