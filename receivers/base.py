"""Base abstract classes and data models for signal preprocessing and decoding."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any, ClassVar


@dataclass
class RawSample:
    """Raw sensor acquisition point."""

    ts: float  # Host epoch timestamp in seconds
    lux: float  # Measured light intensity in lux
    dev_ts: int  # Device timestamp in milliseconds

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DecodingResult:
    """Output produced by a decoding stage."""

    symbol: str | None = None  # Recovered symbol (e.g. '0', '1', 'L2', 'R')
    confidence: float = 1.0  # Detection confidence (0.0 to 1.0)
    bits: str | None = None  # Recovered bit string
    is_sync: bool = False  # Preamble / sync marker detected
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProcessedSample:
    """Sample output after preprocessing and optional decoding."""

    ts: float
    dev_ts: int
    raw_lux: float
    value: float  # Preprocessed / transformed signal value
    mean: float  # Current estimated mean (μ)
    std: float  # Current estimated standard deviation (σ)
    metadata: dict[str, Any] = field(default_factory=dict)
    decoded: DecodingResult | None = None

    def to_dict(self) -> dict[str, Any]:
        d = {
            "ts": self.ts,
            "dev_ts": self.dev_ts,
            "lux": self.raw_lux,
            "processed": self.value,
            "mean": self.mean,
            "std": self.std,
            "metadata": self.metadata,
            "decoded": self.decoded.to_dict() if self.decoded else None,
        }
        return d


class BasePreprocessor(ABC):
    """Abstract base class for time-series signal preprocessors.

    A preprocessor transforms incoming raw light sensor samples (e.g.
    filtering, detrending, calculating online statistics, and normalizing).
    """

    parameters_schema: ClassVar[dict[str, Any]] = {}

    @property
    @abstractmethod
    def id(self) -> str:
        """Unique machine-readable identifier string."""
        ...

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable display name for UI dropdowns."""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """Brief explanation of the preprocessing transform."""
        ...

    @abstractmethod
    def reset(self) -> None:
        """Reset internal buffers and running statistics."""
        ...

    @abstractmethod
    def process_sample(self, sample: RawSample) -> ProcessedSample:
        """Transform a single incoming raw sensor sample.

        Args:
            sample: The raw sensor sample.

        Returns:
            A ProcessedSample containing the transformed value and metrics.
        """
        ...

    def process_batch(self, samples: list[RawSample]) -> list[ProcessedSample]:
        """Transform a batch / sequence of raw sensor samples."""
        return [self.process_sample(s) for s in samples]

    def get_info(self) -> dict[str, Any]:
        """Return serialized metadata for API and UI consumption."""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "parameters_schema": self.parameters_schema,
        }


class BaseDecoder(ABC):
    """Abstract base class for optical code decoders.

    A decoder consumes preprocessed samples and attempts to recover
    transmitted symbols, clock synchronization, or message payloads.
    """

    parameters_schema: ClassVar[dict[str, Any]] = {}

    @property
    @abstractmethod
    def id(self) -> str:
        """Unique machine-readable identifier string."""
        ...

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable display name for UI dropdowns."""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """Brief explanation of the decoding algorithm."""
        ...

    @abstractmethod
    def reset(self) -> None:
        """Reset internal decoder state and buffers."""
        ...

    @abstractmethod
    def process_sample(self, sample: ProcessedSample) -> DecodingResult | None:
        """Process an incoming preprocessed sample.

        Args:
            sample: The preprocessed sample.

        Returns:
            A DecodingResult if a symbol/event was recognized, else None.
        """
        ...

    def get_state(self) -> dict[str, Any]:
        """Return diagnostic state for telemetry / UI."""
        return {}

    def get_info(self) -> dict[str, Any]:
        """Return serialized metadata for API and UI consumption."""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "parameters_schema": self.parameters_schema,
            "state": self.get_state(),
        }
