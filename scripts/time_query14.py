"""Time task 14 (rolling form) before and after adding the indexes in sql/02_indexes.sql.

Run from the project root:  python scripts/time_query14.py
"""
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

ANALYSIS_SQL = PROJECT_ROOT / "sql" / "03_analysis_queries.sql"
INDEX_SQL = PROJECT_ROOT / "sql" / "02_indexes.sql"
INDEX_NAMES = ["idx_fact_match_home_kickoff", "idx_fact_match_away_kickoff"]
RUNS = 3


def task14_query():
    """Return the task 14 query, the text between its START and END markers."""
    text_all = ANALYSIS_SQL.read_text(encoding="utf-8")
    start = text_all.index("-- TASK 14 START")
    end = text_all.index("-- TASK 14 END")
    return text_all[start:end]


def fastest_time_ms(conn, sql):
    """Run EXPLAIN ANALYZE several times and return the fastest execution time in ms."""
    times = []
    for _ in range(RUNS):
        plan_lines = conn.exec_driver_sql("EXPLAIN ANALYZE " + sql).fetchall()
        for (line,) in plan_lines:
            if line.startswith("Execution Time:"):
                times.append(float(line.split()[2]))
    return min(times)


def main():
    engine = create_engine(os.environ["DATABASE_URL"], isolation_level="AUTOCOMMIT")
    sql = task14_query()
    with engine.connect() as conn:
        # Remove the indexes first, so the "before" time has no index to use.
        for name in INDEX_NAMES:
            conn.exec_driver_sql(f"DROP INDEX IF EXISTS {name}")
        before = fastest_time_ms(conn, sql)

        conn.exec_driver_sql(INDEX_SQL.read_text(encoding="utf-8"))
        after = fastest_time_ms(conn, sql)

    print(f"Task 14 before the index: {before:.2f} ms (fastest of {RUNS} runs)")
    print(f"Task 14 after the index:  {after:.2f} ms (fastest of {RUNS} runs)")


if __name__ == "__main__":
    main()