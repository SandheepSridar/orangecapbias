"""Data-quality checks for the MOVI paper site. Run after build.py and before every deploy.

Rebuilds MOVI straight from the raw Cricsheet JSON (no shared code or tables with the build),
then compares it with every number printed on the page. Exits 1 on any failure.
  uv run --no-project --with pandas python movi_site/dq_checks.py
"""
import html
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

ROOT, PUB = Path(__file__).resolve().parent.parent, Path(__file__).resolve().parent / "public"
fails, count = [], Counter()


def check(group, label, got, want, tol=0.0):
    count[group] += 1
    ok = abs(float(got) - float(want)) <= tol + 1e-9 if tol else got == want
    if not ok:
        fails.append(f"[{group}] {label}: page/data {got!r}, expected {want!r}")


# 1. Raw data ----------------------------------------------------------------------------------
# 1473495 (Punjab v Delhi, 8 May 2025) was abandoned and replayed, so it is not in the official records
files = sorted(f for f in (ROOT / "data/raw/ipl_json").glob("*.json") if f.stem != "1473495")
bi, firsts, innings_balls, n_balls, sums_bad, over_bad = [], defaultdict(list), [], 0, 0, 0
seasons = Counter()
for f in files:
    m = json.loads(f.read_text())
    season = int(m["info"]["dates"][0][:4])
    seasons[season] += 1
    for k, inn in enumerate([i for i in m["innings"] if not i.get("super_over")][:2]):
        order, st, legal, seen = {}, defaultdict(lambda: [0, 0, 0, 0, 0]), 0, set()
        for o in inn.get("overs", []):
            for d in o["deliveries"]:
                n_balls += 1
                r, ex = d["runs"], d.get("extras", {})
                sums_bad += r["total"] != r["batter"] + r["extras"]
                over_bad += not 0 <= o["over"] <= 19
                for who in (d["batter"], d["non_striker"]):
                    order.setdefault(who, len(order) + 1)
                b = d["batter"]
                if b not in seen:
                    seen.add(b)
                    firsts[order[b]].append(legal + 1)
                s = st[b]
                faced = "wides" not in ex
                s[0] += r["batter"]; s[1] += faced; s[4] += 1
                if o["over"] >= 15 and faced:
                    s[2] += r["batter"]; s[3] += 1
                legal += "wides" not in ex and "noballs" not in ex
        for b, s in st.items():
            bi.append((season, f.stem, inn["team"], b, order[b], *s))
check("raw", "seasons present", sorted(seasons), list(range(2008, 2027)))
check("raw", "unique match files", len({f.stem for f in files}), len(files))
check("raw", "deliveries where total != batter + extras", sums_bad, 0)
check("raw", "deliveries outside overs 1-20", over_bad, 0)
check("raw", "season with too few or too many matches", [s for s, n in seasons.items() if not 55 <= n <= 76], [])

# 2. Independent MOVI ---------------------------------------------------------------------------
t = pd.DataFrame(bi, columns="season match team batter pos runs balls druns dballs deliv".split())
check("rebuild", "one innings per batter per match", int(t.duplicated(["match", "batter"]).sum()), 0)
t["pw"] = t.pos * t.deliv
g = t.groupby(["season", "batter"])
q = g[["runs", "balls", "druns", "dballs", "deliv", "pw"]].sum()
q["innings"], q["mean"], q["median"] = g.size(), g.runs.mean(), g.runs.median()
q["team"] = g.team.agg(lambda x: x.mode().iloc[0])
q["pos"], q["sr"] = q.pw / q.deliv, 100 * q.runs / q.balls
q["dsr"] = 100 * q.druns / q.dballs.where(q.dballs > 0)
everyone = q
q = q[q.pos.between(4, 7) & (q.innings >= 7)].copy()
parts = ["mean", "sr"]
for c in parts:
    v = q[c].fillna(q.groupby("season")[c].transform("mean"))
    q["z" + c] = (v - v.groupby("season").transform("mean")) / v.groupby("season").transform("std")
