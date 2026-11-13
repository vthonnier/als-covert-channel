"""Schematics of the experimental setups (for the project update slides).

    uv run python experiments/code/draw_setups.py

Writes PNG (200 dpi) and SVG files to ``docs/figures/``:

* ``setup_bench``  -- common bench: laptop playing the beacon, phone ALS over adb
* ``setup_E1_distance`` -- distance sweep + equivalence with real screens
* ``setup_E2_angle``    -- tilt sweep around the sensor
* ``setup_E3_ambient``  -- iPhone flashlight as controlled ambient light

Drawings are schematic (not to scale) except the model curve of E1.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import patches  # noqa: E402
from matplotlib.transforms import Affine2D  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "docs" / "figures"

INK = "#0f172a"
MUTED = "#64748b"
BEZEL = "#1e293b"
SCREEN = "#d4d4d8"  # the uniform gray beacon video
GLOW = "#facc15"
PHONE = "#334155"
ALS = "#f97316"
BLUE = "#2563eb"
ORANGE = "#ea580c"
GREEN = "#16a34a"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 13, "axes.edgecolor": INK,
    "savefig.facecolor": "white", "figure.facecolor": "white",
})

LAPTOP_DIAG_IN = 14.0


def r_eq(diag_in: float) -> float:
    """Radius (cm) of the disk with the same area as a 16:9 screen."""
    d = diag_in * 2.54
    w, h = d * 16 / math.hypot(16, 9), d * 9 / math.hypot(16, 9)
    return math.sqrt(w * h / math.pi)


# ------------------------------------------------------------------ helpers
def blank(ax, xlim, ylim):
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.set_aspect("equal")
    ax.axis("off")


def screen_side(ax, x=0.0, half=9.0, label=True):
    """Laptop screen seen from the side, emitting toward +x."""
    ax.add_patch(patches.Rectangle((x - 1.4, -half - 0.6), 1.4, 2 * half + 1.2, color=BEZEL, zorder=3))
    ax.add_patch(patches.Rectangle((x - 0.35, -half), 0.35, 2 * half, color=SCREEN, zorder=4))
    # hinge + keyboard base
    ax.add_patch(patches.Rectangle((x - 1.4, -half - 1.6), 13, 1.0, color="#475569", zorder=2))
    if label:
        ax.text(x - 0.7, half + 1.2, "screen", ha="center", va="bottom", fontsize=13, color=INK)


def phone_side(ax, x, angle=0.0, alpha=1.0, als_label=True, z=5, label_xy=None):
    """Phone standing in front of the screen, front face (ALS) toward -x.

    The ALS is the pivot (x, 0); ``angle`` tilts the phone around it (degrees).
    """
    tr = Affine2D().rotate_deg_around(x, 0.0, angle) + ax.transData
    body = patches.FancyBboxPatch((x, -11.0), 0.9, 14.0, boxstyle="round,pad=0,rounding_size=0.35",
                                  color=PHONE, alpha=alpha, transform=tr, zorder=z)
    ax.add_patch(body)
    ax.add_patch(patches.Circle((x, 0.0), 0.45, color=ALS, alpha=alpha, transform=tr, zorder=z + 1))
    if als_label:
        ax.annotate("light sensor", (x + 0.2, 0.3),
                    xytext=label_xy or (x + 4.5, 5.5),
                    fontsize=13, color=ALS, arrowprops=dict(arrowstyle="-", color=ALS, lw=1),
                    zorder=10)


def rays(ax, x0, x1, half=9.0, n=7, color=GLOW, alpha=0.55):
    for y in np.linspace(-half * 0.9, half * 0.9, n):
        ax.plot([x0, x1], [y, 0.0], color=color, lw=1.6, alpha=alpha, zorder=1)


def dim(ax, x0, x1, y, text, color=INK, fs=13):
    ax.annotate("", (x0, y), (x1, y), arrowprops=dict(arrowstyle="<->", color=color, lw=1.6))
    ax.text((x0 + x1) / 2, y - 0.7, text, ha="center", va="top", fontsize=fs, color=color, fontweight="bold")



# --slides: title-free versions (the slide carries the title), E1 without its model
# curve, written as docs/figures/slides/schem_*.png
SLIDE_MODE = "--slides" in sys.argv


def save(fig, name):
    if SLIDE_MODE:
        out = OUT / "slides"
        out.mkdir(parents=True, exist_ok=True)
        fig.savefig(out / f"schem_{name.removeprefix('setup_')}.png", dpi=170, bbox_inches="tight")
        plt.close(fig)
        print(f"saved {out}/schem_{name.removeprefix('setup_')}.png")
        return
    OUT.mkdir(parents=True, exist_ok=True)
    for ext in ("png", "svg"):
        fig.savefig(OUT / f"{name}.{ext}", dpi=200, bbox_inches="tight")
    plt.close(fig)
    print(f"saved {OUT / name}.png/.svg")


# ------------------------------------------------------------------ figures
def title(ax, text):
    if SLIDE_MODE:
        return
    ax.set_title(text, fontsize=16, fontweight="bold", color=INK, loc="left")


def bench():
    fig, ax = plt.subplots(figsize=(10, 6))
    blank(ax, (-12, 26), (-15, 13))
    screen_side(ax)
    rays(ax, 0.0, 8.0)
    phone_side(ax, 8.0, label_xy=(11.5, 5.0))
    dim(ax, 0.0, 8.0, -12.6, "d")
    ins = ax.inset_axes([0.0, 0.35, 0.22, 0.18])
    tt = np.linspace(0, 6, 400)
    ins.plot(tt, np.sin(2 * np.pi * 0.8 * tt), color=BLUE, lw=2)
    ins.axis("off")
    ins.set_title("brightness ± 1–10 %", fontsize=12, color=BLUE)
    title(ax, "Setup")
    save(fig, "setup_bench")


def e1_distance():
    if SLIDE_MODE:
        fig, ax = plt.subplots(figsize=(7, 6))
    else:
        fig, (ax, bx) = plt.subplots(1, 2, figsize=(14, 5.8), gridspec_kw={"width_ratios": [1, 1]})
    blank(ax, (-6, 22), (-15, 13))
    screen_side(ax)
    rays(ax, 0.0, 16.0)
    phone_side(ax, 16.0, label_xy=(12.5, 7.5))
    dim(ax, 0.0, 16.0, -12.6, "d = 2 → 75 cm")
    title(ax, "E1 · Distance × amplitude (1, 3, 5, 10 %)")
    if SLIDE_MODE:
        save(fig, "setup_E1_distance")
        return

    R = r_eq(LAPTOP_DIAG_IN)
    d = np.linspace(0, 85, 400)
    bx.plot(d, 100 * R**2 / (R**2 + d**2), color=BLUE, lw=2.5)
    tested = np.array([2, 5, 10, 20, 35, 55, 75])
    bx.scatter(tested, 100 * R**2 / (R**2 + tested**2), color=BLUE, zorder=5, s=45)
    scen = [('27" monitor @ 70 cm', 27, 70, (40, 34)), ('65" TV @ 2.5 m', 65, 250, (52, 22)),
            ('55" TV @ 2.5 m', 55, 250, (62, 13))]
    for name, inch, D, xy in scen:
        dl = D * R / r_eq(inch)
        y = 100 * R**2 / (R**2 + dl**2)
        bx.scatter([dl], [y], marker="D", s=70, color=ORANGE, zorder=6)
        bx.annotate(name, (dl, y), xytext=xy, fontsize=12, color=ORANGE,
                    arrowprops=dict(arrowstyle="-", color=ORANGE, lw=1))
    bx.set_xlabel("lab distance (cm)")
    bx.set_ylabel("light received (%)")
    bx.set_ylim(0, 105)
    bx.set_xlim(0, 85)
    bx.grid(alpha=0.3)
    bx.spines[["top", "right"]].set_visible(False)
    bx.set_title("Equivalent real screens", fontsize=14, color=INK, loc="left")
    fig.tight_layout()
    save(fig, "setup_E1_distance")


def screen_top(ax, half=15.5, label=True):
    """Laptop screen seen from above: a thin bar along y, emitting toward +x."""
    ax.add_patch(patches.Rectangle((-1.4, -half), 1.4, 2 * half, color=BEZEL, zorder=3))
    ax.add_patch(patches.Rectangle((-0.35, -half), 0.35, 2 * half, color=SCREEN, zorder=4))
    if label:
        ax.text(-0.7, -half - 1.0, "screen (top view)", ha="center", va="top", fontsize=13, color=INK)


def phone_top(ax, x, angle=0.0, alpha=1.0, z=5, als_y=1.5):
    """Upright phone seen from above (7 cm wide), turned around a vertical axis through the ALS."""
    tr = Affine2D().rotate_deg_around(x, als_y, angle) + ax.transData
    ax.add_patch(patches.FancyBboxPatch((x, -3.5), 0.9, 7.0, boxstyle="round,pad=0,rounding_size=0.3",
                                        color=PHONE, alpha=alpha, transform=tr, zorder=z))
    ax.add_patch(patches.Circle((x, als_y), 0.45, color=ALS, alpha=alpha, transform=tr, zorder=z + 1))


def e2_angle():
    """Top view: the upright phone turns sideways (horizontal angle) around the sensor."""
    fig, ax = plt.subplots(figsize=(10, 7))
    blank(ax, (-6, 26), (-17, 15))
    screen_top(ax)
    x, py = 8.0, 1.5
    for yy in np.linspace(-13, 13, 7):
        ax.plot([0, x], [yy, py], color=GLOW, lw=1.5, alpha=0.5, zorder=1)
    for i, a in enumerate([75, 60, 30, 15]):
        phone_top(ax, x, angle=a, alpha=0.15, z=5 + 2 * i, als_y=py)
    phone_top(ax, x, angle=45, alpha=0.7, z=14, als_y=py)
    phone_top(ax, x, angle=0, z=16, als_y=py)
    # screen normal, phone normal at 45 deg, angle arc
    ax.plot([x, x - 7.0], [py, py], ls="--", color=MUTED, lw=1.3)
    th = math.radians(45)
    ax.plot([x, x - 7.0 * math.cos(th)], [py, py - 7.0 * math.sin(th)], ls="--", color=BLUE, lw=1.6)
    ax.add_patch(patches.Arc((x, py), 9, 9, theta1=180, theta2=225, color=BLUE, lw=2))
    ax.text(x - 5.8, py - 2.2, "θ", fontsize=18, color=BLUE, fontweight="bold")
    # protractor ticks on the far side of the pivot
    for a in (0, 15, 30, 45, 60, 75):
        t = math.radians(-a)
        r0, r1 = 9.0, 9.8
        ax.plot([x + r0 * math.cos(t), x + r1 * math.cos(t)], [py + r0 * math.sin(t), py + r1 * math.sin(t)],
                color=MUTED, lw=1.2)
        ax.text(x + 11.2 * math.cos(t), py + 11.2 * math.sin(t), f"{a}°", ha="center", va="center",
                fontsize=11, color=MUTED)
    ax.add_patch(patches.Arc((x, py), 18, 18, theta1=-80, theta2=5, color=MUTED, lw=1.0))
    ax.annotate("light sensor", (x + 0.3, py + 0.3), xytext=(x + 4, py + 7), fontsize=13, color=ALS,
                arrowprops=dict(arrowstyle="-", color=ALS, lw=1))
    dim(ax, 0.0, x, -6.5, "30 cm")
    title(ax, "E2 · Horizontal angle θ = 0 → 75° (30 cm, 3 %)")
    save(fig, "setup_E2_angle")


def e3_ambient():
    """Top view: the flashlight comes from the side, past the screen edge, into the 5 cm gap."""
    fig, ax = plt.subplots(figsize=(10, 7))
    blank(ax, (-6, 30), (-17, 29))
    ax.add_patch(patches.Rectangle((-1.4, -15.5), 1.4, 31, color=BEZEL, zorder=3))
    ax.add_patch(patches.Rectangle((-0.35, -15.5), 0.35, 31, color=SCREEN, zorder=4))
    ax.text(-0.7, -16.5, "screen (top view)", ha="center", va="top", fontsize=13, color=INK)
    x = 7.0
    ax.add_patch(patches.FancyBboxPatch((x, -3.5), 0.9, 7.0, boxstyle="round,pad=0,rounding_size=0.3",
                                        color=PHONE, zorder=5))
    ax.add_patch(patches.Circle((x, 0), 0.45, color=ALS, zorder=6))
    for yy in np.linspace(-13, 13, 7):
        ax.plot([0, x], [yy, 0], color=GLOW, lw=1.5, alpha=0.5, zorder=1)
    dim(ax, 0.0, x, -6.0, "30 cm", fs=13)
    ip = np.array([-2.0, 26.0])
    v = np.array([x - 0.2, 0.0]) - ip
    ang = math.degrees(math.atan2(v[1], v[0]))
    ax.add_patch(patches.Wedge(tuple(ip), np.linalg.norm(v) * 1.05, ang - 7, ang + 7, color=GLOW, alpha=0.35,
                               zorder=2))
    tr = Affine2D().rotate_deg_around(ip[0], ip[1], ang - 90) + ax.transData
    ax.add_patch(patches.FancyBboxPatch((ip[0] - 3.6, ip[1] - 0.45), 7.2, 0.9,
                                        boxstyle="round,pad=0,rounding_size=0.3", color="#52525b",
                                        transform=tr, zorder=7))
    ax.text(ip[0] + 3.5, ip[1], "iPhone flashlight", fontsize=13, color=INK, va="center")
    for i, lv in enumerate(range(5)):
        ax.add_patch(patches.Rectangle((15 + 2.2 * i, 6), 1.5, 1.0 + 1.5 * lv, color=GLOW if lv else "#e5e7eb",
                                       ec="#a16207" if lv else "#9ca3af"))
        ax.text(15.75 + 2.2 * i, 5.3, "off" if lv == 0 else str(lv), ha="center", va="top", fontsize=12)
    title(ax, "E3 · Ambient light (flashlight off → 4, 30 cm, 3 %)")
    save(fig, "setup_E3_ambient")


if __name__ == "__main__":
    bench()
    e1_distance()
    e2_angle()
    e3_ambient()
