"""Least-squares estimators working directly on irregular sensor timestamps.

The ALS delivers ~5.6 Hz with jitter, so we never resample: every estimator
fits a model on the raw (t, lux) points. Each model includes an offset and a
linear drift, because the ambient light drifts slowly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass
class ToneFit:
    amplitude: float  # same unit as x (lux)
    phase: float  # radians, x ~ A sin(2 pi f (t - t_ref) + phase)
    sigma: float  # residual standard deviation
    sigma_amp: float  # 1-sigma noise floor of the amplitude estimate
    n: int

    @property
    def snr(self) -> float:
        return self.amplitude / self.sigma_amp if self.sigma_amp > 0 else math.inf


@dataclass
class TemplateFit:
    coef: float  # projection of x on the template (signed)
    sigma_coef: float  # 1-sigma uncertainty of coef
    sigma: float  # residual standard deviation
    n: int

    @property
    def snr(self) -> float:
        return abs(self.coef) / self.sigma_coef if self.sigma_coef > 0 else math.inf


def _drift_columns(t: np.ndarray) -> list[np.ndarray]:
    span = float(t.max() - t.min()) if t.size else 0.0
    centered = (t - t.mean()) / (span if span > 0 else 1.0)
    return [np.ones_like(t), centered]


def fit_tone(t: np.ndarray, x: np.ndarray, freq: float, t_ref: float = 0.0) -> ToneFit:
    """Fit ``a sin + b cos + offset + drift`` at ``freq`` and return the tone."""
    t = np.asarray(t, dtype=float)
    x = np.asarray(x, dtype=float)
    n = t.size
    if n < 5:
        return ToneFit(0.0, 0.0, 0.0, math.inf, n)
    w = 2 * np.pi * freq * (t - t_ref)
    design = np.column_stack([np.sin(w), np.cos(w), *_drift_columns(t)])
    coef, *_ = np.linalg.lstsq(design, x, rcond=None)
    resid = x - design @ coef
    dof = max(1, n - design.shape[1])
    sigma = float(np.sqrt(np.sum(resid**2) / dof))
    amp = float(np.hypot(coef[0], coef[1]))
    phase = float(np.arctan2(coef[1], coef[0]))
    sigma_amp = sigma * math.sqrt(2.0 / n)
    return ToneFit(amp, phase, sigma, sigma_amp, n)


def fit_template(t: np.ndarray, x: np.ndarray, template: np.ndarray) -> TemplateFit:
    """Fit ``c * template + offset + drift`` and return the template coefficient."""
    t = np.asarray(t, dtype=float)
    x = np.asarray(x, dtype=float)
    template = np.asarray(template, dtype=float)
    n = t.size
    if n < 5 or not np.any(template):
        return TemplateFit(0.0, math.inf, 0.0, n)
    design = np.column_stack([template, *_drift_columns(t)])
    coef, *_ = np.linalg.lstsq(design, x, rcond=None)
    resid = x - design @ coef
    dof = max(1, n - design.shape[1])
    sigma = float(np.sqrt(np.sum(resid**2) / dof))
    try:
        cov = np.linalg.inv(design.T @ design)
        sigma_coef = sigma * math.sqrt(max(cov[0, 0], 0.0))
    except np.linalg.LinAlgError:
        sigma_coef = math.inf
    return TemplateFit(float(coef[0]), sigma_coef, sigma, n)


def detrended_std(t: np.ndarray, x: np.ndarray) -> float:
    """Standard deviation after removing offset and linear drift."""
    t = np.asarray(t, dtype=float)
    x = np.asarray(x, dtype=float)
    if t.size < 3:
        return 0.0
    design = np.column_stack(_drift_columns(t))
    coef, *_ = np.linalg.lstsq(design, x, rcond=None)
    resid = x - design @ coef
    return float(np.sqrt(np.sum(resid**2) / max(1, t.size - 2)))


def window(t: np.ndarray, start: float, end: float) -> np.ndarray:
    """Boolean mask of samples with start <= t < end."""
    return (t >= start) & (t < end)
