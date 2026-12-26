"""Run the whole pipeline in order:  python -m src.pipeline

Order: schema -> extract -> transform -> load -> quality checks.
If an ERROR quality rule fails, the run stops before any later step.
"""
import time

from sqlalchemy import text

from src.extract.fetch_raw import main as extract_raw
from src.load.load_db import get_engine, load_tables, run_sql_file
from src.quality.run_checks import main as run_quality_checks
from src.transform.parse import transform_all


def log_start(engine, step):
    """Write a RUNNING row to etl_run_log and return its run_id."""
    with engine.begin() as conn:
        result = conn.execute(
            text("INSERT INTO etl_run_log (pipeline_step, status) "
                 "VALUES (:step, 'RUNNING') RETURNING run_id"),
            {"step": step},
        )
        return result.scalar_one()


def log_end(engine, run_id, status, rows=None, error=None):
    """Record the final status of one step."""
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE etl_run_log SET finished_at = now(), status = :status, "
                 "rows_loaded = :rows, error_message = :error WHERE run_id = :run_id"),
            {"status": status, "rows": rows, "error": error, "run_id": run_id},
        )


def run_step(engine, name, func, retries=3):
    """Run one step, log it, and retry on failure with growing waits."""
    for attempt in range(1, retries + 1):
        run_id = log_start(engine, name)
        try:
            result = func()
            count = result if isinstance(result, int) else None
            log_end(engine, run_id, "SUCCESS", rows=count)
            return result
        except Exception as error:
            log_end(engine, run_id, "FAILED", error=str(error)[:1000])
            print(f"{name} failed (attempt {attempt} of {retries}): {error}")
            if attempt == retries:
                raise
            time.sleep(5 * attempt)


def main():
    engine = get_engine()
    run_sql_file(engine, "sql/01_schema.sql")
    run_step(engine, "extract", extract_raw)
    tables = run_step(engine, "transform", transform_all)
    run_step(engine, "load", lambda: load_tables(engine, tables))
    run_quality_checks()  # exits with an error if any ERROR rule failed
    print("Pipeline finished.")


if __name__ == "__main__":
    main()