"""
Who leads each season, and how MOVI relates to the other ways of ranking batters.

Sections 1 and 3.1, 3.2 and 3.6 of the paper, and "Why not simply total runs?" in Section 4.
"""

import numpy as np
import pandas as pd
from scipy import stats

import movi

# Awards are published under full names and Cricsheet uses initials. These are the season leaders
# on MOVI and the Orange Cap winners.
FULL_NAMES = {
    "A Symonds": "Andrew Symonds",
    "AB de Villiers": "AB de Villiers",
    "AD Russell": "Andre Russell",
    "B Sai Sudharsan": "Sai Sudharsan",
    "CH Gayle": "Chris Gayle",
    "DA Miller": "David Miller",
    "DA Warner": "David Warner",
    "GJ Maxwell": "Glenn Maxwell",
    "H Klaasen": "Heinrich Klaasen",
    "JC Buttler": "Jos Buttler",
    "KH Pandya": "Krunal Pandya",
    "KL Rahul": "KL Rahul",
    "KS Williamson": "Kane Williamson",
    "MEK Hussey": "Michael Hussey",
    "ML Hayden": "Matthew Hayden",
    "MS Dhoni": "MS Dhoni",
    "N Pooran": "Nicholas Pooran",
    "RD Gaikwad": "Ruturaj Gaikwad",
    "RG Sharma": "Rohit Sharma",
    "RV Uthappa": "Robin Uthappa",
    "SE Marsh": "Shaun Marsh",
    "SR Tendulkar": "Sachin Tendulkar",
    "Shubman Gill": "Shubman Gill",
    "TH David": "Tim David",
    "V Kohli": "Virat Kohli",
    "V Suryavanshi": "Vaibhav Sooryavanshi",
}


def describe_pool(innings, table, pool):
    """Count the data, and describe the pool, its leaders and its not-outs."""
    pool_innings = innings.merge(pool[movi.KEY], on=movi.KEY)
    not_outs = pool_innings[pool_innings["no"]]
    finished = pool_innings[pool_innings["fin"]]

    ranked = table.assign(
        run_rank=table.groupby("season")["runs"].rank(ascending=False, method="min"))
    first = ranked.merge(pool.loc[pool["rank"] == 1, movi.KEY], on=movi.KEY)
    openers = table[(table["pos"] <= 2) & (table["n"] >= movi.MINIMUM_INNINGS)]
    winners = movi.orange_cap_winners(table)

    pairs = [("rpi", "sr"), ("rpi", "med"), ("sr", "dsr"), ("fin_rate", "rpi"),
             ("fin_rate", "sr"), ("rpi", "dsr"), ("sr", "med")]
    return {
        "n": len(pool),
        "innings": len(pool_innings),
        "pool_sizes": pool.groupby("season").size().agg(["min", "median", "max"]).tolist(),
        "deliveries": int(innings["deliveries"].sum()),
        "matches": int(innings["match"].nunique()),
        "leaders_run_rank": first["run_rank"].agg(["median", "min", "max"]).tolist(),
        "leaders_before_five": int((first["pos"] < 5).sum()),
        "leader_innings": [int(first["n"].min()), int(first["n"].max())],
        "corr": {f"{a}-{b}": movi.rounded(
            movi.standardise(pool, a).corr(movi.standardise(pool, b)), 2) for a, b in pairs},
        # Median balls faced, and the share of runs made in the powerplay.
        "opportunity": {
            name: [float(group["balls"].median()),
                   movi.rounded(group["powerplay_runs"].sum() / group["runs"].sum(), 3)]
            for name, group in {"openers": openers, "pool": pool}.items()},
        "oc_pos": movi.rounded([winners["pos"].min(), winners["pos"].max()], 1),
        "not_outs": {
            "share": movi.rounded(pool_innings["no"].mean(), 3),
            "in_wins": movi.rounded(not_outs["team_won"].mean(), 3),
            "finished": movi.rounded(pool_innings["fin"].mean(), 3),
            "finished_under_6_balls": movi.rounded((finished["balls"] < 6).mean(), 3)},
        "short_share": movi.rounded((pool_innings["balls"] < 6).mean(), 3),
        # Within the pool, do scores still fall as batters move down the order?
        "pos_rho": {
            measure: movi.rounded(np.mean([
                stats.spearmanr(season[measure], season["pos"])[0]
                for _, season in pool.groupby("season")]), 2)
            for measure in ["movi", "four", "fin3"]},
    }


def awards(table, pool):
    """The season awards won by MOVI's leaders and by the Orange Cap winners."""
    first = movi.leaders(pool)
    sixes = table.set_index(movi.KEY)["sixes"]
    # Super Striker: the best strike rate, from at least 100 balls and seven innings.
    regular = table[(table["balls"] >= 100) & (table["n"] >= 7)].reset_index(drop=True)
    fastest = movi.leaders(regular, "sr")

    published = pd.read_csv(movi.DATA / "awards.csv")
    won = set(zip(published["season"], published["winner"]))

    def winners_among(batters):
        """The seasons in which the batter won any of the awards."""
        return [int(season) for season, batter in batters.items()
                if (season, FULL_NAMES[batter]) in won]

    return {
        "led_sixes": [int(s) for s, batter in first.items() if sixes[s, batter] == sixes[s].max()],
        "super_striker_rule": [int(s) for s, batter in first.items() if fastest[s] == batter],
        "movi_leaders_with_another_award": winners_among(first),
        "orange_cap_winners_with_another_award":
            winners_among(movi.orange_cap_winners(table)["batter"]),
    }