q["movi"] = q[["z" + c for c in parts]].mean(axis=1)
q = q.reset_index().sort_values(["season", "movi"], ascending=[True, False])
top = q.groupby("season").head(1).set_index("season")

# 3. Leaderboard, awards ------------------------------------------------------------------------
page = (PUB / "index.html").read_text()
strip = lambda s: html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()
text = strip(re.sub(r"(?s)<head>.*?</head>", "", page))
num = lambda s: float(s.replace("\u2212", "-").replace(",", "").rstrip("%."))
surname = lambda s: s.split()[-1]
ref = pd.read_csv(ROOT / "data/reference/movi_recognition.csv").set_index("season")
rows = re.findall(r'<tr data-season="(\d+)">(.*?)</tr>', page, re.S)
check("leaders", "rows", [int(s) for s, _ in rows], sorted(seasons))
check("leaders", "ties for first", int((q.groupby("season").movi.apply(lambda s: (s >= s.max() - 1e-9).sum()) > 1).sum()), 0)
for s, row in rows:
    s, c, w = int(s), re.findall(r"<td[^>]*>(.*?)</td>", row, re.S), top.loc[int(s)]
    name, team = re.match(r"(.*?)<small>(.*?)</small>", c[0]).groups()
    check("leaders", f"{s} name", surname(name), surname(w.batter))
    check("leaders", f"{s} team", html.unescape(team), w.team)
    check("leaders", f"{s} runs", int(c[1]), int(w.runs))
    check("leaders", f"{s} strike rate", num(c[2]), w.sr, .0501)
    check("leaders", f"{s} MOVI", num(c[3]), w.movi, .00501)
    check("leaders", f"{s} award", strip(c[4]), ref.other_award.get(s, "None"))
    if s in ref.index:
        check("leaders", f"{s} award row names the leader", ref.batter[s], w.batter)

official = pd.read_csv(ROOT / "data/reference/ipl_official_awards.csv")
won_any = {int(a.season) for a in official.itertuples() if surname(a.winner) == surname(top.batter[a.season])}
check("leaders", "leaders with an official award", sorted(won_any), sorted(int(s) for s in ref.index))
for s in ref.index:
    kinds = {a.award for a in official[official.season == s].itertuples() if surname(a.winner) == surname(top.batter[s])}
    shown = {{"MVP": "Most Valuable Player"}.get(x, x) for x in ref.other_award[s].split(" + ")}
    check("leaders", f"{s} award names", sorted(shown), sorted(kinds))
four = q.assign(four=sum(((q[c].fillna(q.groupby("season")[c].transform("mean")) - q.groupby("season")[c].transform("mean")) / q.groupby("season")[c].transform("std")) for c in ["mean", "sr", "dsr", "median"]))
was = four.sort_values("four", ascending=False).groupby("season").head(1).set_index("season").batter
check("leaders", "seasons where the older formula named someone else", sorted((s, surname(was[s]), surname(top.batter[s])) for s in top.index if was[s] != top.batter[s]), [(2018, "Karthik", "Russell"), (2024, "Stubbs", "Pooran")])
change = re.search(r"The leader changed in 2018, from (.*?) to (.*?), and in 2024, from (.*?) to (.*?)\.", text)
check("leaders", "change note", [surname(x) for x in change.groups()], ["Karthik", "Russell", "Stubbs", "Pooran"])

