"""Bronze: first load, repeat load, later changes, and an incomplete source."""

import duckdb
import pytest
from pipeline_runner import PipelineRunner

from knowledge_lakehouse.ingestion.database import SuspiciousDeleteError

pytestmark = pytest.mark.integration


def test_bronze_follows_the_sources(runner: PipelineRunner) -> None:
    spark, paths, conn = runner.spark, runner.paths, runner.conn
    runner.prepare_files()
    runner.load_source()
    runner.ingest()

    # Loading again without changes adds nothing.
    for step, counts in runner.ingest().items():
        new_rows = [counts.get(name, 0) for name in ("inserted", "updated", "deleted", "rows_loaded")]
        assert not any(new_rows), step

    # Later changes are picked up, including deletes and a policy that was removed.
    runner.change_source()
    (paths.raw / "policies" / "travel_v1.pdf").unlink()
    changed = runner.ingest()
    assert all(changed["bronze.sales_orders"][name] > 0 for name in ("inserted", "updated", "deleted"))
    assert changed["bronze.policy_pages"]["files_removed"] == 1

    # Bronze now equals Postgres. Times must match whatever the computer's time zone.
    in_postgres = conn.execute(
        "SELECT order_id, status, to_char(ordered_at, 'YYYY-MM-DD HH24:MI:SS') FROM orders"
    )
    bronze = spark.read.format("delta").load(paths.bronze("sales_orders")).where("_deleted_at IS NULL")
    in_bronze = bronze.selectExpr("order_id", "status", "date_format(ordered_at, 'yyyy-MM-dd HH:mm:ss')")
    assert {tuple(row) for row in in_bronze.collect()} == set(in_postgres.fetchall())

    # DuckDB, which builds gold, sees the same Delta table after merges and deletes.
    with duckdb.connect() as duck:
        duck.execute("INSTALL delta; LOAD delta")
        query = f"SELECT count(*) FROM delta_scan('{paths.bronze('sales_orders')}') WHERE _deleted_at IS NULL"  # noqa: S608
        assert duck.execute(query).fetchone() == (bronze.count(),)

    # An incomplete source must not mark half the table as deleted.
    conn.execute("DELETE FROM orders WHERE order_id % 2 = 0")
    conn.commit()
    with pytest.raises(SuspiciousDeleteError, match="Nothing was marked as deleted"):
        runner.ingest()
    failed = spark.read.format("delta").load(paths.run_log).where("status = 'failed'").collect()
    assert [row["step"] for row in failed] == ["bronze.sales_orders"]
