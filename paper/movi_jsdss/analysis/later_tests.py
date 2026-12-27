"""
Three tests suggested by an AI-generated review of a draft (Sections 3.4, 3.5 and 3.9, Table 6).

Fixed before their own results were seen, but after all earlier results were known:
- The Impact Player rule: the seasons 2008 to 2022 against 2023 to 2026.
- Not-outs by stage. A not-out in a first innings lasts until the innings ends, so innings cannot
  be grouped by when they finished. They are grouped by whether the batter arrived before over 16
  and, separately, not-outs are compared with dismissals before and from over 16.
- Role: the pool split at an average position of 5.5, each part ranked alone, and MOVI after
  removing the trend of each statistic on average position.

All of them are reported.
"""

import numpy as np

import movi
import not_outs
import uncertainty

RULE_STARTED = 2023
ROLE_BOUNDARY = 5.5
FIRST_LATE_OVER = 16
SPLITS = 500
SEED = 11


# --- The Impact Player rule ---------------------------------------------------------------------

def ranks_from_halves(innings, rng):
    """Ranks on MOVI from two random halves of each season, one row for each split."""
    ranks = {0: [], 1: []}
    for _ in range(SPLITS):
        half = movi.random_halves(innings, rng)
        for side in ranks:
            table = movi.season_table(innings[half == side])
            index = table.assign(movi=movi.index_from(table, movi.MOVI_STATISTICS))
            ranks[side].append(movi.percentile_rank(index, "movi"))
    return np.array(ranks[0]), np.array(ranks[1]), table["season"].to_numpy()


def describe_period(regular, pool, first_place, data):
    """The pool, its leaders and its not-outs in one period."""
    return {
        "seasons": int(pool["season"].nunique()),
        "batter_seasons": len(pool),
        "pool_share": movi.rounded(len(pool) / len(regular), 3),
        "median_balls": float(pool["balls"].median()),
        "median_innings": float(pool["n"].median()),
        "mean_rpi": movi.rounded(pool["rpi"].mean(), 1),
        "mean_sr": movi.rounded(pool["sr"].mean(), 1),
        "leader_first": movi.rounded(first_place["p_top1"].mean(), 3),
        "not_out_share": movi.rounded(data["notout"].mean(), 3),
        "not_out_model": not_outs.summary(data),
    }


def compare_periods(regular, pool, pool_innings, data):
    """Describe the seasons before and after the rule, and test whether not-outs differ."""
    first_place, _ = uncertainty.resample_leaders(pool, pool_innings)
    rng = np.random.default_rng(SEED)
    first, second, seasons = ranks_from_halves(pool_innings, rng)

    result = {"split_half_all": movi.rounded(movi.mean_correlation(first, second), 3)}
    for name, after in {"2008-2022": False, "2023-2026": True}.items():
        parts = [part[(part["season"] >= RULE_STARTED) == after]
                 for part in (regular, pool, first_place, data)]
        columns = np.flatnonzero((seasons >= RULE_STARTED) == after)
        draws = []
        for _ in range(1000):
            drawn = rng.choice(columns, len(columns))
            draws.append(movi.mean_correlation(first[:100, drawn], second[:100, drawn]))
        result[name] = describe_period(*parts) | {
            "split_half": movi.rounded(
                movi.mean_correlation(first[:, columns], second[:, columns]), 3),
            "split_half_ci": movi.rounded(np.percentile(draws, [2.5, 97.5]), 3),
        }

    data = data.assign(after=(data["season"] >= RULE_STARTED).astype(int))
    # The season controls already cover the period, so it enters only through the interaction.
    model = not_outs.fit(f"win ~ notout * after - after + {not_outs.CONTROLS}", data)
    result["period_interaction"] = {
        "coef": movi.rounded(model.params["notout:after"], 3),
        "ci": movi.rounded(list(model.conf_int().loc["notout:after"]), 3),
        "p": movi.rounded(model.pvalues["notout:after"], 3),
    }
    return result


