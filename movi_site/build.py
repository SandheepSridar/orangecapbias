"""Build the MOVI paper site: fills template.html and data.js from the analysis outputs.

No number is typed into the page by hand. Run from the repo root, then run dq_checks.py:
  uv run --no-project --with pandas,pyarrow python movi_site/build.py
"""
import html
import json
import re
from pathlib import Path

import pandas as pd

PAPER_URL = "movi_paper.pdf"   # the draft; change to the journal link and drop the draft label once published

ROOT, HERE = Path(__file__).resolve().parent.parent, Path(__file__).resolve().parent
TAB, PUB = ROOT / "outputs/tables", HERE / "public"

# two-statistic MOVI, from src/movi_v2.py; teams come from the earlier table, which covers the same batters
rank = pd.read_csv(TAB / "movi_v2_scores.csv").merge(pd.read_csv(TAB / "middle_order_index_all.csv")[["season", "batter", "team"]], on=["season", "batter"], validate="1:1")
boot = pd.read_csv(TAB / "movi_v2_leaders.csv").set_index("season")
res = json.loads((TAB / "movi_v2.json").read_text())
rec = pd.read_csv(ROOT / "data/reference/movi_recognition.csv").set_index("season")["other_award"]
bbb = pd.read_parquet(ROOT / "data/processed/ball_by_ball.parquet")
# Punjab v Delhi, 8 May 2025: abandoned and replayed on 24 May, so not in the official records
bbb = bbb[bbb["innings"].isin([1, 2]) & (bbb["match_id"] != "1473495")].reset_index(drop=True)

bbb["ball"] = bbb["extras_type"] != "wide"
bat = bbb.groupby(["season", "batter"]).agg(runs=("runs_batter", "sum"), balls=("ball", "sum")).reset_index()
bat["sr"] = 100 * bat["runs"] / bat["balls"].clip(lower=1)

# the scores table is rounded, so recompute both statistics in full: rounding twice can shift a printed score by 0.01
rank = rank.drop(columns="sr").merge(bat[["season", "batter", "sr"]], on=["season", "batter"], validate="1:1")
rank["rpi"] = rank["runs"] / rank["n"]
for c in ("rpi", "sr"):
    g = rank.groupby("season")[c]
    rank["z_" + c] = (rank[c] - g.transform("mean")) / g.transform("std")
rank["movi"] = (rank["z_rpi"] + rank["z_sr"]) / 2

lead = rank[rank["rank"] == 1].set_index("season")
oc = bat.sort_values(["runs", "sr"]).groupby("season").tail(1).set_index("season").sort_index().rename(columns={"batter": "oc", "sr": "oc_sr"})   # ties go to strike rate
oc["movi"], oc["sr"], oc["oc_sr"] = lead["batter"], lead["sr"].round(1), oc["oc_sr"].round(1)

# legal ball of the innings on which each position first faces (median over innings where it bats)
legal = ~bbb["extras_type"].isin(["wide", "noball"])
bbb["ballno"] = legal.groupby([bbb["match_id"], bbb["innings"]]).cumsum() - legal + 1
first = bbb.groupby(["match_id", "innings", "batter"]).agg(pos=("batting_position", "first"), b=("ballno", "min"))
arrive = first.groupby("pos")["b"].median().astype(int)

names = {  # full names for the season leaders
    "RG Sharma": "Rohit Sharma", "A Symonds": "Andrew Symonds", "RV Uthappa": "Robin Uthappa", "MS Dhoni": "MS Dhoni",
    "AB de Villiers": "AB de Villiers", "DA Miller": "David Miller", "AD Russell": "Andre Russell",
    "KH Pandya": "Krunal Pandya", "GJ Maxwell": "Glenn Maxwell", "KD Karthik": "Dinesh Karthik",
    "TH David": "Tim David", "H Klaasen": "Heinrich Klaasen", "N Pooran": "Nicholas Pooran", "T Stubbs": "Tristan Stubbs",
    # Orange Cap winners
    "SE Marsh": "Shaun Marsh", "ML Hayden": "Matthew Hayden", "SR Tendulkar": "Sachin Tendulkar", "CH Gayle": "Chris Gayle",
    "MEK Hussey": "Michael Hussey", "DA Warner": "David Warner", "V Kohli": "Virat Kohli", "KS Williamson": "Kane Williamson",
    "KL Rahul": "KL Rahul", "RD Gaikwad": "Ruturaj Gaikwad", "JC Buttler": "Jos Buttler", "Shubman Gill": "Shubman Gill",
    "B Sai Sudharsan": "Sai Sudharsan", "V Suryavanshi": "Vaibhav Suryavanshi"}
