"""
Figures for paper/movi_v2 (run src/movi_v2.py first).

Usage:  uv run --with pandas,pyarrow,matplotlib python src/movi_v2_figures.py
"""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

OUT = Path("paper/movi_v2/figures")
BLUE, LIGHT, ORANGE, GREY, INK = "#2a78d6", "#86b6ef", "#eb6834", "#c3c2b7", "#333333"
plt.rcParams.update({"font.family": "STIXGeneral", "mathtext.fontset": "stix", "font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.edgecolor": "#666666", "axes.linewidth": .8, "text.color": INK, "axes.labelcolor": INK})


def save(fig, name):
    for e in ("pdf", "png"):
        fig.savefig(OUT / f"{name}.{e}", dpi=300, bbox_inches="tight")


# 1. opportunity: balls faced against batting position, Orange Cap winners marked
b = pd.read_parquet("data/processed/ball_by_ball.parquet")
b = b[b["innings"].isin([1, 2]) & (b["match_id"] != "1473495")]      # abandoned and replayed; see movi_v2.py
b = b.assign(balls=b["extras_type"] != "wide")
K = ["season", "batter"]
i = b.groupby(K + ["match_id"]).agg(runs=("runs_batter", "sum"), balls=("balls", "sum"), pos=("batting_position", "first"), n=("balls", "size")).reset_index()
i["pw"] = i["pos"] * i["n"]
t = i.groupby(K).agg(runs=("runs", "sum"), balls=("balls", "sum"), pw=("pw", "sum"), n=("n", "sum"), inns=("runs", "size")).reset_index()
t["pos"], t["sr"] = t["pw"] / t["n"], t["runs"] / t["balls"]
t = t[(t["inns"] >= 7) & (t["pos"] <= 11)]
cap = t.loc[t.sort_values("sr", ascending=False).groupby("season")["runs"].idxmax()]
led = t.merge(pd.read_csv("outputs/tables/movi_v2_leaders.csv")[K], on=K)
fig, ax = plt.subplots(figsize=(5.6, 3))
ax.axvspan(4, 7, color="#eef4fc", zorder=0, lw=0)
ax.scatter(t["pos"], t["balls"], s=7, color=GREY, lw=0, label="Other batters")
ax.scatter(cap["pos"], cap["balls"], s=34, color=ORANGE, ec="white", lw=.8, marker="D", label="Orange Cap winner")
ax.scatter(led["pos"], led["balls"], s=38, color=BLUE, ec="white", lw=.8, label="MOVI leader")
ax.text(5.5, 640, "middle-order pool", ha="center", fontsize=8.5, color="#1c5cab")
ax.set(xlabel="Average batting position in the season", ylabel="Balls faced in the season", xlim=(.8, 11), ylim=(0, 680))
ax.legend(frameon=False, loc="upper right", bbox_to_anchor=(1.0, .93), fontsize=8.5, handletextpad=.2)
save(fig, "fig_opportunity")

# 2. how secure is first place?
L = pd.read_csv("outputs/tables/movi_v2_leaders.csv")
fig, (a, c) = plt.subplots(1, 2, figsize=(6, 3.5), gridspec_kw={"width_ratios": [1.5, 1], "wspace": .12})
y = range(len(L))
a.hlines(y, L["ci_lo"], L["ci_hi"], color=LIGHT, lw=3.6)
a.scatter(L["movi"], y, s=36, color=BLUE, ec="white", lw=1, zorder=3)
a.axvline(0, color="#666666", lw=.8)
a.set(yticks=list(y), xlabel="MOVI (point) and 95% bootstrap interval")
a.set_yticklabels([f"{s}  {n}" for s, n in zip(L["season"], L["batter"])])
c.barh(y, L["p_top1"], height=.6, color=BLUE)
for k, v in enumerate(L["p_top1"]):
    c.text(v + .02, k, f"{100 * v:.0f}%", va="center", fontsize=8)
c.set(xlim=(0, 1), xticks=[0, .5, 1], yticks=[], xlabel="Resamples in which the leader is first")
c.set_xticklabels(["0%", "50%", "100%"])
for q in (a, c):
    q.set_ylim(len(L) - .4, -.6)
    q.grid(axis="x", color="#e4e4e4", lw=.7)
    q.set_axisbelow(True)
a.spines["left"].set_visible(False)
a.tick_params(axis="y", length=0)
save(fig, "fig_first_place")
