"""Slide-ready figures from Beacon Lab trials (physical-condition sweeps).

Reads the saved trials directly (``experiments/results/trials/*/trial.json``),
so the web app does not need to be running.

Examples::

    # SNR + ID success vs distance for one campaign (campaign id from the web app)
    uv run python experiments/code/plot_conditions.py --campaign 20261113-101500_ab12 --x distance_cm

    # several campaigns on one figure, one curve per amplitude
    uv run python experiments/code/plot_conditions.py --campaign A --campaign B --x angle_deg --series amplitude_pct

    # raw lux trace of one trial with the frame layout shaded ("what the sensor sees")
    uv run python experiments/code/plot_conditions.py --trace 20261113-101702_beacon_xxx

Figures are written to ``experiments/results/figures/`` (PNG, 200 dpi).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from beacon.protocol import BeaconConfig  # noqa: E402
from web_app.beacon_service import BeaconLab  # noqa: E402
from web_app.config import RESULTS_DIR, TRIALS_DIR  # noqa: E402

FIG_DIR = RESULTS_DIR / "figures"
COLORS = ["#2563eb", "#ea580c", "#16a34a", "#dc2626", "#7c3aed", "#0891b2"]
LABELS = {
    "distance_cm": "Phone–screen distance (cm)",
    "angle_deg": "Horizontal angle of the phone vs. screen normal (°)",
    "flashlight_level": "Flashlight level (0 = off)",
    "screen_brightness_pct": "Screen brightness (%)",
    "amplitude_pct": "Beacon amplitude (%)",
    "ambient_lux": "Ambient light (lux)",
    "source": "Source content",
    "slot_s": "FSK slot length (s)",
}


def load_rows(campaigns: list[str], input_source: str | None) -> list[dict]:
    rows = []
    for p in sorted(TRIALS_DIR.glob("*/trial.json")):
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("status") != "done" or rec.get("variant") == "reference":
            continue  # baseline passes carry no decoding outcome
        if campaigns and rec.get("campaign_id") not in campaigns:
            continue
        row = BeaconLab._row(rec)
        if input_source and row.get("input_source") != input_source:
            continue
        rows.append(row)
    return rows


def _x_value(row: dict, x: str):
    v = row.get(x, row.get(f"cond_{x}"))
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v


def group(rows: list[dict], x: str, series: str | None) -> dict:
    out: dict = {}
    for r in rows:
        xv = _x_value(r, x)
        if xv is None:
            continue
        out.setdefault(r.get(series) if series else None, {}).setdefault(xv, []).append(r)
    return out


def _stat(items: list[dict], key: str):
    vals = [float(it[key]) for it in items if isinstance(it.get(key), (int, float))
            and not isinstance(it.get(key), bool)]
    return (np.mean(vals), np.std(vals), len(vals)) if vals else (np.nan, np.nan, 0)


def _rate(items: list[dict], key: str):
    # a completed trial with no decoded ID (e.g. no LOCK found) counts as a failure
    vals = [bool(it.get(key)) for it in items]
    return (np.mean(vals), len(vals)) if vals else (np.nan, 0)


def plot_sweep(rows: list[dict], x: str, series: str | None, title: str, out: Path) -> None:
    groups = group(rows, x, series)
    if not groups:
        raise SystemExit(f"No completed trial with a value for '{x}'")
    # the video-aware (informed) decoder only matters on real content: draw its
    # success curve when at least one trial produced an informed result
    has_informed = any(r.get("informed_correct") is not None for r in rows)
    # same for the measured-baseline decoder (needs recorded baseline passes)
    has_measured = any(r.get("measured_correct") is not None for r in rows)
    fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(15, 4.4))
    for i, (s, by_x) in enumerate(sorted(groups.items(), key=lambda kv: (0, kv[0], "") if isinstance(kv[0], (int, float)) else (1, 0, str(kv[0])))):
        xs = sorted(by_x)
        color = COLORS[i % len(COLORS)]
        lab = f"{series} = {s}" if series else None
        snr = [_stat(by_x[v], "snr_db") for v in xs]
        ax1.errorbar(xs, [m for m, _, _ in snr], yerr=[sd for _, sd, _ in snr], marker="o",
                     capsize=4, color=color, label=lab)
        sig = [_stat(by_x[v], "signal_lux") for v in xs]
        noi = [_stat(by_x[v], "noise_lux") for v in xs]
        ax2.errorbar(xs, [m for m, _, _ in sig], yerr=[sd for _, sd, _ in sig], marker="o",
                     capsize=4, color=color, label=f"signal{'' if not lab else ' · ' + lab}")
        ax2.plot(xs, [m for m, _, _ in noi], "--", marker="x", color=color, alpha=0.7,
                 label=f"noise{'' if not lab else ' · ' + lab}")
        known = [_rate(by_x[v], "known_correct") for v in xs]
        lock = [_rate(by_x[v], "lock_correct") for v in xs]
        ax3.plot(xs, [m for m, _ in known], marker="o", color=color,
                 label=f"blind, known start{'' if not lab else ' · ' + lab}")
        ax3.plot(xs, [m for m, _ in lock], ":", marker="s", color=color,
                 label=f"blind, autonomous LOCK{'' if not lab else ' · ' + lab}")
        if has_informed:
            inf = [_rate(by_x[v], "informed_correct") for v in xs]
            ax3.plot(xs, [m for m, _ in inf], "-.", marker="D", color=color,
                     label=f"video-aware (content sync){'' if not lab else ' · ' + lab}")
        if has_measured:
            mea = [_rate(by_x[v], "measured_correct") for v in xs]
            ax3.plot(xs, [m for m, _ in mea], "--", marker="^", color=color,
                     label=f"measured baseline{'' if not lab else ' · ' + lab}")
        for v, (_, n) in zip(xs, known, strict=True):
            ax3.annotate(f"n={n}", (v, 1.02), ha="center", fontsize=7, color="#64748b")
    xl = LABELS.get(x, x)
    ax1.axhline(0, color="#94a3b8", lw=0.8)
    ax1.set(xlabel=xl, ylabel="SNR (dB)", title="Received beacon SNR")
    ax2.set(xlabel=xl, ylabel="lux", title="Beacon amplitude vs. noise floor")
    ax3.set(xlabel=xl, ylabel="ID success rate", title="ID decoding", ylim=(-0.05, 1.12))
    for ax in (ax1, ax2, ax3):
        ax.grid(alpha=0.3)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(fontsize=8)
    fig.suptitle(title, fontsize=13, fontweight="bold")
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=200)
    print(f"saved {out}")


def plot_trace(trial_id: str, out: Path) -> None:
    folder = TRIALS_DIR / trial_id
    rec = json.loads((folder / "trial.json").read_text(encoding="utf-8"))
    data = np.genfromtxt(folder / "samples.csv", delimiter=",", names=True)
    t, lux = data["t_rel_s"], data["raw_lux"]
    cfg = BeaconConfig.from_dict(rec["config"])
    fig, ax = plt.subplots(figsize=(14, 4))
    shade = {"lock": "#fde68a", "gap": "#e2e8f0", "data": "#bfdbfe", "check": "#ddd6fe"}
    for r in range(cfg.repeats):
        f0 = r * cfg.frame_s
        for seg in cfg.segments(rec["beacon_id"]):
            if seg.kind in shade:
                ax.axvspan(f0 + seg.start, f0 + seg.end, color=shade[seg.kind], alpha=0.6, lw=0)
    ax.plot(t, lux, ".-", ms=3, lw=0.8, color="#0f172a")
    cond = rec.get("conditions") or {}
    desc = ", ".join(f"{k}={v}" for k, v in cond.items() if v not in ("", None) and k != "notes")
    row = BeaconLab._row(rec)
    ax.set(xlabel="time since playback start (s)", ylabel="raw lux",
           title=f"ALS capture · ID {rec['beacon_id']} · {cfg.scheme.upper()} {cfg.amplitude * 100:g}% · "
                 f"decoded {row.get('known_id')} ({'OK' if row.get('known_correct') else 'FAIL'}) · {desc}")
    ax.grid(alpha=0.3)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c, alpha=0.6) for c in shade.values()]
    ax.legend(handles, ["LOCK preamble", "gap (noise)", "data units", "checksum"], fontsize=8,
              loc="lower right")
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=200)
    print(f"saved {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--campaign", action="append", default=[], help="campaign id (repeatable)")
    ap.add_argument("--x", default="distance_cm", help="x axis column (default distance_cm)")
    ap.add_argument("--series", default=None, help="one curve per value of this column")
    ap.add_argument("--input", default="device", help="device | mock | all (default device)")
    ap.add_argument("--title", default=None)
    ap.add_argument("--trace", default=None, help="plot the raw trace of this trial id instead")
    ap.add_argument("--out", default=None, help="output PNG path")
    args = ap.parse_args()

    if args.trace:
        plot_trace(args.trace, Path(args.out) if args.out else FIG_DIR / f"trace_{args.trace}.png")
        return
    rows = load_rows(args.campaign, None if args.input == "all" else args.input)
    print(f"{len(rows)} completed trial(s)")
    title = args.title or f"Beacon reception vs. {LABELS.get(args.x, args.x).split(' (')[0].lower()}"
    out = Path(args.out) if args.out else FIG_DIR / f"sweep_{args.x}{'_by_' + args.series if args.series else ''}.png"
    plot_sweep(rows, args.x, args.series, title, out)


if __name__ == "__main__":
    main()
