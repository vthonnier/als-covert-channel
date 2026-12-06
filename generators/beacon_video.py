"""Luminance beacon generator (FSK / PN-BPSK) for ALS experiments.

Two outputs:

* ``generate_frames`` -- lightweight preview on a uniform gray patch (block
  dithered frames), playable by the regular image transmitter of the web app.
* ``render_video``    -- the real experiment: an MP4 (uniform gray or a real
  source video) modulated by a linear-light gain, plus its unmodulated
  reference and a JSON sidecar (see beacon/embed.py).

The code payload is the decimal beacon ID (e.g. "228").
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
from PIL import Image

from beacon.embed import DITHER_MODES, gain_lut
from beacon.protocol import SCHEMES, BeaconConfig
from generators.base import BaseLuminanceGenerator, FrameData, GenerationResult

# Parameters that belong to the beacon protocol (the rest are rendering options)
CONFIG_KEYS = (
    "scheme", "amplitude", "id_bits", "checksum", "repeats", "lead_s", "tail_s",
    "preamble", "lock_freq", "lock_s", "lock_amplitude", "gap_s", "freqs",
    "slot_s", "margin_s", "chip_rate", "pn_length",
)
RENDER_KEYS = (
    "source", "source_start_s", "width", "fps", "gray_level", "crf", "preset",
    "dither", "dither_block", "x264_params", "build_reference", "seed",
    "adaptive", "adaptive_target_luma", "adaptive_max_pct", "adaptive_window_s", "start_mode",
)


def split_params(params: dict[str, Any]) -> tuple[BeaconConfig, dict[str, Any]]:
    """Split flat UI parameters into (BeaconConfig, render options)."""
    params = dict(params or {})
    cfg_part = {k: params[k] for k in CONFIG_KEYS if k in params and params[k] is not None}
    if isinstance(cfg_part.get("freqs"), str):
        cfg_part["freqs"] = [float(f) for f in cfg_part["freqs"].replace(";", ",").split(",") if f.strip()]
    if "lock_amplitude" in cfg_part and float(cfg_part["lock_amplitude"]) <= 0:
        cfg_part.pop("lock_amplitude")
    if params.get("amplitude_pct") is not None:
        cfg_part["amplitude"] = float(params["amplitude_pct"]) / 100.0
    if params.get("lock_amplitude_pct") is not None:
        lock_pct = float(params["lock_amplitude_pct"])
        if lock_pct > 0:
            cfg_part["lock_amplitude"] = lock_pct / 100.0
        else:
            cfg_part.pop("lock_amplitude", None)
    for key in ("checksum", "preamble"):
        if isinstance(cfg_part.get(key), str):
            cfg_part[key] = cfg_part[key].lower() in ("1", "true", "yes", "on")
    for key in ("id_bits", "repeats", "pn_length"):
        if key in cfg_part:
            cfg_part[key] = int(cfg_part[key])
    render = {k: params[k] for k in RENDER_KEYS if k in params and params[k] is not None}
    return BeaconConfig.from_dict(cfg_part), render


class BeaconVideoGenerator(BaseLuminanceGenerator):
    """Video watermark carrying an ID in a slow global luminance modulation."""

    default_fps: float = 10.0
    output_kind: str = "video"
    parameters_schema: ClassVar[dict[str, Any]] = {
        "scheme": {"type": "select", "options": list(SCHEMES), "default": "fsk",
                   "description": "M-FSK (one frequency per slot) or PN-spread BPSK"},
        "amplitude_pct": {"type": "float", "default": 1.0, "min": 0.0, "max": 20.0,
                          "description": "Gain amplitude in linear light (±%)"},
        "id_bits": {"type": "int", "default": 8, "min": 1, "max": 16,
                    "description": "Number of ID bits"},
        "checksum": {"type": "bool", "default": True,
                     "description": "Append a checksum unit (detects one wrong unit)"},
        "repeats": {"type": "int", "default": 1, "min": 1, "max": 10,
                    "description": "Number of consecutive frames (soft-combined by the receiver)"},
        "preamble": {"type": "bool", "default": True,
                     "description": "LOCK preamble for autonomous synchronization"},
        "lock_freq": {"type": "float", "default": 1.0, "description": "LOCK frequency (Hz)"},
        "lock_s": {"type": "float", "default": 6.0, "description": "LOCK duration (s)"},
        "lock_amplitude_pct": {"type": "float", "default": 0.0,
                               "description": "LOCK amplitude (±%, 0 = 3 x amplitude, max 5 %)"},
        "gap_s": {"type": "float", "default": 2.0, "description": "Flat gap after LOCK (s)"},
        "lead_s": {"type": "float", "default": 3.0, "description": "Flat lead (s)"},
        "tail_s": {"type": "float", "default": 2.0, "description": "Flat tail (s)"},
        "freqs": {"type": "str", "default": "0.5,0.8,1.1,1.4",
                  "description": "FSK frequencies (Hz, power-of-two count)"},
        "slot_s": {"type": "float", "default": 20.0, "description": "FSK slot duration (s)"},
        "margin_s": {"type": "float", "default": 1.0, "description": "FSK analysis margin (s)"},
        "chip_rate": {"type": "float", "default": 2.0, "description": "PN chip rate (chips/s)"},
        "pn_length": {"type": "select", "options": [7, 15, 31, 63], "default": 15,
                      "description": "PN sequence length (chips per bit)"},
        "source": {"type": "str", "default": "__gray__",
                   "description": "Source video (file in experiments/videos) or __gray__"},
        "source_start_s": {"type": "float", "default": 0.0,
                           "description": "Start offset in the source video (s)"},
        "gray_level": {"type": "int", "default": 160, "min": 0, "max": 255,
                       "description": "Gray level of the uniform source"},
        "width": {"type": "int", "default": 1280, "description": "Output width (px)"},
        "fps": {"type": "float", "default": 30.0, "description": "Output frame rate"},
        "crf": {"type": "int", "default": 12, "min": 0, "max": 51,
                "description": "x264 CRF (lower = better, bigger)"},
        "preset": {"type": "select",
                   "options": ["ultrafast", "veryfast", "fast", "medium", "slow"],
                   "default": "fast", "description": "x264 preset"},
        "dither": {"type": "select", "options": list(DITHER_MODES), "default": "block",
                   "description": "Dithering of fractional code values"},
        "dither_block": {"type": "int", "default": 16, "description": "Dither tile size (px)"},
        "build_reference": {"type": "bool", "default": True,
                            "description": "Also render the unmodulated reference (A/B)"},
        "adaptive": {"type": "select", "options": ["off", "boost"], "default": "off",
                     "description": "Content-adaptive gain: boost the beacon on dark content"},
        "adaptive_target_luma": {"type": "float", "default": 0.3, "min": 0.05, "max": 1.0,
                                 "description": "Boost until amplitude × luma ≈ amplitude × this linear luma"},
        "adaptive_max_pct": {"type": "float", "default": 12.0, "min": 0.0, "max": 30.0,
                             "description": "Cap of the boosted gain amplitude (±%)"},
        "adaptive_window_s": {"type": "float", "default": 2.0, "min": 0.2, "max": 20.0,
                              "description": "Smoothing of the content luma and of the boost (s)"},
        "start_mode": {"type": "select", "options": ["fixed", "brightest"], "default": "fixed",
                       "description": "Where the frame starts in the clip: source_start_s, or the brightest stretch"},
    }

    @property
    def id(self) -> str:
        return "beacon_video"

    @property
    def name(self) -> str:
        return "Luminance Beacon (FSK / PN) - Video Watermark"

    @property
    def description(self) -> str:
        return (
            "Encodes an ID in a slow, low-amplitude global luminance modulation "
            "(linear-light gain + dithering) read by the ALS. Use the Beacon Lab "
            "panel to render real videos; this preview plays on a gray patch."
        )

    def get_info(self) -> dict[str, Any]:
        info = super().get_info()
        info["output_kind"] = self.output_kind
        return info

    def generate_code(self, length: int | None = None, **kwargs: Any) -> str:
        bits = int(kwargs.get("id_bits", 8))
        return str(random.randint(0, (1 << bits) - 1))

    @staticmethod
    def parse_id(code: str) -> int:
        code = str(code).strip()
        if code.lower().startswith("0b"):
            return int(code[2:], 2)
        return int(code)

    def generate_frames(
        self, code: str, fps: float | None = None, **kwargs: Any
    ) -> GenerationResult:
        """Preview: gray patch, block-dithered, sampled at ``fps``."""
        cfg, render = split_params(kwargs)
        beacon_id = cfg.check_id(self.parse_id(code))
        target_fps = fps if fps and fps > 0 else self.default_fps
        duration_ms = max(10, round(1000.0 / target_fps))
        gray = int(render.get("gray_level", 160))
        y_val = 16 + 219 * gray / 255.0
        n = int(cfg.total_s * target_fps)
        t = np.arange(n) / target_fps
        gains = cfg.waveform(t, beacon_id)
        size = 32
        rng = np.random.default_rng(0)
        thresholds = ((rng.permutation(size * size) + 0.5) / (size * size)).reshape(size, size)
        frames = []
        segs = cfg.segments(beacon_id)
        for k, g in enumerate(gains):
            y_mod = float(gain_lut(float(g))[round(y_val)])
            # back to full-range RGB gray so the browser shows the same light
            level = np.floor((y_mod - 16) * 255.0 / 219.0 + thresholds)
            img = Image.fromarray(np.clip(level, 0, 255).astype(np.uint8), "L").convert("RGB")
            tf = t[k] % cfg.frame_s
            seg = next((s for s in segs if s.start <= tf < s.end), None)
            label = seg.kind if seg is None or seg.index < 0 else f"{seg.kind}{seg.index}={seg.value}"
            frames.append(FrameData(
                index=k, data_url=self.pil_to_data_url(img), duration_ms=duration_ms,
                symbol=label, luminance_level=float(level.mean()) / 255.0,
                metadata={"gain": round(float(g), 5)},
            ))
        return GenerationResult(
            generator_id=self.id, code=str(beacon_id), fps=target_fps,
            total_duration_ms=len(frames) * duration_ms, frame_count=len(frames),
            frames=frames,
            metadata={"config": cfg.to_dict(), "summary": cfg.summary(),
                      "units": cfg.encode(beacon_id), "preview": True},
        )

    def render_video(
        self, code: str, out_path: str | Path, progress=None, cancel=None, **params: Any
    ) -> dict[str, Any]:
        """Render the real beacon video. Returns the sidecar metadata."""
        from beacon.embed import embed_beacon_video

        cfg, render = split_params(params)
        beacon_id = cfg.check_id(self.parse_id(code))
        source = render.pop("source", None)
        return embed_beacon_video(
            out_path, cfg, beacon_id, source,
            width=int(render.pop("width", 1280)),
            fps=float(render.pop("fps", 30.0)),
            source_start_s=float(render.pop("source_start_s", 0.0)),
            gray_level=int(render.pop("gray_level", 160)),
            crf=int(render.pop("crf", 12)),
            preset=str(render.pop("preset", "fast")),
            dither=str(render.pop("dither", "block")),
            dither_block=int(render.pop("dither_block", 16)),
            build_reference=bool(render.pop("build_reference", True)),
            seed=int(render.pop("seed", 0)),
            adaptive=str(render.pop("adaptive", "off")),
            adaptive_target_luma=float(render.pop("adaptive_target_luma", 0.3)),
            adaptive_max_pct=float(render.pop("adaptive_max_pct", 12.0)),
            adaptive_window_s=float(render.pop("adaptive_window_s", 2.0)),
            start_mode=str(render.pop("start_mode", "fixed")),
            progress=progress, cancel=cancel,
            **({"x264_params": render["x264_params"]} if "x264_params" in render else {}),
        )
