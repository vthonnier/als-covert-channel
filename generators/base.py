"""Base abstract class and data models for luminance code generators."""

from __future__ import annotations

import base64
import io
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from PIL import Image


@dataclass
class FrameData:
    """Represents a single optical frame in a transmission sequence."""

    index: int
    data_url: str  # Base64 data URL (e.g. data:image/png;base64,...)
    duration_ms: int
    symbol: str
    luminance_level: float  # Normalized 0.0 (dark) to 1.0 (max bright)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return asdict(self)


@dataclass
class GenerationResult:
    """Encapsulates the rendered frames and transmission metadata."""

    generator_id: str
    code: str
    fps: float
    total_duration_ms: int
    frame_count: int
    frames: list[FrameData]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to JSON-serializable dictionary."""
        return {
            "generator_id": self.generator_id,
            "code": self.code,
            "fps": self.fps,
            "total_duration_ms": self.total_duration_ms,
            "frame_count": self.frame_count,
            "frames": [f.to_dict() for f in self.frames],
            "metadata": self.metadata,
        }

    def export_gif(self, output_path: str | Path, loop: int = 0) -> Path:
        """Export the rendered sequence as an animated GIF file.

        Args:
            output_path: Target .gif file path.
            loop: Number of loops (0 = infinite).

        Returns:
            Path to the saved GIF file.
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        pil_images: list[Image.Image] = []
        durations: list[int] = []

        for frame in self.frames:
            # Decode base64 image data
            _header, b64_data = frame.data_url.split(",", 1)
            raw_bytes = base64.b64decode(b64_data)
            img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
            pil_images.append(img)
            durations.append(frame.duration_ms)

        if not pil_images:
            raise ValueError("No frames available to export to GIF.")

        pil_images[0].save(
            output_path,
            save_all=True,
            append_images=pil_images[1:],
            duration=durations,
            loop=loop,
            optimize=False,
        )
        return output_path

    def export_images(
        self, output_dir: str | Path, prefix: str = "frame_"
    ) -> list[Path]:
        """Export each frame as an individual PNG image file.

        Args:
            output_dir: Target directory.
            prefix: Filename prefix.

        Returns:
            List of saved image paths.
        """
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        saved_paths: list[Path] = []

        for frame in self.frames:
            _header, b64_data = frame.data_url.split(",", 1)
            raw_bytes = base64.b64decode(b64_data)
            img = Image.open(io.BytesIO(raw_bytes))
            filename = f"{prefix}{frame.index:04d}_{frame.symbol}.png"
            dest = output_dir / filename
            img.save(dest, format="PNG")
            saved_paths.append(dest)

        return saved_paths


class BaseLuminanceGenerator(ABC):
    """Abstract base class for all luminance code generators.

    Subclasses must implement:
        - `id`: unique machine-readable identifier string.
        - `name`: human-readable label for UI selection.
        - `description`: brief description of the optical encoding mechanism.
        - `generate_code(...)`: generates a valid code sequence string.
        - `generate_frames(...)`: renders the code into optical frames.
    """

    default_fps: float = 5.0
    parameters_schema: ClassVar[dict[str, Any]] = {}

    @property
    @abstractmethod
    def id(self) -> str:
        """Unique identifier for this generator (e.g. 'beacon_video')."""
        ...

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable display name for UI dropdowns."""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """Explanation of encoding, modulation scheme, and usage."""
        ...

    @abstractmethod
    def generate_code(self, length: int | None = None, **kwargs: Any) -> str:
        """Generate a new code payload string for this generator.

        Args:
            length: Optional length of the code sequence.
            **kwargs: Additional generator-specific parameters.

        Returns:
            A string representing the code (e.g. '1011001', 'RGBW', etc.).
        """
        ...

    @abstractmethod
    def generate_frames(
        self,
        code: str,
        fps: float | None = None,
        **kwargs: Any,
    ) -> GenerationResult:
        """Render the given code into a sequence of optical image frames.

        Args:
            code: The code string to encode.
            fps: Target playback frame rate (frames per second).
            **kwargs: Additional rendering options (dimensions, levels, patch mode, etc.).

        Returns:
            GenerationResult containing frames and metadata.
        """
        ...

    def get_info(self) -> dict[str, Any]:
        """Return serialized metadata for API and UI consumption."""
        default_code = ""
        try:
            default_code = self.generate_code()
        except Exception:
            default_code = ""

        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "default_fps": self.default_fps,
            "default_code": default_code,
            "parameters_schema": self.parameters_schema,
        }

    @staticmethod
    def pil_to_data_url(image: Image.Image, format: str = "PNG") -> str:
        """Helper to convert a PIL Image into a base64 Data URL string."""
        buffer = io.BytesIO()
        image.save(buffer, format=format)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        mime = f"image/{format.lower()}"
        return f"data:{mime};base64,{encoded}"
