"""
Two-statistic MOVI: every number in paper/movi_v2 comes from this script.

MOVI = mean of within-season z-scores of runs per innings and strike rate, among batters
with average position 4-7 and at least 7 innings. The four-statistic version (adding
death-over strike rate and median) is in middle_order_index.py and movi_robustness.py.

Writes outputs/tables/movi_v2.json, movi_v2_leaders.csv and movi_v2_scores.csv.

Usage:  uv run --with pandas,pyarrow,scipy python src/movi_v2.py
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

OUT = Path("outputs/tables")
KEY = ["season", "batter"]
TWO, FOUR = ["rpi", "sr"], ["rpi", "sr", "dsr", "med"]
SPLITS, B = 500, 2000
VOID = "1473495"      # Punjab v Delhi, 8 May 2025: abandoned and replayed on 24 May, so not in the official records


# --- innings ---------------------------------------------------------------------
def load():
    b = pd.read_parquet("data/processed/ball_by_ball.parquet")
    b = b[b["innings"].isin([1, 2]) & (b["match_id"] != VOID)].copy()
    b["balls"] = (b["extras_type"] != "wide").astype(int)
    b["dballs"] = b["balls"] * (b["phase"] == "death")
    b["druns"] = b["runs_batter"] * b["dballs"]
    b["pp"] = b["runs_batter"] * (b["phase"] == "powerplay")
    exp = b[b["balls"] == 1].groupby(["season", "over"])["runs_batter"].mean().rename("exp")
    b = b.join(exp, on=["season", "over"])
    b["exp"] *= b["balls"]
    i = b.groupby(KEY + ["match_id"]).agg(
        runs=("runs_batter", "sum"), balls=("balls", "sum"), druns=("druns", "sum"), dballs=("dballs", "sum"),
        exp=("exp", "sum"), pp=("pp", "sum"), pos=("batting_position", "first"), deliveries=("balls", "size"),
        team=("batting_team", "first"), stage=("match_stage", "first")).reset_index()
    out, retired, won, pom = set(), set(), {}, {}
    for f in Path("data/raw/ipl_json").glob("*.json"):
        j = json.loads(f.read_text())
        o = j["info"]["outcome"]
        won[f.stem], pom[f.stem] = o.get("winner") or o.get("eliminator"), j["info"].get("player_of_match", [])
        for inn in [x for x in j["innings"] if not x.get("super_over")][:2]:
            for w in (w for ov in inn.get("overs", []) for d in ov["deliveries"] for w in d.get("wickets", [])):
                (retired if w["kind"] in ("retired hurt", "retired not out") else out).add((f.stem, w["player_out"]))
    k = list(zip(i["match_id"].astype(str), i["batter"]))
    i["out"] = [x in out for x in k]
    i["no"] = ~i["out"]
    i["won"] = [won[m] == t for (m, _), t in zip(k, i["team"])]
    i["fin"] = i["no"] & i["won"] & np.array([x not in retired for x in k])      # unbeaten at the end of a win
    i["pom"] = [x in pom[m] for m, x in k]
    mt = i.groupby("match_id")[["runs", "balls"]].transform("sum")     # Lemmer (2011): T = R (MSR/GMSR)^.5
    i["adj"] = i["runs"] * np.sqrt((i["runs"] / i["balls"].clip(lower=1)) / (mt["runs"] / mt["balls"]))
    i["runs_no"], i["adj_no"], i["n"], i["pw"] = i["runs"] * i["no"], i["adj"] * i["no"], 1, i["pos"] * i["deliveries"]
    return i


SUMS = ["n", "runs", "balls", "druns", "dballs", "exp", "pp", "out", "no", "won", "fin", "pom", "adj", "runs_no", "adj_no", "pw", "deliveries"]


def table(i):
    """One row per batter-season with every statistic used below."""
    g = i.groupby(KEY)
    t = g[SUMS].sum()
    t["med"], t["pos_inn"] = g["runs"].median(), g["pos"].mean()
    t = t.reset_index()
    t["pos"] = t["pw"] / t["deliveries"]
    t["rpi"] = t["runs"] / t["n"]
    t["sr"] = 100 * t["runs"] / t["balls"].clip(lower=1)
    t["dsr"] = 100 * t["druns"] / t["dballs"].where(t["dballs"] > 0)
    t["rae"], t["fin_rate"] = t["runs"] - t["exp"], t["fin"] / t["n"]
    t["rae_inn"], t["rae100"] = t["rae"] / t["n"], 100 * t["rae"] / t["balls"].clip(lower=1)
    ave = t["runs"] / t["out"].clip(lower=1)                           # never out: counted as out once
    e26 = lambda tot, unb: (tot - unb + (2.1 - .005 * unb / t["no"].clip(lower=1)) * unb) / t["n"]
    rate = np.sqrt(t["sr"] / t["season"].map(GSR))
    t["bk"], t["bk25"], t["bk75"] = np.sqrt(ave * t["sr"]), ave ** .75 * t["sr"] ** .25, ave ** .25 * t["sr"] ** .75
    t["tg"], t["et"] = e26(t["runs"], t["runs_no"]) * rate, e26(t["adj"], t["adj_no"])
    t["bk_nc"], t["tg_nc"], t["et_nc"] = np.sqrt(t["rpi"] * t["sr"]), t["rpi"] * rate, t["adj"] / t["n"]
    return t


def z(t, c):
    s = t[c].astype(float)
    g = s.fillna(s.groupby(t["season"]).transform("mean")).groupby(t["season"])
    return (s.fillna(g.transform("mean")) - g.transform("mean")) / g.transform("std")


def score(t, comps=TWO):
    return sum(z(t, c) for c in comps) / len(comps)


def add(t):
    return t.assign(movi=score(t), four=score(t, FOUR), adj2=score(t, ["rpi", "rae100"]), med2=score(t, ["med", "sr"]),
                    fin3=score(t, ["rpi", "sr", "fin_rate"]))


def pool(t, lo=4, hi=7, m=7, pos="pos"):
    return t[t[pos].between(lo, hi) & (t["n"] >= m)].reset_index(drop=True)


def top(t, c="movi"):
    return t.loc[t.groupby("season")[c].idxmax()].set_index("season")["batter"]


def ci(d, k=2):                                                       # t interval over the 19 seasons
    return [round(float(x), k) for x in stats.t.interval(.95, len(d) - 1, np.mean(d), stats.sem(d))]


def halve(i, rng):
    u = pd.Series(rng.random(len(i)), index=i.index)
    return u.groupby([i["season"], i["batter"]]).rank(method="first") % 2


def pct(t, c):
    return t.groupby("season")[c].rank(pct=True)


I = load()
GSR = 100 * I.groupby("season")["runs"].sum() / I.groupby("season")["balls"].sum()
T = table(I)
Q = add(pool(T))
Q["rank"] = Q.groupby("season")["movi"].rank(ascending=False, method="min")
base = top(Q)
P = I.merge(Q[KEY], on=KEY)
R = {"n": len(Q), "innings": len(P), "pool_sizes": Q.groupby("season").size().agg(["min", "median", "max"]).tolist(), "deliveries": int(I["deliveries"].sum()), "matches": int(I["match_id"].nunique())}
old = pd.read_csv(OUT / "middle_order_index_all.csv").merge(Q[KEY + ["four"]], on=KEY)   # same pool as the four-statistic paper
assert len(old) == len(Q) and (old["index"] - old["four"]).abs().max() < .0051


def changes(t, c="movi"):
    x = top(t, c)
    m = Q.merge(t[KEY + [c]].rename(columns={c: "v"}), on=KEY)
    return {"same": int((x == base).sum()), "rho": round(float(np.mean([stats.spearmanr(g["movi"], g["v"], nan_policy="omit")[0] for _, g in m.groupby("season")])), 5),
            "changed": [f"{s}: {base[s]} -> {x[s]}" for s in base.index if x[s] != base[s]]}


# --- 1. leaders, opportunity, overlap ----------------------------------------------
T["run_rank"] = T.groupby("season")["runs"].rank(ascending=False, method="min")
L = T.merge(Q[Q["rank"] == 1][KEY + ["movi"]], on=KEY)
R["leaders_run_rank"] = L["run_rank"].agg(["median", "min", "max"]).tolist()
R["leaders_before_five"] = int((L["pos"] < 5).sum())
R["leader_innings"] = [int(L["n"].min()), int(L["n"].max())]
R["corr"] = {f"{a}-{b}": round(float(z(Q, a).corr(z(Q, b))), 2) for a, b in [("rpi", "sr"), ("rpi", "med"), ("sr", "dsr"), ("fin_rate", "rpi"), ("fin_rate", "sr"), ("rpi", "dsr"), ("sr", "med")]}
op = T[(T["pos"] <= 2) & (T["n"] >= 7)]
R["opportunity"] = {k: [float(g["balls"].median()), round(float(g["pp"].sum() / g["runs"].sum()), 3)] for k, g in {"openers": op, "pool": Q}.items()}
O = T.loc[T.sort_values("sr", ascending=False).groupby("season")["runs"].idxmax()].set_index("season")     # Orange Cap: ties go to strike rate
R["oc_pos"] = [round(float(O["pos"].min()), 1), round(float(O["pos"].max()), 1)]
R["not_outs"] = {"share": round(float(P["no"].mean()), 3), "in_wins": round(float(P[P["no"]]["won"].mean()), 3), "finished": round(float(P["fin"].mean()), 3),
                 "finished_under_6_balls": round(float((P[P["fin"]]["balls"] < 6).mean()), 3)}
R["pos_rho"] = {c: round(float(np.mean([stats.spearmanr(g[c], g["pos"])[0] for _, g in Q.groupby("season")])), 2) for c in ["movi", "four", "fin3"]}

sx = pd.read_parquet("data/processed/ball_by_ball.parquet").query("innings in (1, 2) and runs_batter == 6").groupby(KEY).size()
fast = top(T[(T["balls"] >= 100) & (T["n"] >= 7)].reset_index(drop=True), "sr")      # Super Striker rule, awarded since 2018
R["awards"] = {"led_sixes": [int(s) for s in base.index if sx.get((s, base[s]), 0) == sx[s].max()], "super_striker_rule": [int(s) for s in base.index if fast[s] == base[s]]}

# --- 2. every batter in one ranking: does the middle order ever lead? ------------------
A = add(T[T["n"] >= 7].reset_index(drop=True))
A["mid"] = A["pos"].between(4, 7)
R["all_batters"] = {"n": len(A), "mid_share": round(float(A["mid"].mean()), 3),
                    **{c: [f"{s} {b}" for s, b in A.loc[A.groupby("season")[c].idxmax()].query("mid")[KEY].to_numpy()] for c in ["movi", "four", "bk", "tg", "et", "bk_nc", "tg_nc", "et_nc", "runs"]}}

# --- 3. sensitivity ------------------------------------------------------------------
long = I[I["balls"] >= 6]
n6 = long.groupby(KEY).size()
S = {"pos 3.5-7": pool(T, lo=3.5), "pos 3.75-7": pool(T, lo=3.75), "pos 4-6": pool(T, hi=6), "pos over innings": pool(T, pos="pos_inn"),
     "min 5": pool(T, m=5), "min 8": pool(T, m=8), "min 10": pool(T, m=10), "league only": pool(table(I[I["stage"] == "league"])),
     "ignore short": pool(table(long)), "require 7 long": pool(T[pd.MultiIndex.from_frame(T[KEY]).isin(n6[n6 >= 7].index)])}
R["sens"] = {k: changes(add(v)) | {"n": len(v)} for k, v in S.items()} | {k: changes(Q, c) for k, c in {"four statistics": "four", "over-adjusted speed": "adj2", "median volume": "med2", "add games finished": "fin3"}.items()}
R["short_share"] = round(float((P["balls"] < 6).mean()), 3)
w = np.linspace(0, 1, 2001)[:, None]
keep = {}
for s, g in Q.groupby("season"):
    keep[int(s)] = float((g["batter"].to_numpy()[(w * z(Q, "rpi")[g.index].to_numpy() + (1 - w) * z(Q, "sr")[g.index].to_numpy()).argmax(1)] == base[s]).mean())
R["weights"] = {"mean": round(float(np.mean(list(keep.values()))), 3), "by_season": {k: round(v, 3) for k, v in keep.items()}}
mid = np.linspace(.4, .6, 401)[:, None]
R["weights"]["stable_40_60"] = [int(s) for s, g in Q.groupby("season") if (g["batter"].to_numpy()[(mid * z(Q, "rpi")[g.index].to_numpy() + (1 - mid) * z(Q, "sr")[g.index].to_numpy()).argmax(1)] == base[s]).all()]

# --- 4. resampling innings (pool held fixed) ---------------------------------------------
STAT = ["movi", "four", "bk", "tg", "bk_nc", "tg_nc", "et", "et_nc", "runs"]


def resample(rng):
    rows, own = [], {c: [] for c in STAT}
    for s, ds in P.groupby("season"):
        names, M = [], []
        for b, g in ds.groupby("batter"):
            a = g[["runs", "balls", "druns", "dballs", "out", "runs_no", "no", "adj", "adj_no"]].to_numpy(float)[rng.integers(0, len(g), (B, len(g)))]
            r, bl, dr, db, o, rn, no, ad, an = a.sum(1).T
            n, med = a.shape[1], np.median(a[..., 0], axis=1)
            with np.errstate(divide="ignore", invalid="ignore"):
                sr, dsr = 100 * r / np.maximum(bl, 1), np.where(db > 0, 100 * dr / db, np.nan)
            e, et = [(x - y + (2.1 - .005 * y / np.maximum(no, 1)) * y) / n for x, y in ((r, rn), (ad, an))]
            M.append([r / n, sr, dsr, med, np.sqrt(r / np.maximum(o, 1) * sr), e * np.sqrt(sr), np.sqrt(r / n * sr), r / n * np.sqrt(sr), et, ad / n, r])
            names.append(b)
        M = np.array(M).transpose(1, 2, 0)                              # statistic x resample x batter
        M[2] = np.where(np.isnan(M[2]), np.nanmean(M[2], axis=1, keepdims=True), M[2])
        Z = (M[:4] - M[:4].mean(2, keepdims=True)) / M[:4].std(2, ddof=1, keepdims=True)
        V = {"movi": Z[:2].mean(0), "four": Z.mean(0), "bk": M[4], "tg": M[5], "bk_nc": M[6], "tg_nc": M[7], "et": M[8], "et_nc": M[9], "runs": M[10]}
        q = Q[Q["season"] == s]
        for c, v in V.items():
            own[c].append((v.argmax(1) == names.index(top(q, c)[s])).mean())
        rk = (-V["movi"]).argsort(1).argsort(1) + 1
        j, p1 = names.index(base[s]), (rk == 1).mean(0)
        pub = q.set_index("batter")["rank"].reindex(names).to_numpy()
        ru = max((i for i in range(len(names)) if i != j), key=lambda i: p1[i])
        lo, hi = np.percentile(V["movi"][:, j], [2.5, 97.5])
        rows.append(dict(season=int(s), batter=base[s], movi=q["movi"].max(), ci_lo=lo, ci_hi=hi, p_top1=p1[j], p_top3=(rk[:, j] <= 3).mean(), p_top5=(rk[:, j] <= 5).mean(),
                         list3=p1[pub <= 3].sum(), list5=p1[pub <= 5].sum(), challenger=names[ru], p_challenger=p1[ru]))
    return pd.DataFrame(rows), {c: round(float(np.mean(v)), 5) for c, v in own.items()}


boot, own = resample(np.random.default_rng(2026))
R["boot"] = {c: [round(float(f(boot[c])), 3) for f in (np.mean, np.min, np.max)] for c in ["p_top1", "p_top3", "p_top5", "list3", "list5"]}
R["boot"]["half_or_more"] = boot.loc[boot["p_top1"] >= .5, "season"].tolist()
R["boot"]["challenger_ahead"] = [f"{r.season}: {r.challenger} {r.p_challenger:.2f} v {r.batter} {r.p_top1:.2f}" for r in boot.itertuples() if r.p_challenger >= r.p_top1]
R["own_first"] = own
x = Q[(Q["rank"] == 1)][KEY + ["pos", "n", "runs", "rpi", "sr", "movi", "dsr", "med", "fin", "no", "pom"]].merge(boot.drop(columns=["movi"]), on=KEY)
x.round(6).to_csv(OUT / "movi_v2_leaders.csv", index=False)
Q[KEY + ["rank", "pos", "n", "runs", "rpi", "sr", "movi", "dsr", "med", "fin"]].sort_values(["season", "rank"]).round(3).to_csv(OUT / "movi_v2_scores.csv", index=False)

# --- 5. random halves: reliability, held-out choice of leaders ---------------------------------
rng = np.random.default_rng(7)
REL = ["movi", "four", "adj2", "runs", "rpi", "sr", "dsr", "med", "fin_rate", "rae", "bk", "tg", "et", "bk_nc", "tg_nc", "et_nc"]
PICK = ["movi", "four", "runs", "bk", "tg", "et", "bk_nc", "tg_nc", "et_nc"]
J = I.merge(T.loc[T["n"] >= 7, KEY], on=KEY)                            # all regular batters, for the run leader
inpool = pd.MultiIndex.from_frame(Q[KEY])
rel, held, oc, pm = {c: [] for c in REL}, {c: [] for c in PICK}, [], {c: [] for c in ["movi", "runs", "four"]}
ranks = [[], []]
for _ in range(SPLITS):
    h = halve(J, rng)
    full = [table(J[h == k]) for k in (1, 0)]
    a, b = [add(t[pd.MultiIndex.from_frame(t[KEY]).isin(inpool)].reset_index(drop=True)) for t in full]
    assert (a["batter"] == b["batter"]).all()
    for c in REL:
        rel[c].append(np.corrcoef(pct(a, c).fillna(.5), pct(b, c).fillna(.5))[0, 1])
    ranks[0].append(pct(a, "movi")), ranks[1].append(pct(b, "movi"))
    zb = z(b, "rae_inn")
    for c in PICK:
        held[c].append(zb[a.groupby("season")[c].idxmax()].to_numpy())
    for c in pm:                                                        # top five on one half, awards on the other
        f = a.groupby("season")[c].rank(ascending=False, method="first") <= 5
        s5, rest = b[f].groupby("season")[["pom", "n"]].sum(), b[~f].groupby("season")[["pom", "n"]].sum()
        pm[c].append([s5["pom"] / s5["n"], rest["pom"] / rest["n"]])
    fb = full[1].set_index(KEY)
    m, r = [fb.loc[list(x.items()), ["sr", "rae100"]].to_numpy() for x in (top(a), top(full[0], "runs"))]
    oc.append(m - r)
R["split_half"] = {c: round(float(np.mean(v)), 5) for c, v in rel.items()}
xa, xb = [np.array(v) for v in ranks]


def r_ci(xa, xb, rng):                                                  # interval resamples batter-seasons
    def r(p):
        u, v = xa[:, p] - xa[:, p].mean(1, keepdims=True), xb[:, p] - xb[:, p].mean(1, keepdims=True)
        return ((u * v).sum(1) / np.sqrt((u ** 2).sum(1) * (v ** 2).sum(1))).mean()
    return [round(float(q), 3) for q in np.percentile([r(rng.integers(0, xa.shape[1], xa.shape[1])) for _ in range(1000)], [2.5, 97.5])]


R["split_half_ci"] = r_ci(xa[:100], xb[:100], rng)
sh = R["split_half"]["movi"]
R["spearman_brown"] = round(2 * sh / (1 + sh), 3)
y = Q.assign(season=Q["season"] + 1).merge(Q, on=KEY, suffixes=("_a", "_b"))
R["year_to_year"] = {"n": len(y), **{c: round(float(np.corrcoef(*[pct(y, c + s).fillna(.5) for s in ("_a", "_b")])[0, 1]), 5) for c in REL}}
H = {c: np.mean(v, 0) for c, v in held.items()}
R["held_out"] = {c: round(float(v.mean()), 2) for c, v in H.items()}
R["held_out_diff"] = {c: [round(float((H["movi"] - H[c]).mean()), 2)] + ci(H["movi"] - H[c]) for c in PICK[1:]}
R["pom_held_out"] = {c: {"top5": round(float(np.mean(v, 0)[0].mean()), 3), "rest": round(float(np.mean(v, 0)[1].mean()), 3), "diff_ci": ci(np.mean(v, 0)[0] - np.mean(v, 0)[1], 3),
                         "seasons_higher": int((np.mean(v, 0)[0] > np.mean(v, 0)[1]).sum())} for c, v in pm.items()}
f5 = Q["rank"] <= 5
R["pom_full"] = {k: round(float(g["pom"].sum() / g["n"].sum()), 3) for k, g in {"leader": Q[Q["rank"] == 1], "top5": Q[f5], "rest": Q[~f5]}.items()}
topo = J[~pd.MultiIndex.from_frame(J[KEY]).isin(inpool)].merge(T.loc[T["pos"] < 4, KEY], on=KEY)
v = []
for _ in range(100):
    h = halve(topo, rng)
    a, b = [add(table(topo[h == k])) for k in (0, 1)]
    v.append(np.corrcoef(pct(a, "movi"), pct(b, "movi"))[0, 1])
R["top_order"] = {"n": len(a), "split_half": round(float(np.mean(v)), 3)}

# --- 6. against the Orange Cap winner ---------------------------------------------------------
G = T.merge(base.rename("batter").reset_index(), on=KEY).set_index("season")
oc = np.mean(oc, 0)
gaps = {"full sr": G["sr"] - O["sr"], "full adj": G["rae100"] - O["rae100"], "held sr": pd.Series(oc[:, 0]), "held adj": pd.Series(oc[:, 1])}
p = {k: float(stats.wilcoxon(g).pvalue) for k, g in gaps.items()}
order, holm, run = sorted(p, key=p.get), {}, 0
for i, k in enumerate(order):
    run = max(run, min(1, (4 - i) * p[k]))
    holm[k] = run
R["vs_oc"] = {k: {"gap": round(float(g.mean()), 1), "ci": ci(g, 1), "higher": int((g > 0).sum()), "p": round(p[k], 3), "holm": round(holm[k], 3)} for k, g in gaps.items()}
R["vs_oc"]["balls"] = [float(G["balls"].median()), float(O["balls"].median())]
R["vs_oc"]["pool_median_faster"] = int((Q.groupby("season")["sr"].median() > O["sr"]).sum())
R["vs_oc"]["pairs"] = [[int(s), O["batter"][s], round(O["sr"][s], 1), G["batter"][s], round(G["sr"][s], 1)] for s in G.index]

# --- 7. published measures ---------------------------------------------------------------------
R["published"] = {c: changes(Q, c) for c in ["bk", "bk25", "bk75", "tg", "et", "bk_nc", "tg_nc", "et_nc", "runs", "rpi", "sr", "rae"]}
chk = T[(T["season"] == 2009)].set_index("batter")["et"]
assert np.allclose(chk.reindex(["AB de Villiers", "KC Sangakkara", "YK Pathan", "A Symonds"]), [55.60, 32.11, 26.24, 41.17], atol=.02)   # Lemmer (2011), Table 1

(OUT / "movi_v2.json").write_text(json.dumps(R, indent=1))
print(json.dumps(R))
print(x.round(2).to_string())
