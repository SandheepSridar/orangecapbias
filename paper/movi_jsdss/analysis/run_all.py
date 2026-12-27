"""
Run every analysis in the paper and write the results that index.qmd reads.

Usage:  python analysis/run_all.py
"""

import json
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import leaders
import later_tests
import not_outs
import other_leagues
import sensitivity
import uncertainty

RESULTS = Path(__file__).parents[1] / "results"

# The analyses do not depend on each other, so they run at the same time.
ANALYSES = [
    uncertainty.run_halves,
    uncertainty.run_resampling,
    leaders.run,
    sensitivity.run,
    not_outs.run,
    later_tests.run,
    partial(other_leagues.run, "IPL"),
    partial(other_leagues.run, "BBL"),
    partial(other_leagues.run, "CPL"),
    partial(other_leagues.run, "BBL", complete_only=True),
    partial(other_leagues.run, "CPL", complete_only=True),
]


def main():
    """Run the analyses, join those that share a file, and write the files."""
    RESULTS.mkdir(exist_ok=True)
    files = {}
    with ProcessPoolExecutor(max_workers=4) as workers:
        for analysis in [workers.submit(analysis) for analysis in ANALYSES]:
            for name, contents in analysis.result().items():
                if name.endswith(".csv"):
                    contents.to_csv(RESULTS / name, index=False)
                else:
                    files.setdefault(name, {}).update(contents)
    for name, contents in files.items():
        (RESULTS / name).write_text(json.dumps(contents, indent=1) + "\n")
    print(f"Results written to {RESULTS}")


if __name__ == "__main__":
    main()
