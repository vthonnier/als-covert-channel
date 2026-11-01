# Luminance Code Generators for Scientific Experiments

This module houses the optical code generators for optical covert-channel, side-channel, and ambient light sensor (ALS) experiments.

It is decoupled from the web application and sensor acquisition backend so you can write, iterate on, and test custom experimental encoding scripts independently.

---

## Architecture Overview

```
generators/
├── base.py              # BaseLuminanceGenerator ABC, FrameData, GenerationResult
├── registry.py          # Auto-discovery & dynamic generator registry
├── cli.py               # Standalone command-line testing & export utility
│
│   # Experimental Generator Implementations:
├── binary_ook.py        # Binary On-Off Keying (High/Low luminance pulses)
├── multilevel_pam.py    # 4-Level Pulse Amplitude Modulation (grayscale intensities)
└── rgbw_stealth.py      # RGBW multi-spectral color keying for multi-channel ALS
```

---

## How to Create a New Generator

Any new generator dropped into this directory (`generators/`) is **automatically discovered** by both the CLI and the Web Application.

1. Create a new file in `generators/`, e.g. `generators/my_custom_code.py`.
2. Subclass `BaseLuminanceGenerator` from `generators.base`.
3. Implement `id`, `name`, `description`, `generate_code()`, and `generate_frames()`.

### Minimal Template

```python
from typing import Any
from PIL import Image, ImageDraw
from generators.base import BaseLuminanceGenerator, FrameData, GenerationResult


class CustomPulseGenerator(BaseLuminanceGenerator):
    default_fps: float = 5.0
    parameters_schema = {
        "width": {"type": "int", "default": 640},
        "height": {"type": "int", "default": 640},
    }

    @property
    def id(self) -> str:
        return "my_custom_pulse"

    @property
    def name(self) -> str:
        return "Custom Optical Pulse Modulation"

    @property
    def description(self) -> str:
        return "Encodes scientific pulse-width codes into optical luminance frames."

    def generate_code(self, length: int | None = None, **kwargs: Any) -> str:
        # Return a sample or random code payload
        return "101100"

    def generate_frames(
        self, code: str, fps: float | None = None, **kwargs: Any
    ) -> GenerationResult:
        target_fps = fps or self.default_fps
        frame_duration_ms = int(1000.0 / target_fps)
        frames = []

        for idx, char in enumerate(code):
            intensity = 255 if char == "1" else 0
            img = Image.new("RGB", (640, 640), (intensity, intensity, intensity))
            data_url = self.pil_to_data_url(img)

            frames.append(
                FrameData(
                    index=idx,
                    data_url=data_url,
                    duration_ms=frame_duration_ms,
                    symbol=f"sym_{char}",
                    luminance_level=intensity / 255.0,
                )
            )

        return GenerationResult(
            generator_id=self.id,
            code=code,
            fps=target_fps,
            total_duration_ms=len(frames) * frame_duration_ms,
            frame_count=len(frames),
            frames=frames,
        )
```

---

## Running Standalone via CLI

### List available generators
```powershell
python -m generators.cli --list
```

### Generate a new random code
```powershell
python -m generators.cli --gen binary_ook --new-code
```

### Render and export an animated GIF for an experiment
```powershell
python -m generators.cli --gen binary_ook --code 1011001 --fps 5.0 --export-gif ook_test.gif
```

### Export individual frames as PNGs
```powershell
python -m generators.cli --gen rgbw_color --code RGBWRW --export-dir ./experiment_frames
```
