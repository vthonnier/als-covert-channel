"""Null / Passthrough Decoder.

Placeholder decoder that performs no symbol decoding, allowing raw
preprocessed time-series signals to stream directly to monitoring tools.
"""

from __future__ import annotations

from typing import Any

from receivers.base import BaseDecoder, DecodingResult, ProcessedSample


class NullDecoder(BaseDecoder):
    """Placeholder decoder that outputs no decoded symbols."""

    @property
    def id(self) -> str:
        return "none"

    @property
    def name(self) -> str:
        return "None (Monitoring Only)"

    @property
    def description(self) -> str:
        return "Disables symbol decoding; passes preprocessed signal directly."

    def reset(self) -> None:
        pass

    def process_sample(self, sample: ProcessedSample) -> DecodingResult | None:
        # No decoding performed at this stage
        return None

    def get_state(self) -> dict[str, Any]:
        return {"active": False}

