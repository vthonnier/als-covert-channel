"""Per-campaign decoding summary + figures for the Beacon Lab batch campaigns.

Reads ``experiments/results/trials/*/trial.json`` directly (no web app needed),
groups beacon trials by campaign and sweep point, and reports for every
decoding method the ID success rate, the checksum-validated success rate,
the unit (symbol) error rate and the median fit residual.

    uv run python experiments/code/summarize_campaigns.py \
        --campaign 20261206-153311_42e7 --campaign 20261206-153314_28d1 ...

Writes ``<out>.csv`` (one row per campaign × point × method) and, with
``--figures``, PNGs to ``experiments/results/figures/``.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics as st
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "experiments" / "results"
TRIALS = RESULTS / "trials"
CAMPAIGNS = RESULTS / "campaigns"
FIG_DIR = RESULTS / "figures"

METHODS = ["known_start", "lock", "informed", "measured", "measured_cross"]
METHOD_LABEL = {
    "known_start": "blind (known start)",
    "lock": "blind (LOCK)",
    "informed": "content-sync (theoretical model)",
    "measured": "measured baseline (same setup)",
    "measured_cross": "measured baseline (reference setup)",
}
COLORS = {
    "known_start": "#9ca3af",
    "lock": "#6b7280",
    "informed": "#2563eb",
    "measured": "#16a34a",
    "measured_cross": "#ea580c",
}


def load(campaign_ids: list[str]) -> tuple[dict, dict]:
    camps = {c: json.loads((CAMPAIGNS / f"{c}.json").read_text(encoding="utf-8")) for c in campaign_ids}
    trials = defaultdict(list)
    for p in sorted(TRIALS.glob("*/trial.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("campaign_id") in camps and d.get("variant", "beacon") == "beacon" and d.get("status") == "done":
            trials[d["campaign_id"]].append(d)
    return camps, trials


def point_key(d: dict) -> tuple:
    return tuple(sorted((d.get("point") or {}).items()))


def summarize(trials: list[dict]) -> dict:
    out = {}
    for m in METHODS:
        oc = [t["analysis"]["outcome"].get(m) or {} for t in trials]
        tried = [o for o in oc if o.get("n_frames")]
        if not tried:
            continue
        ok = sum(bool(o.get("correct")) for o in tried)
        ok_ck = sum(bool(o.get("correct") and o.get("checksum_ok")) for o in tried)
        ue = sum(o.get("unit_errors") or 0 for o in tried)
        ut = sum(o.get("units_total") or 0 for o in tried)
        res = [o["residual_pct"] for o in tried if o.get("residual_pct") is not None]
        out[m] = {
            "n": len(tried),
            "ok": ok,
            "ok_ck": ok_ck,
            "uer": ue / ut if ut else None,
            "res": st.median(res) if res else None,
        }
    lux = [t["analysis"].get("lux_mean") for t in trials if t["analysis"].get("lux_mean") is not None]
    out["_lux"] = st.median(lux) if lux else None
    return out


def build(camps: dict, trials: dict) -> list[dict]:
    rows = []
    for cid, camp in camps.items():
        groups = defaultdict(list)
        for t in trials[cid]:
            groups[point_key(t)].append(t)
        for key, ts in sorted(groups.items(), key=lambda kv: [str(v) for _, v in kv[0]]):
            s = summarize(ts)
            for m in METHODS:
                if m not in s:
                    continue
                rows.append({
                    "campaign_id": cid,
                    "campaign": camp["name"].split(" · ")[0],
                    **{k: v for k, v in key},
                    "method": m,
                    "n": s[m]["n"],
                    "id_ok": s[m]["ok"],
                    "id_ok_checksum": s[m]["ok_ck"],
                    "unit_error_rate": None if s[m]["uer"] is None else round(s[m]["uer"], 3),
                    "median_residual_pct": None if s[m]["res"] is None else round(s[m]["res"], 2),
                    "median_lux": s["_lux"],
                })
    return rows


def figures(rows: list[dict], tags: dict[str, str]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    FIG_DIR.mkdir(parents=True, exist_ok=True)
    by = defaultdict(list)
    for r in rows:
        by[r["campaign_id"]].append(r)

    def bars(ax, cid, xkey, methods, title, xfmt=str, extra_key=None, extra_val=None):
        rs = [r for r in by[cid] if extra_key is None or r.get(extra_key) == extra_val]
        xs = sorted({r[xkey] for r in rs})
        w = 0.8 / len(methods)
        for i, m in enumerate(methods):
            vals, labels = [], []
            for x in xs:
                r = next((r for r in rs if r[xkey] == x and r["method"] == m), None)
                vals.append(100 * r["id_ok_checksum"] / r["n"] if r else 0)
                labels.append(f"{r['id_ok_checksum']}/{r['n']}" if r else "n/a")
            pos = [j + (i - (len(methods) - 1) / 2) * w for j in range(len(xs))]
            ax.bar(pos, vals, w, color=COLORS[m], label=METHOD_LABEL[m])
            for p, v, lab in zip(pos, vals, labels):
                ax.text(p, v + 2, lab, ha="center", va="bottom", fontsize=7)
        ax.set_xticks(range(len(xs)), [xfmt(x) for x in xs])
        ax.set_ylim(0, 115)
        ax.set_ylabel("ID decoded + checksum OK (%)")
        ax.set_title(title, fontsize=10)
        ax.grid(axis="y", alpha=0.3)

    main = ["known_start", "informed", "measured"]
    # E7b
    if "E7b" in tags:
        fig, ax = plt.subplots(figsize=(6, 4))
        bars(ax, tags["E7b"], "amplitude_pct", main, "E7b: real clip, 5 cm, n = 10 / point", lambda x: f"{x} %")
        ax.set_xlabel("Beacon amplitude")
        ax.legend(fontsize=7, loc="upper left")
        fig.tight_layout()
        fig.savefig(FIG_DIR / "E7b_success_by_amplitude.png", dpi=200)
        plt.close(fig)
    # E9
    if "E9" in tags:
        fig, ax = plt.subplots(figsize=(7, 4))
        bars(ax, tags["E9"], "distance_cm", main + ["measured_cross"],
             "E9: real clip 3 %, n = 5 / point, reference baseline at 35 cm", lambda x: f"{x} cm")
        ax.set_xlabel("Phone–screen distance")
        ax.legend(fontsize=7, loc="upper right")
        fig.tight_layout()
        fig.savefig(FIG_DIR / "E9_success_by_distance.png", dpi=200)
        plt.close(fig)
    # E10
    if "E10" in tags:
        cid = tags["E10"]
        amps = sorted({r["amplitude_pct"] for r in by[cid]})
        fig, axes = plt.subplots(1, len(amps), figsize=(12, 4), sharey=True)
        for ax, a in zip(axes, amps):
            bars(ax, cid, "distance_cm", main + ["measured_cross"], f"E10 fast 8-FSK, {a} %",
                 lambda x: f"{x} cm", "amplitude_pct", a)
        axes[0].legend(fontsize=7, loc="upper right")
        fig.tight_layout()
        fig.savefig(FIG_DIR / "E10_success_by_distance_amplitude.png", dpi=200)
        plt.close(fig)
    # E11
    if "E11" in tags:
        cid = tags["E11"]
        fig, axes = plt.subplots(1, 2, figsize=(9, 4), sharey=True)
        for ax, d in zip(axes, sorted({r["distance_cm"] for r in by[cid]})):
            bars(ax, cid, "repeats", main + ["measured_cross"], f"E11 fast 8-FSK 6 %, {d} cm",
                 lambda x: f"{x}× ({28.5 * x:.0f} s)", "distance_cm", d)
            ax.set_xlabel("Frame repetitions (soft-combined)")
        axes[0].legend(fontsize=7, loc="upper left")
        fig.tight_layout()
        fig.savefig(FIG_DIR / "E11_success_by_repeats.png", dpi=200)
        plt.close(fig)
    # residuals vs distance, all real-video campaigns pooled per (distance, method)
    fig, ax = plt.subplots(figsize=(6, 4))
    pool = defaultdict(list)
    for r in rows:
        if r["median_residual_pct"] is not None and "distance_cm" in r:
            pool[(r["method"], r["distance_cm"])].append(r["median_residual_pct"])
    for m in ["informed", "measured", "measured_cross"]:
        xs = sorted(d for (mm, d) in pool if mm == m)
        if xs:
            ax.plot(xs, [st.median(pool[(m, d)]) for d in xs], "o-", color=COLORS[m], label=METHOD_LABEL[m])
    ax.set_xlabel("Phone–screen distance (cm)")
    ax.set_ylabel("Median fit residual (% of mean lux)")
    ax.set_title("Model residual vs distance (E7b, E9, E10, E11 pooled)", fontsize=10)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "residual_vs_distance_by_method.png", dpi=200)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--campaign", action="append", required=True)
    ap.add_argument("--out", default=str(RESULTS / "E7b_E9_E10_E11_results"))
    ap.add_argument("--figures", action="store_true")
    a = ap.parse_args()
    camps, trials = load(a.campaign)
    rows = build(camps, trials)
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with open(a.out + ".csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        pt = ", ".join(f"{k}={r[k]}" for k in keys if k not in (
            "campaign_id", "campaign", "method", "n", "id_ok", "id_ok_checksum",
            "unit_error_rate", "median_residual_pct", "median_lux") and r.get(k) is not None)
        print(f"{r['campaign']:<45} {pt:<45} {r['method']:<15} "
              f"{r['id_ok']}/{r['n']} (ck {r['id_ok_checksum']}) UER {r['unit_error_rate']} res {r['median_residual_pct']}")
    if a.figures:
        tags = {camps[c]["name"].split()[0]: c for c in camps}
        figures(rows, tags)


if __name__ == "__main__":
    main()