esc = html.escape

board = "".join(
    f'<tr data-season="{s}"><th scope="row">{s}</th><td class="who">{esc(names[r.batter])}<small>{esc(r.team)}</small></td>'
    f'<td class="n">{r.runs}</td><td class="n">{r.sr:.1f}</td><td class="n score">{r.movi:.2f}</td>'
    f'<td class="aw">{esc(rec.get(s, "")) or "<span>None</span>"}</td></tr>' for s, r in lead.iterrows())

LO, HI = 120, 240                       # strike-rate axis
pc = lambda v: round(100 * (v - LO) / (HI - LO), 2)
speed = "".join(
    f'<li><b>{s}</b><span class="names"><i class="m"></i>{esc(names[r.movi])} {r.sr:.1f}<br><i class="o"></i>{esc(names[r.oc])} {r.oc_sr:.1f}</span>'
    f'<span class="track" aria-hidden="true"><u style="left:{pc(min(r.sr, r.oc_sr))}%;width:{pc(max(r.sr, r.oc_sr)) - pc(min(r.sr, r.oc_sr)):.2f}%"></u>'
    f'<i class="o" style="left:{pc(r.oc_sr)}%"></i><i class="m" style="left:{pc(r.sr)}%"></i></span></li>' for s, r in oc.iterrows())

sure = "".join(
    f'<li><b>{s}</b><span class="names">{esc(names[r.batter])}</span><span class="bar" aria-hidden="true">'
    f'<i class="t3" style="width:{100 * r.p_top3:.1f}%"></i><i class="t1" style="width:{100 * r.p_top1:.1f}%"></i></span>'
    f'<span class="val">{100 * r.p_top1:.0f}%<small>{100 * r.p_top3:.0f}%</small></span></li>' for s, r in boot.iterrows())

v = res["vs_oc"]
gx = lambda x: round(100 * (x + 20) / 60, 2)        # axis from -20 to +40
sg = lambda x: f"{x:+.1f}".replace("-", "\u2212")
gaps = "".join(
    f'<li><span class="lab">{lab}<small>{sub}</small></span><span class="ci" aria-hidden="true"><u style="left:{gx(d["ci"][0])}%;width:{gx(d["ci"][1]) - gx(d["ci"][0]):.2f}%"></u>'
    f'<i style="left:{gx(d["gap"])}%"></i></span><span class="val">{sg(d["gap"])}<small>{sg(d["ci"][0])} to {sg(d["ci"][1])}</small></span></li>'
    for lab, sub, d in [("Whole season", "Strike rate", v["full sr"]), ("Whole season", "Adjusted for the over", v["full adj"]),
                        ("Fair test", "Strike rate", v["held sr"]), ("Fair test", "Adjusted for the over", v["held adj"])])