# 4. Season explorer (data.js) --------------------------------------------------------------------
js = json.loads((PUB / "data.js").read_text().removeprefix("window.MOVI = ").rstrip(";\n"))
for s, rs in js["seasons"].items():
    want = q[q.season == int(s)].reset_index(drop=True)
    check("explorer", f"{s} rows", len(rs), 8)
    for i, r in enumerate(rs):
        cand = want[(want.runs == r[2]) & (want.innings == r[3]) & (want.batter.map(surname) == surname(r[0]))]
        check("explorer", f"{s} #{i + 1} {r[0]} found once in raw data", len(cand), 1)
        if len(cand) != 1:
            continue
        w = cand.iloc[0]
        check("explorer", f"{s} {r[0]} team", r[1], w.team)
        for lab, got, exp, tol in [("rank value", r[5], want.movi[i], .00501), ("sr", r[4], w.sr, .0501), ("movi", r[5], w.movi, .00501),
                                   *[(p, r[6 + j], w["z" + p], .00501) for j, p in enumerate(parts)]]:
            check("explorer", f"{s} {r[0]} {lab}", got, exp, tol)
for p, b in js["arrive"].items():
    check("arrival", f"position {p} first ball", b, int(pd.Series(firsts[int(p)]).median()))

# 5. Orange Cap comparison -------------------------------------------------------------------------
cap = everyone.reset_index().sort_values(["season", "runs", "sr"]).groupby("season").tail(1).set_index("season")
won = pd.read_csv(ROOT / "data/reference/orange_cap_winners.csv").set_index("season")
speed = re.search(r'<ul class="rows pairs">(.*?)</ul>', page, re.S)[1]
pairs = re.findall(r"<li><b>(\d+)</b>.*?</i>([^<]+?) ([\d.]+)<br><i class=\"o\"></i>([^<]+?) ([\d.]+)</span>.*?</u>\s*<i class=\"o\" style=\"left:([\d.]+)%\"></i><i class=\"m\" style=\"left:([\d.]+)%\">", speed, re.S)
check("orange cap", "rows", len(pairs), len(seasons))
for s, mn, ms, on, os_, ox, mx in pairs:
    s = int(s)
    check("orange cap", f"{s} winner vs raw run leader", surname(on), surname(cap.batter[s]))
    check("orange cap", f"{s} winner vs reference list", surname(on), surname(won.winner[s]))
    check("orange cap", f"{s} winner runs vs reference list", int(cap.runs[s]), int(won.total_runs[s]))
    check("orange cap", f"{s} leader name", surname(mn), surname(top.batter[s]))
    check("orange cap", f"{s} leader sr", num(ms), top.sr[s], .0501)
    check("orange cap", f"{s} winner sr", num(os_), cap.sr[s], .0501)
    check("orange cap", f"{s} leader mark", 120 + 1.2 * float(mx), num(ms), .02)
    check("orange cap", f"{s} winner mark", 120 + 1.2 * float(ox), num(os_), .02)
gap = top.sr - cap.sr

# 6. Certainty and fair test (simulation results: checked against the saved run) ----------------------
res = json.loads((ROOT / "outputs/tables/movi_v2.json").read_text())
boot = pd.read_csv(ROOT / "outputs/tables/movi_v2_leaders.csv").set_index("season")
sure = re.search(r'<section class="sure".*?</section>', page, re.S)[0]
bars = re.findall(r'<b>(\d+)</b><span class="names">([^<]+)</span>.*?t3" style="width:([\d.]+)%.*?t1" style="width:([\d.]+)%.*?<span class="val">(\d+)%<small>(\d+)%', sure, re.S)
check("certainty", "rows", len(bars), len(seasons))
for s, nm, w3, w1, p1, p3 in bars:
    s = int(s)
    check("certainty", f"{s} name", surname(nm), surname(top.batter[s]))
    check("certainty", f"{s} bootstrap file names the leader", boot.batter[s], top.batter[s])
    for lab, got, exp, tol in [("first", p1, boot.p_top1[s], .501), ("top three", p3, boot.p_top3[s], .501), ("first bar", w1, boot.p_top1[s], .06), ("top three bar", w3, boot.p_top3[s], .06)]:
        check("certainty", f"{s} {lab}", float(got), 100 * exp, tol)
