"""
Turn Cricsheet match files into the two tables that every analysis reads.

data/innings.csv.gz  one row for each batter in each innings, including those who faced no ball
data/overs.csv.gz    the runs, balls and sixes of each of those batters in each over

The tables are supplied, so this script is needed only to rebuild them. Cricsheet corrects its
files from time to time, so a new download may give slightly different numbers.

Usage:  python analysis/prepare_data.py IPL_FOLDER BBL_FOLDER CPL_FOLDER
Each folder holds the unzipped JSON files from https://cricsheet.org/downloads/
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

DATA = Path(__file__).parents[1] / "data"
LEAGUES = ["IPL", "BBL", "CPL"]

# Punjab v Delhi, 8 May 2025: abandoned and replayed in full on 24 May, so the official records
# leave it out.
REPLAYED_MATCH = "1473495"

PLAYOFF_WORDS = ["qualifier", "eliminat", "semi final", "semifinal", "3rd place", "final"]
RETIRED = ["retired hurt", "retired not out"]


def season_of(info, league):
    """Name the season. Cricsheet labels some IPL seasons 2007/08, so the IPL uses the year."""
    return info["dates"][0][:4] if league == "IPL" else str(info["season"])


def new_batter(position, balls_so_far, score):
    """Start the record of a batter who has just arrived at the crease."""
    return {
        "position": position,
        "arrival_balls": balls_so_far,
        "arrival_score": score,
        "runs": 0,
        "balls": 0,
        "deliveries": 0,
        "out": False,
        "retired": False,
        "dismissal_over": None,
        "overs": defaultdict(lambda: [0, 0, 0]),
    }


def read_innings(innings):
    """Follow one innings ball by ball. Return its batters, in order of arrival, and its total."""
    batters, score, legal_balls = {}, 0, 0
    for over in innings.get("overs", []):
        over_number = over["over"] + 1
        for delivery in over["deliveries"]:
            # Position is order of arrival. The non-striker counts, or an opener whose partner
            # is out before they face a ball would be recorded as batting at number three.
            for name in (delivery["batter"], delivery["non_striker"]):
                if name not in batters:
                    batters[name] = new_batter(len(batters) + 1, legal_balls, score)

            extras = delivery.get("extras", {})
            is_wide = "wides" in extras
            runs = delivery["runs"]["batter"]
            striker = batters[delivery["batter"]]
            striker["runs"] += runs
            striker["deliveries"] += 1
            if not is_wide:
                striker["balls"] += 1
                in_over = striker["overs"][over_number]
                in_over[0] += runs
                in_over[1] += 1
                in_over[2] += runs == 6

            score += delivery["runs"]["total"]
            legal_balls += not is_wide and "noballs" not in extras

            for wicket in delivery.get("wickets", []):
                if wicket["player_out"] in batters:
                    dismissed = batters[wicket["player_out"]]
                    dismissed["retired" if wicket["kind"] in RETIRED else "out"] = True
                    dismissed["dismissal_over"] = over_number
    return batters, score


def read_match(path, league):
    """Return the innings rows and over rows of one match."""
    match = json.loads(path.read_text())
    info, outcome = match["info"], match["info"]["outcome"]
    stage = info.get("event", {}).get("stage", "").lower()
    # A tie settled by a super over has an "eliminator" in place of a winner.
    winner = outcome.get("winner") or outcome.get("eliminator")

    innings_rows, over_rows = [], []
    main_innings = [i for i in match["innings"] if not i.get("super_over")][:2]
    for number, innings in enumerate(main_innings, start=1):
        batters, total = read_innings(innings)
        for name, batter in batters.items():
            place = {"league": league, "match": path.stem, "innings": number, "batter": name}
            for over, (runs, balls, sixes) in batter.pop("overs").items():
                over_rows.append(place | {"over": over, "runs": runs, "balls": balls,
                                          "sixes": sixes})
            innings_rows.append(place | batter | {
                "season": season_of(info, league),
                "team": innings["team"],
                "team_total": total,
                "team_won": winner == innings["team"],
                # The match was won outright, without a rain-adjusted target.
                "clear_result": bool(outcome.get("winner")) and "method" not in outcome,
                "league_stage": not any(word in stage for word in PLAYOFF_WORDS),
                "player_of_match": name in info.get("player_of_match", []),
            })
    return innings_rows, over_rows, stage == "final" and season_of(info, league)


def main(folders):
    """Read every match and write the two tables."""
    innings_rows, over_rows, finished = [], [], set()
    for league, folder in zip(LEAGUES, folders, strict=True):
        for path in sorted(Path(folder).glob("*.json")):
            match_innings, match_overs, final_of = read_match(path, league)
            if final_of:
                finished.add((league, final_of))
            if path.stem != REPLAYED_MATCH:
                innings_rows += match_innings
                over_rows += match_overs

    innings = pd.DataFrame(innings_rows).astype({"dismissal_over": "Int64"})
    # A season still being played has no final yet, and is left out.
    complete = [key in finished for key in zip(innings["league"], innings["season"])]
    innings = innings[complete]
    overs = pd.DataFrame(over_rows)
    overs = overs[overs["match"].isin(innings["match"])]

    order = ["league", "season", "batter", "match"]
    innings = innings.sort_values(order)
    innings = innings[order + [column for column in innings if column not in order]]
    overs = overs.sort_values(["league", "match", "innings", "batter", "over"])

    DATA.mkdir(exist_ok=True)
    for name, table in {"innings": innings, "overs": overs}.items():
        # Without a time stamp, the same data always give the same file.
        table.to_csv(DATA / f"{name}.csv.gz", index=False,
                     compression={"method": "gzip", "mtime": 0})
        print(f"{name}: {len(table):,} rows")


if __name__ == "__main__":
    main(sys.argv[1:])
