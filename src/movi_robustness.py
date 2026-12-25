"""
MOVI robustness and validity checks for the Paper 2 manuscript.

Rebuilds MOVI from ball_by_ball.parquet (must match middle_order_index.py), then
tests: component redundancy, sensitivity to weights / thresholds / definitions,
bootstrap uncertainty of the #1 rank, split-half and year-to-year reliability,
agreement with simpler metrics, strike-rate comparison with the run leader (also
on held-out innings), alternative designs, a minimum-balls rule, and published
batting measures.

Writes outputs/tables/movi_robustness.json and movi_bootstrap.csv.

Usage:  uv run --with pandas,pyarrow,scipy python src/movi_robustness.py
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

OUT = Path("outputs/tables")
COMPS = ["mean_rpi", "sr", "death_sr", "median_rpi"]
KEY = ["season", "batter"]
B = 2000
rng = np.random.default_rng(2026)



def innings_table(bbb):
    """One row per batter-innings, with the league-average runs for the same balls."""
    bbb = bbb[bbb["innings"].isin([1, 2])].copy()
    bbb["legal"] = (bbb["extras_type"] != "wide").astype(int)
    bbb["death"] = ((bbb["phase"] == "death") & (bbb["legal"] == 1)).astype(int)
    bbb["death_runs"] = bbb["runs_batter"] * bbb["death"]
    # context benchmark: league scoring rate for the same season and over
    exp = bbb[bbb["legal"] == 1].groupby(["season", "over"])["runs_batter"].mean().rename("exp")
    bbb = bbb.join(exp, on=["season", "over"])
    bbb["exp"] *= bbb["legal"]
    bbb["pp_runs"] = bbb["runs_batter"] * (bbb["phase"] == "powerplay")
    return bbb.groupby(KEY + ["match_id"]).agg(
        date=("date", "first"), sixes=("runs_batter", lambda r: (r == 6).sum()), runs=("runs_batter", "sum"), balls=("legal", "sum"),
        druns=("death_runs", "sum"), dballs=("death", "sum"), exp=("exp", "sum"), pp_runs=("pp_runs", "sum"),
        pos=("batting_position", "first"), deliveries=("runs_batter", "size")).reset_index()


# Punjab v Delhi, 8 May 2025: abandoned and replayed on 24 May, so not in the official records
inn = innings_table(pd.read_parquet("data/processed/ball_by_ball.parquet").query("match_id != '1473495'"))


def season_table(d):
    g = d.assign(pw=d["pos"] * d["deliveries"]).groupby(KEY)
    t = g.agg(runs=("runs", "sum"), balls=("balls", "sum"), druns=("druns", "sum"),
              dballs=("dballs", "sum"), exp=("exp", "sum"), pp_runs=("pp_runs", "sum"), innings=("runs", "size"),
              mean_rpi=("runs", "mean"), median_rpi=("runs", "median"),
              pos_inn=("pos", "mean"), pw=("pw", "sum"), dl=("deliveries", "sum")).reset_index()
    t["avg_pos"] = t["pw"] / t["dl"]
    t["sr"] = 100 * t["runs"] / t["balls"].where(t["balls"] > 0)
    t["death_sr"] = 100 * t["druns"] / t["dballs"].where(t["dballs"] > 0)
    t["rae"] = t["runs"] - t["exp"]          # runs above over-matched expectation
    t["rae100"] = 100 * t["rae"] / t["balls"].where(t["balls"] > 0)
    return t


def z(s):
    return (s - s.mean()) / s.std(ddof=1)


def score(q, comps=COMPS, w=None):
    q = q.copy()
    for c in comps:
        filled = q.groupby("season")[c].transform(lambda s: s.fillna(s.mean()))
        q["z_" + c] = filled.groupby(q["season"]).transform(z)
    Z = q[["z_" + c for c in comps]].to_numpy()
    q["movi"] = Z @ (np.full(len(comps), 1 / len(comps)) if w is None else np.asarray(w))
    return q


def pool(t, lo=4, hi=7, m=7, pos="avg_pos"):
    return t[(t[pos] >= lo) & (t[pos] <= hi) & (t["innings"] >= m)]


def top(q, col="movi"):
    return q.loc[q.groupby("season")[col].idxmax()].set_index("season")["batter"]


T = season_table(inn)
Q = score(pool(T))
base = top(Q)
Q["rank"] = Q.groupby("season")["movi"].rank(ascending=False, method="min")
ref = pd.read_csv(OUT / "middle_order_index_all.csv")
chk = Q.merge(ref, on=KEY, how="outer", suffixes=("", "_ref"))
assert len(chk) == len(ref) == len(Q) and (chk["movi"] - chk["index"]).abs().max() < 0.0051
res = {"n_batter_seasons": len(Q), "pool_per_season": Q.groupby("season").size().describe()[["min", "50%", "max"]].tolist()}

# 1. component redundancy ----------------------------------------------------
Zc = ["z_" + c for c in COMPS]
C = Q[Zc].corr()
ev = np.linalg.eigvalsh(C.to_numpy())[::-1]
res["component_corr"] = C.round(2).values.tolist()
res["pca_explained"] = (ev / ev.sum()).round(3).tolist()
res["no_death_balls"] = int((Q["dballs"] == 0).sum())
res["death_balls_lt30"] = int((Q["dballs"] < 30).sum())

# 2. sensitivity -------------------------------------------------------------
def compare(q):
    t = top(q)
    m = Q.merge(q[KEY + ["movi"]], on=KEY, suffixes=("", "_v"))
    rho = m.groupby("season").apply(lambda g: stats.spearmanr(g["movi"], g["movi_v"])[0], include_groups=False).mean()
    changed = [f"{s}: {base[s]} -> {t[s]}" for s in base.index if t[s] != base[s]]
    return {"same_top": len(base) - len(changed), "mean_rho": round(float(rho), 3), "changed": changed}

sens = {}
for i, c in enumerate(COMPS):
    sens[f"drop {c}"] = compare(score(pool(T), [x for x in COMPS if x != c]))
sens["pos 3.5-7"] = compare(score(pool(T, lo=3.5)))
sens["pos 3.75-7"] = compare(score(pool(T, lo=3.75)))
sens["pos 4-6"] = compare(score(pool(T, hi=6)))
for m in (5, 8, 10):
    sens[f"min {m} innings"] = compare(score(pool(T, m=m)))
sens["innings-weighted position"] = compare(score(pool(T, pos="pos_inn")))
W = rng.dirichlet(np.ones(4), 10000)
Zm = Q[Zc].to_numpy()
hit = {}
for s, idx in Q.reset_index(drop=True).groupby("season").groups.items():
    names = Q["batter"].to_numpy()[idx]
    hit[int(s)] = float((names[(Zm[idx] @ W.T).argmax(axis=0)] == base[s]).mean())
res["sensitivity"] = sens
res["dirichlet_top_share"] = {k: round(v, 3) for k, v in hit.items()}
res["dirichlet_mean"] = round(float(np.mean(list(hit.values()))), 3)

# 3. bootstrap over innings (pool membership held fixed) ----------------------
def bootstrap(inn, Q, base, rng):
    rows = []
    qi = inn.merge(Q[KEY], on=KEY)
    for s, ds in qi.groupby("season"):
        names, M = [], []
        for b, d in ds.groupby("batter"):
            a = d[["runs", "balls", "druns", "dballs"]].to_numpy()
            a = a[rng.integers(0, len(a), (B, len(a)))]
            tot = a.sum(axis=1).astype(float)
            with np.errstate(divide="ignore", invalid="ignore"):
                M.append(np.stack([a[..., 0].mean(1), 100 * tot[:, 0] / tot[:, 1],
                                   100 * tot[:, 2] / tot[:, 3], np.median(a[..., 0], axis=1)], axis=1))
            names.append(b)
        M = np.stack(M, axis=1)                                    # B x players x 4
        M = np.where(np.isfinite(M), M, np.nan)
        M = np.where(np.isnan(M), np.nanmean(M, axis=1, keepdims=True), M)
        idx = ((M - M.mean(1, keepdims=True)) / M.std(1, ddof=1, keepdims=True)).mean(2)
        rk = (-idx).argsort(1).argsort(1) + 1
        j = names.index(base[s])
        p1 = (rk == 1).mean(0)
        # does the published top k contain whoever wins the resample?
        pub = Q[Q.season == s].set_index("batter")["rank"].reindex(names).to_numpy()
        k = np.argsort(-p1)
        ru = [i for i in k if i != j][0]
        lo, hi = np.percentile(idx[:, j], [2.5, 97.5])
        rows.append(dict(season=int(s), batter=base[s], movi=Q[(Q.season == s) & (Q.batter == base[s])]["movi"].iloc[0],
                         ci_lo=lo, ci_hi=hi, p_top1=p1[j], p_top3=(rk[:, j] <= 3).mean(), p_top5=(rk[:, j] <= 5).mean(),
                         list3=p1[pub <= 3].sum(), list5=p1[pub <= 5].sum(),
                         challenger=names[ru], p_challenger=p1[ru], pool=len(names)))
    return pd.DataFrame(rows).round(3)


boot = bootstrap(inn, Q, base, rng)
boot.to_csv(OUT / "movi_bootstrap.csv", index=False)
res["bootstrap"] = {c: round(float(boot[c].mean()), 3) for c in ["p_top1", "p_top3", "p_top5"]}
res["shortlist"] = {c: {"mean": round(float(boot[c].mean()), 3), "min": float(boot[c].min()), "max": float(boot[c].max())} for c in ["list3", "list5"]}
res["bootstrap"]["seasons_p_top1_ge_half"] = int((boot["p_top1"] >= .5).sum())

# 4. reliability --------------------------------------------------------------
METRICS = ["movi", "runs", "mean_rpi", "median_rpi", "sr", "death_sr", "rae"]
o = inn.merge(Q[KEY], on=KEY)
# within-season ranks so that season scoring inflation does not create reliability
def wcorr(d, a, b, by):
    x, y = d.groupby(by)[a].rank(pct=True), d.groupby(by)[b].rank(pct=True)
    ok = x.notna() & y.notna()
    return stats.pearsonr(x[ok], y[ok])
halves = []
for _ in range(100):                         # random splits of each batter's innings
    o["u"] = rng.random(len(o))
    half = o.groupby(KEY)["u"].rank(method="first") % 2
    h = [score(season_table(o[half == k])) for k in (0, 1)]
    m = h[0].merge(h[1], on=KEY, suffixes=("_a", "_b"))
    halves.append({c: wcorr(m, c + "_a", c + "_b", "season")[0] for c in METRICS})
halves = pd.DataFrame(halves).mean()
res["split_half"] = halves.round(3).to_dict()
res["split_half_spearman_brown"] = (2 * halves / (1 + halves)).round(3).to_dict()
nx = Q.assign(season=Q["season"] + 1)
yy = nx.merge(Q, on=KEY, suffixes=("_a", "_b"))
res["year_to_year"] = {"n": len(yy), **{c: round(float(wcorr(yy, c + "_a", c + "_b", "season")[0]), 3) for c in METRICS}}

# 5. agreement with simpler metrics ------------------------------------------
def within_rho(a, b):
    return round(float(Q.groupby("season").apply(lambda g: stats.spearmanr(g[a], g[b], nan_policy="omit")[0], include_groups=False).mean()), 3)
Q["rae_inn"] = Q["rae"] / Q["innings"]
res["agreement"] = {c: {"rho": within_rho("movi", c), "same_top": int((top(Q, c) == base).sum()),
                        "changed": [f"{s}: {top(Q, c)[s]}" for s in base.index if top(Q, c)[s] != base[s]]}
                    for c in ["runs", "mean_rpi", "sr", "rae", "rae_inn"]}
res["movi_vs"] = {c: within_rho("movi", c) for c in ["avg_pos", "innings", "balls"]}
early, late = Q[Q["avg_pos"] < 5], Q[Q["avg_pos"] >= 5]
res["position_split"] = {"n_early": len(early), "n_late": len(late),
                         "mean_early": round(early["movi"].mean(), 3), "mean_late": round(late["movi"].mean(), 3),
                         "tops_early": int((Q[Q["rank"] == 1]["avg_pos"] < 5).sum())}

# 6. MOVI #1 vs season run leader (Orange Cap) --------------------------------
def ci95(d):                                 # t interval over the 19 seasons
    return [round(float(x), 1) for x in stats.t.interval(.95, len(d) - 1, d.mean(), stats.sem(d))]


T["run_rank"] = T.groupby("season")["runs"].rank(ascending=False, method="min")
oc = T.loc[T.sort_values("sr", ascending=False).groupby("season")["runs"].idxmax()].set_index("season")
mv = T.merge(base.rename("batter").reset_index(), on=KEY).set_index("season")
ph = {}
for nm, col in [("sr", "sr"), ("over_adjusted_per100", "rae100")]:
    d = mv[col] - oc[col]
    ph[nm] = {"higher_in": int((d > 0).sum()), "mean_gap": round(d.mean(), 1), "ci95": ci95(d), "wilcoxon_p": float(stats.wilcoxon(d).pvalue)}
med = Q.groupby("season")["sr"].median() - oc["sr"]
ph["pool_median_sr"] = {"higher_in": int((med > 0).sum()), "mean_gap": round(med.mean(), 1)}
ph["movi_run_rank"] = {int(s): int(r) for s, r in mv["run_rank"].items()}
ph["movi_balls_median"], ph["oc_balls_median"] = float(mv["balls"].median()), float(oc["balls"].median())
ph["table"] = [dict(season=int(s), oc=oc.batter[s], oc_runs=int(oc.runs[s]), oc_balls=int(oc.balls[s]), oc_sr=round(oc.sr[s], 1),
                    movi=mv.batter[s], runs=int(mv.runs[s]), balls=int(mv.balls[s]), sr=round(mv.sr[s], 1)) for s in mv.index]
res["vs_orange_cap"] = ph
for nm, g in {"openers": T[(T["avg_pos"] <= 2) & (T["innings"] >= 7)], "movi_pool": Q}.items():
    res[f"opportunity_{nm}"] = {"n": len(g), "median_balls": float(g["balls"].median()),
                                "powerplay_run_share": round(float(g["pp_runs"].sum() / g["runs"].sum()), 3)}
# awards that can be checked in the data: most sixes, and the Super Striker rule
# (highest strike rate, 100+ balls and 7+ matches; first awarded in 2018)
T["sixes"] = inn.groupby(KEY)["sixes"].sum().reindex(pd.MultiIndex.from_frame(T[KEY])).to_numpy()
fast = top(T[(T["balls"] >= 100) & (T["innings"] >= 7)], "sr")
res["awards_in_data"] = {
    "led_sixes": [int(s) for s in base.index if T[(T.season == s) & (T.batter == base[s])]["sixes"].iloc[0] == T[T.season == s]["sixes"].max()],
    "led_super_striker_rule": [int(s) for s in base.index if fast[s] == base[s]]}
res["max_oc_avg_pos"] = round(float(oc["avg_pos"].max()), 2)

# 7. MOVI leader vs run leader on held-out innings ----------------------------
# Both leaders are picked on a random half of each batter's innings and compared
# on the other half, so neither is rewarded for the luck that got them picked.
rng2 = np.random.default_rng(7)


def halve(d, rng):
    u = pd.Series(rng.random(len(d)), index=d.index)
    return u.groupby([d["season"], d["batter"]]).rank(method="first") % 2


allq = inn.merge(T.loc[T["innings"] >= 7, KEY], on=KEY)
gaps = []
for i in range(300):
    h = halve(allq, rng2)
    a, b = season_table(allq[h == 1]), season_table(allq[h == 0]).set_index(KEY)
    lead = {"movi": top(score(a.merge(Q[KEY], on=KEY))), "runs": top(a, "runs")}
    v = {k: b.loc[list(zip(t.index, t))].reset_index("batter") for k, t in lead.items()}
    gaps.append((v["movi"][["sr", "rae100"]] - v["runs"][["sr", "rae100"]]).assign(i=i).reset_index())
gaps = pd.concat(gaps).groupby("season")[["sr", "rae100"]].mean()
res["held_out"] = {c: {"mean_gap": round(gaps[c].mean(), 1), "higher_in": int((gaps[c] > 0).sum()),
                       "ci95": ci95(gaps[c]),
                       "wilcoxon_p": round(float(stats.wilcoxon(gaps[c]).pvalue), 3)} for c in gaps}

# 8. reliability of alternative designs, with intervals; top-order benchmark ----
DESIGNS = {"movi": COMPS, "no death_sr": ["mean_rpi", "sr", "median_rpi"], "no median": ["mean_rpi", "sr", "death_sr"],
           "mean_rpi + sr": ["mean_rpi", "sr"], "mean_rpi + rae100": ["mean_rpi", "rae100"]}


def reliability(inn, keys, rng, designs=DESIGNS, n=100):
    """Mean split-half r of within-season percentile ranks; 95% CI resamples batter-seasons."""
    o = inn.merge(keys, on=KEY)
    R = {d: [] for d in designs}
    for _ in range(n):
        h = halve(o, rng)
        t = [season_table(o[h == k]).sort_values(KEY).reset_index(drop=True) for k in (0, 1)]
        for d, comps in designs.items():
            R[d].append([score(x, comps).groupby("season")["movi"].rank(pct=True).to_numpy() for x in t])
    pick = rng.integers(0, len(keys), (1000, len(keys)))

    def r(x, y):                             # row-wise correlation, averaged over splits
        x, y = x - x.mean(-1, keepdims=True), y - y.mean(-1, keepdims=True)
        return ((x * y).sum(-1) / np.sqrt((x ** 2).sum(-1) * (y ** 2).sum(-1))).mean(0)
    out = {}
    for d, a in R.items():
        a = np.array(a)
        bs = [r(a[:, 0, p], a[:, 1, p]) for p in pick]
        out[d] = {"r": round(float(r(a[:, 0], a[:, 1])), 3), "ci95": np.percentile(bs, [2.5, 97.5]).round(3).tolist()}
    return out


res["design_reliability"] = reliability(inn, Q[KEY], rng2)
for d, comps in DESIGNS.items():
    q = score(pool(T), comps)
    p = q.assign(season=q["season"] + 1).merge(q, on=KEY, suffixes=("_a", "_b"))
    res["design_reliability"][d] |= {k: v for k, v in compare(q).items() if k != "changed"} | {"year_to_year": round(float(wcorr(p, "movi_a", "movi_b", "season")[0]), 3)}
topo = T[(T["avg_pos"] < 4) & (T["innings"] >= 7)]
res["top_order"] = {"n": len(topo), **reliability(inn, topo[KEY], rng2, {"movi": COMPS})["movi"]}

# 9. minimum balls per innings ---------------------------------------------------
# Does ignoring short innings (under 6 balls), or requiring 7 longer ones to qualify,
# make the leader less dependent on luck? Kept apart from the sensitivity table in 2.
rng3 = np.random.default_rng(6)
outs = set()                                 # who was dismissed is only in the raw match files
for f in Path("data/raw/ipl_json").glob("*.json"):
    for i in [i for i in json.loads(f.read_text())["innings"] if not i.get("super_over")][:2]:
        for d in (d for over in i.get("overs", []) for d in over["deliveries"]):
            outs |= {(f.stem, w["player_out"]) for w in d.get("wickets", []) if w["kind"] not in ("retired hurt", "retired not out")}
mine = inn.merge(Q[KEY], on=KEY)
short = mine[mine["balls"] < 6]
dismissed = [(str(m), b) in outs for m, b in zip(short["match_id"], short["batter"])]
long = inn[inn["balls"] >= 6]
n6 = long.groupby(KEY).size()
regular = T[pd.MultiIndex.from_frame(T[KEY]).isin(n6[n6 >= 7].index)]


def ranked(q):
    return q.assign(rank=q.groupby("season")["movi"].rank(ascending=False, method="min"))


def p_first(d, q):
    return round(float(bootstrap(d, q, top(q), np.random.default_rng(2026))["p_top1"].mean()), 3)


ignore, require = ranked(score(pool(season_table(long)))), ranked(score(pool(regular)))
size, fewer = require.groupby("season").size(), []
for _ in range(20):                          # control: today's rule with as few rivals, dropped at random
    u = pd.Series(rng3.random(len(Q)), index=Q.index).where(Q["rank"] > 1, -1)
    fewer.append(p_first(inn, ranked(score(Q[u.groupby(Q["season"]).rank() <= Q["season"].map(size)]))))
res["min_balls"] = {
    "short_share": round(len(short) / len(mine), 3), "short_dismissed": round(float(np.mean(dismissed)), 3),
    "current": {"n": len(Q), "p_top1": p_first(inn, Q)},
    "random_smaller_pool_p_top1": round(float(np.mean(fewer)), 3),
    "share_kept_by_require": {nm: round(float(g[KEY].merge(require[KEY], on=KEY).shape[0] / len(g)), 3)
                              for nm, g in {"pos 4-5": Q[Q["avg_pos"] < 5], "pos 5-7": Q[Q["avg_pos"] >= 5]}.items()}}
for nm, d, q in [("ignore_short", long, ignore), ("require_7_long", inn, require)]:
    c = compare(q)
    res["min_balls"][nm] = {"n": len(q), "same_top": c["same_top"], "changed": c["changed"], "p_top1": p_first(d, q),
                            "split_half": reliability(d, q[KEY], rng3, {"movi": COMPS})["movi"]}

# 10. overlapping components and published batting measures ------------------------
# Do the overlapping components distort
# equal weights, and does MOVI add anything to measures that already exist?
rng4 = np.random.default_rng(10)
ones, C4 = np.ones(4), C.to_numpy()
themes = Q[KEY].assign(many=(Q["z_mean_rpi"] + Q["z_median_rpi"]) / 2, fast=(Q["z_sr"] + Q["z_death_sr"]) / 2)
mv_w = np.linalg.solve(C4, ones) / (ones @ np.linalg.solve(C4, ones))   # discounts overlap
pc_w = np.abs(np.linalg.eigh(C4)[1][:, -1])
ov = {f"{a} + {b}": compare(score(pool(T), [a, b])) for a in ("mean_rpi", "median_rpi") for b in ("sr", "death_sr")}
ov["two themes"] = compare(score(themes, ["many", "fast"]))
ov["min-variance weights"] = compare(score(pool(T), w=mv_w)) | {"weights": mv_w.round(3).tolist()}
ov["first principal component"] = compare(score(pool(T), w=pc_w / pc_w.sum())) | {"weights": (pc_w / pc_w.sum()).round(3).tolist()}
res["overlap"] = ov

# Barr & Kantor (2004): AVE^(1-a) SR^a. Lemmer: TG = e26 (SR/GSR)^.5 (2008, series rate as
# revised in 2011) and ET (2011) = e26 of runs scaled by (match SR / all players' match SR)^.5
inn["out"] = [(str(m), b) in outs for m, b in zip(inn["match_id"], inn["batter"])]
mt = inn.groupby("match_id")[["runs", "balls"]].transform("sum")
inn["adj"] = inn["runs"] * np.sqrt((inn["runs"] / inn["balls"].clip(lower=1)) / (mt["runs"] / mt["balls"]))
gsr = 100 * inn.groupby("season")["runs"].sum() / inn.groupby("season")["balls"].sum()


SUMS = ["n", "runs", "balls", "out", "no", "runs_no", "adj", "adj_no"]
inn["n"], inn["no"] = 1, ~inn["out"]
inn["runs_no"], inn["adj_no"] = inn["runs"] * inn["no"], inn["adj"] * inn["no"]


def measures(a, season):                     # a: SUMS over a batter's innings, on the last axis
    n, r, b, o, no, rno, t, tno = np.moveaxis(np.asarray(a, float), -1, 0)
    sr = 100 * r / np.maximum(b, 1)
    ave = r / np.maximum(o, 1)                        # never out: counted as out once
    e26 = lambda tot, unb: (tot - unb + (2.1 - .005 * unb / np.maximum(no, 1)) * unb) / n    # Lemmer (2008)
    rate = np.sqrt(sr / np.asarray(gsr.loc[season]))
    return {"bk50": np.sqrt(ave * sr), "bk25": ave ** .75 * sr ** .25, "bk75": ave ** .25 * sr ** .75,
            "tg": e26(r, rno) * rate, "et": e26(t, tno),
            "bk50_no_credit": np.sqrt(r / n * sr), "tg_no_credit": r / n * rate, "et_no_credit": t / n}


def published(d):
    g = d.groupby(KEY)[SUMS].sum()
    return g[["out"]].rename(columns={"out": "outs"}).assign(**measures(g.to_numpy(), g.index.get_level_values("season"))).reset_index()


pt = inn[(inn["season"] == 2009) & inn["batter"].isin(["MK Pandey", "AB de Villiers", "KC Sangakkara", "YK Pathan"])]
assert np.allclose(published(pt).set_index("batter")["et"].loc[["MK Pandey", "AB de Villiers", "KC Sangakkara", "YK Pathan"]],
                   [69.92, 55.60, 32.11, 26.24], atol=.02)      # Lemmer (2011), Table 1
PUB = ["bk50", "bk25", "bk75", "tg", "et", "bk50_no_credit", "tg_no_credit", "et_no_credit"]
HELD = ["movi", "bk50", "tg", "et", "runs", "bk50_no_credit", "tg_no_credit", "et_no_credit"]
mine = inn.merge(Q[KEY], on=KEY)
P = Q.merge(published(mine), on=KEY)
pr = {c: [] for c in ["movi"] + PUB}
held = []
for i in range(500):
    h = halve(mine, rng4)
    t = [score(season_table(mine[h == k])).merge(published(mine[h == k]), on=KEY) for k in (0, 1)]
    m = t[0].merge(t[1], on=KEY, suffixes=("_a", "_b"))
    for c in pr:
        pr[c].append(wcorr(m, c + "_a", c + "_b", "season")[0])
    # season leader picked on one half, scored on the other against the same pool
    v = t[1].assign(rae_inn=t[1]["rae"] / t[1]["innings"]).set_index(KEY)
    cols = ["mean_rpi", "sr", "death_sr", "rae_inn"]
    v = v[cols].groupby("season").transform(z)
    for c in HELD:
        held.append(v.loc[list(zip(top(t[0], c).index, top(t[0], c)))].reset_index().assign(by=c, i=i))
held = pd.concat(held).groupby(["by", "season"])[cols].mean()
py = P.assign(season=P["season"] + 1).merge(P, on=KEY, suffixes=("_a", "_b"))


def p_first_pub(c):                          # as section 3, for a published measure
    lead, out = top(P, c), []
    for s, ds in mine.groupby("season"):
        names, V = zip(*[(b, measures(g[SUMS].to_numpy(float)[rng4.integers(0, len(g), (B, len(g)))].sum(1), s)[c]) for b, g in ds.groupby("batter")])
        out.append((np.stack(V, 1).argmax(1) == names.index(lead[s])).mean())
    return round(float(np.mean(out)), 3)


Pr = lambda a, b: round(float(P.groupby("season").apply(lambda g: stats.spearmanr(g[a], g[b], nan_policy="omit")[0], include_groups=False).mean()), 4)
P["rae_inn"] = P["rae"] / P["innings"]
res["published"] = {"never_out": int((P["outs"] == 0).sum())}
for c in ["movi"] + PUB:
    t = top(P, c)
    res["published"][c] = {"same_top": int((t == base).sum()), "rho": Pr("movi", c), "changed": [f"{s}: {t[s]}" for s in base.index if t[s] != base[s]],
                           "split_half": round(float(np.mean(pr[c])), 3), "year_to_year": round(float(wcorr(py, c + "_a", c + "_b", "season")[0]), 4),
                           "rho_with": {k: Pr(c, k) for k in ["avg_pos", "death_sr", "rae_inn", "sr", "mean_rpi"]}}
for c in [c for c in HELD if c not in ("movi", "runs")]:
    res["published"][c]["p_top1"] = p_first_pub(c)
res["published"]["held_out_z"] = {c: held.loc[c].mean().round(2).to_dict() for c in HELD}
d = {(c, k): held.loc["movi"][k] - held.loc[c][k] for c in HELD[1:] for k in cols}
res["published"]["held_out_movi_minus"] = {f"{c} {k}": {"mean": round(float(x.mean()), 2), "ci95": [round(float(y), 2) for y in stats.t.interval(.95, 18, x.mean(), stats.sem(x))]} for (c, k), x in d.items()}
# the same measures over every batter with 7+ innings: does the middle order ever lead?
A = published(inn.merge(T.loc[T["innings"] >= 7, KEY], on=KEY)).merge(T[KEY + ["avg_pos"]], on=KEY)
mid = pd.MultiIndex.from_frame(A[KEY]).isin(pd.MultiIndex.from_frame(Q[KEY]))
res["published"]["all_batters"] = {}
for c in ["bk50", "tg", "et"]:
    rk = A.groupby("season")[c].rank(ascending=False, method="min")
    res["published"]["all_batters"][c] = {"mid_leads": [f"{s} {b}" for s, b in A.loc[(rk == 1) & mid, KEY].to_numpy()],
                                         "best_mid_rank_median": float(rk[mid].groupby(A["season"]).min().median()), "mid_in_top10": round(float(mid[rk <= 10].mean()), 3)}
res["published"]["all_batters"]["mid_share"] = round(float(mid.mean()), 3)

(OUT / "movi_robustness.json").write_text(json.dumps(res, indent=1))
print(json.dumps({k: v for k, v in res.items()}, indent=None))
print(boot.to_string())
