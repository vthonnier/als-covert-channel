"""Standard Scaler (Z-Score) Preprocessor.

Calculates rolling mean (μ) and standard deviation (σ), and normalizes the signal:
    z = (x - μ) / σ
This centers the ambient baseline around 0 and scales signal variations to unit variance,
which is critical for thresholding and optical covert channel demodulation.
"""

from __future__ import annotations

import collections
import math
from typing import Any

from receivers.base import BasePreprocessor, ProcessedSample, RawSample


class StandardScalerPreprocessor(BasePreprocessor):
    """Z-score normalizer with rolling statistics window."""

    def __init__(self, window_size: int = 50, epsilon: float = 1e-4) -> None:
        self.window_size = window_size
        self.epsilon = epsilon
        self._buffer: collections.deque[float] = collections.deque(maxlen=window_size)
        self._count = 0

    @property
    def id(self) -> str:
        return "standard_scaler"

    @property
    def name(self) -> str:
        return "Standard Scaler (Z-Score: Mean & Std)"

    @property
    def description(self) -> str:
        return (
            "Calculates rolling mean (μ) and sample standard deviation (σ), "
            "normalizing the signal to z = (x - μ) / σ to isolate optical pulses."
        )

    @property
    def parameters_schema(self) -> dict[str, Any]:
        return {
            "window_size": {
                "type": "int",
                "default": 50,
                "min": 5,
                "max": 1000,
                "description": "Number of rolling samples used to calculate mean and std",
            },
            "epsilon": {
                "type": "float",
                "default": 1e-4,
                "description": "Zero-division safety epsilon",
            },
        }

    def reset(self) -> None:
        self._buffer.clear()
        self._count = 0

    def process_sample(self, sample: RawSample) -> ProcessedSample:
        lux = float(sample.lux)
        self._buffer.append(lux)
        self._count += 1

        n = len(self._buffer)
        if n == 0:
            return ProcessedSample(
                ts=sample.ts,
                dev_ts=sample.dev_ts,
                raw_lux=lux,
                value=0.0,
                mean=lux,
                std=0.0,
            )

        mean = sum(self._buffer) / n

        if n > 1:
            variance = sum((x - mean) ** 2 for x in self._buffer) / (n - 1)
            std = math.sqrt(variance)
        else:
            std = 0.0

        # Z-score normalization
        z_score = (lux - mean) / std if std > self.epsilon else 0.0

        return ProcessedSample(
            ts=sample.ts,
            dev_ts=sample.dev_ts,
            raw_lux=lux,
            value=round(z_score, 4),
            mean=round(mean, 2),
            std=round(std, 2),
            metadata={
                "window_size": n,
                "sample_count": self._count,
                "variance": round(variance if n > 1 else 0.0, 4),
            },
        )
