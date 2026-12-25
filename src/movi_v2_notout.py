"""
Does staying not out go with winning, beyond the runs scored and balls used?

Design, fixed before the results were seen:
- Unit: innings by batters arriving at positions 4-7. Matches with a DLS result, no result
  or a tie are left out.
- Main test: first innings only. In a chase, winning is often the reason the batter is not
  out, so the chase result is reported but cannot be read as an effect of staying in.
- Model: logistic regression of the team winning on not out, with runs, balls (and squares),
  the over of arrival, position, the team's score on arrival relative to the season's norm
  for that over, and season. Standard errors are clustered by match.
- Second outcome: the team's final first-innings total (linear model, same controls).
- Checks: innings of 6+ balls; arrival in the death overs or earlier; no controls for arrival.
- Added after the results: direct matching, to see whether the answer depends on the model.

Writes outputs/tables/movi_v2_notout.json.
Usage:  uv run --with pandas,pyarrow,statsmodels python src/movi_v2_notout.py
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

rows = []
for f in Path("data/raw/ipl_json").glob("*.json"):
    j = json.loads(f.read_text())
    o = j["info"]["outcome"]
    if not o.get("winner") or o.get("method"):
        continue
    for k, inn in enumerate([x for x in j["innings"] if not x.get("super_over")][:2]):
        bat, order, score, legal = {}, [], 0, 0
        for ov in inn.get("overs", []):
            for d in ov["deliveries"]:
                for b in (d["batter"], d["non_striker"]):
                    if b not in bat:
                        order.append(b)
                        bat[b] = dict(pos=len(order), arrive=legal, at=score, runs=0, balls=0, out=False, retired=False)
                e = d.get("extras", {})
                bat[d["batter"]]["runs"] += d["runs"]["batter"]
                bat[d["batter"]]["balls"] += "wides" not in e
                score += d["runs"]["total"]
                legal += "wides" not in e and "noballs" not in e
                for w in d.get("wickets", []):
                    if w["player_out"] in bat:
                        bat[w["player_out"]]["retired" if w["kind"] in ("retired hurt", "retired not out") else "out"] = True
        for b, v in bat.items():
            rows.append(dict(match=f.stem, season=int(str(j["info"]["dates"][0])[:4]), innings=k + 1, batter=b, total=score, win=int(o["winner"] == inn["team"]), **v))
D = pd.DataFrame(rows)
D["over"] = D["arrive"] / 6
D["bin"] = D["arrive"] // 12                                            # norm: mean score on arrival, by season and two-over block
D["ahead"] = D["at"] - D.groupby(["season", "innings", "bin"])["at"].transform("mean")
D = D[D["pos"].between(4, 7) & (D["balls"] > 0) & ~D["retired"]].copy()
D["notout"] = (~D["out"]).astype(int)
CTRL = "runs + I(runs**2) + balls + I(balls**2) + over + I(over**2) + ahead + C(pos) + C(season)"


def fit(d, controls=CTRL):
    g = {"groups": d["match"].astype("category").cat.codes}
    m = smf.logit("win ~ notout + " + controls, d).fit(disp=0, cov_type="cluster", cov_kwds=g)
    a = [m.predict(d.assign(notout=v)).mean() for v in (0, 1)]
    lo, hi = m.conf_int().loc["notout"]
    t = smf.ols("total ~ notout + " + controls, d).fit(cov_type="cluster", cov_kwds=g)
    # turn the interval into percentage points by moving the coefficient alone
    def shift(c):
        x = np.log(p0 / (1 - p0)) + c
        return float((1 / (1 + np.exp(-x)) - p0).mean())
    p0 = m.predict(d.assign(notout=0))
    return {"n": len(d), "matches": int(d["match"].nunique()), "not_outs": int(d["notout"].sum()), "raw_win": [round(float(d.loc[d["notout"] == v, "win"].mean()), 3) for v in (0, 1)],
            "win_gap": round(float(a[1] - a[0]), 4), "win_ci": [round(shift(lo), 4), round(shift(hi), 4)], "p": round(float(m.pvalues["notout"]), 4),
            "ten_runs": round(float((m.predict(d.assign(runs=d["runs"] + 10)) - m.predict(d)).mean()), 4),
            "total_gap": round(float(t.params["notout"]), 2), "total_ci": [round(float(x), 2) for x in t.conf_int().loc["notout"]], "total_p": round(float(t.pvalues["notout"]), 4)}


F = D[D["innings"] == 1]
R = {"first innings": fit(F), "first, 6+ balls": fit(F[F["balls"] >= 6]), "first, arrived before over 16": fit(F[F["over"] < 15]), "first, arrived from over 16": fit(F[F["over"] >= 15]),
     "first, no arrival controls": fit(F, "runs + I(runs**2) + balls + I(balls**2) + C(season)"), "chase": fit(D[D["innings"] == 2])}


def matched(d, limit=1.5, near=5):
    """Each not-out innings against its nearest dismissed innings from other matches."""
    d = d.reset_index(drop=True)
    X = d[["runs", "balls", "over", "ahead", "pos"]].to_numpy(float) / np.array([5, 4, 1.5, 12, 1])
    no, ou, m, w = np.where(d["notout"] == 1)[0], np.where(d["notout"] == 0)[0], d["match"].to_numpy(), d["win"].to_numpy()
    gap, who = [], []
    for i in no:
        q = np.sqrt(((X[ou] - X[i]) ** 2).sum(1))
        q[m[ou] == m[i]] = np.inf
        k = np.argsort(q)[:near]
        k = k[q[k] < limit]
        if len(k):
            gap.append(w[i] - w[ou[k]].mean()), who.append(m[i])
    u = np.unique(who, return_inverse=True)[1]
    tot, cnt, rng = np.bincount(u, gap), np.bincount(u), np.random.default_rng(1)
    bs = [tot[i].sum() / cnt[i].sum() for i in (rng.integers(0, len(tot), len(tot)) for _ in range(2000))]
    return {"matched": len(gap), "of": len(no), "win_gap": round(float(np.mean(gap)), 4), "win_ci": np.percentile(bs, [2.5, 97.5]).round(4).tolist()}


R["first, matched"] = matched(F)
Path("outputs/tables/movi_v2_notout.json").write_text(json.dumps(R, indent=1))
for k, v in R.items():
    print(k, json.dumps(v))
