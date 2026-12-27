"""
MOVI in two other leagues: the Big Bash League (BBL) and the Caribbean Premier League (CPL).

Design, fixed before any BBL or CPL result was seen:
- Data: Cricsheet men's matches (Open Data Commons Attribution License). Every season whose final has
  been played. Both leagues are reported, whatever they show.
- Main test: MOVI exactly as defined for the IPL (average position 4-7, at least 7 innings, equal weights).
- Second test: at least 5 innings, about half of a ten-match league stage, because both leagues are shorter.
- A season needs at least five batters in the pool to be ranked.
- Reported for each: where the leading run-scorer batted; balls faced by openers and the pool; how often the
  leader comes first in 2,000 resamples; split-half reliability and held-out scoring over 500 splits, against
  the published measures with and without credit for not-outs; the not-out model of movi_v2_notout.py
  (positions 4-7, first innings); and the leaders kept with a lower position bound of 3.5.
- Added after the results were seen: the official BBL season pages and published CPL season tables showed that some
  matches in the seasons listed in GAPS are not in Cricsheet, so everything is repeated without those seasons.
- The IPL is run through the same code as a check. It must reproduce the paper.

Writes outputs/tables/movi_v2_leagues.json.
Usage:  uv run --with pandas,scipy,statsmodels python src/movi_v2_leagues.py
Data:   https://cricsheet.org/downloads/ (bbl_male_json.zip, cpl_male_json.zip), unzipped in data/raw/leagues/
"""

import json
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats

LEAGUES = {"IPL": "data/raw/ipl_json", "BBL": "data/raw/leagues/bbl", "CPL": "data/raw/leagues/cpl"}
GAPS = {"BBL": ["2011/12", "2012/13", "2013/14", "2014/15", "2015/16"], "CPL": ["2013", "2014", "2016"]}
VOID = "1473495"                                                        # replayed 2025 IPL match
COLS = ["runs", "balls", "out", "runs_no", "no", "adj", "adj_no", "exp"]
PICK = ["movi", "runs", "bk", "tg", "et", "bk_nc", "tg_nc", "et_nc"]
CTRL = "runs + I(runs**2) + balls + I(balls**2) + over + I(over**2) + ahead + C(pos) + C(season)"


def load(league):
    rows, balls, finals, matches = [], defaultdict(lambda: [0, 0]), set(), set()
    for f in sorted(Path(LEAGUES[league]).glob("*.json")):
        j = json.loads(f.read_text())
        i, o = j["info"], j["info"]["outcome"]
        season = i["dates"][0][:4] if league == "IPL" else str(i["season"])
        if i.get("event", {}).get("stage") == "Final":
            finals.add(season)
        if f.stem == VOID:
            continue
        for k, inn in enumerate([x for x in j["innings"] if not x.get("super_over")][:2]):
            bat, score, legal = {}, 0, 0
            for ov in inn.get("overs", []):
                for d in ov["deliveries"]:
                    for b in (d["batter"], d["non_striker"]):
                        bat.setdefault(b, dict(pos=len(bat) + 1, arrive=legal, at=score, runs=0, balls=0, d=0, faced=defaultdict(int), out=False, retired=False))
                    e, v, r = d.get("extras", {}), bat[d["batter"]], d["runs"]["batter"]
                    v["runs"] += r
                    v["d"] += 1
                    if "wides" not in e:
                        v["balls"] += 1
                        v["faced"][ov["over"]] += 1
                        balls[season, ov["over"]][0] += r
                        balls[season, ov["over"]][1] += 1
                    score += d["runs"]["total"]
                    legal += "wides" not in e and "noballs" not in e
                    for w in d.get("wickets", []):
                        if w["player_out"] in bat:
                            bat[w["player_out"]]["retired" if w["kind"] in ("retired hurt", "retired not out") else "out"] = True
            clear = bool(o.get("winner")) and not o.get("method")
            rows += [dict(match=f.stem, season=season, innings=k + 1, batter=b, total=score, clear=clear, win=int(o.get("winner") == inn["team"]), **v) for b, v in bat.items()]
    D = pd.DataFrame(rows)
    D = D[D["season"].isin(finals)].reset_index(drop=True)
    rate = {k: r / n for k, (r, n) in balls.items()}
    D["exp"] = [sum(n * rate[s, ov] for ov, n in f.items()) for s, f in zip(D["season"], D["faced"])]
    return D.drop(columns="faced")


