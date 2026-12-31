"""Silver rules for customers, orders, order lines and returns."""

from pyspark.sql import DataFrame
from pyspark.sql import functions as F  # noqa: N812

from knowledge_lakehouse.transforms.checks import CheckedRows, Reason, first_reason

LINEAGE = ("_source", "_run_id", "_loaded_at")


def active_rows(bronze: DataFrame) -> DataFrame:
    """Rows that still exist in the sales system."""
    return bronze.where("_deleted_at IS NULL").drop("_deleted_at")


def check_customers(customers: DataFrame) -> CheckedRows:
    rows = customers.withColumn("_reason", F.lit(None).cast("string"))
    return CheckedRows("customers", "customer_id", rows, customers.count())


def check_orders(orders: DataFrame, customers: DataFrame) -> CheckedRows:
    rows = flag_unknown(orders, customers, "customer_id").withColumn(
        "_reason",
        first_reason(
            (F.col("customer_id").isNull(), Reason.MISSING_CUSTOMER_ID),
            (~F.col("_known_customer_id"), Reason.UNKNOWN_CUSTOMER_ID),
        ),
    )
    return CheckedRows("orders", "order_id", rows.drop("_known_customer_id"), orders.count())


def check_order_lines(lines: DataFrame, orders: DataFrame, products: DataFrame) -> CheckedRows:
    """A line is rejected with its order, so that lines and orders always agree."""
    rows = flag_unknown(flag_unknown(lines, orders, "order_id"), products, "product_id").withColumn(
        "_reason",
        first_reason(
            (~F.col("_known_product_id"), Reason.UNKNOWN_PRODUCT_ID),
            (~F.col("_known_order_id"), Reason.ORDER_UNAVAILABLE),
        ),
    )
    rows = rows.drop("_known_order_id", "_known_product_id")
    return CheckedRows("order_lines", "order_line_id", rows, lines.count())


def check_returns(returns: DataFrame, lines: DataFrame) -> CheckedRows:
    rows = flag_unknown(returns, lines, "order_line_id").withColumn(
        "_reason", first_reason((~F.col("_known_order_line_id"), Reason.ORDER_LINE_UNAVAILABLE))
    )
    return CheckedRows("returns", "return_id", rows.drop("_known_order_line_id"), returns.count())


def flag_unknown(rows: DataFrame, reference: DataFrame, key: str) -> DataFrame:
    """Add `_known_<key>`: whether the value exists in the reference table. Never adds or drops rows."""
    known = reference.select(key).distinct().withColumn(f"_known_{key}", F.lit(True))
    return rows.join(known, key, "left").withColumn(
        f"_known_{key}", F.coalesce(f"_known_{key}", F.lit(False))
    )
