# Can One Season Identify the Best Middle-Order Batter? Evidence from the Indian Premier League

Manuscript, data and code. Everything needed to reproduce the paper is in this folder.

## Reproduce the paper

    pip install -r requirements.txt
    python analysis/run_all.py
    quarto render index.qmd --to jasa-pdf

The analysis takes about half a minute on a laptop and writes `results/`. The manuscript reads its results tables and both figures from there. Random seeds are fixed. With the package versions in `requirements.txt`, the results match those supplied exactly. The PDF needs [Quarto](https://quarto.org) (tested with 1.11.10) and LaTeX.

## Where each result comes from

| Paper | Script | Results file |
|---|---|---|
| Figure 1; Sections 1, 3.1, 3.2 (awards) | `leaders.py` | `batter_seasons.csv`, `movi_v2.json`, `movi_v2_role_share.json` |
| Table 2, Figure 2, Section 3.3 | `uncertainty.py` | `movi_v2_leaders.csv`, `movi_v2.json` |
| Table 3, Section 3.4 | `sensitivity.py` | `movi_v2.json`, `movi_v2_sensitivity.json` |
| Section 3.4 (role within the pool) | `later_tests.py` | `movi_v2_review_tests.json` |
| Section 3.5 | `not_outs.py`, `later_tests.py` | `movi_v2_notout.json`, `movi_v2_review_tests.json` |
| Table 4, Section 3.6 | `leaders.py` (agreement with MOVI), `uncertainty.py` (the rest) | `movi_v2.json` |
| Table 5, Sections 3.7 and 3.8 | `uncertainty.py` | `movi_v2.json` |
| Table 6, Section 3.9 | `later_tests.py` | `movi_v2_review_tests.json` |
| Table 7, Section 3.10 | `other_leagues.py`; the IPL column is from the main results | `movi_v2_leagues.json`, `movi_v2.json`, `movi_v2_notout.json` |
| Section 4 (why not total runs) | `leaders.py` | `movi_v2_total_runs.json` |

Start with `analysis/movi.py`. It defines MOVI, the pool and the published measures, and lists the short names used in the results files. Each script begins with what was fixed before its results were seen and what was added later.

Table 1 describes the measures and has no computed values. Two comparisons were made by hand and have no script: the season run totals against the IPL's official tables, and the BBL and CPL run totals against published season tables.

## Data

| File | Contents |
|---|---|
| `data/innings.csv.gz` | One row for each batter in each innings: IPL 2008 to 2026, BBL 2011/12 to 2025/26, CPL 2013 to 2026 |
| `data/overs.csv.gz` | Runs, balls and sixes for each of those batters in each over |
| `data/awards.csv` | IPL season awards, with the page each came from |

The first two tables are made by `analysis/prepare_data.py` from ball-by-ball files by [Cricsheet](https://cricsheet.org), available under the Open Data Commons Attribution License. The files used are dated 2 June 2026 (IPL), 21 December 2026 (BBL) and 3 November 2026 (CPL). Cricsheet corrects its files from time to time, so a new download may give slightly different numbers.

## Licence

The code in `analysis/` and in `index.qmd` is under the MIT License (see `LICENSE`). The licence does not cover the text of the paper, the match data, which stay under Cricsheet's Open Data Commons Attribution License, or the journal's template files (`_extensions/`, `_quarto.yml` and `agsm.bst`).

## Use of AI

The code was written with an AI assistant. See `ai_statement.md` and the Acknowledgments in the paper.