def measures(m, n):
    """m: last axis COLS. Statistics for each batter-season from summed innings."""
    r, bl, o, rn, no, ad, an, ex = np.moveaxis(m, -1, 0)
    rpi, sr = r / n, 100 * r / np.maximum(bl, 1)
    e, et = [(x - y + (2.1 - .005 * y / np.maximum(no, 1)) * y) / n for x, y in ((r, rn), (ad, an))]
    return {"rpi": rpi, "sr": sr, "runs": r, "bk": np.sqrt(r / np.maximum(o, 1) * sr), "tg": e * np.sqrt(sr), "et": et, "bk_nc": np.sqrt(rpi * sr),
            "tg_nc": rpi * np.sqrt(sr), "et_nc": ad / n, "rae": (r - ex) / n}


def z(x):
    return (x - x.mean(-1, keepdims=True)) / x.std(-1, ddof=1, keepdims=True)


def add(v):
    return v | {"movi": (z(v["rpi"]) + z(v["sr"])) / 2}


def ci(d):
    return [round(float(x), 2) for x in stats.t.interval(.95, len(d) - 1, np.mean(d), stats.sem(d))]


def rank_pct(x):
    return stats.rankdata(x, axis=-1) / x.shape[-1]


def pool_tests(X, T, lo, m, seed=1, B=2000, SPLITS=500, full=True):
    Q = T[T["pos"].between(lo, 7) & (T["n"] >= m)]
    sizes = Q.groupby("season").size()
    use = sizes[sizes >= 5].index.tolist()
    lead, first, pa, pb, held = {}, {}, [], [], {c: [] for c in PICK}
    rng = np.random.default_rng(seed)
    g = {k: v[COLS].to_numpy(float) for k, v in X.groupby(["season", "batter"])}
    for s in use:
        names = Q.loc[Q["season"] == s, "batter"].tolist()
        A = [g[s, b] for b in names]
        n = np.array([len(a) for a in A])
        full_ = add(measures(np.array([a.sum(0) for a in A]), n))["movi"]
        j = int(full_.argmax())
        lead[s] = [names[j], round(float(full_[j]), 2)]
        if not full:
            continue
        M = np.stack([a[rng.integers(0, len(a), (B, len(a)))].sum(1) for a in A], 1)
        first[s] = float((add(measures(M, n))["movi"].argmax(1) == j).mean())
        H = [[], []]
        for a in A:                                                     # odd and even places in a random order, as in movi_v2.py
            o = a[rng.random((SPLITS, len(a))).argsort(1)]
            H[0].append(o[:, 0::2].sum(1)), H[1].append(o[:, 1::2].sum(1))
        a, b = [add(measures(np.stack(h, 1), k)) for h, k in zip(H, ((n + 1) // 2, n // 2))]
        pa.append(rank_pct(a["movi"])), pb.append(rank_pct(b["movi"]))
        zb = z(b["rae"])
        for c in PICK:
            held[c].append(np.take_along_axis(zb, a[c].argmax(1)[:, None], 1).mean())
    R = {"batter_seasons": int(sizes[use].sum()), "seasons": len(use), "left_out": [s for s in sorted(T["season"].unique()) if s not in use],
         "pool_sizes": sizes[use].agg(["min", "median", "max"]).tolist(), "leaders": lead}
    if not full:
        return R
    pa, pb = np.concatenate(pa, 1), np.concatenate(pb, 1)

    def rel(idx, k):
        u, v = pa[:k, idx], pb[:k, idx]
        u, v = u - u.mean(1, keepdims=True), v - v.mean(1, keepdims=True)
        return float(((u * v).sum(1) / np.sqrt((u ** 2).sum(1) * (v ** 2).sum(1))).mean())
    N = pa.shape[1]
    bs = [rel(rng.integers(0, N, N), 100) for _ in range(1000)]
    held = {c: np.array(v) for c, v in held.items()}
    return R | {"leader_first": round(float(np.mean(list(first.values()))), 3), "leader_first_by_season": {s: round(v, 2) for s, v in first.items()},
                "split_half": round(rel(np.arange(N), SPLITS), 3), "split_half_ci": np.percentile(bs, [2.5, 97.5]).round(3).tolist(),
                "held_out": {c: round(float(v.mean()), 2) for c, v in held.items()},
                "held_out_diff": {c: [round(float((held["movi"] - held[c]).mean()), 2)] + ci(held["movi"] - held[c]) for c in PICK[1:]}}


def not_out(D):
    D = D[D["clear"]].copy()
    D["over"], D["bin"] = D["arrive"] / 6, D["arrive"] // 12
    D["ahead"] = D["at"] - D.groupby(["season", "innings", "bin"])["at"].transform("mean")
    d = D[(D["innings"] == 1) & D["pos"].between(4, 7) & (D["balls"] > 0) & ~D["retired"]].copy()
    d["notout"] = (~d["out"]).astype(int)
    kw = dict(cov_type="cluster", cov_kwds={"groups": d["match"].astype("category").cat.codes})
    m, t = smf.logit("win ~ notout + " + CTRL, d).fit(disp=0, **kw), smf.ols("total ~ notout + " + CTRL, d).fit(**kw)
    p0 = m.predict(d.assign(notout=0))
    sh = lambda c: round(100 * float((1 / (1 + np.exp(-(np.log(p0 / (1 - p0)) + c))) - p0).mean()), 1)
    return {"n": len(d), "not_outs": int(d["notout"].sum()), "win_gap": sh(m.params["notout"]), "win_ci": [sh(c) for c in m.conf_int().loc["notout"]],
            "ten_runs": round(100 * float((m.predict(d.assign(runs=d["runs"] + 10)) - m.predict(d)).mean()), 1),
            "total_gap": round(float(t.params["notout"]), 1), "total_ci": [round(float(x), 1) for x in t.conf_int().loc["notout"]]}


def run(league, drop=()):
    D = load(league)
    D = D[~D["season"].isin(drop)].reset_index(drop=True)
    X = D[D["d"] > 0].copy()
    X["no"] = ~X["out"]
    mt = X.groupby("match")[["runs", "balls"]].transform("sum")
    X["adj"] = X["runs"] * np.sqrt((X["runs"] / X["balls"].clip(lower=1)) / (mt["runs"] / mt["balls"]))
    X["runs_no"], X["adj_no"], X["pw"] = X["runs"] * X["no"], X["adj"] * X["no"], X["pos"] * X["d"]
    T = X.groupby(["season", "batter"]).agg(n=("runs", "size"), runs=("runs", "sum"), balls=("balls", "sum"), d=("d", "sum"), pw=("pw", "sum")).reset_index()
    T["pos"], T["sr"] = T["pw"] / T["d"], T["runs"] / T["balls"].clip(lower=1)
    O = T.sort_values(["runs", "sr"], ascending=False).groupby("season").head(1).set_index("season").sort_index()
    R = {"seasons": int(T["season"].nunique()), "matches": int(X["match"].nunique()), "deliveries": int(X["d"].sum()),
         "run_leader_pos": {s: [r["batter"], round(float(r["pos"]), 1)] for s, r in O.iterrows()}, "run_leader_middle": int((O["pos"] >= 4).sum())}
    for m in (7, 5):
        q = pool_tests(X, T, 4, m)
        wide = pool_tests(X, T, 3.5, m, full=False)["leaders"]
        q["same_from_3.5"] = sum(wide[s][0] == q["leaders"][s][0] for s in q["leaders"])
        reg = T[T["n"] >= m]
        q["median_balls"] = {"openers": float(reg.loc[reg["pos"] <= 2, "balls"].median()), "pool": float(reg.loc[reg["pos"].between(4, 7), "balls"].median())}
        R[f"min {m}"] = q
    return league + (" without gaps" if drop else ""), R | {"not_out_model": not_out(D)}


if __name__ == "__main__":
    with Pool(5) as p:
        R = dict(p.starmap(run, [(l,) for l in LEAGUES] + list(GAPS.items())))
    Path("outputs/tables/movi_v2_leagues.json").write_text(json.dumps(R, indent=1))
    for k, v in R.items():
        for a, b in v.items():
            print(k, a, json.dumps(b))
