"""Splits rows into clean and quarantined, and proves that none went missing."""

from dataclasses import dataclass
from enum import StrEnum

from delta.tables import DeltaTable
from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F  # noqa: N812

from knowledge_lakehouse.storage.paths import DataPaths

REASON = "_reason"


class Reason(StrEnum):
    AMBIGUOUS_DATE = "ambiguous_date"
    CONFLICTING_RECORDS = "conflicting_records"
    INVALID_AMOUNT = "invalid_amount"
    INVALID_DATE = "invalid_date"
    MISSING_CUSTOMER_ID = "missing_customer_id"
    MISSING_POLICY_DETAILS = "missing_policy_details"
    ORDER_LINE_UNAVAILABLE = "order_line_unavailable"
    ORDER_UNAVAILABLE = "order_unavailable"
    UNKNOWN_CUSTOMER_ID = "unknown_customer_id"
    UNKNOWN_PRODUCT_ID = "unknown_product_id"
    UNREADABLE = "unreadable"


class ReconciliationError(RuntimeError):
    """Rows appeared or disappeared while building a table."""


@dataclass(frozen=True)
class CheckedRows:
    """Rows for one silver table. `_reason` says why a row is rejected, or is null if it is clean."""

    table: str
    record_id: str  # SQL expression that identifies a row in the quarantine table
    rows: DataFrame
    rows_in: int
    duplicates: int = 0


def first_reason(*checks: tuple[Column, Reason]) -> Column:
    """The first check that is true decides the reason."""
    return F.coalesce(*(F.when(failed, F.lit(reason.value)) for failed, reason in checks))


def save(spark: SparkSession, checked: CheckedRows, paths: DataPaths, run_id: str) -> dict[str, int]:
    """Rebuild the table and its part of quarantine, then check that every row is accounted for."""
    rows = checked.rows.withColumn("_silver_run_id", F.lit(run_id)).cache()
    clean = rows.where(F.col(REASON).isNull()).drop(REASON)
    clean.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(
        paths.silver(checked.table)
    )
    rejected = rows.where(F.col(REASON).isNotNull()).select(
        F.lit(checked.table).alias("table_name"),
        F.expr(f"CAST({checked.record_id} AS string)").alias("record_id"),
        F.col(REASON).alias("reason"),
        F.to_json(F.struct(*(c for c in rows.columns if not c.startswith("_")))).alias("record"),
        F.col("_source").alias("source"),
        F.col("_run_id").alias("bronze_run_id"),
        F.lit(run_id).alias("silver_run_id"),
    )
    _write_quarantine(spark, rejected, checked.table, paths.silver("quarantine"))
    rows.unpersist()

    # Count what was actually written rather than what we meant to write.
    rows_out = spark.read.format("delta").load(paths.silver(checked.table)).count()
    quarantine = spark.read.format("delta").load(paths.silver("quarantine"))
    quarantined = quarantine.where(F.col("table_name") == checked.table).count()
    if checked.rows_in != rows_out + quarantined + checked.duplicates:
        raise ReconciliationError(
            f"{checked.table}: {checked.rows_in} rows in, but {rows_out} out + {quarantined} quarantined "
            f"+ {checked.duplicates} duplicates"
        )
    return {
        "rows_in": checked.rows_in,
        "rows_out": rows_out,
        "quarantined": quarantined,
        "duplicates": checked.duplicates,
    }


def _write_quarantine(spark: SparkSession, rejected: DataFrame, table: str, target: str) -> None:
    writer = rejected.coalesce(1).write.format("delta").mode("overwrite")
    if DeltaTable.isDeltaTable(spark, target):
        writer = writer.option("replaceWhere", f"table_name = '{table}'")
    writer.save(target)
