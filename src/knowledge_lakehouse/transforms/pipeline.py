"""Builds all silver tables from bronze.

Silver is rebuilt in full on every run. An order can become valid when its customer arrives later, and
rebuilding handles that without special cases. At this size it takes seconds.
"""

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F  # noqa: N812

from knowledge_lakehouse.storage.paths import DataPaths
from knowledge_lakehouse.storage.run_log import RunLog
from knowledge_lakehouse.transforms import files, sales
from knowledge_lakehouse.transforms.checks import CheckedRows, save
from knowledge_lakehouse.transforms.customer_matching import MATCH, assign_person_ids, find_matches


def transform(spark: SparkSession, paths: DataPaths) -> None:
    log = RunLog(spark, paths.run_log)

    def bronze(table: str) -> DataFrame:
        return spark.read.format("delta").load(paths.bronze(table))

    def build(checked: CheckedRows) -> DataFrame:
        with log.step(f"silver.{checked.table}") as step:
            step.counts = save(spark, checked, paths, log.run_id)
        return spark.read.format("delta").load(paths.silver(checked.table))

    products = build(files.check_product_snapshots(bronze("product_files")))
    customers = build(sales.check_customers(_match_customers(spark, bronze("sales_customers"), paths, log)))
    orders = build(sales.check_orders(sales.active_rows(bronze("sales_orders")), customers))
    lines = build(sales.check_order_lines(sales.active_rows(bronze("sales_order_lines")), orders, products))
    build(sales.check_returns(sales.active_rows(bronze("sales_returns")), lines))
    build(files.check_tickets(bronze("tickets"), customers, products, orders))
    build(files.check_policy_pages(bronze("policy_pages")))
    build(files.check_guidance_sections(bronze("guidance_sections")))


def _match_customers(spark: SparkSession, bronze: DataFrame, paths: DataPaths, log: RunLog) -> DataFrame:
    customers = sales.active_rows(bronze)
    target = paths.silver("customer_matches")
    with log.step("silver.customer_matches") as step:
        found = find_matches(spark, customers)
        found.coalesce(1).write.format("delta").mode("overwrite").save(target)
        matches = spark.read.format("delta").load(target)
        accepted = matches.where(F.col("decision") == MATCH).count()
        step.counts = {"matches": accepted, "for_review": matches.count() - accepted}
    return assign_person_ids(spark, customers, matches)
