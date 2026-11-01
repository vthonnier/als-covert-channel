"""Optical Covert Channel Receivers & Signal Processing Pipeline.

Provides modular preprocessors and decoders for analyzing incoming
sensor time-series streams.
"""

from receivers.base import (
    BaseDecoder,
    BasePreprocessor,
    DecodingResult,
    ProcessedSample,
    RawSample,
)
from receivers.pipeline import ReceiverPipeline
from receivers.registry import (
    DecoderRegistry,
    PreprocessorRegistry,
    get_decoder_registry,
    get_preprocessor_registry,
)

__all__ = [
    "BaseDecoder",
    "BasePreprocessor",
    "DecoderRegistry",
    "DecodingResult",
    "PreprocessorRegistry",
    "ProcessedSample",
    "RawSample",
    "ReceiverPipeline",
    "get_decoder_registry",
    "get_preprocessor_registry",
]

