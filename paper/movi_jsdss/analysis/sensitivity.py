"""
How far MOVI's leaders depend on its own definition (Section 3.4 and Table 3).

Three kinds of change:
- 20 single changes: eight to who is compared, six to what is counted, and six to how the two
  statistics are scaled and combined.
- The weight on runs per innings, from 0 to 1.
- Several choices at once: 3 x 2 x 4 x 2 x 3 x 6 = 864 definitions, one of them MOVI. Changes to
  what is measured, such as adding the median score, are left out of these.

The scaling changes and the combinations were added after the other results were known, but were
fixed before their own results were seen. All of them are reported.

For the scaling changes and the combinations, a season keeps its leader only if MOVI's leader is
first alone: a tie counts as a change.
"""

import itertools

import numpy as np
import pandas as pd

import movi

LOWER_BOUNDS = (3.5, 3.75, 4)
UPPER_BOUNDS = (6, 7)
MINIMUMS = (5, 7, 8, 10)
MATCHES = ("all", "league")
WEIGHTS = (0.4, 0.5, 0.6)

SCALINGS = {
    "z-scores": movi.z_scores,
    "ranks": lambda x: pd.Series(x).rank().to_numpy(),
    "min-max": lambda x: (x - x.min()) / (x.max() - x.min()),
    "median and IQR":
        lambda x: (x - np.median(x)) / np.subtract(*np.percentile(x, [75, 25])),
    "ratio to mean": lambda x: x / x.mean(),
    # A weighted sum of logs ranks batters as the weighted product does.
    "product": lambda x: np.log(np.maximum(x, 1e-9)),
}


def change_who_and_what(innings, table, pool):
    """The 14 single changes to who is compared and what is counted."""
    long_innings = innings[innings["balls"] >= 6]
    count = long_innings.groupby(movi.KEY).size()
    enough = pd.MultiIndex.from_frame(table[movi.KEY]).isin(count[count >= 7].index)
    league_stage = movi.season_table(innings[innings["league_stage"]])

    pools = {
        "pos 3.5-7": movi.pool(table, low=3.5),
        "pos 3.75-7": movi.pool(table, low=3.75),
        "pos 4-6": movi.pool(table, high=6),
        "pos over innings": movi.pool(table, position="pos_inn"),
        "min 5": movi.pool(table, minimum=5),
        "min 8": movi.pool(table, minimum=8),
        "min 10": movi.pool(table, minimum=10),
        "league only": movi.pool(league_stage),
        "ignore short": movi.pool(movi.season_table(long_innings)),
        "require 7 long": movi.pool(table[enough]),
    }
    statistics = {"four statistics": "four", "over-adjusted speed": "adj2",
                  "median volume": "med2", "add games finished": "fin3"}
    return {name: movi.agreement(pool, other) | {"n": len(other)}
            for name, other in pools.items()
            } | {name: movi.agreement(pool, pool, measure)
                 for name, measure in statistics.items()}


def change_weights(pool):
    """The share of weightings under which each season's leader stays first."""
    every_weight = np.linspace(0, 1, 2001)[:, None]
    near_equal = np.linspace(0.4, 0.6, 401)[:, None]
    shares, stable = {}, []
    scored = pool.assign(z_rpi=movi.standardise(pool, "rpi"), z_sr=movi.standardise(pool, "sr"))
    for season, group in scored.groupby("season"):
        rpi, sr = group["z_rpi"].to_numpy(), group["z_sr"].to_numpy()
        leader = group["movi"].to_numpy().argmax()

        def stays_first(weights):
            """Whether the leader is still first, for each weight on runs per innings."""
            return (weights * rpi + (1 - weights) * sr).argmax(axis=1) == leader

        shares[int(season)] = float(stays_first(every_weight).mean())
        if stays_first(near_equal).all():
            stable.append(int(season))
    return {
        "mean": movi.rounded(np.mean(list(shares.values())), 3),
        "by_season": {season: movi.rounded(share, 3) for season, share in shares.items()},
        "stable_40_60": stable,
    }


def by_season(table, low=movi.LOWEST_POSITION, high=movi.HIGHEST_POSITION,
              minimum=movi.MINIMUM_INNINGS):
    """The pool as arrays: names, runs per innings and strike rate for each season."""
    chosen = table[table["pos"].between(low, high) & (table["n"] >= minimum)]
    return {int(season): (group["batter"].to_numpy(), group["rpi"].to_numpy(),
                          group["sr"].to_numpy())
            for season, group in chosen.groupby("season")}


