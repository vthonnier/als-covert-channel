"""Pulse Amplitude Modulation (PAM-4) Luminance Code Generator.

Encodes symbols using 4 distinct optical intensity levels (0%, 33%, 66%, 100%).
Provides higher optical bandwidth by transmitting 2 bits per frame symbol.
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


class MultilevelPAMGenerator(BaseLuminanceGenerator):
    """Generates optical frames with 4 distinct discrete luminance levels."""

    default_fps: float = 4.0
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
        "guard_frames": {
            "type": "int",
            "default": 2,
            "description": "Number of level-0 idle frames before and after transmission",
        },
    }

    LEVEL_MAP: ClassVar[dict[str, int]] = {
        "0": 0,  # 0% - Off / Dark
        "1": 85,  # 33% - Low
        "2": 170,  # 66% - Medium
        "3": 255,  # 100% - Full Bright
    }

    SYMBOL_LABELS: ClassVar[dict[str, str]] = {
        "0": "L0 (0% - Dark)",
        "1": "L1 (33% - Low)",
        "2": "L2 (66% - Mid)",
        "3": "L3 (100% - High)",
    }

    @property
    def id(self) -> str:
        return "multilevel_pam"

    @property
    def name(self) -> str:
        return "4-Level PAM (Grayscale Levels)"

    @property
    def description(self) -> str:
        return (
            "Pulse Amplitude Modulation with 4 discrete luminance levels (0, 1, 2, 3), "
            "allowing 2 bits per frame for higher optical data throughput."
        )

    def generate_code(self, length: int | None = None, **kwargs: Any) -> str:
        """Generate a random PAM-4 sequence (e.g. '02130321')."""
        n = length if length is not None else 12
        return "".join(random.choice("0123") for _ in range(n))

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
        guard_frames = int(kwargs.get("guard_frames", 2))

        # Filter only valid symbols '0', '1', '2', '3'
        clean_code = "".join(ch for ch in code if ch in "0123")
        if not clean_code:
            clean_code = "0123"

        sequence: list[tuple[str, str]] = []

        # Leading guard
        for _ in range(guard_frames):
            sequence.append(("0", "guard"))

        # Calibration step (staircase: 0 -> 1 -> 2 -> 3)
        for lvl in "0123":
            sequence.append((lvl, "calibration"))

        # Payload
        for lvl in clean_code:
            sequence.append((lvl, "payload"))

        # Trailing guard
        for _ in range(guard_frames):
            sequence.append(("0", "guard"))

        frames: list[FrameData] = []
        for idx, (lvl, tag) in enumerate(sequence):
            intensity = self.LEVEL_MAP[lvl]
            norm_lum = intensity / 255.0

            img = Image.new("RGB", (width, height), color=(0, 0, 0))
            draw = ImageDraw.Draw(img)

            if mode == "fullscreen":
                draw.rectangle(
                    [(0, 0), (width, height)], fill=(intensity, intensity, intensity)
                )
            else:
                cx, cy = width // 2, height // 2
                bw, bh = int(width * 0.6), int(height * 0.6)
                draw.rectangle(
                    [(cx - bw // 2, cy - bh // 2), (cx + bw // 2, cy + bh // 2)],
                    fill=(intensity, intensity, intensity),
                )

            data_url = self.pil_to_data_url(img, format="PNG")

            frames.append(
                FrameData(
                    index=idx,
                    data_url=data_url,
                    duration_ms=frame_duration_ms,
                    symbol=f"L{lvl}",
                    luminance_level=norm_lum,
                    metadata={
                        "tag": tag,
                        "level": int(lvl),
                        "intensity_byte": intensity,
                        "label": self.SYMBOL_LABELS[lvl],
                    },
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
            metadata={"mode": mode, "levels": 4, "guard_frames": guard_frames},
        )


def main() -> None:
    """CLI testing helper for PAM-4 generator."""
    parser = argparse.ArgumentParser(
        description="Generate PAM-4 optical transmission frames."
    )
    parser.add_argument("--code", help="PAM-4 sequence (e.g. 02130321)")
    parser.add_argument("--fps", type=float, default=4.0, help="Frame rate in Hz")
    parser.add_argument("--export-gif", help="Save animated GIF")
    args = parser.parse_args()

    gen = MultilevelPAMGenerator()
    code = args.code if args.code else gen.generate_code()
    print(f"[*] Generating PAM-4 frames for code: {code} at {args.fps} Hz...")
    result = gen.generate_frames(code, fps=args.fps)
    print(f"[+] Rendered {result.frame_count} frames.")

    if args.export_gif:
        out = result.export_gif(args.export_gif)
        print(f"[+] Saved animated GIF: {out}")


if __name__ == "__main__":
    main()
