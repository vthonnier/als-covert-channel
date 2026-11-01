"""Luminance Code Generators package.

Provides modular and extensible image/video code generators for optical covert channels
and ambient light sensor (ALS) experiments.
"""

from generators.base import (
    BaseLuminanceGenerator,
    FrameData,
    GenerationResult,
)
from generators.registry import GeneratorRegistry, get_registry

__all__ = [
    "BaseLuminanceGenerator",
    "FrameData",
    "GenerationResult",
    "GeneratorRegistry",
    "get_registry",
]

