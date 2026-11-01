"""Receiver Pipeline coordinating Preprocessing and Decoding stages."""

from __future__ import annotations

from typing import Any

from receivers.base import BaseDecoder, BasePreprocessor, ProcessedSample, RawSample
from receivers.decoders.null_decoder import NullDecoder
from receivers.preprocessors.standard_scaler import StandardScalerPreprocessor
from receivers.registry import get_decoder_registry, get_preprocessor_registry


class ReceiverPipeline:
    """Real-time signal processing pipeline for sensor receivers.

    Connects:
        Raw Sensor Acquisition -> Preprocessing (Filtering/Normalization) -> Decoding (Symbol Recovery)
    """

    def __init__(
        self,
        preprocessor: BasePreprocessor | None = None,
        decoder: BaseDecoder | None = None,
    ) -> None:
        self.preprocessor: BasePreprocessor = (
            preprocessor or StandardScalerPreprocessor()
        )
        self.decoder: BaseDecoder = decoder or NullDecoder()

    def set_preprocessor(
        self, preprocessor: BasePreprocessor | str, **params: Any
    ) -> BasePreprocessor:
        """Switch active preprocessor by instance or registered ID."""
        if isinstance(preprocessor, str):
            registry = get_preprocessor_registry()
            cls = registry.get_class(preprocessor)
            if not cls:
                raise ValueError(f"Unknown preprocessor ID: '{preprocessor}'")
            self.preprocessor = cls(**params)
        elif isinstance(preprocessor, BasePreprocessor):
            self.preprocessor = preprocessor
        else:
            raise TypeError(f"Invalid preprocessor: {type(preprocessor)}")

        self.preprocessor.reset()
        return self.preprocessor

    def set_decoder(self, decoder: BaseDecoder | str, **params: Any) -> BaseDecoder:
        """Switch active decoder by instance or registered ID."""
        if isinstance(decoder, str):
            registry = get_decoder_registry()
            cls = registry.get_class(decoder)
            if not cls:
                raise ValueError(f"Unknown decoder ID: '{decoder}'")
            self.decoder = cls(**params)
        elif isinstance(decoder, BaseDecoder):
            self.decoder = decoder
        else:
            raise TypeError(f"Invalid decoder: {type(decoder)}")

        self.decoder.reset()
        return self.decoder

    def reset(self) -> None:
        """Reset internal buffers of both preprocessor and decoder."""
        self.preprocessor.reset()
        self.decoder.reset()

    def process(
        self, host_ts: float, lux: float, dev_ts: int | None = None
    ) -> ProcessedSample:
        """Process a newly arrived raw sample through the pipeline stages."""
        device_timestamp = dev_ts if dev_ts is not None else int(host_ts * 1000)
        raw = RawSample(ts=host_ts, lux=lux, dev_ts=device_timestamp)

        # 1. Preprocessing stage (mean/std, normalization, filtering)
        processed = self.preprocessor.process_sample(raw)

        # 2. Decoding stage (symbol recovery, preamble detection)
        decoding_result = self.decoder.process_sample(processed)
        if decoding_result is not None:
            processed.decoded = decoding_result

        return processed

    def get_status(self) -> dict[str, Any]:
        """Return diagnostic status of active pipeline stages."""
        return {
            "preprocessor": self.preprocessor.get_info(),
            "decoder": self.decoder.get_info(),
        }
