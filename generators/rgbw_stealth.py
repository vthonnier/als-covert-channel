"""RGBW Color-Shift Keying Optical Code Generator.

Modulates multi-spectral color frames (Red, Green, Blue, White, Black).
Directly targets multi-channel ALS hardware (e.g. RGBW sysfs kernel drivers)
to test color-selective covert channels and differential channel detection.
"""

from __future__ import annotations

import argparse
import random
from typing import Any, ClassVar

from PIL import Image, ImageDraw

from generators.base import (
    BaseLuminanceGenerator,
    FrameData,
    GenerationResult,
)


class RGBWColorGenerator(BaseLuminanceGenerator):
    """Generates optical frames cycling across discrete Red, Green, Blue, and White channels."""

    default_fps: float = 3.0
    parameters_schema: ClassVar[dict[str, Any]] = {
        "width": {
            "type": "int",
            "default": 640,
            "description": "Frame width in pixels",
        },
        "height": {
            "type": "int",
            "default": 640,
            "description": "Frame height in pixels",
        },
        "mode": {
            "type": "select",
            "options": ["fullscreen", "patch"],
            "default": "fullscreen",
            "description": "Fullscreen solid illumination or centered optical patch",
        },
    }

    COLOR_MAP: ClassVar[dict[str, tuple[int, int, int]]] = {
        "R": (255, 0, 0),  # Red channel peak
        "G": (0, 255, 0),  # Green channel peak
        "B": (0, 0, 255),  # Blue channel peak
        "W": (255, 255, 255),  # All channels (White/Clear)
        "K": (0, 0, 0),  # Blank (Black)
    }

    LUMINANCE_WEIGHTS: ClassVar[dict[str, float]] = {
        "R": 0.2126,
        "G": 0.7152,
        "B": 0.0722,
        "W": 1.0,
        "K": 0.0,
    }

    @property
    def id(self) -> str:
        return "rgbw_color"

    @property
    def name(self) -> str:
        return "RGBW Multi-Channel Color Keying"

    @property
    def description(self) -> str:
        return (
            "Multi-channel spectral optical modulation using Red (R), Green (G), Blue (B), "
            "and White (W). Ideal for multi-spectral sensor analysis and differential covert channels."
        )

    def generate_code(self, length: int | None = None, **kwargs: Any) -> str:
        """Generate a random sequence of RGBW symbols (e.g. 'RGBWRWGB')."""
        n = length if length is not None else 10
        return "".join(random.choice("RGBW") for _ in range(n))

    def generate_frames(
        self,
        code: str,
        fps: float | None = None,
        **kwargs: Any,
    ) -> GenerationResult:
        target_fps = fps if fps and fps > 0 else self.default_fps
        frame_duration_ms = max(10, int(1000.0 / target_fps))

        width = int(kwargs.get("width", 640))
        height = int(kwargs.get("height", 640))
        mode = str(kwargs.get("mode", "fullscreen"))

        clean_code = "".join(ch for ch in code.upper() if ch in self.COLOR_MAP)
        if not clean_code:
            clean_code = "RGBW"

        # Frame sequence with start sync and end idle
        sequence: list[tuple[str, str]] = [("K", "sync_start"), ("W", "sync_start")]
        for ch in clean_code:
            sequence.append((ch, "payload"))
        sequence.append(("K", "idle_end"))

        frames: list[FrameData] = []
        for idx, (color_code, tag) in enumerate(sequence):
            rgb = self.COLOR_MAP[color_code]
            lum = self.LUMINANCE_WEIGHTS[color_code]

            img = Image.new("RGB", (width, height), color=(0, 0, 0))
            draw = ImageDraw.Draw(img)

            if mode == "fullscreen":
                draw.rectangle([(0, 0), (width, height)], fill=rgb)
            else:
                cx, cy = width // 2, height // 2
                bw, bh = int(width * 0.6), int(height * 0.6)
                draw.rectangle(
                    [(cx - bw // 2, cy - bh // 2), (cx + bw // 2, cy + bh // 2)],
                    fill=rgb,
                )

            data_url = self.pil_to_data_url(img, format="PNG")

            frames.append(
                FrameData(
                    index=idx,
                    data_url=data_url,
                    duration_ms=frame_duration_ms,
                    symbol=f"Color_{color_code}",
                    luminance_level=lum,
                    metadata={"color": color_code, "rgb": rgb, "tag": tag},
                )
            )

        total_duration_ms = len(frames) * frame_duration_ms

        return GenerationResult(
            generator_id=self.id,
            code=clean_code,
            fps=target_fps,
            total_duration_ms=total_duration_ms,
            frame_count=len(frames),
            frames=frames,
            metadata={"mode": mode, "channels": ["R", "G", "B", "W"]},
        )


def main() -> None:
    """CLI testing helper for RGBW generator."""
    parser = argparse.ArgumentParser(description="Generate RGBW optical frames.")
    parser.add_argument("--code", help="Color code sequence (e.g. RGBWRWGB)")
    parser.add_argument("--fps", type=float, default=3.0, help="Frame rate in Hz")
    parser.add_argument("--export-gif", help="Save animated GIF")
    args = parser.parse_args()

    gen = RGBWColorGenerator()
    code = args.code if args.code else gen.generate_code()
    print(f"[*] Generating RGBW frames for: {code} at {args.fps} Hz...")
    result = gen.generate_frames(code, fps=args.fps)
    print(f"[+] Rendered {result.frame_count} frames.")

    if args.export_gif:
        out = result.export_gif(args.export_gif)
        print(f"[+] Saved animated GIF: {out}")


if __name__ == "__main__":
    main()
