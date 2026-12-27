"""
MOVI in two other leagues: the Big Bash League (BBL) and the Caribbean Premier League (CPL).
Section 3.10 and Table 7.

Fixed before any BBL or CPL result was seen:
- Every completed season in Cricsheet is used, and both leagues are reported.
- The main test uses MOVI exactly as defined for the IPL. The second lowers the minimum to five
  innings, because both leagues play shorter seasons.
- A season needs at least five batters in the pool to be ranked.
- The IPL is run through the same code as a check. Its random draws differ from those in
  uncertainty.py, so its shares and held-out scores differ slightly from the main results.

Added after the results were seen: official season pages showed that some matches in the seasons
listed in INCOMPLETE are missing from Cricsheet, so everything is repeated without those seasons.
"""

import numpy as np
from scipy import stats

import movi
import not_outs

INCOMPLETE = {
    "BBL": ["2011/12", "2012/13", "2013/14", "2014/15", "2015/16"],
    "CPL": ["2013", "2014", "2016"],
}
SMALLEST_POOL = 5
RESAMPLES, SPLITS = 2000, 500
SEED = 1
CHOOSERS = ["movi", "runs", "bk", "tg", "et", "bk_nc", "tg_nc", "et_nc"]
COLUMNS = ["runs", "balls", "out", "runs_no", "no", "adj", "adj_no", "exp"]


def score(totals, innings):
    """Every measure, from an array of totals whose last axis is COLUMNS."""
    sums = {name: totals[..., position] for position, name in enumerate(COLUMNS)}
    sums["n"] = innings
    result = movi.measures(sums) | {"runs": sums["runs"]}
    result["movi"] = (movi.z_scores(result["rpi"]) + movi.z_scores(result["sr"])) / 2
    result["rae"] = (sums["runs"] - sums["exp"]) / innings
    return result


