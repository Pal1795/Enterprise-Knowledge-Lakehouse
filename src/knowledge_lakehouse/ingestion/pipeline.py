"""Loads all sources into bronze."""

from pyspark.sql import SparkSession

from knowledge_lakehouse.core.config import PostgresSettings
from knowledge_lakehouse.ingestion.database import SALES_TABLES, load_table
from knowledge_lakehouse.ingestion.files import load_files
from knowledge_lakehouse.ingestion.parsers import GUIDANCE, POLICIES, PRODUCTS, TICKETS
from knowledge_lakehouse.storage.paths import DataPaths
from knowledge_lakehouse.storage.run_log import RunLog


def ingest(spark: SparkSession, paths: DataPaths, postgres: PostgresSettings, schema: str) -> None:
    log = RunLog(spark, paths.run_log)
    for table in SALES_TABLES:
        with log.step(f"bronze.{table.bronze_name}") as step:
            target = paths.bronze(table.bronze_name)
            step.counts = load_table(spark, table, schema, target, postgres, log.run_id)

    folders = {
        PRODUCTS: paths.raw / "products",
        TICKETS: paths.raw / "tickets",
        POLICIES: paths.raw / "policies",
        GUIDANCE: paths.web_pages,
    }
    for source, folder in folders.items():
        with log.step(f"bronze.{source.name}") as step:
            step.counts = load_files(spark, source, folder, paths.bronze(source.name), log.run_id)
