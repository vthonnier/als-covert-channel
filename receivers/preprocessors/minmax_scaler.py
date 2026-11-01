"""Min-Max Scaler Preprocessor.

Normalizes light sensor samples into a bounded range [0.0, 1.0]:
    norm = (x - min) / (max - min)
Useful for level-based thresholding and multi-level PAM symbol slicing.
"""

from __future__ import annotations

import collections
import math
from typing import Any

from receivers.base import BasePreprocessor, ProcessedSample, RawSample


class MinMaxPreprocessor(BasePreprocessor):
    """Normalizes rolling signal into bounded range [0.0, 1.0]."""

    def __init__(self, window_size: int = 50, epsilon: float = 1e-4) -> None:
        self.window_size = window_size
        self.epsilon = epsilon
        self._buffer: collections.deque[float] = collections.deque(maxlen=window_size)
        self._count = 0

    @property
    def id(self) -> str:
        return "minmax_scaler"

    @property
    def name(self) -> str:
        return "Min-Max Scaler (0.0 to 1.0)"

    @property
    def description(self) -> str:
        return (
            "Scales time-series values into the range [0.0, 1.0] using rolling extrema, "
            "making amplitude thresholds independent of absolute lux scale."
        )

    @property
    def parameters_schema(self) -> dict[str, Any]:
        return {
            "window_size": {
                "type": "int",
                "default": 50,
                "description": "Rolling sample window to determine min and max",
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
        min_val = min(self._buffer)
        max_val = max(self._buffer)
        span = max_val - min_val

        mean = sum(self._buffer) / n
        std = (
            math.sqrt(sum((x - mean) ** 2 for x in self._buffer) / (n - 1))
            if n > 1
            else 0.0
        )

        norm_val = (lux - min_val) / span if span > self.epsilon else 0.5

        return ProcessedSample(
            ts=sample.ts,
            dev_ts=sample.dev_ts,
            raw_lux=lux,
            value=round(norm_val, 4),
            mean=round(mean, 2),
            std=round(std, 2),
            metadata={
                "min": round(min_val, 2),
                "max": round(max_val, 2),
                "span": round(span, 2),
            },
        )
