"""
What an award for most total runs in the middle-order pool would reward, compared with MOVI.
Innings, average position and strike rate of each season's leader, and how far each measure follows the number of innings.

Writes outputs/tables/movi_v2_total_runs.json.
Usage:  uv run --with pandas,scipy,statsmodels python src/movi_v2_total_runs.py
"""

import json
from pathlib import Path

from movi_v2_leagues import load, z

D = load("IPL")
X = D[D["d"] > 0].copy()
X["pw"] = X["pos"] * X["d"]
T = X.groupby(["season", "batter"]).agg(n=("runs", "size"), runs=("runs", "sum"), balls=("balls", "sum"), d=("d", "sum"), pw=("pw", "sum")).reset_index()
T["pos"], T["rpi"], T["sr"] = T["pw"] / T["d"], T["runs"] / T["n"], 100 * T["runs"] / T["balls"]
P = T[T["pos"].between(4, 7) & (T["n"] >= 7)].copy()
P["movi"] = P.groupby("season")[["rpi", "sr"]].transform(lambda c: z(c.to_numpy())).mean(axis=1)

out = {}
for name, col in (("movi", "movi"), ("total runs", "runs")):
    L = P.sort_values(col, ascending=False).groupby("season").head(1).sort_values("season")
    out[name] = {"mean": L[["n", "pos", "runs", "rpi", "sr", "balls"]].mean().round(2).to_dict(), "leaders": dict(zip(L["season"], L["batter"])),
                 "innings": L["n"].tolist(), "pos": L["pos"].round(1).tolist(), "sr": L["sr"].round(1).tolist()}
a, b = out["movi"], out["total runs"]
out["same leader"] = sum(a["leaders"][s] == b["leaders"][s] for s in a["leaders"])
diff = [s for s in a["leaders"] if a["leaders"][s] != b["leaders"][s]]
i = list(a["leaders"])
out["where they differ"] = {"seasons": len(diff), "run leader had more innings": sum(b["innings"][i.index(s)] > a["innings"][i.index(s)] for s in diff),
                            "run leader batted earlier": sum(b["pos"][i.index(s)] < a["pos"][i.index(s)] for s in diff),
                            "run leader was slower": sum(b["sr"][i.index(s)] < a["sr"][i.index(s)] for s in diff)}
out["correlation with innings"] = {c: round(float(P.groupby("season")[[c, "n"]].corr(method="spearman").xs("n", level=1)[c].mean()), 2) for c in ("movi", "runs")}
Path("outputs/tables/movi_v2_total_runs.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out))
