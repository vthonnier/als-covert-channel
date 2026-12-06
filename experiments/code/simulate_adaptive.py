"""Simulate the content-adaptive beacon (beacon/adaptive.py) on real clips.

Sensor model calibrated on the 2026-12-06 batch: ``lux = round(G·L_out + σ·n(t))``
with ``L_out`` the displayed linear luma (content × (1 + beacon gain)), G = 220
(35 cm) or 129 (55 cm) lux per unit luma (bbb_3min: 70 / 41 lux at luma 0.318),
``n`` a unit red noise. The content-model residual measured in that batch is about
the same **in lux** on every clip (≈ 3 lux RMS at 35 cm, ≈ 2 lux at 55 cm, bright
or dark), so it is modelled as additive (σ = 3 / 2 lux), plus a 0.1 s sensor
integration, 5.557 Hz sampling and the integer-lux quantization of the Android API.
Decoding: informed (content-sync) decoder, start known, envelope divided out.

    uv run python experiments/code/simulate_adaptive.py --clip experiments/videos/clip_dark_tears_of_steel.mp4 ...
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from beacon.adaptive import boost_envelope, brightest_start  # noqa: E402
from beacon.embed import _content_luma, probe_video  # noqa: E402
from beacon.informed import informed_decode  # noqa: E402
from beacon.protocol import BeaconConfig  # noqa: E402

FS = 5.557
FPS = 30.0
GAIN = {35: 220.0, 55: 129.0}
SIGMA_LUX = {35: 3.0, 55: 2.0}
SCHEMES = {
    "4-FSK 20 s low (113 s)": dict(scheme="fsk", slot_s=20, freqs=[0.5, 0.8, 1.1, 1.4]),
    "4-FSK 10 s high (63 s)": dict(scheme="fsk", slot_s=10, margin_s=1, freqs=[1.1, 1.5, 1.9, 2.3]),
    "PN 15 @ 2.5 Hz (73 s)": dict(scheme="pn", chip_rate=2.5, pn_length=15),
}
MODES = {"fixed": (False, False), "brightest": (False, True), "boost": (True, False),
         "boost+brightest": (True, True)}


def red_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    X = np.fft.rfft(rng.normal(0, 1, n))
    f = np.fft.rfftfreq(n, 1 / FS)
    y = np.fft.irfft(X / np.sqrt(np.maximum(f, 0.15)), n)
    return y / y.std()


def run(luma_full, cfg, dist, boost, brightest, rng, sigma, max_pct, target):
    T = cfg.total_s
    n = int(round(T * FPS))
    start = brightest_start(luma_full, FPS, T, target) if brightest else 0.0
    L = luma_full[int(start * FPS): int(start * FPS) + n]
    env = boost_envelope(L, FPS, cfg.amplitude, target, max_pct / 100) if boost else None
    tv = np.arange(n) / FPS
    g = cfg.waveform(tv, 228) * (env if env is not None else 1.0)
    out = L * (1 + g)
    k = 3  # 0.1 s integration
    out_i = np.convolve(out, np.ones(k) / k, mode="same")
    t0 = 1000.0
    t = np.arange(t0 - 2, t0 + T + 2, 1 / FS)
    idx = np.clip(((t - t0) * FPS).astype(int), 0, n - 1)
    x = np.round(GAIN[dist] * out_i[idx] + SIGMA_LUX[dist] * sigma * red_noise(t.size, rng))
    r = informed_decode(t, x, cfg, L, FPS, beacon_id=228, start_ts=t0, envelope=env)
    ok = any(f.get("correct") and f.get("checksum_ok") for f in (r.get("frames") or []))
    return ok, start, (env.mean() if env is not None else 1.0), (env.max() if env is not None else 1.0)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clip", action="append", required=True)
    ap.add_argument("--runs", type=int, default=8)
    ap.add_argument("--amp", type=float, default=3.0, help="nominal amplitude (%)")
    ap.add_argument("--max-pct", type=float, default=12.0)
    ap.add_argument("--target", type=float, default=0.3)
    ap.add_argument("--sigma", type=float, default=1.0, help="scale of the measured residual")
    ap.add_argument("--dist", type=int, action="append", default=[])
    args = ap.parse_args()
    for clip in args.clip:
        luma = _content_luma(clip, FPS, float(probe_video(clip)["duration"]), 0.0)
        print(f"\n[{Path(clip).name}] mean luma {luma.mean():.3f}")
        for dist in args.dist or [35, 55]:
            for sname, d in SCHEMES.items():
                cfg = BeaconConfig.from_dict(dict(amplitude=args.amp / 100, **d))
                row = []
                for mname, (boost, bright) in MODES.items():
                    rng = np.random.default_rng(7)
                    res = [run(luma, cfg, dist, boost, bright, rng, args.sigma, args.max_pct, args.target)
                           for _ in range(args.runs)]
                    ok = sum(r[0] for r in res)
                    extra = f" (start {res[0][1]:.0f}s, gain ×{res[0][2]:.1f} mean, ×{res[0][3]:.1f} max)" if boost or bright else ""
                    row.append(f"{mname} {ok}/{args.runs}{extra}")
                print(f"  {dist} cm  {sname:24s} " + " | ".join(row))


if __name__ == "__main__":
    main()
