"""
How much one season can tell us (Sections 3.3 and 3.6 to 3.8, Figure 2, Tables 4 and 5).

- Resampling: redraw each batter's innings and see who ranks first.
- Split halves: rank the pool on two random halves of the innings and correlate the rankings.
- Held-out innings: choose leaders on one half and judge them on the other, so that luck in the
  first half does not help them in the second.

The pool is held fixed throughout.
"""

import numpy as np
import pandas as pd
from scipy import stats

import movi

RESAMPLES = 2000
SPLITS = 500
TOP_ORDER_SPLITS = 100
RESAMPLING_SEED, SPLITTING_SEED = 2026, 7

RESAMPLED = ["movi", "four", "bk", "tg", "bk_nc", "tg_nc", "et", "et_nc", "runs"]
RELIABILITY = ["movi", "four", "adj2", "runs", "rpi", "sr", "dsr", "med", "fin_rate", "rae",
               "bk", "tg", "et", "bk_nc", "tg_nc", "et_nc"]
CHOOSERS = ["movi", "four", "runs", "bk", "tg", "et", "bk_nc", "tg_nc", "et_nc"]


# --- Resampling innings -----------------------------------------------------------------------

def resample_batter(innings, rng):
    """Every statistic for one batter-season, in each resample of its innings."""
    columns = ["runs", "balls", "death_runs", "death_balls", "out", "runs_no", "no", "adj",
               "adj_no"]
    values = innings[columns].to_numpy(float)
    drawn = values[rng.integers(0, len(values), (RESAMPLES, len(values)))]
    sums = dict(zip(columns, drawn.sum(axis=1).T)) | {"n": len(values)}
    with np.errstate(divide="ignore", invalid="ignore"):
        dsr = np.where(sums["death_balls"] > 0,
                       100 * sums["death_runs"] / sums["death_balls"], np.nan)
    return movi.measures(sums) | {
        "runs": sums["runs"], "med": np.median(drawn[..., 0], axis=1), "dsr": dsr}


def resample_season(innings, rng):
    """One season's scores: for each measure, a row per resample and a column per batter."""
    batters = [resample_batter(rows, rng) for _, rows in innings.groupby("batter")]
    scores = {name: np.column_stack([batter[name] for batter in batters]) for name in batters[0]}
    average = np.nanmean(scores["dsr"], axis=1, keepdims=True)
    scores["dsr"] = np.where(np.isnan(scores["dsr"]), average, scores["dsr"])
    z = {name: movi.z_scores(scores[name]) for name in movi.FOUR_STATISTICS}
    scores["movi"] = np.mean([z[name] for name in movi.MOVI_STATISTICS], axis=0)
    scores["four"] = np.mean([z[name] for name in movi.FOUR_STATISTICS], axis=0)
    return scores


def resample_leaders(pool, pool_innings):
    """
    How often each season's leader stays first.

    Returns a table of MOVI's leaders and, for each measure, how often its own leader comes first.
    """
    rng = np.random.default_rng(RESAMPLING_SEED)
    rows, own_first = [], {name: [] for name in RESAMPLED}
    own_leader = {name: movi.leaders(pool, name) for name in RESAMPLED}
    for season, innings in pool_innings.groupby("season"):
        names = sorted(innings["batter"].unique())
        scores = resample_season(innings, rng)
        for name in RESAMPLED:
            leader = names.index(own_leader[name][season])
            own_first[name].append((scores[name].argmax(axis=1) == leader).mean())

        ranks = (-scores["movi"]).argsort(axis=1).argsort(axis=1) + 1
        first = (ranks == 1).mean(axis=0)
        published = pool[pool["season"] == season].set_index("batter")["rank"][names].to_numpy()
        leader = names.index(own_leader["movi"][season])
        others = [batter for batter in range(len(names)) if batter != leader]
        challenger = max(others, key=lambda batter: first[batter])
        low, high = np.percentile(scores["movi"][:, leader], [2.5, 97.5])
        rows.append({
            "season": int(season),
            "batter": names[leader],
            "ci_lo": low,
            "ci_hi": high,
            "p_top1": first[leader],
            "p_top3": (ranks[:, leader] <= 3).mean(),
            "p_top5": (ranks[:, leader] <= 5).mean(),
            # How often whoever comes first is in the original top three or five.
            "list3": first[published <= 3].sum(),
            "list5": first[published <= 5].sum(),
            "challenger": names[challenger],
            "p_challenger": first[challenger],
        })
    return pd.DataFrame(rows), {name: np.mean(shares) for name, shares in own_first.items()}


def summarise_resamples(resampled):
    """Averages and extremes over the seasons."""
    summary = {
        column: movi.rounded([resampled[column].mean(), resampled[column].min(),
                              resampled[column].max()], 3)
        for column in ["p_top1", "p_top3", "p_top5", "list3", "list5"]}
    summary["half_or_more"] = resampled.loc[resampled["p_top1"] >= 0.5, "season"].tolist()
    ahead = resampled[resampled["p_challenger"] >= resampled["p_top1"]]
    summary["challenger_ahead"] = [
        f"{row.season}: {row.challenger} {row.p_challenger:.2f} v {row.batter} {row.p_top1:.2f}"
        for row in ahead.itertuples()]
    return summary


