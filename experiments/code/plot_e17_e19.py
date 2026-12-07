"""Figure for the 2026-12-07 batch: success per clip, fixed vs adaptive beacon, 35 and 55 cm.

Reads experiments/results/E17_E19_results.csv (written by summarize_campaigns.py)
and plots the content-sync decoder's checksum-validated success rate.

    .venv/Scripts/python.exe experiments/code/plot_e17_e19.py
"""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
CSV = ROOT / "experiments" / "results" / "E17_E19_results.csv"
OUT = ROOT / "experiments" / "results" / "figures" / "E17_E19_adaptive_vs_fixed.png"

CLIPS = [  # brightest to darkest
    ("clip_bright_big_buck_bunny.mp4", "Bright\n(BBB @56 s)"),
    ("bbb_3min.mp4", "BBB 3 min"),
    ("clip_static_sintel.mp4", "Static\n(Sintel)"),
    ("clip_fastcut_elephants_dream.mp4", "Fast cuts\n(Elephants Dream)"),
    ("clip_dark_tears_of_steel.mp4", "Dark\n(Tears of Steel)"),
]
SERIES = [  # (campaign name prefix, label, color)
    ("E19", "Fixed 3 %, PN (control)", "#9ca3af"),
    ("E17", "Adaptive, PN", "#257de0"),
    ("E18", "Adaptive, 4-FSK high tones", "#f47230"),
]


def load() -> dict:
    data = {}
    with CSV.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["method"] != "informed":
                continue
            exp = r["campaign"].split()[0]
            data[(exp, r["source"], int(float(r["distance_cm"])))] = (int(r["id_ok_checksum"]), int(r["n"]))
    return data


def main() -> None:
    data = load()
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8), sharey=True)
    w = 0.26
    for ax, dist in zip(axes, (35, 55)):
        for j, (exp, label, color) in enumerate(SERIES):
            for i, (src, _) in enumerate(CLIPS):
                k, n = data.get((exp, src, dist), (0, 0))
                x = i + (j - 1) * (w + 0.02)
                h = k / n if n else 0
                ax.bar(x, max(h, 0.008), w, color=color, label=label if i == 0 else None)
                ax.text(x, h + 0.02, f"{k}/{n}", ha="center", va="bottom", fontsize=8, color="#191919")
        tot = []
        for exp, label, _ in SERIES:
            ks = [data.get((exp, s, dist), (0, 0)) for s, _ in CLIPS]
            tot.append(f"{label.split(',')[0] if exp == 'E19' else exp} {sum(k for k, _ in ks)}/{sum(n for _, n in ks)}")
        ax.set_title(f"{dist} cm   ·   " + ",  ".join(tot), fontsize=10, color="#191919", loc="left")
        ax.set_xticks(range(len(CLIPS)), [c for _, c in CLIPS], fontsize=9)
        ax.set_ylim(0, 1.12)
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color="#e5e5e5", linewidth=0.8)
        ax.set_axisbelow(True)
    axes[0].set_ylabel("Success (right ID + checksum)", color="#666666")
    axes[0].yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    fig.legend(*axes[0].get_legend_handles_labels(), frameon=False, fontsize=9, ncol=3, loc="upper right")
    fig.suptitle("Adaptive beacon vs fixed 3 % on five real clips (content-sync decoder)", x=0.01, ha="left", fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, dpi=150)
    print(OUT)


if __name__ == "__main__":
    main()
