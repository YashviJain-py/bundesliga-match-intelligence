"""Compare the points we calculate from fact_match with OpenLigaDB's official table.

Run with:  python -m src.quality.validate_points
"""
import json
from pathlib import Path

from sqlalchemy import text

from src.load.load_db import get_engine, upsert

RAW_DIR = Path("data/raw")

# Points per team per season, worked out from finished matches only.
# A win gives 3 points, a draw 1, a defeat 0.
COMPUTED_POINTS_SQL = """
WITH team_matches AS (
    SELECT league_shortcut, season_start_year,
           home_team_id AS team_id,
           home_goals_ft AS goals_for,
           away_goals_ft AS goals_against
    FROM fact_match
    WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
    UNION ALL
    SELECT league_shortcut, season_start_year,
           away_team_id,
           away_goals_ft,
           home_goals_ft
    FROM fact_match
    WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
)
SELECT league_shortcut, season_start_year, team_id,
       SUM(CASE WHEN goals_for > goals_against THEN 3
                WHEN goals_for = goals_against THEN 1
                ELSE 0 END) AS computed_points
FROM team_matches
GROUP BY league_shortcut, season_start_year, team_id
"""


def load_official_points():
    """Read every saved official table and return one row per team-season."""
    rows = []
    for path in sorted(RAW_DIR.glob("*_table.json")):
        league, season_text, _ = path.name.split("_")
        for team in json.loads(path.read_text(encoding="utf-8")):
            rows.append({
                "league_shortcut": league,
                "season_start_year": int(season_text),
                "team_id": team["teamId"],
                "official_points": team["points"],
            })
    return rows


def build_validation_rows(official_rows, computed_rows):
    """Pair each official row with our computed points and work out the difference."""
    computed = {
        (r["league_shortcut"], r["season_start_year"], r["team_id"]): r["computed_points"]
        for r in computed_rows
    }
    validation = []
    for row in official_rows:
        key = (row["league_shortcut"], row["season_start_year"], row["team_id"])
        computed_points = computed.get(key, 0)  # no matches found means 0 points
        validation.append({
            **row,
            "computed_points": computed_points,
            "points_diff": computed_points - row["official_points"],
        })
    return validation


def main():
    """Compare every team-season and store the results in table_validation."""
    engine = get_engine()
    with engine.connect() as conn:
        computed_rows = [dict(r) for r in conn.execute(text(COMPUTED_POINTS_SQL)).mappings()]
    official_rows = load_official_points()
    validation = build_validation_rows(official_rows, computed_rows)

    with engine.begin() as conn:
        upsert(conn, "table_validation", validation,
               ["league_shortcut", "season_start_year", "team_id"])

    mismatches = [r for r in validation if r["points_diff"] != 0]
    print(f"Checked {len(validation)} team-seasons. Mismatches: {len(mismatches)}")
    for r in mismatches:
        print(f"  {r['league_shortcut']} {r['season_start_year']} team {r['team_id']}: "
              f"official {r['official_points']}, computed {r['computed_points']}, "
              f"diff {r['points_diff']}")


if __name__ == "__main__":
    main()