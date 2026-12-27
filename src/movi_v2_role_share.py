"""
Share of IPL runs off the bat by order of arrival (positions 1-3, 4-7, 8 or later), overall and in the last five overs.
Super overs and the replayed 2025 match are excluded, as in the paper.

Writes outputs/tables/movi_v2_role_share.json.   Usage:  python3 src/movi_v2_role_share.py
"""

import json
from collections import Counter
from pathlib import Path

VOID = "1473495"
runs, matches = Counter(), 0
for f in Path("data/raw/ipl_json").glob("*.json"):
    if f.stem == VOID:
        continue
    matches += 1
    for inn in [x for x in json.loads(f.read_text())["innings"] if not x.get("super_over")][:2]:
        pos = {}
        for ov in inn.get("overs", []):
            for d in ov["deliveries"]:
                for b in (d["batter"], d["non_striker"]):
                    pos.setdefault(b, len(pos) + 1)
                p = pos[d["batter"]]
                group = "1-3" if p <= 3 else "4-7" if p <= 7 else "8+"
                runs["all", group] += d["runs"]["batter"]
                if ov["over"] >= 15:
                    runs["last five overs", group] += d["runs"]["batter"]

out = {"matches": matches}
for part in ("all", "last five overs"):
    total = sum(v for (p, _), v in runs.items() if p == part)
    out[part] = {"runs": total} | {g: round(100 * runs[part, g] / total, 1) for g in ("1-3", "4-7", "8+")}
Path("outputs/tables/movi_v2_role_share.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out))
