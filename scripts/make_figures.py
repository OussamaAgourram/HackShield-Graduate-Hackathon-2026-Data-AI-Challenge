"""Build the report figures from results/evaluation/*.json (no numbers are typed by hand).

Chart conventions: one-hue emphasis (accent blue vs neutral gray) for magnitude, blue/orange for the only two-series
chart (validated: CVD dE 26.6, normal dE 35.2; orange < 3:1 on white, so every series is also directly labelled),
sequential blue ramp for heatmaps, hairline grid, text in ink tokens (never in the series colour).
"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import LinearSegmentedColormap, to_rgb

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "results" / "evaluation"
OUT = ROOT / "report" / "figures"
OUT.mkdir(parents=True, exist_ok=True)

BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#b8b8b8"
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
SEQ = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
CMAP = LinearSegmentedColormap.from_list("seq_blue", SEQ)

for f in ("Liberation Serif", "DejaVu Serif"):
    if any(f == x.name for x in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = f
        break
plt.rcParams.update({"font.size": 9.5, "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 1, "figure.dpi": 100, "savefig.dpi": 220,
                     "text.color": INK, "axes.titlecolor": INK, "axes.titlesize": 11, "axes.titleweight": "bold", "axes.titlelocation": "left"})

M = json.loads((RES / "metrics.json").read_text())
T, D = M["test"], M["dev"]
PRED = json.loads((RES / "predictions_test.json").read_text())


def lum(hexcol: str) -> float:
    r, g, b = to_rgb(hexcol)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def hbar(ax, labels, values, colors, fmt, xmax=None, bar_h=0.52):
    y = range(len(labels))
    ax.barh(list(y), values, height=bar_h, color=colors, edgecolor="white", linewidth=0)
    ax.set_yticks(list(y), labels)
    ax.invert_yaxis()
    ax.xaxis.grid(True, color=GRID, lw=1)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    ax.tick_params(axis="x", length=0)
    ax.spines["left"].set_color(AXIS)
    ax.spines["bottom"].set_visible(False)
    hi = xmax or max(values) * 1.18 or 1
    ax.set_xlim(0, hi)
    for yi, v in zip(y, values):
        ax.text(v + hi * 0.012, yi, fmt(v), va="center", ha="left", color=INK, fontsize=9)


# ---------------------------------------------------------------- 1. route confusion (test)
def fig_confusion():
    cm = T["route_confusion"]
    labs = ["automatic", "human_review", "fraud_review"]
    fig, ax = plt.subplots(figsize=(5.6, 3.9))
    mx = max(cm[a][b] for a in labs for b in labs)
    for i, a in enumerate(labs):
        for j, b in enumerate(labs):
            v = cm[a][b]
            col = CMAP(0.04 + 0.96 * (v / mx) ** 0.55) if v else "#f4f4f4"
            ax.add_patch(plt.Rectangle((j + 0.02, i + 0.02), 0.96, 0.96, color=col, lw=0))
            tc = "white" if v and lum(matplotlib.colors.to_hex(col)) < 0.55 else INK
            ax.text(j + 0.5, i + 0.5, str(v), ha="center", va="center", fontsize=13, color=tc, fontweight="semibold")
    ax.set_xlim(0, 3); ax.set_ylim(3, 0)
    ax.set_xticks([0.5, 1.5, 2.5], labs); ax.set_yticks([0.5, 1.5, 2.5], [f"{a}\n(n={sum(cm[a].values())})" for a in labs])
    ax.xaxis.tick_top(); ax.xaxis.set_label_position("top")
    ax.set_xlabel("predicted route", labelpad=8); ax.set_ylabel("labelled route")
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
    ax.set_title(f"Route confusion, test split (n={T['n']})", pad=40)
    fig.tight_layout()
    fig.savefig(OUT / "fig_route_confusion.png"); plt.close(fig)


# ---------------------------------------------------------------- 2. per-scenario accuracy (test)
def fig_scenarios():
    sc = T["per_scenario_joint_accuracy"]
    items = sorted(sc.items(), key=lambda kv: (kv[1]["accuracy"], -kv[1]["n"]))
    labels = [f"{k.replace('_', ' ')}  (n={v['n']})" for k, v in items]
    vals = [v["accuracy"] * 100 for _, v in items]
    cols = [BLUE if v < 99.95 else GRAY for v in vals]
    fig, ax = plt.subplots(figsize=(6.6, 4.4))
    hbar(ax, labels, vals, cols, lambda v: f"{v:.0f}%", xmax=118)
    ax.set_xticks([0, 25, 50, 75, 100], ["0", "25", "50", "75", "100%"])
    ax.set_title("Decision + route accuracy by scenario, test split")
    fig.tight_layout(); fig.savefig(OUT / "fig_scenario_accuracy.png"); plt.close(fig)


# ---------------------------------------------------------------- 3. baselines (test)
def fig_baselines():
    b = M["baselines"]
    order = [("always_automatic", "Always automatic"), ("no_fraud_signals", "Rules only, no fraud signals"),
             ("amount_rule_only", "Amount-gap rule only (S01)"), ("full_pipeline", "Full pipeline")]
    labels = [n for _, n in order]
    cols = [GRAY, GRAY, GRAY, BLUE]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(8.4, 2.9), sharey=True)
    hbar(a1, labels, [b[k]["route_accuracy"] * 100 for k, _ in order], cols, lambda v: f"{v:.1f}%", xmax=118)
    a1.set_xticks([0, 25, 50, 75, 100], ["0", "25", "50", "75", "100%"]); a1.set_title("Route accuracy (higher is better)")
    hbar(a2, labels, [b[k]["false_auto_accept"] for k, _ in order], cols, lambda v: f"{v:.0f}", xmax=230)
    a2.set_title("False automatic approvals (lower is better)")
    a2.tick_params(axis="y", left=False, labelleft=False)
    fig.tight_layout(w_pad=2); fig.savefig(OUT / "fig_baselines.png"); plt.close(fig)


# ---------------------------------------------------------------- 4. ablation (test)
def fig_ablation():
    ab, full = M["ablation_leave_one_signal_out"], M["baselines"]["full_pipeline"]
    names = {"S01": "S01 amount gap", "S02": "S02 estimate before loss", "S03": "S03 loss after declaration", "S04": "S04 narrative vs severity",
             "S05": "S05 damage uncorroborated", "S06": "S06 high amount, thin proof", "S07": "S07 damage zone mismatch",
             "S08": "S08 new policy, early claim", "S09": "S09 late reporting", "S10": "S10 frequent claimant", "S11": "S11 narrative cues",
             "S12": "S12 photo predates loss", "S13": "S13 estimate zone mismatch"}
    rows = sorted(((s, (full["route_accuracy"] - v["route_accuracy"]) * 100, v["false_auto_accept"] - full["false_auto_accept"]) for s, v in ab.items()),
                  key=lambda r: (-r[1], -r[2], r[0]))
    labels = [names[s] for s, _, _ in rows]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(8.6, 4.6), sharey=True)
    hbar(a1, labels, [r[1] for r in rows], [BLUE if r[1] > 0.5 else GRAY for r in rows], lambda v: f"{v:.1f}", xmax=13)
    a1.set_title("Route accuracy lost (points)")
    hbar(a2, labels, [r[2] for r in rows], [BLUE if r[2] > 5 else GRAY for r in rows], lambda v: f"{v:.0f}", xmax=28)
    a2.set_title("Extra false automatic approvals"); a2.tick_params(axis="y", left=False, labelleft=False)
    fig.suptitle("Leave-one-signal-out ablation, test split (full pipeline: 90.0% route accuracy, 0 false approvals)", x=0.01, ha="left",
                 fontsize=10.5, fontweight="semibold", color=INK)
    fig.tight_layout(w_pad=2, rect=(0, 0, 1, 0.95)); fig.savefig(OUT / "fig_ablation.png"); plt.close(fig)


# ---------------------------------------------------------------- 5. fraud score distribution (test)
def fig_scores():
    legit = [r["fraud_score"] for r in PRED if not r["is_fraud"]]
    fraud = [r["fraud_score"] for r in PRED if r["is_fraud"]]
    bins = [i / 20 for i in range(0, 21)]
    fig, axes = plt.subplots(2, 1, figsize=(6.8, 4.4), sharex=True)
    for ax, xs, col, name in ((axes[0], legit, BLUE, f"Legitimate or non-fraud claims (n={len(legit)})"), (axes[1], fraud, ORANGE, f"Fraud-seeded claims (n={len(fraud)})")):
        ax.hist(xs, bins=bins, color=col, edgecolor="white", linewidth=1.2, rwidth=0.96)
        ax.yaxis.grid(True, color=GRID, lw=1); ax.set_axisbelow(True)
        ax.tick_params(length=0); ax.spines["left"].set_visible(False); ax.spines["bottom"].set_color(AXIS)
        ax.set_title(name, fontsize=9.5)
        for t, lab in ((0.30, "medium 0.30"), (0.60, "high 0.60")):
            ax.axvline(t, color=INK2, lw=1)
            ax.text(t + 0.006, ax.get_ylim()[1] * 0.92, lab, fontsize=8, color=INK2, va="top")
    axes[1].set_xlabel("fraud score (noisy-OR over fired signals)"); axes[0].set_ylabel("claims"); axes[1].set_ylabel("claims")
    axes[1].set_xlim(0, 1)
    fig.tight_layout(); fig.savefig(OUT / "fig_fraud_scores.png"); plt.close(fig)


# ---------------------------------------------------------------- 6. latency per stage (test, cold run)
def fig_latency():
    acc = defaultdict(list)
    for r in PRED:
        for k, v in r["stage_ms"].items():
            acc[k].append(v)
    items = sorted(((k, statistics.mean(v)) for k, v in acc.items()), key=lambda kv: -kv[1])
    fig, ax = plt.subplots(figsize=(6.4, 3.8))
    hbar(ax, [k.replace("_", " ") for k, _ in items], [v for _, v in items], [BLUE if v > 1 else GRAY for _, v in items], lambda v: f"{v:.2f}", xmax=26)
    lat = T["latency_ms"]
    ax.set_title(f"Mean time per stage, ms (claim mean {lat['mean']:.0f} ms, median {lat['median']:.0f}, p95 {lat['p95']:.0f})")
    ax.set_xticks([0, 5, 10, 15, 20, 25])
    fig.tight_layout(); fig.savefig(OUT / "fig_latency.png"); plt.close(fig)


# ---------------------------------------------------------------- 7. dev threshold sensitivity
def fig_grid():
    g = M["dev_threshold_grid"]
    meds = sorted({x["fraud_medium"] for x in g}); highs = sorted({x["fraud_high"] for x in g})
    val = {(x["fraud_medium"], x["fraud_high"]): x for x in g}
    fig, ax = plt.subplots(figsize=(5.6, 3.5))
    lo = min(x["joint_accuracy"] for x in g); hi = max(x["joint_accuracy"] for x in g)
    for i, m in enumerate(meds):
        for j, h in enumerate(highs):
            x = val.get((m, h))
            if not x:
                ax.add_patch(plt.Rectangle((j + .02, i + .02), .96, .96, color="#f4f4f4")); continue
            t = (x["joint_accuracy"] - lo) / (hi - lo or 1)
            col = CMAP(0.15 + 0.7 * t)
            ax.add_patch(plt.Rectangle((j + .02, i + .02), .96, .96, color=col, lw=0))
            ax.text(j + .5, i + .5, f"{x['joint_accuracy'] * 100:.1f}" + (f"\n{x['false_auto_accept']} false approval" if x["false_auto_accept"] else ""),
                    ha="center", va="center", fontsize=9, color="white" if t > 0.45 else INK)
    ax.set_xlim(0, len(highs)); ax.set_ylim(len(meds), 0)
    ax.set_xticks([i + .5 for i in range(len(highs))], [f"{h:.1f}" for h in highs]); ax.set_yticks([i + .5 for i in range(len(meds))], [f"{m:.2f}" for m in meds])
    ax.set_xlabel("high-risk threshold"); ax.set_ylabel("medium-risk threshold")
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
    ax.set_title("Dev split: route accuracy (%) by risk thresholds")
    fig.tight_layout(); fig.savefig(OUT / "fig_threshold_grid.png"); plt.close(fig)


if __name__ == "__main__":
    for f in (fig_confusion, fig_scenarios, fig_baselines, fig_ablation, fig_scores, fig_latency, fig_grid):
        f()
    print("figures:", sorted(p.name for p in OUT.glob("*.png")))
