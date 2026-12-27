"""
Does staying not out go with winning, beyond the runs scored and balls used? (Section 3.5)

Fixed before the results were seen:
- Each row is an innings by a batter arriving at positions four to seven. Matches with a
  rain-adjusted result, a tie or no result are left out.
- The main test uses first innings only. In a chase, winning is often the reason that the batter
  is not out, so the chase result is reported but does not show an effect of staying in.
- The model is a logistic regression of the team winning on whether the batter was not out, with
  controls for runs, balls, the over and position of arrival, the team's score on arrival, and
  season. Standard errors are clustered by match.
- The second outcome is the side's final total, in a linear model with the same controls.
- Checks: innings of at least six balls, early and late arrivals, and no controls for arrival.

Added after the results were seen: matching each not-out innings with similar dismissed ones, to
see whether the answer depends on the model.
"""

import numpy as np
import statsmodels.formula.api as smf

import movi

BATTING = "runs + I(runs**2) + balls + I(balls**2)"
ARRIVAL = "over + I(over**2) + ahead + C(position)"
CONTROLS = f"{BATTING} + {ARRIVAL} + C(season)"


def model_data(arrivals):
    """The innings to model, with the state of the match when each batter arrived."""
    data = arrivals[arrivals["clear_result"]].copy()
    data["over"] = data["arrival_balls"] / 6
    # The norm is the mean score at that point: same season, same innings, same two overs.
    data["two_overs"] = data["arrival_balls"] // 12
    norm = data.groupby(["season", "innings", "two_overs"])["arrival_score"].transform("mean")
    data["ahead"] = data["arrival_score"] - norm

    data = data[data["position"].between(movi.LOWEST_POSITION, movi.HIGHEST_POSITION)
                & (data["balls"] > 0) & ~data["retired"]].copy()
    data["notout"] = (~data["out"]).astype(int)
    data["win"] = data["team_won"].astype(int)
    return data


def fit(formula, data, model=smf.logit):
    """Fit a model with standard errors clustered by match."""
    options = {"disp": 0} if model is smf.logit else {}
    matches = data["match"].astype("category").cat.codes
    return model(formula, data).fit(cov_type="cluster", cov_kwds={"groups": matches}, **options)


def change_in_winning(coefficient, baseline):
    """Turn a logit coefficient into a mean change in the chance of winning."""
    log_odds = np.log(baseline / (1 - baseline)) + coefficient
    return float((1 / (1 + np.exp(-log_odds)) - baseline).mean())


def not_out_models(data, controls=CONTROLS):
    """Fit both models. Changes in the chance of winning are from 0 to 1."""
    win = fit(f"win ~ notout + {controls}", data)
    total = fit(f"team_total ~ notout + {controls}", data, smf.ols)
    baseline = win.predict(data.assign(notout=0))
    ten_more_runs = win.predict(data.assign(runs=data["runs"] + 10)) - win.predict(data)
    return {
        "n": len(data),
        "matches": int(data["match"].nunique()),
        "not_outs": int(data["notout"].sum()),
        "raw_win": [data.loc[data["notout"] == value, "win"].mean() for value in (0, 1)],
        "win_gap": change_in_winning(win.params["notout"], baseline),
        "win_ci": [change_in_winning(limit, baseline) for limit in win.conf_int().loc["notout"]],
        "p": win.pvalues["notout"],
        "ten_runs": ten_more_runs.mean(),
        "total_gap": total.params["notout"],
        "total_ci": list(total.conf_int().loc["notout"]),
        "total_p": total.pvalues["notout"],
    }


def summary(data, controls=CONTROLS):
    """The two models' results, rounded for the results file."""
    digits = {"raw_win": 3, "win_gap": 4, "win_ci": 4, "p": 4, "ten_runs": 4, "total_gap": 2,
              "total_ci": 2, "total_p": 4}
    return {name: movi.rounded(value, digits[name]) if name in digits else value
            for name, value in not_out_models(data, controls).items()}


def match_similar(data, furthest=1.5, neighbours=5):
    """Compare each not-out innings with the most similar dismissed ones from other matches."""
    # Differences of 5 runs, 4 balls, 1.5 overs, 12 runs of score or 1 position count equally.
    columns = ["runs", "balls", "over", "ahead", "position"]
    features = data[columns].to_numpy(float) / np.array([5, 4, 1.5, 12, 1])
    match, win = data["match"].to_numpy(), data["win"].to_numpy()
    not_out = np.flatnonzero(data["notout"] == 1)
    dismissed = np.flatnonzero(data["notout"] == 0)

    gaps, matches = [], []
    for row in not_out:
        distance = np.sqrt(((features[dismissed] - features[row]) ** 2).sum(axis=1))
        distance[match[dismissed] == match[row]] = np.inf
        nearest = np.argsort(distance)[:neighbours]
        nearest = nearest[distance[nearest] < furthest]
        if len(nearest):
            gaps.append(win[row] - win[dismissed[nearest]].mean())
            matches.append(match[row])

    # The interval resamples matches, because innings in one match share its result.
    index = np.unique(matches, return_inverse=True)[1]
    total, count = np.bincount(index, gaps), np.bincount(index)
    rng = np.random.default_rng(1)
    means = []
    for _ in range(2000):
        drawn = rng.integers(0, len(total), len(total))
        means.append(total[drawn].sum() / count[drawn].sum())
    return {"matched": len(gaps), "of": len(not_out), "win_gap": movi.rounded(np.mean(gaps), 4),
            "win_ci": movi.rounded(np.percentile(means, [2.5, 97.5]), 4)}


def run():
    """Return the contents of each results file."""
    data = model_data(movi.load_arrivals())
    first = data[data["innings"] == 1]
    return {"movi_v2_notout.json": {
        "first innings": summary(first),
        "first, 6+ balls": summary(first[first["balls"] >= 6]),
        "first, arrived before over 16": summary(first[first["over"] < 15]),
        "first, arrived from over 16": summary(first[first["over"] >= 15]),
        "first, no arrival controls": summary(first, f"{BATTING} + C(season)"),
        "chase": summary(data[data["innings"] == 2]),
        "first, matched": match_similar(first),
    }}
