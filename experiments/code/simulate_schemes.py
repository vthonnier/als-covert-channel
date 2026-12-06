"""Offline comparison of beacon schemes on real content with a measured-shape residual.

The sensor is simulated as ``lux = 5 + 150·L·(1 + g)·(1 + σ·n(t))`` where ``L``
is the clip's linear luma, ``g`` the beacon and ``n`` a unit red noise
(PSD ∝ 1/f above 0.15 Hz), the shape measured on the reference passes by
capacity_analysis.py (σ = 5 % ≈ the measured content-model residual). Each run
starts at a different point of the clip; decoding is the informed (content-sync)
decoder with the start known. Used in docs/BITRATE_LEVERS.md.

    uv run python experiments/code/simulate_schemes.py --clip experiments/videos/bbb_3min.mp4
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from beacon.embed import measure_luma  # noqa: E402
from beacon.informed import informed_decode  # noqa: E402
from beacon.protocol import BeaconConfig  # noqa: E402

FS = 5.557
SCHEMES = {
    "4-FSK 20 s, low tones (current)": dict(scheme="fsk", slot_s=20, freqs=[0.5, 0.8, 1.1, 1.4]),
    "4-FSK 10 s, low tones": dict(scheme="fsk", slot_s=10, margin_s=1, freqs=[0.5, 0.8, 1.1, 1.4]),
    "4-FSK 10 s, high tones": dict(scheme="fsk", slot_s=10, margin_s=1, freqs=[1.1, 1.5, 1.9, 2.3]),
    "PN/BPSK 15 chips @ 2.5 Hz": dict(scheme="pn", chip_rate=2.5, pn_length=15),
}


def red_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    X = np.fft.rfft(rng.normal(0, 1, n))
    f = np.fft.rfftfreq(n, 1 / FS)
    y = np.fft.irfft(X / np.sqrt(np.maximum(f, 0.15)), n)
    return y / y.std()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clip", required=True)
    ap.add_argument("--runs", type=int, default=12)
    ap.add_argument("--sigma", type=float, default=0.05, help="residual RMS (fraction)")
    ap.add_argument("--amp", type=float, action="append", default=[])
    args = ap.parse_args()
    fps = 30.0
    luma = measure_luma(args.clip, fps)
    for amp in args.amp or [0.03, 0.05]:
        for name, d in SCHEMES.items():
            cfg = BeaconConfig.from_dict(dict(amplitude=amp, **d))
            T = cfg.total_s
            rng = np.random.default_rng(1)
            ok = 0
            for k in range(args.runs):
                t0 = 1000.0
                t = np.arange(t0 - 3, t0 + T + 3, 1 / FS)
                tau = t - t0
                off = k * 90  # 3 s steps through the clip
                L = luma[np.clip((tau * fps).astype(int) + off, 0, len(luma) - 1)]
                g = cfg.waveform(np.clip(tau, 0, T), 228)
                x = np.round(5 + 150 * L * (1 + g) * (1 + args.sigma * red_noise(t.size, rng)))
                r = informed_decode(t, x, cfg, luma[off:off + int(T * fps) + 1], fps, beacon_id=228, start_ts=t0)
                ok += any(f.get("correct") and f.get("checksum_ok") for f in (r.get("frames") or []))
            print(f"amp {amp * 100:.0f} %  {name:30s} frame {T:5.0f} s  ID+checksum ok {ok}/{args.runs}")


if __name__ == "__main__":
    main()