gaps = re.findall(r'<li><span class="lab">.*?<u style="left:([\d.]+)%;width:([\d.]+)%"></u><i style="left:([\d.]+)%"></i></span><span class="val">([^<]+)<small>(\S+) to (\S+)</small>', page, re.S)
wants = [res["vs_oc"][k] for k in ("full sr", "full adj", "held sr", "held adj")]
check("fair test", "rows", len(gaps), 4)
for (l, w, x, mean, lo, hi), d in zip(gaps, wants):
    check("fair test", "mean", num(mean), d["gap"]); check("fair test", "low", num(lo), d["ci"][0]); check("fair test", "high", num(hi), d["ci"][1])
    check("fair test", "mark", .6 * float(x) - 20, num(mean), .02); check("fair test", "bar start", .6 * float(l) - 20, num(lo), .02)
    check("fair test", "bar end", .6 * (float(l) + float(w)) - 20, num(hi), .03)

# 7. Every number in the prose -------------------------------------------------------------------------
op, best = everyone[(everyone.pos <= 2) & (everyone.innings >= 7)], top.movi.idxmax()
sens = [v["same"] for v in res["sens"].values()]
b = top.loc[best]
prose = [
    (r"In (\d+) seasons, no winner has averaged a batting position below number three", [19]),
    (r"Number (\d) first ball (\d+) balls left (\d+)", [5, js["arrive"]["5"], 121 - js["arrive"]["5"]]),
    (r"typical opener's season has (\d+) balls", [round(op.balls.median())]),
    (r"typical middle-order season has (\d+)", [round(q.balls.median())]),
    (r"Openers make (\d+)% of their runs", [round(100 * res["opportunity"]["openers"][1])]),
    (r"batters make (\d+)% of theirs", [round(100 * res["opportunity"]["pool"][1])]),
    (r"(\d+) of these (\d+) leaders won none", [19 - len(ref), 19]),
    (r"in (\d+): (\d+) runs at a strike rate of ([\d.]+)", [best, int(b.runs), round(b.sr, 1)]),
    (r"replayed each season ([\d,]+) times", [int(re.search(r"^SPLITS, B = \d+, (\d+)", (ROOT / "src/movi_v2.py").read_text(), re.M)[1])]),
    (r"first in (\d+)% of replays and in the top three in (\d+)%", [round(100 * boot.p_top1.mean()), round(100 * boot.p_top3.mean())]),
    (r"across (\d+) alternative definitions, the same player leads in (\d+) to (\d+) of the (\d+)", [len(sens), min(sens), max(sens), 19]),
    (r"correlation ([\d.]+)", [round(res["split_half"]["movi"], 2)]),
    (r"higher strike rate in (\d+) of (\d+) seasons, by ([\d.]+) runs", [int((gap > 0).sum()), 19, round(gap.mean(), 1)]),
    (r"gap fell to ([\d.]+), and the middle-order leader was faster in (\d+) of (\d+)", [res["vs_oc"]["held sr"]["gap"], res["vs_oc"]["held sr"]["higher"], 19]),
    (r"([\d,]+) deliveries from ([\d,]+) IPL matches, (\d+) to (\d+), giving (\d+)", [n_balls, len(files), 2008, 2026, len(q)]),
]
for pat, want in prose:
    m = re.search(pat, text)
    check("prose", pat[:45], [num(x) for x in m.groups()] if m else None, [float(x) for x in want])
check("prose", "games finished is the largest change", min(res["sens"], key=lambda k: res["sens"][k]["same"]), "add games finished")
check("prose", "highest scorer named", surname(re.search(r"highest score belongs to (.*?) in \d", text)[1]), surname(b.batter))
cap_pos = max(everyone.loc[(s, cap.batter[s]), "pos"] for s in cap.index)
check("prose", "no Orange Cap winner averages below number three", bool(cap_pos <= 3), True)

import hashlib
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
check("prose", "linked paper is version 2", sha(PUB / "movi_paper.pdf"), sha(ROOT / "paper/movi_v2/movi_v2_paper.pdf"))
title = re.search(r'<p class="title">(.*?)</p>', page)[1]
check("prose", "paper title", title.split("?")[0] in re.sub(r"\\\\|\s+", " ", (ROOT / "paper/movi_v2/main.tex").read_text()), True)
check("prose", "no four-statistic or shortlist wording", re.findall(r"(?i)shortlist|provisional|Finishing|Consistency", text), [])