def rank_everyone(table):
    """Rank all batters together: when does a middle-order batter come first?"""
    regular = table[table["n"] >= movi.MINIMUM_INNINGS].reset_index(drop=True)
    regular = movi.add_indices(regular)
    in_middle = regular["pos"].between(movi.LOWEST_POSITION, movi.HIGHEST_POSITION)
    result = {"n": len(regular), "mid_share": movi.rounded(in_middle.mean(), 3)}
    for measure in ["movi", "four", "bk", "tg", "et", "bk_nc", "tg_nc", "et_nc", "runs"]:
        first = regular.loc[regular.groupby("season")[measure].idxmax()]
        first = first[in_middle[first.index]]
        result[measure] = [f"{row.season} {row.batter}" for row in first.itertuples()]
    return result


def compare_measures(table, pool):
    """How far the published measures and simple statistics agree with MOVI within the pool."""
    # Our E_T must match the values that Lemmer (2011, Table 1) gives for IPL 2009.
    lemmer = {"AB de Villiers": 55.60, "KC Sangakkara": 32.11, "YK Pathan": 26.24,
              "A Symonds": 41.17}
    ours = table[table["season"] == 2009].set_index("batter")["et"]
    assert np.allclose(ours[list(lemmer)], list(lemmer.values()), atol=0.02)

    pool = pool.assign(bk25=pool["ave"] ** 0.75 * pool["sr"] ** 0.25,
                       bk75=pool["ave"] ** 0.25 * pool["sr"] ** 0.75)
    names = ["bk", "bk25", "bk75", "tg", "et", "bk_nc", "tg_nc", "et_nc", "runs", "rpi", "sr",
             "rae"]
    return {name: movi.agreement(pool, pool, name) for name in names}


def compare_total_runs(pool):
    """What an award for the most runs from the middle order would reward instead."""
    first = {}
    for name, measure in {"movi": "movi", "total runs": "runs"}.items():
        ordered = pool.sort_values(measure, ascending=False)
        first[name] = ordered.groupby("season").head(1).set_index("season").sort_index()
    by_movi, by_runs = first["movi"], first["total runs"]
    differ = by_movi["batter"] != by_runs["batter"]

    result = {
        name: {
            "mean": rows[["n", "pos", "runs", "rpi", "sr", "balls"]].mean().round(2).to_dict(),
            "leaders": {str(season): batter for season, batter in rows["batter"].items()},
            "innings": rows["n"].tolist(),
            "pos": rows["pos"].round(1).tolist(),
            "sr": rows["sr"].round(1).tolist(),
        } for name, rows in first.items()}
    result["same leader"] = int((~differ).sum())
    result["where they differ"] = {
        "seasons": int(differ.sum()),
        "run leader had more innings": int((by_runs["n"] > by_movi["n"])[differ].sum()),
        "run leader batted earlier":
            int((by_runs["pos"].round(1) < by_movi["pos"].round(1))[differ].sum()),
        "run leader was slower":
            int((by_runs["sr"].round(1) < by_movi["sr"].round(1))[differ].sum())}
    result["correlation with innings"] = {
        measure: movi.rounded(np.mean([
            season[measure].corr(season["n"], method="spearman")
            for _, season in pool.groupby("season")]), 2)
        for measure in ["movi", "runs"]}
    return result


def share_of_runs(innings):
    """The share of runs off the bat made from each part of the batting order."""
    overs = movi.load_table("overs", "IPL").merge(
        innings[["match", "innings", "batter", "position"]], on=["match", "innings", "batter"])
    group = pd.cut(overs["position"], [0, 3, 7, 11], labels=["1-3", "4-7", "8+"])
    result = {"matches": int(innings["match"].nunique())}
    for name, first_over in {"all": 1, "last five overs": 16}.items():
        runs = overs["runs"].where(overs["over"] >= first_over, 0)
        total = int(runs.sum())
        shares = 100 * runs.groupby(group, observed=True).sum() / total
        result[name] = {"runs": total} | shares.round(1).to_dict()
    return result


def score_table(pool):
    """Every batter-season in the pool, ranked."""
    columns = ["rank", "pos", "n", "runs", "rpi", "sr", "movi", "dsr", "med", "fin"]
    return pool[movi.KEY + columns].sort_values(["season", "rank"]).round(3)


def figure_data(table):
    """Balls faced and average position of every regular batter, for Figure 1."""
    regular = table[(table["n"] >= movi.MINIMUM_INNINGS) & (table["pos"] <= 11)]
    names = {"n": "innings", "balls": "balls_faced", "pos": "position"}
    regular = regular.rename(columns=names)
    return regular[["season", "batter", "innings", "runs", "balls_faced", "position"]].round(4)


def run():
    """Return the contents of each results file."""
    innings = movi.load_innings()
    table = movi.season_table(innings)
    pool = movi.middle_order(table)
    main = describe_pool(innings, table, pool) | {
        "awards": awards(table, pool),
        "all_batters": rank_everyone(table),
        "published": compare_measures(table, pool),
    }
    return {
        "movi_v2.json": main,
        "movi_v2_scores.csv": score_table(pool),
        "movi_v2_total_runs.json": compare_total_runs(pool),
        "movi_v2_role_share.json": share_of_runs(innings),
        "batter_seasons.csv": figure_data(table),
    }