def leader_table(pool, resampled):
    """The table of season leaders (Table 2), with the resampling results."""
    columns = ["pos", "n", "runs", "rpi", "sr", "movi", "dsr", "med", "fin", "no", "pom"]
    first = pool.loc[pool["rank"] == 1, movi.KEY + columns]
    return first.merge(resampled, on=movi.KEY).round(6)


# --- Random halves -----------------------------------------------------------------------------

def award_rates(chosen, other):
    """Player of the Match awards per innings for the chosen batters and for the rest."""
    rates = []
    for group in (other[chosen], other[~chosen]):
        totals = group.groupby("season")[["pom", "n"]].sum()
        rates.append(totals["pom"] / totals["n"])
    return rates


def split_season_halves(table, pool, innings, rng):
    """
    Split every regular batter's innings in half, SPLITS times, and collect:

    - correlations between the rankings from the two halves, for each measure
    - ranks on MOVI from each half, for the interval
    - what each measure's leaders, chosen on one half, scored on the other (RAE per innings)
    - Player of the Match awards on one half for the top five of the other
    - the scoring rates of MOVI's leader minus those of the run leader, on the other half
    """
    regular = table.loc[table["n"] >= movi.MINIMUM_INNINGS, movi.KEY]
    innings = innings.merge(regular, on=movi.KEY)
    pool_keys = pd.MultiIndex.from_frame(pool[movi.KEY])

    correlations = {name: [] for name in RELIABILITY}
    held_out = {name: [] for name in CHOOSERS}
    awards = {name: [] for name in ["movi", "runs", "four"]}
    ranks, against_run_leader = ([], []), []
    for _ in range(SPLITS):
        half = movi.random_halves(innings, rng)
        everyone = [movi.season_table(innings[half == side]) for side in (1, 0)]
        chosen_on, judged_on = [
            movi.add_indices(side[pd.MultiIndex.from_frame(side[movi.KEY]).isin(pool_keys)]
                             .reset_index(drop=True)) for side in everyone]

        for name in RELIABILITY:
            pair = [movi.percentile_rank(side, name) for side in (chosen_on, judged_on)]
            correlations[name].append(np.corrcoef(*pair)[0, 1])
            if name == "movi":
                ranks[0].append(pair[0])
                ranks[1].append(pair[1])

        performance = movi.standardise(judged_on, "rae_inn")
        for name in CHOOSERS:
            first = chosen_on.groupby("season")[name].idxmax()
            held_out[name].append(performance[first].to_numpy())
        for name in awards:
            order = chosen_on.groupby("season")[name].rank(ascending=False, method="first")
            awards[name].append(award_rates(order <= 5, judged_on))

        rates = everyone[1].set_index(movi.KEY)[["sr", "rae100"]]
        movi_leader = rates.loc[list(movi.leaders(chosen_on).items())].to_numpy()
        run_leader = rates.loc[list(movi.leaders(everyone[0], "runs").items())].to_numpy()
        against_run_leader.append(movi_leader - run_leader)

    return {
        "correlations": {name: np.mean(values) for name, values in correlations.items()},
        "ranks": [np.array(side) for side in ranks],
        "held_out": {name: np.mean(values, axis=0) for name, values in held_out.items()},
        "awards": {name: np.mean(values, axis=0) for name, values in awards.items()},
        "against_run_leader": np.mean(against_run_leader, axis=0),
    }


def correlation_interval(ranks, rng):
    """A 95% interval for the split-half correlation of MOVI, by resampling batter-seasons."""
    first, second = ranks[0][:100], ranks[1][:100]      # 100 splits are enough for the interval
    size = first.shape[1]
    draws = []
    for _ in range(1000):
        drawn = rng.integers(0, size, size)
        draws.append(movi.mean_correlation(first[:, drawn], second[:, drawn]))
    return movi.rounded(np.percentile(draws, [2.5, 97.5]), 3)


def top_order_reliability(table, innings, rng):
    """The split-half correlation of MOVI's formula for batters above the middle order."""
    regular = table[(table["n"] >= movi.MINIMUM_INNINGS) & (table["pos"] < movi.LOWEST_POSITION)]
    innings = innings.merge(regular[movi.KEY], on=movi.KEY)
    correlations = []
    for _ in range(TOP_ORDER_SPLITS):
        half = movi.random_halves(innings, rng)
        pair = [movi.percentile_rank(
            movi.add_indices(movi.season_table(innings[half == side])), "movi") for side in (0, 1)]
        correlations.append(np.corrcoef(*pair)[0, 1])
    return {"n": len(regular), "split_half": movi.rounded(np.mean(correlations), 3)}


