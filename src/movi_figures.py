"""
Figures for the MOVI manuscript (paper/movi). Run after middle_order_index.py
and movi_robustness.py.

Usage:  uv run --with pandas,matplotlib python src/movi_figures.py
"""

import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

TAB, OUT = Path("outputs/tables"), Path("paper/movi/figures")
OUT.mkdir(parents=True, exist_ok=True)
BLUE, ORANGE, INK, MUTED, GRID = "#257de0", "#f47230", "#222222", "#666666", "#e4e4e4"
plt.rcParams.update({"font.family": "serif", "font.serif": ["STIXGeneral"], "mathtext.fontset": "stix",
                     "font.size": 9, "axes.edgecolor": MUTED, "axes.labelcolor": INK, "text.color": INK,
                     "xtick.color": INK, "ytick.color": INK, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.axisbelow": True, "svg.fonttype": "none"})
res = json.loads((TAB / "movi_robustness.json").read_text())
boot = pd.read_csv(TAB / "movi_bootstrap.csv")


def save(fig, name):
    for ext in ("pdf", "png"):
        fig.savefig(OUT / f"{name}.{ext}", dpi=300, bbox_inches="tight")
    plt.close(fig)


# 1. strike rate: run leader vs MOVI leader
t = pd.DataFrame(res["vs_orange_cap"]["table"])
fig, ax = plt.subplots(figsize=(6.3, 4.1))
y = range(len(t))
ax.hlines(y, t[["oc_sr", "sr"]].min(axis=1), t[["oc_sr", "sr"]].max(axis=1), color="#c9c9c9", lw=2, zorder=1)
ax.scatter(t["oc_sr"], y, s=42, color=ORANGE, edgecolor="white", marker="s", label="Orange Cap winner", zorder=3)
ax.scatter(t["sr"], y, s=48, color=BLUE, edgecolor="white", label="MOVI leader", zorder=3)
ax.set_yticks(y, [f"{r.season}   {r.oc} / {r.movi}" for r in t.itertuples()])
ax.invert_yaxis()
ax.grid(axis="x", color=GRID)
ax.tick_params(axis="y", length=0)
ax.set_xlabel("Season strike rate (runs per 100 balls faced)")
ax.legend(frameon=False, loc="lower center", bbox_to_anchor=(.4, 1), ncol=2)
save(fig, "fig_strike_rates")

# 2. bootstrap interval for the leader's MOVI + P(rank 1)
fig, (a, b) = plt.subplots(1, 2, figsize=(6.3, 4.1), sharey=True, gridspec_kw={"width_ratios": [1.5, 1], "wspace": .14})
y = range(len(boot))
a.hlines(y, boot["ci_lo"], boot["ci_hi"], color="#84b9f3", lw=3)
a.scatter(boot["movi"], y, s=36, color=BLUE, edgecolor="white", zorder=3)
a.axvline(0, color=MUTED, lw=.8)
a.set_yticks(y, [f"{r.season}  {r.batter}" for r in boot.itertuples()])
a.invert_yaxis()
a.set_xlabel("MOVI (point) and 95% bootstrap interval")
b.barh(y, boot["p_top1"], color=BLUE, height=.6)
for i, v in enumerate(boot["p_top1"]):
    b.text(v + .02, i, f"{v:.2f}", va="center", fontsize=8)
b.set_xlim(0, 1)
b.set_xlabel("Share of resamples ranked first")
for x in (a, b):
    x.grid(axis="x", color=GRID)
    x.tick_params(axis="y", length=0)
save(fig, "fig_bootstrap")
