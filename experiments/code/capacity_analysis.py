"""Channel analysis for the ALS beacon on real video (docs/BITRATE_LEVERS.md).

Answers three questions with data already recorded, no new trial needed:

1. **Noise floor**: on the reference passes (clip played without beacon), what
   is left after the content-sync model is subtracted? That residual is the
   noise the beacon has to beat. Its spectrum gives a Shannon capacity
   estimate for a given beacon amplitude.
2. **Content in the beacon band**: how much of the clip's own luminance falls
   in the 0.2–2.8 Hz band the ALS can see (what a blind receiver fights)?
3. **Precoding budget**: the transmitter knows the content. If it cancels the
   content's in-band luminance with the same gain it uses for the beacon
   ("known-interference pre-cancellation"), how large a gain swing does that
   need, and how much in-band content is left when the swing is capped at
   3 / 5 / 10 %?

Usage (from the repo root)::

    uv run python experiments/code/capacity_analysis.py \
        --clip experiments/videos/bbb_3min.mp4 \
        --trials 'experiments/results/trials/20261206-*_ref_*'

Only numpy is needed. Prints a table; ``--json out.json`` saves it.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from beacon.embed import measure_luma  # noqa: E402
from beacon.informed import align, compensate  # noqa: E402

FS = 5.557  # ALS rate (Hz)
BAND = (0.2, 2.7)  # usable beacon band below Nyquist (Hz)


def welch(x: np.ndarray, fs: float, nper: int = 128) -> tuple[np.ndarray, np.ndarray]:
    """One-sided PSD (units²/Hz), Hann window, 50 % overlap."""
    x = np.asarray(x, float) - np.mean(x)
    nper = min(nper, x.size)
    step = nper // 2
    win = np.hanning(nper)
    scale = 1.0 / (fs * np.sum(win**2))
    segs = [x[i:i + nper] for i in range(0, x.size - nper + 1, step)]
    P = np.mean([np.abs(np.fft.rfft((s - s.mean()) * win)) ** 2 for s in segs], axis=0) * scale
    P[1:-1] *= 2
    return np.fft.rfftfreq(nper, 1 / fs), P


def band_power(f: np.ndarray, P: np.ndarray, lo: float, hi: float) -> float:
    m = (f >= lo) & (f <= hi)
    return float(np.trapezoid(P[m], f[m])) if m.sum() > 1 else 0.0


def capacity(f: np.ndarray, N: np.ndarray, amp_pct: float, lo: float, hi: float) -> float:
    """Water-filling capacity (bit/s) for a beacon of RMS ``amp_pct/√2`` % in
    [lo, hi] against noise PSD ``N`` (%²/Hz)."""
    m = (f >= lo) & (f <= hi)
    fb, Nb = f[m], np.maximum(N[m], 1e-6)
    df = float(np.mean(np.diff(f)))
    budget = (amp_pct**2) / 2.0  # total signal power (%²)
    # bisection on the water level
    lo_w, hi_w = 0.0, float(Nb.max() + budget / (df * Nb.size) * 10 + 1)
    for _ in range(100):
        w = 0.5 * (lo_w + hi_w)
        if np.sum(np.maximum(0, w - Nb)) * df > budget:
            hi_w = w
        else:
            lo_w = w
    S = np.maximum(0, lo_w - Nb)
    return float(np.sum(np.log2(1 + S / Nb)) * df)


def bandpass_fft(x: np.ndarray, fs: float, lo: float, hi: float) -> np.ndarray:
    X = np.fft.rfft(x - x.mean())
    f = np.fft.rfftfreq(x.size, 1 / fs)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, x.size)


def sensor_view(luma: np.ndarray, fps: float, fs: float = FS, integ_s: float = 0.1) -> np.ndarray:
    """What an ideal ALS sees: box-integrate ``integ_s`` then sample at ``fs``."""
    k = max(1, int(round(integ_s * fps)))
    sm = np.convolve(luma, np.ones(k) / k, mode="same")
    t = np.arange(0, luma.size / fps, 1 / fs)
    return sm[np.minimum((t * fps).astype(int), luma.size - 1)]


def precoding(luma: np.ndarray, fps: float, caps=(3, 5, 10)) -> dict:
    """Gain g(t) = 1 − BP(C)/C cancels the content's in-band luminance.
    Report the needed swing and the in-band content left after capping."""
    C = np.maximum(luma, 1e-4)
    bp = bandpass_fft(C, fps, *BAND)
    need = 100 * bp / C  # % gain swing needed, frame by frame
    out = {"need_p50": float(np.percentile(np.abs(need), 50)),
           "need_p90": float(np.percentile(np.abs(need), 90)),
           "need_p99": float(np.percentile(np.abs(need), 99))}
    base = sensor_view(C, fps)
    out["inband_rms_pct"] = float(np.std(bandpass_fft(base, FS, *BAND)) / base.mean() * 100)
    for cap in caps:
        g = 1 - np.clip(need, -cap, cap) / 100
        y = sensor_view(C * g, fps)
        out[f"left_rms_pct_cap{cap}"] = float(np.std(bandpass_fft(y, FS, *BAND)) / y.mean() * 100)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clip", action="append", default=[], help="source clip(s) for content/precoding stats")
    ap.add_argument("--trials", default="", help="glob of reference-pass trial folders (no beacon)")
    ap.add_argument("--fps", type=float, default=30.0)
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    report: dict = {"clips": {}, "passes": []}

    lumas: dict[str, np.ndarray] = {}
    for clip in args.clip:
        luma = measure_luma(clip, args.fps)
        lumas[Path(clip).name] = luma
        r = precoding(luma, args.fps)
        r["mean_luma"] = float(luma.mean())
        report["clips"][Path(clip).name] = r
        print(f"\n[{Path(clip).name}] mean linear luma {luma.mean():.3f}, "
              f"in-band content (0.2–2.7 Hz, ideal sensor) {r['inband_rms_pct']:.2f} % RMS")
        print(f"  pre-cancellation swing needed: median {r['need_p50']:.1f} %, p90 {r['need_p90']:.1f} %, p99 {r['need_p99']:.1f} %")
        print("  in-band content left with swing capped at 3/5/10 %: "
              + ", ".join(f"{r[f'left_rms_pct_cap{c}']:.2f} %" for c in (3, 5, 10)))

    for d in sorted(glob.glob(args.trials)) if args.trials else []:
        tj = json.loads(Path(d, "trial.json").read_text())
        a = np.genfromtxt(Path(d, "samples.csv"), delimiter=",", names=True)
        dur = tj["video"]["video"]["duration_s"]
        src = Path(tj["video"]["source"]["path"].replace("\\", "/")).name
        start = float(tj["video"]["source"].get("start_s") or 0.0)
        t_abs = a["host_ts_s"]
        x = a["raw_lux"].astype(float)
        row = {"trial": Path(d).name, "distance_cm": tj["conditions"].get("distance_cm"),
               "duration_s": dur, "lux_mean": float(x.mean())}
        m = (a["t_rel_s"] >= 0) & (a["t_rel_s"] <= dur)
        xr = 100 * (x[m] - x[m].mean()) / x[m].mean()
        f, P = welch(xr, FS)
        row["raw_inband_rms_pct"] = math.sqrt(band_power(f, P, *BAND))
        if src in lumas:
            ref = lumas[src][int(start * args.fps): int((start + dur) * args.fps)]
            al = align(t_abs, x, ref, args.fps, tj.get("start_ts"))
            if al:
                c = compensate(t_abs, x, ref, args.fps, al["shift_ts"], al["smoothing_s"])
                g = c["g_pct"]
                f2, N = welch(g, FS)
                row.update(r2=al["r2"], resid_rms_pct=float(np.std(g)),
                           resid_inband_rms_pct=math.sqrt(band_power(f2, N, *BAND)),
                           quant_floor_pct=100 * (1 / math.sqrt(12)) / float(x.mean()))
                row["capacity_bps"] = {a: capacity(f2, N, a, *BAND) for a in (3, 6, 10)}
                row["psd_pct2_per_hz"] = {str(q): float(np.interp(q, f2, N)) for q in (0.3, 0.5, 1.0, 1.5, 2.0, 2.5)}
        report["passes"].append(row)
        cap = row.get("capacity_bps", {})
        print(f"\n[{row['trial'][:45]}] {row['distance_cm']} cm, {row['lux_mean']:.0f} lux: raw in-band "
              f"{row['raw_inband_rms_pct']:.1f} %; after content-sync r²={row.get('r2', float('nan')):.3f}, "
              f"residual in-band {row.get('resid_inband_rms_pct', float('nan')):.2f} % "
              f"(quantization floor {row.get('quant_floor_pct', float('nan')):.2f} %)")
        if cap:
            print("  residual PSD %²/Hz @ " + ", ".join(f"{k} Hz {v:.2f}" for k, v in row["psd_pct2_per_hz"].items()))
            print("  Shannon capacity vs this noise: " + ", ".join(f"{k} % → {v:.2f} bit/s" for k, v in cap.items()))
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