# --- Not-outs by stage --------------------------------------------------------------------------

def compare_dismissals(data):
    """Compare early and late dismissals with staying not out."""
    late = data["dismissal_over"] >= FIRST_LATE_OVER
    data = data.assign(early=(data["out"] & ~late).astype(int),
                       late=(data["out"] & late).astype(int))
    model = not_outs.fit(f"win ~ early + late + {not_outs.CONTROLS}", data)
    baseline = model.predict(data.assign(early=0, late=0))
    return {stage: {
        "n": int(data[stage].sum()),
        "gap_v_not_out": movi.rounded(
            not_outs.change_in_winning(model.params[stage], baseline), 4),
        "ci": movi.rounded([not_outs.change_in_winning(limit, baseline)
                            for limit in model.conf_int().loc[stage]], 4),
        "p": movi.rounded(model.pvalues[stage], 3),
    } for stage in ("early", "late")}


# --- Role ---------------------------------------------------------------------------------------

def rank_part(part, leader):
    """Rank one part of the pool alone. Its leaders are shown with their rank in the whole pool."""
    part = movi.add_indices(part.reset_index(drop=True))
    first = part.loc[part.groupby("season")["movi"].idxmax()].set_index("season")
    return {
        "n": len(part),
        "sizes": part.groupby("season").size().agg(["min", "median", "max"]).tolist(),
        "same_as_movi": int((first["batter"] == leader).sum()),
        "leaders": {int(season): [row["batter"], int(row["rank"])]
                    for season, row in first.iterrows()},
    }


def remove_position_trend(pool):
    """Take the within-season linear trend on average position out of both statistics."""
    pool = pool.copy()
    for column in movi.MOVI_STATISTICS:
        for _, season in pool.groupby("season"):
            trend = np.polyval(np.polyfit(season["pos"], season[column], 1), season["pos"])
            pool.loc[season.index, f"{column}_level"] = season[column] - trend
    levels = [f"{column}_level" for column in movi.MOVI_STATISTICS]
    return pool.assign(level=movi.index_from(pool, levels))


def compare_roles(pool):
    """Rank the upper and lower parts of the pool separately, and remove the position trend."""
    leader = movi.leaders(pool)
    level = remove_position_trend(pool)
    first = level.loc[level.groupby("season")["level"].idxmax()]
    agreement = movi.agreement(pool, level, "level")
    return {
        "upper": rank_part(pool[pool["pos"] < ROLE_BOUNDARY], leader),
        "lower": rank_part(pool[pool["pos"] >= ROLE_BOUNDARY], leader),
        "position_removed": agreement | {
            "rho": movi.rounded(agreement["rho"], 3),
            "leaders_before_five": int((first["pos"] < 5).sum())},
    }


def run():
    """Return the contents of each results file."""
    innings = movi.load_innings()
    table = movi.season_table(innings)
    regular = table[table["n"] >= movi.MINIMUM_INNINGS]
    pool = movi.middle_order(table)
    pool_innings = innings.merge(pool[movi.KEY], on=movi.KEY)
    data = not_outs.model_data(movi.load_arrivals())
    data = data[data["innings"] == 1]
    late_arrival = data["over"] >= FIRST_LATE_OVER - 1

    return {"movi_v2_review_tests.json": {
        "batters": {"all": len(regular),
                    "before_4": int((regular["pos"] < movi.LOWEST_POSITION).sum()),
                    "pool": len(pool),
                    "after_7": int((regular["pos"] > movi.HIGHEST_POSITION).sum())},
        **compare_periods(regular, pool, pool_innings, data),
        "arrival": {"before over 16": not_outs.summary(data[~late_arrival]),
                    "from over 16": not_outs.summary(data[late_arrival])},
        "dismissal_stage": compare_dismissals(data),
        "role": compare_roles(pool),
    }}