def year_to_year(pool):
    """Correlate each batter's rank with their rank in the next season."""
    pairs = pool.assign(season=pool["season"] + 1).merge(
        pool, on=movi.KEY, suffixes=("_before", "_after"))
    result = {"n": len(pairs)}
    for name in RELIABILITY:
        ranks = [movi.percentile_rank(pairs, f"{name}_{when}") for when in ("before", "after")]
        result[name] = movi.rounded(np.corrcoef(*ranks)[0, 1], 5)
    return result


def summarise_awards(rates):
    """Player of the Match awards on held-out innings, for the top five and the rest."""
    top_five, rest = rates
    return {
        "top5": movi.rounded(top_five.mean(), 3),
        "rest": movi.rounded(rest.mean(), 3),
        "diff_ci": movi.t_interval(top_five - rest, 3),
        "seasons_higher": int((top_five > rest).sum()),
    }


def awards_on_same_innings(pool):
    """Player of the Match awards per innings, on the innings that also made the ranking."""
    top_five = pool["rank"] <= 5
    groups = {"leader": pool[pool["rank"] == 1], "top5": pool[top_five], "rest": pool[~top_five]}
    return {name: movi.rounded(group["pom"].sum() / group["n"].sum(), 3)
            for name, group in groups.items()}


# --- Against the Orange Cap winner --------------------------------------------------------------

def holm(p_values):
    """Holm's correction for several tests."""
    corrected, largest = {}, 0
    for position, name in enumerate(sorted(p_values, key=p_values.get)):
        adjusted = min(1, (len(p_values) - position) * p_values[name])
        largest = max(largest, adjusted)
        corrected[name] = largest
    return corrected


def compare_orange_cap(table, pool, held_out):
    """How fast MOVI's leader scored, against the Orange Cap winner (Table 5)."""
    run_leader = movi.orange_cap_winners(table)
    first = movi.leaders(pool).rename("batter").reset_index()
    movi_leader = table.merge(first, on=movi.KEY).set_index("season")
    gaps = {
        "full sr": movi_leader["sr"] - run_leader["sr"],
        "full adj": movi_leader["rae100"] - run_leader["rae100"],
        "held sr": held_out[:, 0],
        "held adj": held_out[:, 1],
    }
    p_values = {name: float(stats.wilcoxon(gap).pvalue) for name, gap in gaps.items()}
    corrected = holm(p_values)
    result = {name: {
        "gap": movi.rounded(gap.mean(), 1),
        "ci": movi.t_interval(gap, 1),
        "higher": int((gap > 0).sum()),
        "p": movi.rounded(p_values[name], 3),
        "holm": movi.rounded(corrected[name], 3),
    } for name, gap in gaps.items()}
    pool_median = pool.groupby("season")["sr"].median()
    return result | {
        "balls": [float(movi_leader["balls"].median()), float(run_leader["balls"].median())],
        "pool_median_faster": int((pool_median > run_leader["sr"]).sum()),
        "pairs": [[int(season), run_leader["batter"][season],
                   movi.rounded(run_leader["sr"][season], 1), row["batter"],
                   movi.rounded(row["sr"], 1)] for season, row in movi_leader.iterrows()],
    }


def run_resampling():
    """Return the results of resampling innings."""
    innings = movi.load_innings()
    pool = movi.middle_order(movi.season_table(innings))
    resampled, own_first = resample_leaders(pool, innings.merge(pool[movi.KEY], on=movi.KEY))
    return {
        "movi_v2.json": {
            "boot": summarise_resamples(resampled),
            "own_first": {name: movi.rounded(share, 5) for name, share in own_first.items()}},
        "movi_v2_leaders.csv": leader_table(pool, resampled),
    }


def run_halves():
    """Return the results of the tests that split innings into halves."""
    innings = movi.load_innings()
    table = movi.season_table(innings)
    pool = movi.middle_order(table)

    rng = np.random.default_rng(SPLITTING_SEED)
    halves = split_season_halves(table, pool, innings, rng)
    interval = correlation_interval(halves["ranks"], rng)
    top_order = top_order_reliability(table, innings, rng)

    split_half = {name: movi.rounded(value, 5) for name, value in halves["correlations"].items()}
    held_out = halves["held_out"]
    leads = {name: held_out["movi"] - held_out[name] for name in CHOOSERS if name != "movi"}
    return {"movi_v2.json": {
        "split_half": split_half,
        "split_half_ci": interval,
        # The reliability expected of a full season, by the Spearman-Brown formula.
        "spearman_brown": movi.rounded(2 * split_half["movi"] / (1 + split_half["movi"]), 3),
        "year_to_year": year_to_year(pool),
        "held_out": {name: movi.rounded(value.mean(), 2) for name, value in held_out.items()},
        "held_out_diff": {name: [movi.rounded(lead.mean(), 2), *movi.t_interval(lead)]
                          for name, lead in leads.items()},
        "pom_held_out": {name: summarise_awards(rates)
                         for name, rates in halves["awards"].items()},
        "pom_full": awards_on_same_innings(pool),
        "top_order": top_order,
        "vs_oc": compare_orange_cap(table, pool, halves["against_run_leader"]),
    }}