# worked example, from the raw files, and again as a reader with a calculator would do it
work = re.search(r'<div class="wrap work".*?</section>', page, re.S)[0]
wt, last = strip(work), max(seasons)
pool = q[q.season == last]
k = top.loc[last]
check("example", "player and season", re.search(r"Example: (.*?), (\d+) ", wt).groups()[1:] + (surname(re.search(r"Example: (.*?),", wt)[1]),), (str(last), surname(k.batter)))
check("example", "runs, innings, balls, pool", [int(v) for v in re.search(r"made (\d+) runs in (\d+) innings, from (\d+) balls\. That season (\d+) middle", wt).groups()], [int(k.runs), int(k.innings), int(k.balls), len(pool)])
steps = [[num(c) for c in re.findall(r"<td>(.*?)</td>", r)] for r in re.findall(r"<tr>(.*?)</tr>", work) if "<td>" in r]
check("example", "steps", len(steps), 5)
shown = [num(v) for v in re.search(r"MOVI = ([\d.]+) \+ ([\d.]+) 2 = ([\d.]+)", wt).groups()]
for j, c in enumerate(parts):
    avg, sd = pool[c].mean(), pool[c].std()
    for lab, got, exp in zip(("batter", "average", "difference", "deviation", "score"), [r[j] for r in steps], (k[c], avg, k[c] - avg, sd, (k[c] - avg) / sd)):
        check("example", f"{c} {lab}", got, exp, .00501)
    v = [r[j] for r in steps]
    check("example", f"{c} by calculator", [round(v[0] - v[1], 2), round(v[2] / v[3], 2)], [v[2], v[4]])
    check("example", f"{c} score in formula", shown[j], v[4])
check("example", "total by calculator", round(sum(shown[:2]) / 2, 2), shown[2])
check("example", "total from raw data", shown[2], k.movi, .00501)
check("example", "total on leaderboard", shown[2], num(re.findall(r'<td class="n score">([^<]+)', page)[-1]))
place = lambda s: 1 if s == "first" else int(re.match(r"\d+", s)[0])
rk = re.search(r"ranked (\w+) of the (\d+) for runs per innings and (\w+) for strike rate", wt).groups()
check("example", "ranks", [place(rk[0]), int(rk[1]), place(rk[2])], [int((pool["mean"] > k["mean"] + 1e-9).sum()) + 1, len(pool), int((pool.sr > k.sr + 1e-9).sum()) + 1])
check("example", "lead came mainly from runs", bool(k.zmean > k.zsr), True)

# 8. The page itself -------------------------------------------------------------------------------------
check("page", "unfilled template fields", re.findall(r"\{\{|\bnan\b|undefined|None(?=%)", page), [])
ids = re.findall(r'\bid="([^"]+)"', page)
check("page", "duplicate ids", len(ids), len(set(ids)))
check("page", "broken in-page links", [a for a in re.findall(r'href="#([^"]+)"', page) if a not in ids], [])
local = [x for x in re.findall(r'(?:src|href)="([^"#]+)"', page) if not x.startswith("http")] + re.findall(r"url\(([^)]+)\)", (PUB / "styles.css").read_text())
check("page", "missing files", [x for x in local + ["share.png"] if not (PUB / x).exists()], [])
check("page", "TNPL or private content", re.findall(r"(?i)tnpl|tamil|@gmail|/Users/", page + (PUB / "data.js").read_text() + (PUB / "app.js").read_text()), [])

print("\n".join(f"  {k:<11}{n:>5} checks" for k, n in count.items()))
print(f"{sum(count.values())} checks, {len(fails)} failed")
print("\n".join(fails[:40]))
sys.exit(bool(fails))