def test_season(batters, rng):
    """
    Resample and split one season's innings.

    batters holds one array for each batter: a row for each innings and a column for each of
    COLUMNS. Returns how often the leader comes first, the ranks on MOVI from each half, and what
    each measure's leader, chosen on one half, scored on the other.
    """
    count = np.array([len(batter) for batter in batters])
    leader = score(np.array([batter.sum(axis=0) for batter in batters]), count)["movi"].argmax()

    resampled = np.stack([
        batter[rng.integers(0, len(batter), (RESAMPLES, len(batter)))].sum(axis=1)
        for batter in batters], axis=1)
    stays_first = (score(resampled, count)["movi"].argmax(axis=1) == leader).mean()

    halves = [[], []]
    for batter in batters:
        shuffled = batter[rng.random((SPLITS, len(batter))).argsort(axis=1)]
        halves[0].append(shuffled[:, 0::2].sum(axis=1))
        halves[1].append(shuffled[:, 1::2].sum(axis=1))
    chosen_on = score(np.stack(halves[0], axis=1), (count + 1) // 2)
    judged_on = score(np.stack(halves[1], axis=1), count // 2)

    ranks = [stats.rankdata(side["movi"], axis=-1) / len(batters)
             for side in (chosen_on, judged_on)]
    performance = movi.z_scores(judged_on["rae"])
    held_out = {}
    for name in CHOOSERS:
        first = chosen_on[name].argmax(axis=1)
        held_out[name] = performance[np.arange(SPLITS), first].mean()
    return float(stays_first), ranks, held_out


def ranked_pool(table, minimum, low=movi.LOWEST_POSITION):
    """The pool, without seasons that have too few batters to rank."""
    chosen = movi.pool(table, low=low, minimum=minimum)
    size = chosen.groupby("season")["batter"].transform("size")
    return chosen[size >= SMALLEST_POOL].reset_index(drop=True)


def test_pool(innings, table, minimum):
    """Every test of MOVI for one league and one minimum number of innings."""
    pool = ranked_pool(table, minimum)
    leader = movi.leaders(pool)
    from_three_and_a_half = movi.leaders(ranked_pool(table, minimum, low=3.5))
    regular = table[table["n"] >= minimum]
    in_middle = regular["pos"].between(movi.LOWEST_POSITION, movi.HIGHEST_POSITION)

    rng = np.random.default_rng(SEED)
    arrays = {key: rows[COLUMNS].to_numpy(float) for key, rows in innings.groupby(movi.KEY)}
    first_place, ranks, held_out = {}, ([], []), {name: [] for name in CHOOSERS}
    for season, batters in pool.groupby("season")["batter"]:
        stays_first, season_ranks, scores = test_season(
            [arrays[season, batter] for batter in batters], rng)
        first_place[season] = stays_first
        for side, values in zip(ranks, season_ranks):
            side.append(values)
        for name in CHOOSERS:
            held_out[name].append(scores[name])

    first, second = [np.concatenate(side, axis=1) for side in ranks]
    draws = []
    for _ in range(1000):
        drawn = rng.integers(0, len(pool), len(pool))
        draws.append(movi.mean_correlation(first[:100, drawn], second[:100, drawn]))

    held_out = {name: np.array(values) for name, values in held_out.items()}
    leads = {name: held_out["movi"] - held_out[name] for name in CHOOSERS if name != "movi"}
    return {
        "batter_seasons": len(pool),
        "seasons": len(leader),
        "left_out": sorted(set(table["season"]) - set(pool["season"])),
        "pool_sizes": pool.groupby("season").size().agg(["min", "median", "max"]).tolist(),
        "leaders": {str(season): [leader[season], movi.rounded(rows["movi"].max(), 2)]
                    for season, rows in pool.groupby("season")},
        "leader_first": movi.rounded(np.mean(list(first_place.values())), 3),
        "leader_first_by_season": {str(season): movi.rounded(share, 2)
                                   for season, share in first_place.items()},
        "split_half": movi.rounded(movi.mean_correlation(first, second), 3),
        "split_half_ci": movi.rounded(np.percentile(draws, [2.5, 97.5]), 3),
        "held_out": {name: movi.rounded(values.mean(), 2) for name, values in held_out.items()},
        "held_out_diff": {name: [movi.rounded(lead.mean(), 2), *movi.t_interval(lead)]
                          for name, lead in leads.items()},
        "same_from_3.5": int((from_three_and_a_half[leader.index] == leader).sum()),
        "median_balls": {"openers": float(regular.loc[regular["pos"] <= 2, "balls"].median()),
                         "pool": float(regular.loc[in_middle, "balls"].median())},
    }


def not_out_result(arrivals):
    """The not-out models for first innings, with chances of winning in percentage points."""
    data = not_outs.model_data(arrivals)
    result = not_outs.not_out_models(data[data["innings"] == 1])
    points = {name: movi.rounded(np.multiply(result[name], 100), 1)
              for name in ["win_gap", "win_ci", "ten_runs"]}
    return points | {"n": result["n"], "not_outs": result["not_outs"],
                     "total_gap": movi.rounded(result["total_gap"], 1),
                     "total_ci": movi.rounded(result["total_ci"], 1)}


def run(league, complete_only=False):
    """Return the contents of the results file for one league."""
    leave_out = INCOMPLETE[league] if complete_only else []
    innings, arrivals = [
        rows[~rows["season"].isin(leave_out)].reset_index(drop=True)
        for rows in (movi.load_innings(league), movi.load_arrivals(league))]
    table = movi.season_table(innings)
    run_leader = movi.orange_cap_winners(table)
    name = f"{league} without gaps" if complete_only else league
    return {"movi_v2_leagues.json": {name: {
        "seasons": int(table["season"].nunique()),
        "matches": int(innings["match"].nunique()),
        "deliveries": int(innings["deliveries"].sum()),
        "run_leader_pos": {str(season): [row["batter"], movi.rounded(row["pos"], 1)]
                           for season, row in run_leader.iterrows()},
        "run_leader_middle": int((run_leader["pos"] >= movi.LOWEST_POSITION).sum()),
        "min 7": test_pool(innings, table, 7),
        "min 5": test_pool(innings, table, 5),
        "not_out_model": not_out_result(arrivals),
    }}}