def ranked_first(names, scores):
    """The batters with the highest score: more than one if they tie."""
    return sorted(names[np.flatnonzero(scores >= scores.max() - 1e-9)])


def rank_correlation(first, second):
    """Spearman's correlation."""
    return np.corrcoef(pd.Series(first).rank(), pd.Series(second).rank())[0, 1]


def change_scaling(table, leader):
    """The six single changes to how the two statistics are scaled and combined."""
    seasons = by_season(table)
    z = movi.z_scores
    combine = {name: lambda rpi, sr, scale=scale: scale(rpi) + scale(sr)
               for name, scale in SCALINGS.items() if name != "z-scores"}
    combine["lower z-score"] = lambda rpi, sr: np.minimum(z(rpi), z(sr))

    result = {}
    for name, score in combine.items():
        changed, correlations = [], []
        for season, (names, rpi, sr) in seasons.items():
            scores = score(rpi, sr)
            first = ranked_first(names, scores)
            correlations.append(rank_correlation((z(rpi) + z(sr)) / 2, scores))
            if first != [leader[season]]:
                changed.append(f"{season}: {leader[season]} -> {' = '.join(first)}")
        result[name] = {"same": len(seasons) - len(changed),
                        "rho": movi.rounded(np.mean(correlations), 5), "changed": changed}
    return result


def combine_changes(tables, leader):
    """The leaders under every combination of six choices. One row per definition and season."""
    rows = []
    for low, high, minimum, matches in itertools.product(
            LOWER_BOUNDS, UPPER_BOUNDS, MINIMUMS, MATCHES):
        seasons = by_season(tables[matches], low, high, minimum)
        for (scaling, scale), weight in itertools.product(SCALINGS.items(), WEIGHTS):
            for season, (names, rpi, sr) in seasons.items():
                first = ranked_first(names, weight * scale(rpi) + (1 - weight) * scale(sr))
                rows.append((low, high, minimum, matches, scaling, weight, season, first,
                             first == [leader[season]]))
    return pd.DataFrame(rows, columns=["lo", "hi", "min", "games", "scale", "w", "season",
                                       "first", "same"])


def summarise_combinations(grid, leader):
    """Count the seasons that keep their leader, overall, by season and by choice."""
    choices = ["lo", "hi", "min", "games", "scale", "w"]
    kept = grid.groupby(choices)["same"].sum()
    assert len(kept) == 864 and kept[(4, 7, 7, "all", "z-scores", 0.5)] == 19

    most_often = {}
    for season, rows in grid.groupby("season"):
        batter = rows["first"].explode().value_counts().index[0]
        if batter != leader[season]:
            share = rows["first"].map(lambda first, batter=batter: batter in first).mean()
            most_often[int(season)] = f"{batter} ({share:.2f})"
    return {
        "definitions": len(kept),
        "same_mean": movi.rounded(kept.mean(), 2),
        "same_median": float(kept.median()),
        "same_range": [int(kept.min()), int(kept.max())],
        "at_least_10": movi.rounded((kept >= 10).mean(), 3),
        "at_least_13": movi.rounded((kept >= 13).mean(), 3),
        "ties": int((grid["first"].str.len() > 1).sum()),
        "season_share": {int(season): movi.rounded(share, 3)
                         for season, share in grid.groupby("season")["same"].mean().items()},
        "most_often_first": most_often,
        "by_option": {
            choice: {str(option): movi.rounded(mean, 2)
                     for option, mean in kept.groupby(level=choice).mean().items()}
            for choice in choices},
    }


def run():
    """Return the contents of each results file."""
    innings = movi.load_innings()
    table = movi.season_table(innings)
    pool = movi.middle_order(table)
    leader = movi.leaders(pool)
    tables = {"all": table, "league": movi.season_table(innings[innings["league_stage"]])}
    return {
        "movi_v2.json": {"sens": change_who_and_what(innings, table, pool),
                         "weights": change_weights(pool)},
        "movi_v2_sensitivity.json": {
            "single": change_scaling(table, leader),
            "grid": summarise_combinations(combine_changes(tables, leader), leader)},
    }
