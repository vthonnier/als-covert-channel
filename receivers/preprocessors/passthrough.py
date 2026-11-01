"""Passthrough Preprocessor.

Leaves raw lux measurements unaltered, but still computes online rolling statistics
(mean and standard deviation) for monitoring.
"""

from __future__ import annotations

import collections
import math
from typing import Any

from receivers.base import BasePreprocessor, ProcessedSample, RawSample


class PassthroughPreprocessor(BasePreprocessor):
    """Raw sensor stream passthrough with statistical monitoring."""

    def __init__(self, window_size: int = 50) -> None:
        self.window_size = window_size
        self._buffer: collections.deque[float] = collections.deque(maxlen=window_size)

    @property
    def id(self) -> str:
        return "passthrough"

    @property
    def name(self) -> str:
        return "Passthrough (Raw Lux)"

    @property
    def description(self) -> str:
        return "Preserves raw sensor measurements without scaling or normalization."

    @property
    def parameters_schema(self) -> dict[str, Any]:
        return {
            "window_size": {
                "type": "int",
                "default": 50,
                "description": "Rolling sample window for mean/std monitoring",
            },
        }

    def reset(self) -> None:
        self._buffer.clear()

    def process_sample(self, sample: RawSample) -> ProcessedSample:
        lux = float(sample.lux)
        self._buffer.append(lux)

        n = len(self._buffer)
        mean = sum(self._buffer) / n
        std = (
            math.sqrt(sum((x - mean) ** 2 for x in self._buffer) / (n - 1))
            if n > 1
            else 0.0
        )

        return ProcessedSample(
            ts=sample.ts,
            dev_ts=sample.dev_ts,
            raw_lux=lux,
            value=round(lux, 2),
            mean=round(mean, 2),
            std=round(std, 2),
            metadata={"mode": "unmodified"},
        )

