"""Load flat rows into PostgreSQL without creating duplicates."""
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()


def get_engine():
    """Create a database connection from DATABASE_URL in .env."""
    return create_engine(os.environ["DATABASE_URL"])


def run_sql_file(engine, path):
    """Run every statement in a .sql file (used for the schema)."""
    sql = Path(path).read_text(encoding="utf-8")
    raw = engine.raw_connection()
    try:
        cursor = raw.cursor()
        cursor.execute(sql)
        raw.commit()
    finally:
        raw.close()


def upsert(conn, table, rows, key_cols):
    """Insert rows. If the key already exists, update the row instead.
    Running this twice creates no duplicates. Returns the number of rows sent."""
    if not rows:
        return 0
    cols = list(rows[0].keys())
    update_cols = [c for c in cols if c not in key_cols]
    if update_cols:
        action = "DO UPDATE SET " + ", ".join(f"{c} = EXCLUDED.{c}" for c in update_cols)
    else:
        action = "DO NOTHING"
    sql = (
        f"INSERT INTO {table} ({', '.join(cols)}) "
        f"VALUES ({', '.join(':' + c for c in cols)}) "
        f"ON CONFLICT ({', '.join(key_cols)}) {action}"
    )
    conn.execute(text(sql), rows)
    return len(rows)


def load_tables(engine, tables):
    """Load every table in foreign-key order, in one transaction.
    Returns the total number of rows sent."""
    sent = 0
    with engine.begin() as conn:
        sent += upsert(conn, "dim_league", tables["dim_league"], ["league_shortcut"])
        sent += upsert(conn, "dim_team", tables["dim_team"], ["team_id"])
        sent += upsert(conn, "dim_venue", tables["dim_venue"], ["venue_id"])
        sent += upsert(conn, "fact_match", tables["fact_match"], ["match_id"])

        # Volunteers edit goals, so replace each loaded match's goals as a set.
        match_ids = [row["match_id"] for row in tables["fact_match"]]
        conn.execute(text("DELETE FROM fact_goal WHERE match_id = ANY(:ids)"),
                     {"ids": match_ids})
        sent += upsert(conn, "fact_goal", tables["fact_goal"], ["goal_id"])
    return sent