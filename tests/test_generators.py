"""Unit tests for optical code generators and registry."""

import tempfile
from pathlib import Path

from generators.base import FrameData, GenerationResult
from generators.binary_ook import BinaryOOKGenerator
from generators.multilevel_pam import MultilevelPAMGenerator
from generators.registry import get_registry
from generators.rgbw_stealth import RGBWColorGenerator


def test_registry_discovery():
    registry = get_registry()
    generators = registry.list_all()
    assert len(generators) >= 3

    ids = [g.id for g in generators]
    assert "binary_ook" in ids
    assert "multilevel_pam" in ids
    assert "rgbw_color" in ids


def test_binary_ook_generator():
    gen = BinaryOOKGenerator()
    assert gen.id == "binary_ook"

    # Test random code generation
    code = gen.generate_code(length=12)
    assert len(code) == 12
    assert all(c in "01" for c in code)

    # Test frame generation
    result = gen.generate_frames(code="1010", fps=5.0)
    assert isinstance(result, GenerationResult)
    assert result.fps == 5.0
    assert result.frame_count > 0
    assert len(result.frames) == result.frame_count

    # Check frame properties
    frame0 = result.frames[0]
    assert isinstance(frame0, FrameData)
    assert frame0.data_url.startswith("data:image/png;base64,")
    assert frame0.duration_ms == 200

    # Test GIF export
    with tempfile.TemporaryDirectory() as tmpdir:
        gif_path = Path(tmpdir) / "test.gif"
        saved = result.export_gif(gif_path)
        assert saved.exists()
        assert saved.stat().st_size > 0


def test_multilevel_pam_generator():
    gen = MultilevelPAMGenerator()
    assert gen.id == "multilevel_pam"

    code = gen.generate_code(length=8)
    assert len(code) == 8
    assert all(c in "0123" for c in code)

    result = gen.generate_frames(code="0123", fps=4.0)
    assert result.frame_count > 0
    # Check that levels map to 0.0, ~0.33, ~0.66, 1.0
    symbols = [f.symbol for f in result.frames]
    assert "L0" in symbols
    assert "L3" in symbols


def test_rgbw_color_generator():
    gen = RGBWColorGenerator()
    assert gen.id == "rgbw_color"

    code = gen.generate_code(length=6)
    assert len(code) == 6
    assert all(c in "RGBW" for c in code)

    result = gen.generate_frames(code="RGBW", fps=2.0)
    assert result.frame_count > 0
    symbols = [f.symbol for f in result.frames]
    assert "Color_R" in symbols
    assert "Color_G" in symbols
    assert "Color_B" in symbols
    assert "Color_W" in symbols
