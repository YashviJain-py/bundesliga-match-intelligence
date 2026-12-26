"""Data-quality rules. Each rule counts the rows that break it and stores pass/fail in dq_results.

Run with:  python -m src.quality.run_checks
"""
import sys

from sqlalchemy import text

from src.load.load_db import get_engine

# (rule name, table checked, severity, SQL that returns the number of failing rows)
# ERROR rules stop the pipeline. WARN rules are recorded and reported only.
RULES = [
    ("No match has the same team at home and away", "fact_match", "ERROR",
     "SELECT COUNT(*) FROM fact_match WHERE home_team_id = away_team_id"),

    ("No negative goal counts", "fact_match", "ERROR",
     """SELECT COUNT(*) FROM fact_match
        WHERE home_goals_ht < 0 OR away_goals_ht < 0
           OR home_goals_ft < 0 OR away_goals_ft < 0"""),

    # bl2 2010/11: OpenLigaDB lists 306 finished matches with no final scores.
    # It is excluded here and recorded as a WARN finding below.
    ("Finished matches have a full-time score (except known gap)", "fact_match", "ERROR",
     """SELECT COUNT(*) FROM fact_match
        WHERE is_finished AND (home_goals_ft IS NULL OR away_goals_ft IS NULL)
          AND NOT (league_shortcut = 'bl2' AND season_start_year = 2010)"""),

    ("No season has more than 306 matches", "fact_match", "ERROR",
     """SELECT COUNT(*) FROM (
            SELECT 1 FROM fact_match
            GROUP BY league_shortcut, season_start_year
            HAVING COUNT(*) > 306) AS too_many"""),

    ("Every match's teams exist in dim_team", "fact_match", "ERROR",
     """SELECT COUNT(*) FROM fact_match f
        WHERE NOT EXISTS (SELECT 1 FROM dim_team t WHERE t.team_id = f.home_team_id)
           OR NOT EXISTS (SELECT 1 FROM dim_team t WHERE t.team_id = f.away_team_id)"""),

    ("Every goal belongs to a known match", "fact_goal", "ERROR",
     """SELECT COUNT(*) FROM fact_goal g
        LEFT JOIN fact_match m ON m.match_id = g.match_id
        WHERE m.match_id IS NULL"""),

    ("Every season in the official table has 18 teams", "table_validation", "ERROR",
     """SELECT COUNT(*) FROM (
            SELECT 1 FROM table_validation
            GROUP BY league_shortcut, season_start_year
            HAVING COUNT(*) <> 18) AS wrong_size"""),

    ("Every season is complete (306 finished matches)", "fact_match", "WARN",
     """SELECT COUNT(*) FROM (
            SELECT 1 FROM fact_match
            GROUP BY league_shortcut, season_start_year
            HAVING COUNT(*) FILTER (WHERE is_finished) <> 306) AS incomplete"""),

    ("Every team plays 34 matches in each season", "fact_match", "WARN",
     """SELECT COUNT(*) FROM (
            SELECT league_shortcut, season_start_year, team_id, COUNT(*) AS played
            FROM (
                SELECT league_shortcut, season_start_year, home_team_id AS team_id FROM fact_match
                UNION ALL
                SELECT league_shortcut, season_start_year, away_team_id FROM fact_match
            ) AS appearances
            GROUP BY league_shortcut, season_start_year, team_id
            HAVING COUNT(*) <> 34) AS wrong_count"""),

    ("Kickoff falls inside the season window (1 July to 30 June)", "fact_match", "WARN",
     """SELECT COUNT(*) FROM fact_match
        WHERE CAST(kickoff_utc AS date) NOT BETWEEN make_date(season_start_year, 7, 1)
                                              AND make_date(season_start_year + 1, 6, 30)"""),

    ("Table validation has no points differences", "table_validation", "WARN",
     "SELECT COUNT(*) FROM table_validation WHERE points_diff <> 0"),

    ("Finished matches have an attendance figure", "fact_match", "WARN",
     "SELECT COUNT(*) FROM fact_match WHERE is_finished AND attendance IS NULL"),

    ("Every match has a venue", "fact_match", "WARN",
     "SELECT COUNT(*) FROM fact_match WHERE venue_id IS NULL"),

    ("Goals add up to the full-time score", "fact_match", "WARN",
     """SELECT COUNT(*) FROM fact_match f
        LEFT JOIN (SELECT match_id, COUNT(*) AS goal_count FROM fact_goal GROUP BY match_id) g
               ON g.match_id = f.match_id
        WHERE f.is_finished
          AND COALESCE(g.goal_count, 0)
              <> COALESCE(f.home_goals_ft, 0) + COALESCE(f.away_goals_ft, 0)"""),

    ("Finished matches have a last-updated timestamp", "fact_match", "WARN",
     "SELECT COUNT(*) FROM fact_match WHERE is_finished AND last_update_utc IS NULL"),

    ("Known source gap: bl2 2010/11 has no final scores in OpenLigaDB", "fact_match", "WARN",
     """SELECT COUNT(*) FROM fact_match
        WHERE league_shortcut = 'bl2' AND season_start_year = 2010
          AND home_goals_ft IS NULL"""),
]


def main():
    """Run every rule, store each result in dq_results, and print a summary."""
    engine = get_engine()
    with engine.begin() as conn:
        run_id = conn.execute(text(
            "INSERT INTO etl_run_log (pipeline_step, status) "
            "VALUES ('quality_checks', 'RUNNING') RETURNING run_id"
        )).scalar_one()

    failed_errors = []
    with engine.begin() as conn:
        for name, table, severity, sql in RULES:
            failed_rows = conn.execute(text(sql)).scalar_one()
            passed = failed_rows == 0
            conn.execute(text(
                "INSERT INTO dq_results (run_id, rule_name, table_name, severity, passed, failed_rows) "
                "VALUES (:run_id, :rule, :table, :severity, :passed, :failed)"
            ), {"run_id": run_id, "rule": name, "table": table, "severity": severity,
                "passed": passed, "failed": failed_rows})
            label = "PASS" if passed else "FAIL"
            print(f"{label}  {severity:<5}  {name}: {failed_rows}")
            if not passed and severity == "ERROR":
                failed_errors.append(name)

    status = "FAILED" if failed_errors else "SUCCESS"
    with engine.begin() as conn:
        conn.execute(text(
            "UPDATE etl_run_log SET finished_at = now(), status = :status WHERE run_id = :run_id"
        ), {"status": status, "run_id": run_id})

    if failed_errors:
        print("\nERROR rules failed. The mart tables must not be refreshed:")
        for name in failed_errors:
            print(f"  - {name}")
        sys.exit(1)
    print(f"\nAll {len(RULES)} rules ran. All ERROR rules passed.")


if __name__ == "__main__":
    main()