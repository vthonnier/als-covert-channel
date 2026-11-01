"""Binary On-Off Keying (OOK) Luminance Code Generator.

Modulates binary bits into high and low luminance optical frames.
Suitable for side-channel and optical covert-channel communication experiments.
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


class BinaryOOKGenerator(BaseLuminanceGenerator):
    """Generates optical frames for binary sequences using On-Off Keying."""

    default_fps: float = 5.0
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
        "high_level": {
            "type": "int",
            "default": 255,
            "min": 0,
            "max": 255,
            "description": "Illuminance level for bit '1' (0-255)",
        },
        "low_level": {
            "type": "int",
            "default": 0,
            "min": 0,
            "max": 255,
            "description": "Illuminance level for bit '0' (0-255)",
        },
        "include_preamble": {
            "type": "bool",
            "default": True,
            "description": "Prepend sync preamble (10101) for clock synchronization",
        },
        "guard_frames": {
            "type": "int",
            "default": 2,
            "description": "Number of dark idle frames before and after transmission",
        },
    }

    @property
    def id(self) -> str:
        return "binary_ook"

    @property
    def name(self) -> str:
        return "Binary On-Off Keying (OOK)"

    @property
    def description(self) -> str:
        return (
            "Binary optical intensity modulation. Encodes '1' as bright white/high-lux "
            "and '0' as dark/low-lux. Supports sync preambles and centered target patches."
        )

    def generate_code(self, length: int | None = None, **kwargs: Any) -> str:
        """Generate a random binary code payload (e.g. '1011001011')."""
        n = length if length is not None else 16
        return "".join(random.choice("01") for _ in range(n))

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
        high_level = int(kwargs.get("high_level", 255))
        low_level = int(kwargs.get("low_level", 0))
        include_preamble = bool(kwargs.get("include_preamble", True))
        guard_frames = int(kwargs.get("guard_frames", 2))

        # Sanitize code (only keep '0' and '1')
        clean_code = "".join(ch for ch in code if ch in "01")
        if not clean_code:
            clean_code = "1010"

        # Build full symbol sequence
        symbol_sequence: list[tuple[str, str]] = []  # (symbol, type_tag)

        # 1. Leading guard frames (idle low)
        for _ in range(guard_frames):
            symbol_sequence.append(("0", "guard_start"))

        # 2. Sync preamble
        if include_preamble:
            for bit in "10101":
                symbol_sequence.append((bit, "preamble"))

        # 3. Payload bits
        for bit in clean_code:
            symbol_sequence.append((bit, "payload"))

        # 4. Trailing guard frames
        for _ in range(guard_frames):
            symbol_sequence.append(("0", "guard_end"))

        frames: list[FrameData] = []
        for idx, (bit, tag) in enumerate(symbol_sequence):
            intensity = high_level if bit == "1" else low_level
            norm_lum = intensity / 255.0

            img = Image.new("RGB", (width, height), color=(0, 0, 0))
            draw = ImageDraw.Draw(img)

            if mode == "fullscreen":
                draw.rectangle(
                    [(0, 0), (width, height)], fill=(intensity, intensity, intensity)
                )
            else:
                # Centered target box (60% of frame)
                cx, cy = width // 2, height // 2
                bw, bh = int(width * 0.6), int(height * 0.6)
                box = [(cx - bw // 2, cy - bh // 2), (cx + bw // 2, cy + bh // 2)]
                draw.rectangle(box, fill=(intensity, intensity, intensity))

            data_url = self.pil_to_data_url(img, format="PNG")

            frames.append(
                FrameData(
                    index=idx,
                    data_url=data_url,
                    duration_ms=frame_duration_ms,
                    symbol=f"bit_{bit}",
                    luminance_level=norm_lum,
                    metadata={"tag": tag, "intensity_byte": intensity, "bit": bit},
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
            metadata={
                "high_level": high_level,
                "low_level": low_level,
                "mode": mode,
                "preamble_included": include_preamble,
                "guard_frames": guard_frames,
            },
        )


def main() -> None:
    """Standalone CLI helper for running or testing this generator directly."""
    parser = argparse.ArgumentParser(
        description="Generate Binary OOK optical transmission frames."
    )
    parser.add_argument(
        "--code", help="Binary code string to transmit (default: random 16 bits)"
    )
    parser.add_argument(
        "--fps", type=float, default=5.0, help="Transmission frame rate in Hz"
    )
    parser.add_argument("--export-gif", help="Export as animated GIF to target path")
    parser.add_argument(
        "--export-dir", help="Export frames as individual PNG files to directory"
    )
    args = parser.parse_args()

    gen = BinaryOOKGenerator()
    code = args.code if args.code else gen.generate_code()
    print(f"[*] Generating Binary OOK for code: {code} at {args.fps} Hz...")
    result = gen.generate_frames(code, fps=args.fps)
    print(
        f"[+] Rendered {result.frame_count} frames (total duration: {result.total_duration_ms} ms)"
    )

    if args.export_gif:
        out = result.export_gif(args.export_gif)
        print(f"[+] Saved animated GIF: {out}")

    if args.export_dir:
        paths = result.export_images(args.export_dir)
        print(f"[+] Saved {len(paths)} frames into {args.export_dir}")


if __name__ == "__main__":
    main()
