"""Copies the Postgres sales tables into bronze, reading only what changed since the last load."""

from dataclasses import dataclass

from delta.tables import DeltaTable
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F  # noqa: N812 - the usual name in PySpark code

from knowledge_lakehouse.core.config import PostgresSettings
from knowledge_lakehouse.core.spark import read_postgres

# If more than this share of rows seems to be gone, the source copy is probably incomplete.
MAX_DELETED_SHARE = 0.10


class SuspiciousDeleteError(RuntimeError):
    """So many rows are missing from the source that marking them deleted is unsafe."""


@dataclass(frozen=True)
class DatabaseTable:
    name: str
    key: str

    @property
    def bronze_name(self) -> str:
        return f"sales_{self.name}"


SALES_TABLES = (
    DatabaseTable("customers", "customer_id"),
    DatabaseTable("orders", "order_id"),
    DatabaseTable("order_lines", "order_line_id"),
    DatabaseTable("returns", "return_id"),
)


def load_table(
    spark: SparkSession,
    table: DatabaseTable,
    schema: str,
    target: str,
    postgres: PostgresSettings,
    run_id: str,
) -> dict[str, int]:
    """Merge changed rows by primary key and mark rows that no longer exist in the source."""
    source = f"{schema}.{table.name}"
    if not DeltaTable.isDeltaTable(spark, target):
        rows = _with_metadata(read_postgres(spark, f"SELECT * FROM {source}", postgres), source, run_id)  # noqa: S608
        rows.write.format("delta").save(target)
        return {"inserted": spark.read.format("delta").load(target).count(), "updated": 0, "deleted": 0}

    bronze = DeltaTable.forPath(spark, target)
    # ">=" rather than ">" so rows sharing the last timestamp are not missed; the merge ignores repeats.
    query = f"SELECT * FROM {source} WHERE updated_at >= '{_last_update(bronze.toDF())}'"  # noqa: S608
    changes = _with_metadata(read_postgres(spark, query, postgres), source, run_id)
    (
        bronze.alias("old")
        .merge(changes.alias("new"), f"old.{table.key} = new.{table.key}")
        .whenMatchedUpdateAll("new.updated_at <> old.updated_at OR old._deleted_at IS NOT NULL")
        .whenNotMatchedInsertAll()
        .execute()
    )
    metrics = bronze.history(1).select("operationMetrics").collect()[0][0]
    deleted = _mark_deleted(spark, bronze, table, source, postgres)
    return {
        "inserted": int(metrics["numTargetRowsInserted"]),
        "updated": int(metrics["numTargetRowsUpdated"]),
        "deleted": deleted,
    }


def _mark_deleted(
    spark: SparkSession, bronze: DeltaTable, table: DatabaseTable, source: str, postgres: PostgresSettings
) -> int:
    """`updated_at` can't show a row that is gone, so compare the full list of keys."""
    source_keys = read_postgres(spark, f"SELECT {table.key} FROM {source}", postgres).cache()  # noqa: S608
    active = bronze.toDF().where("_deleted_at IS NULL")
    missing = active.join(source_keys, table.key, "left_anti").count()
    if missing > MAX_DELETED_SHARE * active.count():
        raise SuspiciousDeleteError(
            f"{missing} rows are missing from {source}, more than {MAX_DELETED_SHARE:.0%} of the table. "
            "Nothing was marked as deleted. Check that the source is complete."
        )
    if missing:
        (
            bronze.alias("old")
            .merge(source_keys.alias("new"), f"old.{table.key} = new.{table.key}")
            .whenNotMatchedBySourceUpdate("old._deleted_at IS NULL", {"_deleted_at": F.current_timestamp()})
            .execute()
        )
    source_keys.unpersist()
    return missing


def _last_update(bronze: DataFrame) -> str:
    latest: str = bronze.select(F.date_format(F.max("updated_at"), "yyyy-MM-dd HH:mm:ss.SSSSSS")).collect()[
        0
    ][0]
    return latest


def _with_metadata(rows: DataFrame, source: str, run_id: str) -> DataFrame:
    return (
        rows.withColumn("_source", F.lit(source))
        .withColumn("_run_id", F.lit(run_id))
        .withColumn("_loaded_at", F.current_timestamp())
        .withColumn("_deleted_at", F.lit(None).cast("timestamp"))
    )
