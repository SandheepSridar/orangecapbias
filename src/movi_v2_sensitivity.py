"""
Extra sensitivity tests for the two-statistic MOVI: other ways of scaling and combining the
two statistics, and several choices changed at once.

Design, fixed before the results were seen:
- A. Six single changes, same pool as MOVI (position 4-7, 7+ innings, equal weights):
  average of within-season ranks; min-max scaling; median and interquartile range in place of
  mean and standard deviation; ratio to the pool mean; product of the two statistics; and the
  lower of the two z-scores.
- B. Every combination of: lower position bound 3.5, 3.75 or 4; upper bound 6 or 7; minimum 5, 7, 8
  or 10 innings; all matches or league matches only; weight on runs per innings 40, 50 or 60%;
  and MOVI's scaling or the first five changes in A (the sixth has no weights).
  3 x 2 x 4 x 2 x 3 x 6 = 864 definitions, one of them MOVI.
- Left out of B: options that change what is measured (four statistics, median score, games
  finished, short innings ignored). Their single effects are in movi_v2.py.
- A season counts as unchanged only if MOVI's leader is first alone. A tie counts as a change.
- Everything in A and B is reported, whatever it shows.

Writes outputs/tables/movi_v2_sensitivity.json.
Usage:  uv run --with pandas,pyarrow python src/movi_v2_sensitivity.py
"""

import itertools
import json
from pathlib import Path

import numpy as np
import pandas as pd

KEY = ["season", "batter"]
b = pd.read_parquet("data/processed/ball_by_ball.parquet")
b = b[b["innings"].isin([1, 2]) & (b["match_id"].astype(str) != "1473495")].copy()      # replayed 2025 match, as in movi_v2.py
b["balls"] = (b["extras_type"] != "wide").astype(int)
I = b.groupby(KEY + ["match_id"]).agg(runs=("runs_batter", "sum"), balls=("balls", "sum"), d=("balls", "size"),
                                      pos=("batting_position", "first"), stage=("match_stage", "first")).reset_index()
I["pw"] = I["pos"] * I["d"]


def table(i):
    t = i.groupby(KEY).agg(n=("runs", "size"), runs=("runs", "sum"), balls=("balls", "sum"), d=("d", "sum"), pw=("pw", "sum")).reset_index()
    return t.assign(pos=t["pw"] / t["d"], rpi=t["runs"] / t["n"], sr=100 * t["runs"] / t["balls"].clip(lower=1))


SCALE = {
    "z-scores": lambda x: (x - x.mean()) / x.std(ddof=1),
    "ranks": lambda x: pd.Series(x).rank().to_numpy(),
    "min-max": lambda x: (x - x.min()) / (x.max() - x.min()),
    "median and IQR": lambda x: (x - np.median(x)) / np.subtract(*np.percentile(x, [75, 25])),
    "ratio to mean": lambda x: x / x.mean(),
    "product": lambda x: np.log(np.maximum(x, 1e-9)),                   # weighted sum of logs ranks like the weighted product
}
T = {"all": table(I), "league": table(I[I["stage"] == "league"])}


def seasons(t, lo=4, hi=7, m=7):
    q = t[t["pos"].between(lo, hi) & (t["n"] >= m)]
    return {int(s): (g["batter"].to_numpy(), g["rpi"].to_numpy(), g["sr"].to_numpy()) for s, g in q.groupby("season")}


def first(names, score):
    top = np.flatnonzero(score >= score.max() - 1e-9)
    return sorted(names[top])


def spearman(a, c):
    return np.corrcoef(pd.Series(a).rank(), pd.Series(c).rank())[0, 1]


Q = seasons(T["all"])
z = SCALE["z-scores"]
MOVI = {s: (z(r) + z(v)) / 2 for s, (_, r, v) in Q.items()}
base = {s: first(Q[s][0], MOVI[s])[0] for s in Q}
assert base == pd.read_csv("outputs/tables/movi_v2_scores.csv").query("rank == 1").set_index("season")["batter"].to_dict()

R = {"single": {}}
for name in list(SCALE)[1:] + ["lower z-score"]:
    f = SCALE.get(name)
    sc = {s: np.minimum(z(r), z(v)) if f is None else f(r) + f(v) for s, (_, r, v) in Q.items()}
    lead = {s: first(Q[s][0], sc[s]) for s in Q}
    R["single"][name] = {"same": sum(lead[s] == [base[s]] for s in Q), "rho": round(float(np.mean([spearman(MOVI[s], sc[s]) for s in Q])), 5),
                         "changed": [f"{s}: {base[s]} -> {' = '.join(lead[s])}" for s in Q if lead[s] != [base[s]]]}

rows = []
for lo, hi, m, games in itertools.product((3.5, 3.75, 4), (6, 7), (5, 7, 8, 10), ("all", "league")):
    P = seasons(T[games], lo, hi, m)
    for (name, f), w in itertools.product(SCALE.items(), (.4, .5, .6)):
        for s, (names, r, v) in P.items():
            rows.append((lo, hi, m, games, name, w, s, first(names, w * f(r) + (1 - w) * f(v))))
G = pd.DataFrame(rows, columns=["lo", "hi", "min", "games", "scale", "w", "season", "lead"])
G["same"] = [x == [base[s]] for x, s in zip(G["lead"], G["season"])]
OPT = ["lo", "hi", "min", "games", "scale", "w"]
n = G.groupby(OPT)["same"].sum()
assert len(n) == 864 and n[(4, 7, 7, "all", "z-scores", .5)] == 19 and (G.groupby(OPT).size() == 19).all()
share = G.groupby("season")["same"].mean()
often = G.explode("lead").groupby("season")["lead"].agg(lambda x: x.value_counts().index[0])
R["grid"] = {"definitions": len(n), "same_mean": round(float(n.mean()), 2), "same_median": float(n.median()), "same_range": [int(n.min()), int(n.max())],
             "at_least_10": round(float((n >= 10).mean()), 3), "at_least_13": round(float((n >= 13).mean()), 3), "ties": int((G["lead"].str.len() > 1).sum()),
             "season_share": {int(s): round(float(v), 3) for s, v in share.items()},
             "most_often_first": {int(s): f"{x} ({(G[G['season'] == s]['lead'].map(lambda k: x in k)).mean():.2f})" for s, x in often.items() if x != base[s]},
             "by_option": {o: {str(k): round(float(v), 2) for k, v in n.groupby(level=o).mean().items()} for o in OPT}}
Path("outputs/tables/movi_v2_sensitivity.json").write_text(json.dumps(R, indent=1))
print(json.dumps(R, indent=1))
