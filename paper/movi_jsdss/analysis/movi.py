"""
Definitions shared by every analysis: the data, MOVI, the published measures and the statistics.

Short names used for columns and in the results files:

    n        innings                         movi    MOVI, from rpi and sr
    pos      average batting position        four    MOVI from rpi, sr, dsr and med
    rpi      runs per innings                adj2    MOVI with sr adjusted for the over
    sr       strike rate                     med2    MOVI with med in place of rpi
    dsr      strike rate in overs 16 to 20   fin3    MOVI with games finished added
    med      median score                    bk      Barr-Kantor, with a weight of 0.5
    no       innings that were not out       tg, et  Lemmer's T_G and E_T
    fin      unbeaten at the end of a win    *_nc    the same with no credit for not-outs
    rae      runs above expectation          pom     Player of the Match awards
"""

from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

DATA = Path(__file__).parents[1] / "data"
KEY = ["season", "batter"]

# The definition of the pool.
LOWEST_POSITION, HIGHEST_POSITION = 4, 7
MINIMUM_INNINGS = 7

MOVI_STATISTICS = ["rpi", "sr"]
FOUR_STATISTICS = ["rpi", "sr", "dsr", "med"]


# --- Data -----------------------------------------------------------------------------------

def load_table(name, league):
    """Read one league from a table made by prepare_data.py."""
    table = pd.read_csv(DATA / f"{name}.csv.gz", dtype={"season": str, "match": str})
    return table[table["league"] == league].drop(columns="league").reset_index(drop=True)


def load_arrivals(league="IPL"):
    """Every batter who came to the crease, including those who never faced a delivery."""
    arrivals = load_table("innings", league)
    if league == "IPL":
        arrivals["season"] = arrivals["season"].astype(int)
    return arrivals


def load_innings(league="IPL"):
    """Every innings in which the batter faced a delivery, with the quantities analysed later."""
    innings = load_arrivals(league).query("deliveries > 0").reset_index(drop=True)
    innings = innings.merge(over_totals(league, innings), on=["match", "innings", "batter"],
                            how="left")
    added = ["exp", "powerplay_runs", "death_runs", "death_balls", "sixes"]
    innings[added] = innings[added].fillna(0)      # batters who faced only wides

    innings["n"] = 1
    innings["no"] = ~innings["out"]
    innings["fin"] = innings["no"] & innings["team_won"] & ~innings["retired"]
    innings["pom"] = innings["player_of_match"]
    innings["pos_x_deliveries"] = innings["position"] * innings["deliveries"]

    # Lemmer (2011) scales each score by the batter's strike rate relative to the match's.
    match = innings.groupby("match")[["runs", "balls"]].transform("sum")
    relative_rate = (innings["runs"] / innings["balls"].clip(lower=1)) / (
        match["runs"] / match["balls"])
    innings["adj"] = innings["runs"] * np.sqrt(relative_rate)
    innings["runs_no"] = innings["runs"] * innings["no"]
    innings["adj_no"] = innings["adj"] * innings["no"]

    season = innings.groupby("season")[["runs", "balls"]].transform("sum")
    innings["season_sr"] = 100 * season["runs"] / season["balls"]
    return innings


def over_totals(league, innings):
    """Totals of each innings that depend on the over: expected runs, powerplay, death, sixes."""
    overs = load_table("overs", league)
    overs = overs.merge(innings[["match", "season"]].drop_duplicates(), on="match")

    # Expected runs are those of the average batter, from as many balls in the same over number
    # of the same season.
    average = overs.groupby(["season", "over"])[["runs", "balls"]].transform("sum")
    overs["exp"] = overs["balls"] * average["runs"] / average["balls"]
    overs["powerplay_runs"] = overs["runs"].where(overs["over"] <= 6, 0)
    overs["death_runs"] = overs["runs"].where(overs["over"] >= 16, 0)
    overs["death_balls"] = overs["balls"].where(overs["over"] >= 16, 0)
    columns = ["exp", "powerplay_runs", "death_runs", "death_balls", "sixes"]
    return overs.groupby(["match", "innings", "batter"])[columns].sum().reset_index()


# --- Measures ---------------------------------------------------------------------------------

def limited_average(total, total_not_out, not_outs, innings):
    """Lemmer's e26: an average that limits the credit for not-outs (Equation 2 in the paper)."""
    mean_not_out = total_not_out / np.maximum(not_outs, 1)
    credited = (2.1 - 0.005 * mean_not_out) * total_not_out
    return (total - total_not_out + credited) / innings


def measures(sums, season_sr=1):
    """
    Runs per innings, strike rate and the published measures, from a batter's totals.

    Totals may be table columns or arrays, so the same formulas serve whole seasons, halves and
    resamples. season_sr rescales T_G by a constant within a season, which cannot change a
    ranking, so it can be left out when only the ranking is needed.
    """
    rpi = sums["runs"] / sums["n"]
    sr = 100 * sums["runs"] / np.maximum(sums["balls"], 1)
    average = sums["runs"] / np.maximum(sums["out"], 1)      # never out counts as out once
    relative_rate = np.sqrt(sr / season_sr)
    return {
        "rpi": rpi,
        "sr": sr,
        "ave": average,
        "bk": np.sqrt(average * sr),
        "tg": limited_average(sums["runs"], sums["runs_no"], sums["no"], sums["n"])
        * relative_rate,
        "et": limited_average(sums["adj"], sums["adj_no"], sums["no"], sums["n"]),
        "bk_nc": np.sqrt(rpi * sr),
        "tg_nc": rpi * relative_rate,
        "et_nc": sums["adj"] / sums["n"],
    }


