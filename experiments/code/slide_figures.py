"""Presentation figures for the project update (large fonts, deck colors).

    uv run python experiments/code/slide_figures.py

Reads the saved trials (E1-E3) and the live ceiling-lamp capture, writes PNGs to
``docs/figures/slides/``.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from beacon.protocol import BeaconConfig  # noqa: E402
from web_app.beacon_service import BeaconLab  # noqa: E402
from web_app.config import RESULTS_DIR, TRIALS_DIR  # noqa: E402

OUT = ROOT / "docs" / "figures" / "slides"
E1, E2, E3 = "20261113-122624_acde", "20261113-134618_9883", "20261113-143345_3434"
LAMP_CSV = RESULTS_DIR / "ambient" / "ceiling_lamp_live_stream_20261113.csv"

NAVY = "#004187"
INK = "#0F172A"
MUTED = "#64748B"
GRID = "#E2E8F0"
RED = "#C2410C"
AMP_COLORS = {1: "#94A3B8", 3: "#004187", 5: "#2E7DD7", 10: "#7FB3EA"}

plt.rcParams.update({
    "font.family": "Arial", "font.size": 15, "axes.edgecolor": MUTED, "axes.labelcolor": INK,
    "xtick.color": INK, "ytick.color": INK, "axes.spines.top": False, "axes.spines.right": False,
    "savefig.facecolor": "white", "figure.facecolor": "white", "axes.titleweight": "bold",
})


def rows(campaign):
    out = []
    for p in sorted(TRIALS_DIR.glob("*/trial.json")):
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("campaign_id") == campaign and rec.get("status") == "done":
            out.append(BeaconLab._row(rec))
    return out


def marker_for(items):
    """Filled = every trial decoded autonomously (LOCK); hollow = start known only; x = failed."""
    if all(r["lock_correct"] for r in items):
        return "o", "full"
    if all(r["known_correct"] for r in items):
        return "o", "none"
    return "X", "full"


def legend_handles(color=INK):
    return [Line2D([], [], marker="o", ls="", color=color, ms=9, label="ID decoded autonomously"),
            Line2D([], [], marker="o", ls="", color=color, mfc="white", ms=9, label="ID decoded, start known"),
            Line2D([], [], marker="X", ls="", color=RED, ms=10, label="ID wrong")]


def save(fig, name):
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / f"{name}.png", dpi=170, bbox_inches="tight")
    plt.close(fig)
    print("saved", OUT / f"{name}.png")


def r_eq(diag_in):
    d = diag_in * 2.54
    return math.sqrt((d * 16 / math.hypot(16, 9)) * (d * 9 / math.hypot(16, 9)) / math.pi)


# ------------------------------------------------------------------ figures
def fig_trace():
    """What the sensor sees: one E1 trial (2 cm, 10 %), with the frame layout."""
    rec_dir = next(p for p in sorted(TRIALS_DIR.iterdir())
                   if (p / "trial.json").exists()
                   and json.loads((p / "trial.json").read_text(encoding="utf-8")).get("campaign_id") == E1
                   and json.loads((p / "trial.json").read_text(encoding="utf-8"))["point"] == {"amplitude_pct": 10, "distance_cm": 2})
    rec = json.loads((rec_dir / "trial.json").read_text(encoding="utf-8"))
    d = np.genfromtxt(rec_dir / "samples.csv", delimiter=",", names=True)
    t, x = d["t_rel_s"], d["raw_lux"]
    cfg = BeaconConfig.from_dict(rec["config"])
    fig = plt.figure(figsize=(12, 4.6))
    gs = fig.add_gridspec(2, 2, height_ratios=[0.55, 2], hspace=0.55, wspace=0.18)
    strip = fig.add_subplot(gs[0, :])
    shade = {"lead": "#F1F5F9", "lock": "#FDE68A", "gap": "#F1F5F9", "data": "#DBEAFE",
             "check": "#E9D5FF", "tail": "#F1F5F9"}
    units = cfg.encode(rec["beacon_id"])
    for seg in cfg.segments(rec["beacon_id"]):
        strip.axvspan(seg.start, seg.end, color=shade.get(seg.kind, "#F1F5F9"), lw=0)
        strip.axvline(seg.start, color="white", lw=2)
        if seg.kind == "lock":
            label = "LOCK"
        elif seg.kind in ("data", "check"):
            label = f"{'checksum' if seg.kind == 'check' else 'symbol'} {cfg.freqs[units[seg.index]]:g} Hz"
        else:
            continue
        strip.text((seg.start + seg.end) / 2, 0.5, label, ha="center", va="center", fontsize=12, color=INK)
    strip.set_xlim(0, cfg.total_s)
    strip.set_yticks([])
    strip.spines[["left"]].set_visible(False)
    strip.set_xlabel("one 113 s frame = 8-bit ID (2 bits per 20 s symbol) + checksum", fontsize=12)
    zooms = [(1.4, 13.0), (0.5, 73.0)]
    for i, (f, t0) in enumerate(zooms):
        ax = fig.add_subplot(gs[1, i])
        m = (t >= t0) & (t < t0 + 8)
        ax.plot(t[m] - t0, x[m], color=NAVY, lw=1.6, marker="o", ms=4)
        ax.set_title(f"symbol at {f:g} Hz (8 s)", loc="left", fontsize=14, color=INK)
        ax.set_xlabel("time (s)")
        if i == 0:
            ax.set_ylabel("sensor (lux)")
        ax.grid(color=GRID)
    save(fig, "trace_frame")


def fig_e1():
    data = rows(E1)
    R = r_eq(14)
    fig, ax = plt.subplots(figsize=(8.2, 4.6))
    for amp in (1, 3, 5, 10):
        pts = sorted([r for r in data if r["amplitude_pct"] == amp], key=lambda r: r["distance_cm"])
        xs = [r["distance_cm"] for r in pts]
        ys = [r["snr_db"] for r in pts]
        ax.plot(xs, ys, color=AMP_COLORS[amp], lw=2.4, zorder=2)
        for r in pts:
            mk, fill = marker_for([r])
            color = RED if mk == "X" else AMP_COLORS[amp]
            ax.plot(r["distance_cm"], r["snr_db"], marker=mk, ms=10 if mk == "X" else 9, color=color,
                    mfc=color if fill == "full" else "white", mew=2, zorder=3)
    ax.axhline(0, color=MUTED, lw=1, ls="--")
    ax.set_xlabel("phone–screen distance (cm), 14\" laptop")
    ax.set_ylabel("received SNR (dB)")
    ax.set_xlim(0, 84)
    ax.grid(color=GRID)
    top = ax.secondary_xaxis("top")
    scen = [(70 * R / r_eq(27), '27" monitor\n@ 70 cm'), (250 * R / r_eq(65), '65" TV\n@ 2.5 m'),
            (350 * R / r_eq(65), '65" TV\n@ 3.5 m')]
    top.set_xticks([s for s, _ in scen])
    top.set_xticklabels([n for _, n in scen], fontsize=11, color=NAVY)
    top.tick_params(length=4, color=NAVY)
    leg1 = ax.legend(handles=legend_handles(), loc="lower left", fontsize=11, frameon=False)
    ax.add_artist(leg1)
    ax.legend(handles=[Line2D([], [], color=AMP_COLORS[a], lw=3, label=f"{a} % modulation") for a in (1, 3, 5, 10)],
              loc="lower right", fontsize=11, frameon=False, ncol=2)
    ax.set_ylim(-12, 31)
    save(fig, "e1_distance")


def fig_e2_e3():
    e2, e3 = rows(E2), rows(E3)
    fig, (a, b) = plt.subplots(1, 2, figsize=(12, 4.3), gridspec_kw={"wspace": 0.28})
    # E2: angle
    angles = sorted({r["angle_deg"] for r in e2 if r["angle_deg"] >= 0})
    ys = [np.mean([r["snr_db"] for r in e2 if r["angle_deg"] == ang]) for ang in angles]
    a.plot(angles, ys, color=NAVY, lw=2.4)
    for ang, y in zip(angles, ys, strict=True):
        items = [r for r in e2 if r["angle_deg"] == ang]
        mk, fill = marker_for(items)
        c = RED if mk == "X" else NAVY
        a.plot(ang, y, marker=mk, ms=10, color=c, mfc=c if fill == "full" else "white", mew=2)
    neg = [r for r in e2 if r["angle_deg"] == -45]
    a.plot(45, np.mean([r["snr_db"] for r in neg]), marker="D", ms=8, color=MUTED, mfc="white", mew=2)
    a.annotate("−45° (other side)", (45, np.mean([r["snr_db"] for r in neg])), xytext=(47, 21),
               fontsize=11, color=MUTED, arrowprops=dict(arrowstyle="-", color=MUTED))
    a.axhline(0, color=MUTED, lw=1, ls="--")
    a.set_xticks(angles)
    a.set_xlabel("horizontal angle (°)  ·  30 cm, 3 %")
    a.set_ylabel("received SNR (dB)")
    a.set_title("Angle", loc="left", color=INK)
    a.grid(color=GRID)
    # E3: flashlight
    levels = sorted({r["flashlight_level"] for r in e3})
    ys = [np.mean([r["snr_db"] for r in e3 if r["flashlight_level"] == lv]) for lv in levels]
    lux = [np.mean([r["lux_mean"] for r in e3 if r["flashlight_level"] == lv]) for lv in levels]
    b.plot(levels, ys, color=NAVY, lw=2.4)
    for lv, y, lx in zip(levels, ys, lux, strict=True):
        items = [r for r in e3 if r["flashlight_level"] == lv]
        mk, fill = marker_for(items)
        b.plot(lv, y, marker=mk, ms=10, color=NAVY, mfc=NAVY if fill == "full" else "white", mew=2)
        b.text(lv, 2.0, f"{lx:.0f} lux", ha="center", fontsize=11, color=MUTED)
    b.set_ylim(0, 25)
    a.set_ylim(-27, 25)
    b.set_xlim(-0.45, 4.45)
    b.set_xticks(levels)
    b.set_xticklabels(["off", "1", "2", "3", "4"])
    b.set_xlabel("iPhone flashlight level  ·  30 cm, 3 %")
    b.set_title("Steady ambient light", loc="left", color=INK)
    b.grid(color=GRID)
    a.legend(handles=legend_handles(), loc="lower left", fontsize=10.5, frameon=False)
    save(fig, "e2_e3_angle_light")


def fig_lamp():
    d = np.genfromtxt(LAMP_CSV, delimiter=",", names=True)
    t = d["host_ts_s"] - d["host_ts_s"][0]
    x = d["raw_lux"].astype(float)
    grid = np.arange(0.05, 2.78, 0.005)

    def spec(tt, xx):
        tt = tt - tt.mean()
        out = []
        for f in grid:
            A = np.column_stack([np.ones_like(tt), tt, np.sin(2 * np.pi * f * tt), np.cos(2 * np.pi * f * tt)])
            c, *_ = np.linalg.lstsq(A, xx, rcond=None)
            out.append(np.hypot(c[2], c[3]))
        return np.array(out)

    fig, (a, b) = plt.subplots(1, 2, figsize=(12, 4.0), gridspec_kw={"width_ratios": [1, 1.25], "wspace": 0.25})
    m = (t >= 420) & (t < 432)
    a.plot(t[m] - 420, x[m], color=RED, lw=1.8, marker=".", ms=6)
    a.set_xlabel("time (s)")
    a.set_ylabel("sensor (lux)")
    a.set_title("Lamp on: ±9 lux oscillation", loc="left", color=INK)
    a.grid(color=GRID)
    for f in (0.5, 0.8, 1.1, 1.4):
        b.axvspan(f - 0.03, f + 0.03, color="#DBEAFE", lw=0)
    b.axvspan(0.97, 1.03, color="#FDE68A", lw=0)
    m_on = (t >= 405) & (t < 540)
    m_off = (t >= 0) & (t < 65)
    b.plot(grid, spec(t[m_on], x[m_on]), color=RED, lw=1.8, label="ceiling lamp on (~150 lux)")
    b.plot(grid, spec(t[m_off], x[m_off]), color="#16A34A", lw=1.8, label="lamp off (~19 lux)")
    b.axhline(1.5, color=NAVY, ls="--", lw=1.4)
    b.text(2.05, 1.75, "1 % beacon at 150 lux", color=NAVY, fontsize=11)
    b.set_xlabel("frequency (Hz)")
    b.set_ylabel("amplitude (lux)")
    b.set_title("Spectrum: peaks on our tones", loc="left", color=INK)
    hs, _ = b.get_legend_handles_labels()
    b.legend(handles=hs + [Patch(color="#DBEAFE", label="FSK tones"), Patch(color="#FDE68A", label="LOCK tone")],
             loc="upper right", fontsize=11, frameon=False)
    b.grid(color=GRID)
    save(fig, "lamp_flicker")


def fig_scaling():
    """Share of a screen's light reaching the sensor vs distance, for three screen sizes.

    On-axis irradiance from a Lambertian disk of radius R at distance d is
    E = pi * L * R^2 / (R^2 + d^2): the same d / R gives the same share of the
    light, so lab distances on the laptop map to real screens.
    """
    screens = [('14" laptop (lab)', r_eq(14) / 100, "#94A3B8"),
               ('65" TV', r_eq(65) / 100, "#2E7DD7"),
               ("6 × 3 m ad screen", math.sqrt(18 / math.pi), NAVY)]
    d = np.logspace(-1.3, math.log10(60), 600)
    fig, ax = plt.subplots(figsize=(6.6, 4.3))
    lab_r = screens[0][1]
    levels = [(0.75, "3 % beacon decoded (lab: 75 cm)", NAVY), (0.20, "1 % beacon decoded (lab: 20 cm)", MUTED)]
    for name, R, color in screens:
        ax.plot(d, 100 * R**2 / (R**2 + d**2), color=color, lw=2.6, label=name)
    for d_lab, text, color in levels:
        y = 100 * lab_r**2 / (lab_r**2 + d_lab**2)
        ax.axhline(y, color=color, ls="--", lw=1.2)
        ax.text(0.052, y * 1.12, f"{text}: {y:.0f} % of the light", color=color, fontsize=11.5,
                bbox=dict(facecolor="white", edgecolor="none", pad=1.0), zorder=4)
        for _, R, c in screens:
            ax.plot([d_lab * R / lab_r], [y], "o", color=c, ms=8, zorder=5,
                    mfc=c if color == NAVY else "white", mew=2)
    for _, R, c in screens:
        D = 0.75 * R / lab_r
        ax.annotate(f"{D:.2g} m" if D < 10 else f"{D:.0f} m", (D, 100 * lab_r**2 / (lab_r**2 + 0.75**2)),
                    xytext=(-8, -20), textcoords="offset points", ha="right", color=c, fontsize=13,
                    fontweight="bold")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlim(0.05, 60)
    ax.set_ylim(0.8, 130)
    ax.set_xticks([0.1, 0.3, 1, 3, 10, 30])
    ax.set_xticklabels(["0.1", "0.3", "1", "3", "10", "30"])
    ax.set_yticks([1, 3, 10, 30, 100])
    ax.set_yticklabels(["1 %", "3 %", "10 %", "30 %", "100 %"])
    ax.set_xlabel("distance from the screen (m)")
    ax.set_ylabel("light reaching the sensor")
    ax.grid(color=GRID, which="major")
    ax.legend(loc="upper right", fontsize=11.5, frameon=False, handlelength=1.4)
    save(fig, "light_scaling")


if __name__ == "__main__":
    fig_scaling()
    fig_trace()
    fig_e1()
    fig_e2_e3()
    fig_lamp()
