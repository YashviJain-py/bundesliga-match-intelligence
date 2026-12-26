# Bundesliga Match Intelligence

A data pipeline and dashboard for German football. It downloads every Bundesliga and 2. Bundesliga match from 2010/11 to 2025/26 from the free OpenLigaDB API, stores them in PostgreSQL, checks them against the official league tables, rates each club with an Elo model, and shows the results in a Streamlit app.

## What the project answers

- **Time machine table:** the league table after any matchday of any season.
- **Team profile:** each club's Elo rating over time, and its last 10 results.
- **Home advantage:** the home win rate per season, and how complete the attendance data is.
- **Model test:** whether the Elo model predicts unseen matches better than a simple baseline.

## Key results

- **Data:** 9,792 matches (32 league-seasons × 306), 27,982 goals, 55 clubs.
- **Completeness:** every season has 306 finished matches, except bl2 2010/11 (see the known gap below).
- **Points check:** points rebuilt from the matches agree with OpenLigaDB's official table for all 558 club-seasons that have results. The 18 clubs of bl2 2010/11 have no results and show 0 points on both sides, so they are not checked.
- **Elo model:** the settings were chosen on seasons 2010/11 to 2018/19 only (K = 10, home bonus = 50 points). On seasons 2019/20 to 2025/26 (4,284 matches), the Brier score is 0.6158 against 0.6505 for the baseline. Lower is better. Elo beats the baseline in all seven test seasons.

## Known limits

- **Source gap:** bl2 2010/11 lists 306 finished matches with no final scores. They are left out of the model and shown as a warning in the app.
- **Attendance:** only 30% of 1. Bundesliga matches have an attendance figure, and most blanks are not closed-door matches. The field can't identify closed-door games, so the closed-door comparison from the project spec could not be tested. Zeros in 2010/11 are almost certainly data-entry errors.
- **Points check:** OpenLigaDB builds its table from the same results, so agreement confirms the parsing rules are right. It does not check the results themselves. Point deductions would show as mismatches, and none did.
- **Calibration:** the model is accurate for typical matches but too cautious about strong favourites. When it predicts about 0.64, the outcome happens about 0.68 of the time.
- **Draws:** every match gets the same draw probability (the training draw rate, 26.6%), so the model can't tell which matches are likely to be draws.
- **Settings:** K = 10 was the smallest value tried, so a lower K might work better. The settings were not tuned on the test seasons.
- **Early ratings:** every club starts at 1500, so ratings from 2010 to 2013 are still settling.

## Requirements

- Python 3.10 or newer
- PostgreSQL 16, running locally on port 5432

Docker is not needed.

## Setup

1. Clone the repository and open the project folder.
2. Create the environment and install the packages.

   Windows PowerShell:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

   Mac or Linux:
   ```
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. Create the database user and database. Open SQL Shell (psql) and run:
   ```
   CREATE USER analyst WITH PASSWORD 'change_me';
   CREATE DATABASE capstone OWNER analyst;
   ```
4. Copy `.env.example` to `.env`. This file holds the database address. Never upload `.env` to GitHub.

## Run it

Run these in order from the project folder:

1. `python -m src.pipeline`: creates the tables, downloads the raw files (skipped if they already exist), loads the data, and runs the 16 quality checks. The first run takes a few minutes, because the download waits one second between requests. A second run adds no duplicate rows.
2. `python -m src.quality.validate_points`: compares the points from the matches with the official table and stores the result.
3. `python -m src.model.backtest`: chooses the Elo settings on the training seasons, tests on the later seasons, and saves the ratings.
4. `python -m pytest tests -v`: runs 14 tests. These don't need the database.
5. `streamlit run app/streamlit_app.py`: opens the app at http://localhost:8501. The app reads from the database only and never calls the API.

## Data pipeline

- `src/extract/fetch_raw.py` saves each API response to `data/raw/` once.
- `src/transform/parse.py` flattens the nested match data into table rows.
- `src/load/load_db.py` writes rows with upserts (insert, or update if the key exists). Goals are replaced as a set for each match, because volunteers edit them.
- `src/quality/run_checks.py` runs 16 rules and stores each result in `dq_results`. If an ERROR rule fails, the run exits with an error.
- `src/pipeline.py` runs these steps in order and logs each one to `etl_run_log`.

## Tests

The 14 tests in `tests/` cover:

- **Elo model (7 tests):** the rating math, zero-sum updates, and a leakage test. The leakage test changes a late match and checks that no earlier rating changes.
- **Parsers and SQL (7 tests):** six parser tests, and one SQL query checked against a hand-worked answer.

## Project layout

```
bundesliga-match-intelligence/
├── app/
│   └── streamlit_app.py          Streamlit pages (reads SQL only)
├── data/raw/                     Saved API responses (git-ignored)
├── sql/
│   └── 01_schema.sql             Tables and constraints
├── src/
│   ├── extract/fetch_raw.py      Downloads raw JSON
│   ├── transform/parse.py        Flattens matches and goals
│   ├── load/load_db.py           Upserts rows into PostgreSQL
│   ├── quality/
│   │   ├── run_checks.py         16 data-quality rules
│   │   └── validate_points.py    Points vs official table
│   ├── model/
│   │   ├── elo.py                Elo rating model
│   │   └── backtest.py           Training, testing and calibration
│   └── pipeline.py               One-command runner
├── tests/                        14 pytest tests
├── .env.example
├── .gitignore
├── README.md
└── requirements.txt
```

## Not included

- Monte Carlo season simulator and the title-race page
- Prefect orchestration (the plain Python runner has retries instead)
- Incremental mode (`--mode incremental`). The pipeline always does a full run.
- Data-health page
- Stretch ideas: bl3, the DFB-Pokal, and a Poisson goal model