SUMMED = ["n", "runs", "balls", "deliveries", "death_runs", "death_balls", "powerplay_runs",
          "sixes", "exp", "out", "no", "fin", "pom", "adj", "runs_no", "adj_no",
          "pos_x_deliveries"]


def season_table(innings):
    """One row for each batter in each season, with every statistic."""
    grouped = innings.groupby(KEY)
    table = grouped[SUMMED].sum()
    table["med"] = grouped["runs"].median()
    table["pos_inn"] = grouped["position"].mean()
    table["season_sr"] = grouped["season_sr"].first()
    table = table.reset_index()

    table["pos"] = table["pos_x_deliveries"] / table["deliveries"]
    table["dsr"] = 100 * table["death_runs"] / table["death_balls"].where(table["death_balls"] > 0)
    table["fin_rate"] = table["fin"] / table["n"]
    table["rae"] = table["runs"] - table["exp"]
    table["rae_inn"] = table["rae"] / table["n"]
    table["rae100"] = 100 * table["rae"] / table["balls"].clip(lower=1)
    return table.assign(**measures(table, table["season_sr"]))


def standardise(table, column):
    """z-scores within each season. A missing value takes the season's mean."""
    values = table[column].astype(float)
    values = values.fillna(values.groupby(table["season"]).transform("mean"))
    season = values.groupby(table["season"])
    return (values - season.transform("mean")) / season.transform("std")


def index_from(table, statistics):
    """The equally weighted mean of the statistics' z-scores."""
    return sum(standardise(table, column) for column in statistics) / len(statistics)


def add_indices(table):
    """Add MOVI and the versions of it that use other statistics."""
    return table.assign(
        movi=index_from(table, MOVI_STATISTICS),
        four=index_from(table, FOUR_STATISTICS),
        adj2=index_from(table, ["rpi", "rae100"]),
        med2=index_from(table, ["med", "sr"]),
        fin3=index_from(table, ["rpi", "sr", "fin_rate"]),
    )


def pool(table, low=LOWEST_POSITION, high=HIGHEST_POSITION, minimum=MINIMUM_INNINGS,
         position="pos"):
    """The batters who are compared with each other, with MOVI worked out among them."""
    chosen = table[table[position].between(low, high) & (table["n"] >= minimum)]
    return add_indices(chosen.reset_index(drop=True))


def middle_order(table):
    """The paper's middle-order pool, with each batter's rank on MOVI."""
    chosen = pool(table)
    chosen["rank"] = chosen.groupby("season")["movi"].rank(ascending=False, method="min")
    return chosen


# --- Leaders and rankings -----------------------------------------------------------------------

def leaders(table, measure="movi"):
    """The batter ranked first in each season."""
    first = table.loc[table.groupby("season")[measure].idxmax()]
    return first.set_index("season")["batter"]


def orange_cap_winners(table):
    """The highest run-scorer of each season. A tie goes to the higher strike rate."""
    by_rate = table.sort_values("sr", ascending=False)
    return table.loc[by_rate.groupby("season")["runs"].idxmax()].set_index("season")


def agreement(reference, other, measure="movi"):
    """Compare another definition or measure with MOVI: the leaders, and the whole ranking."""
    expected, found = leaders(reference), leaders(other, measure)
    both = reference[KEY + ["movi"]].merge(
        other[KEY + [measure]].rename(columns={measure: "other"}), on=KEY)
    correlations = [stats.spearmanr(season["movi"], season["other"], nan_policy="omit")[0]
                    for _, season in both.groupby("season")]
    return {
        "same": int((found == expected).sum()),
        "rho": rounded(np.mean(correlations), 5),
        "changed": [f"{season}: {expected[season]} -> {found[season]}"
                    for season in expected.index if found[season] != expected[season]],
    }


# --- Statistics -----------------------------------------------------------------------------------

def rounded(value, digits):
    """Round a number, or each number in a list, for the results files."""
    if np.ndim(value):
        return [rounded(item, digits) for item in value]
    return round(float(value), digits)


def z_scores(values):
    """z-scores along the last axis of an array."""
    mean, deviation = values.mean(-1, keepdims=True), values.std(-1, ddof=1, keepdims=True)
    return (values - mean) / deviation


def t_interval(differences, digits=2):
    """A 95% t interval for the mean of one difference per season."""
    centre, error = np.mean(differences), stats.sem(differences)
    return rounded(stats.t.interval(0.95, len(differences) - 1, centre, error), digits)


def random_halves(innings, rng):
    """Split each batter's innings at random into two halves, marked 1 and 0."""
    draws = pd.Series(rng.random(len(innings)), index=innings.index)
    order = draws.groupby([innings["season"], innings["batter"]]).rank(method="first")
    return order % 2


def percentile_rank(table, column):
    """Rank within the season, from 0 to 1. A missing value takes the middle."""
    return table.groupby("season")[column].rank(pct=True).fillna(0.5)


def mean_correlation(first, second):
    """Correlate two arrays row by row, one row for each random split, and average."""
    first = first - first.mean(1, keepdims=True)
    second = second - second.mean(1, keepdims=True)
    scale = np.sqrt((first ** 2).sum(1) * (second ** 2).sum(1))
    return ((first * second).sum(1) / scale).mean()
