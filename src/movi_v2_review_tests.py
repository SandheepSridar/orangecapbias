"""
Three further tests of the two-statistic MOVI, suggested by an AI-generated review of the paper.

Design, fixed before these results were seen (all earlier results were known):
- A. Impact Player rule. Seasons 2008-2022 against 2023-2026: middle-order share of regular
  batters, balls faced, share of not-outs, split-half reliability, how often the leader comes first
  in resamples, and the not-out model, with a test of whether its not-out term differs by period.
- B. Not-outs by stage. In a first innings a not-out ends when the innings does, so innings cannot be
  split by when they ended. Instead: (i) the not-out model for batters arriving before over 16 and
  from over 16, already run as checks in movi_v2_notout.py; (ii) the same model with dismissals
  split into before over 16 and from over 16, each against not out.
- C. Role. The pool split at an average position of 5.5 (about 4-5 against 6-7), each part
  standardised and ranked alone; and MOVI from runs per innings and strike rate after removing
  their linear trend on average position within the season.
- Everything is reported, whatever it shows.

Writes outputs/tables/movi_v2_review_tests.json.
Usage:  uv run --with pandas,pyarrow,statsmodels python src/movi_v2_review_tests.py
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

import movi_v2_notout as N                                              # reruns the not-out model and rewrites the same file

KEY = ["season", "batter"]
OUT = Path("outputs/tables")
b = pd.read_parquet("data/processed/ball_by_ball.parquet")
b = b[b["innings"].isin([1, 2]) & (b["match_id"].astype(str) != "1473495")].copy()      # replayed 2025 match, as in movi_v2.py
b["balls"] = (b["extras_type"] != "wide").astype(int)
X = b.groupby(KEY + ["match_id"]).agg(runs=("runs_batter", "sum"), balls=("balls", "sum"), d=("balls", "size"), pos=("batting_position", "first")).reset_index()
X["pw"] = X["pos"] * X["d"]


def table(i):
    t = i.groupby(KEY).agg(n=("runs", "size"), runs=("runs", "sum"), balls=("balls", "sum"), d=("d", "sum"), pw=("pw", "sum")).reset_index()
    return t.assign(pos=t["pw"] / t["d"], rpi=t["runs"] / t["n"], sr=100 * t["runs"] / t["balls"].clip(lower=1))


def movi(t, cols=("rpi", "sr")):
    g = t.groupby("season")
    return sum((t[c] - g[c].transform("mean")) / g[c].transform("std") for c in cols) / 2


T = table(X)
A = T[T["n"] >= 7].reset_index(drop=True)
Q = A[A["pos"].between(4, 7)].reset_index(drop=True)
Q["movi"] = movi(Q)
Q["rank"] = Q.groupby("season")["movi"].rank(ascending=False, method="min")
L = pd.read_csv(OUT / "movi_v2_leaders.csv").set_index("season")
base = Q.loc[Q.groupby("season")["movi"].idxmax()].set_index("season")["batter"]
assert (base == L["batter"]).all() and len(Q) == 525
R = {"batters": {"all": len(A), "before_4": int((A["pos"] < 4).sum()), "pool": len(Q), "after_7": int((A["pos"] > 7).sum())}}

# --- A. before and after the Impact Player rule
P = X.merge(Q[KEY], on=KEY).reset_index(drop=True)
rng, ra, rb = np.random.default_rng(11), [], []
for _ in range(500):
    h = pd.Series(rng.random(len(P))).groupby([P["season"], P["batter"]]).rank(method="first") % 2
    for k, r in ((0, ra), (1, rb)):
        t = table(P[h == k])
        r.append(movi(t).groupby(t["season"]).rank(pct=True).to_numpy())
ra, rb, new = np.array(ra), np.array(rb), (t["season"] >= 2023).to_numpy()


def rel(idx, k=500):
    u, v = ra[:k, idx], rb[:k, idx]
    u, v = u - u.mean(1, keepdims=True), v - v.mean(1, keepdims=True)
    return ((u * v).sum(1) / np.sqrt((u ** 2).sum(1) * (v ** 2).sum(1))).mean()


F = N.F.assign(new=(N.F["season"] >= 2023).astype(int))
for name, s in (("2008-2022", False), ("2023-2026", True)):
    a, q, w = (x[(x["season"] >= 2023) == s] for x in (A, Q, P))
    idx = np.where(new == s)[0]
    bs = [rel(rng.choice(idx, len(idx)), 100) for _ in range(1000)]
    f = F[F["new"] == s]
    R[name] = {"seasons": int(q["season"].nunique()), "batter_seasons": len(q), "pool_share": round(len(q) / len(a), 3), "median_balls": float(q["balls"].median()),
               "median_innings": float(q["n"].median()), "mean_rpi": round(float(q["rpi"].mean()), 1), "mean_sr": round(float(q["sr"].mean()), 1),
               "split_half": round(float(rel(idx)), 3), "split_half_ci": np.percentile(bs, [2.5, 97.5]).round(3).tolist(),
               "leader_first": round(float(L.loc[(L.index >= 2023) == s, "p_top1"].mean()), 3), "not_out_share": round(float(f["notout"].mean()), 3), "not_out_model": N.fit(f)}
R["split_half_all"] = round(float(rel(np.arange(len(new)))), 3)
m = smf.logit("win ~ notout * new - new + " + N.CTRL, F).fit(disp=0, cov_type="cluster", cov_kwds={"groups": F["match"].astype("category").cat.codes})
R["period_interaction"] = {"coef": round(float(m.params["notout:new"]), 3), "ci": m.conf_int().loc["notout:new"].round(3).tolist(), "p": round(float(m.pvalues["notout:new"]), 3)}

# --- B. not-outs by stage
R["arrival"] = {k: N.R[f"first, arrived {k}"] for k in ("before over 16", "from over 16")}
fall = {}
for f in Path("data/raw/ipl_json").glob("*.json"):
    inn = [x for x in json.loads(f.read_text())["innings"] if not x.get("super_over")][:1]
    for ov in (o for x in inn for o in x.get("overs", [])):
        for w in (w for d in ov["deliveries"] for w in d.get("wickets", [])):
            fall[f.stem, w["player_out"]] = ov["over"]                  # 0 is the first over
over = np.array([fall.get(x, -1) for x in zip(F["match"], F["batter"])])
assert (over[F["out"]] >= 0).all()
F = F.assign(early=(F["out"] & (over < 15)).astype(int), late=(F["out"] & (over >= 15)).astype(int))
m = smf.logit("win ~ early + late + " + N.CTRL, F).fit(disp=0, cov_type="cluster", cov_kwds={"groups": F["match"].astype("category").cat.codes})
p0 = m.predict(F.assign(early=0, late=0))
sh = lambda c: round(float((1 / (1 + np.exp(-(np.log(p0 / (1 - p0)) + c))) - p0).mean()), 4)
R["dismissal_stage"] = {k: {"n": int(F[k].sum()), "gap_v_not_out": sh(m.params[k]), "ci": [sh(c) for c in m.conf_int().loc[k]], "p": round(float(m.pvalues[k]), 3)} for k in ("early", "late")}

# --- C. role
S = {}
for name, x in (("upper", Q[Q["pos"] < 5.5]), ("lower", Q[Q["pos"] >= 5.5])):
    x = x.reset_index(drop=True)
    top = x.loc[movi(x).groupby(x["season"]).idxmax()].set_index("season")
    S[name] = {"n": len(x), "sizes": x.groupby("season").size().agg(["min", "median", "max"]).tolist(), "same_as_movi": int((top["batter"] == base).sum()),
               "leaders": {int(s): [r["batter"], int(r["rank"])] for s, r in top.iterrows()}}
R["role"] = S
for c in ("rpi", "sr"):
    Q[c + "_r"] = 0.0
    for _, g in Q.groupby("season"):
        Q.loc[g.index, c + "_r"] = g[c] - np.polyval(np.polyfit(g["pos"], g[c], 1), g["pos"])
Q["adj"] = movi(Q, ("rpi_r", "sr_r"))
adj = Q.loc[Q.groupby("season")["adj"].idxmax()].set_index("season")
R["role"]["position_removed"] = {"same": int((adj["batter"] == base).sum()), "changed": [f"{s}: {base[s]} -> {adj['batter'][s]}" for s in base.index if adj["batter"][s] != base[s]],
                                 "rho": round(float(np.mean([g["movi"].rank().corr(g["adj"].rank()) for _, g in Q.groupby("season")])), 3), "leaders_before_five": int((adj["pos"] < 5).sum())}

(OUT / "movi_v2_review_tests.json").write_text(json.dumps(R, indent=1))
print(json.dumps(R, indent=1))