# worked example: the latest season's leader
xs, x = lead.index.max(), lead.loc[lead.index.max()]
xp = rank[rank["season"] == xs]
xr, xz = xp[["rpi", "sr"]].rank(ascending=False).loc[xp["rank"] == 1].iloc[0].astype(int), (x["z_rpi"], x["z_sr"])
nth = lambda n: {1: "first", 2: "second", 3: "third"}.get(n) or f"{n}" + ("th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))
ex_steps = "".join(f'<tr><th scope="row">{lab}</th>' + "".join(f"<td>{t}</td>" for t in cells) + "</tr>" for lab, cells in [
    (names[x.batter].split()[-1], [f"{x[c]:.2f}" for c in ("rpi", "sr")]),
    ("Middle-order average", [f"{xp[c].mean():.2f}" for c in ("rpi", "sr")]),
    ("Difference", [f"{x[c] - xp[c].mean():+.2f}".replace("-", "\u2212") for c in ("rpi", "sr")]),
    ("Standard deviation", [f"{xp[c].std():.2f}" for c in ("rpi", "sr")]),
    ("Score", [f"{z:.2f}".replace("-", "\u2212") for z in xz])])

sens = [x["same"] for x in res["sens"].values()]
o, m = res["opportunity"]["openers"], res["opportunity"]["pool"]     # median balls, powerplay share of runs
best = lead["movi"].idxmax()
T = {
    "seasons": len(lead), "first_season": lead.index.min(), "last_season": lead.index.max(),
    "matches": f"{bbb['match_id'].nunique():,}", "deliveries": f"{len(bbb):,}", "batter_seasons": len(rank),
    "arrive5": arrive[5], "left5": 121 - arrive[5],
    "balls_open": f"{o[0]:.0f}", "balls_mid": f"{m[0]:.0f}",
    "pp_open": f"{100 * o[1]:.0f}", "pp_mid": f"{100 * m[1]:.0f}",
    "no_award": len(lead) - len(rec), "best_name": names[lead.batter[best]], "best_season": best, "best_runs": lead.runs[best],
    "best_sr": f"{lead.sr[best]:.1f}", "best_score": f"{lead['movi'][best]:.2f}",
    "p1": f"{100 * res['boot']['p_top1'][0]:.0f}", "p3": f"{100 * res['boot']['p_top3'][0]:.0f}",
    "faster": v["full sr"]["higher"], "gap": f"{v['full sr']['gap']}", "gap_fair": f"{v['held sr']['gap']}",
    "faster_fair": v["held sr"]["higher"], "sens_lo": min(sens), "sens_hi": max(sens), "sens_n": len(sens),
    "ex_name": names[x.batter], "ex_last": names[x.batter].split()[-1], "ex_season": xs, "ex_runs": x.runs, "ex_inns": x.n, "ex_pool": len(xp),
    "ex_balls": bat.set_index(["season", "batter"]).balls[xs, x.batter], "ex_steps": ex_steps, "ex_rr": nth(xr.rpi), "ex_rs": nth(xr.sr),
    "ex_zr": f"{xz[0]:.2f}", "ex_zs": f"{xz[1]:.2f}", "ex_movi": f"{x.movi:.2f}",
    "split_half": f"{res['split_half']['movi']:.2f}",
    "board": board, "speed": speed, "sure": sure, "gaps": gaps,
    "options": "".join(f'<option value="{s}">{s}</option>' for s in lead.index[::-1]),
    "paper": (f'<a class="btn" href="{esc(PAPER_URL)}">Read the draft (PDF)</a><p class="note">Working draft, December 2026. Not yet peer reviewed.</p>' if PAPER_URL
              else '<p class="status">The paper is in preparation. It will be linked here when it is public.</p>'),
}
page = re.sub(r"\{\{(\w+)\}\}", lambda k: str(T[k[1]]), (HERE / "template.html").read_text())
(PUB / "index.html").write_text(page)

top = rank[rank["rank"] <= 8]
data = {"arrive": {int(p): int(b) for p, b in arrive.items() if p <= 7},
        "seasons": {int(s): [[names.get(r.batter, r.batter), r.team, r.runs, r.n, round(r.sr, 1), round(r.movi, 2), round(r.z_rpi, 2), round(r.z_sr, 2)]
                             for _, r in g.sort_values("rank").iterrows()] for s, g in top.groupby("season")}}
(PUB / "data.js").write_text("window.MOVI = " + json.dumps(data, separators=(",", ":")) + ";\n")
print(f"Built {PUB / 'index.html'}; paper link: {PAPER_URL or 'not set'}")
