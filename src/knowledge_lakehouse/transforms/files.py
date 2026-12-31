"""Silver rules for data that arrives as files: products, tickets, policies and guidance."""

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F  # noqa: N812

from knowledge_lakehouse.ingestion.parsers import PRODUCT_COLUMNS
from knowledge_lakehouse.transforms.checks import CheckedRows, Reason, first_reason
from knowledge_lakehouse.transforms.parsing import is_ambiguous_date, parse_amount, parse_timestamp
from knowledge_lakehouse.transforms.sales import LINEAGE, flag_unknown

TICKET_SCHEMA = (
    "ticket_id string, created_at string, channel string, "
    "customer struct<id: bigint, name: string, email: string, phone: string>, "
    "order_id bigint, product_id string, subject string, body string"
)
POLICY_DETAILS = r"Policy (POL-\d+) \| Version ([\d.]+) \| Effective (\d{2} \w+ \d{4}) \| Owner: (.+)"
POLICY_FOOTER = r"\n[^\n]* \| [^\n]* \| Version [\d.]+ Page \d+\s*$"


def check_product_snapshots(bronze: DataFrame) -> CheckedRows:
    """One row per product and month, because prices change over time."""
    rows_in = bronze.count()
    unique = bronze.dropDuplicates(["_source", *PRODUCT_COLUMNS])
    month = F.to_date(F.concat(F.regexp_extract("_source", r"(\d{4}-\d{2})", 1), F.lit("-01")))
    rows = unique.select(
        "product_id",
        month.alias("snapshot_month"),
        "product_name",
        "brand",
        "category",
        parse_amount(F.col("list_price")).alias("list_price"),
        F.to_date(parse_timestamp(F.col("launch_date"))).alias("launch_date"),
        F.col("list_price").alias("source_list_price"),
        F.col("launch_date").alias("source_launch_date"),
        *LINEAGE,
    )
    versions = F.count("*").over(Window.partitionBy("product_id", "snapshot_month"))
    rows = rows.withColumn(
        "_reason",
        first_reason(
            (versions > 1, Reason.CONFLICTING_RECORDS),
            (F.col("list_price").isNull() | (F.col("list_price") <= 0), Reason.INVALID_AMOUNT),
            (is_ambiguous_date(F.col("source_launch_date")), Reason.AMBIGUOUS_DATE),
            (F.col("launch_date").isNull(), Reason.INVALID_DATE),
        ),
    )
    record_id = "date_format(snapshot_month, 'yyyy-MM') || ':' || product_id"
    return CheckedRows("product_snapshots", record_id, rows, rows_in, rows_in - unique.count())


def check_tickets(
    bronze: DataFrame, customers: DataFrame, products: DataFrame, orders: DataFrame
) -> CheckedRows:
    rows_in = bronze.count()
    unique = bronze.dropDuplicates(["payload"])
    parsed = unique.withColumn("ticket", F.from_json("payload", TICKET_SCHEMA))
    rows = parsed.select(
        "ticket.ticket_id",
        parse_timestamp(F.col("ticket.created_at")).alias("created_at"),
        "ticket.channel",
        F.col("ticket.customer.id").alias("customer_id"),
        F.col("ticket.customer.name").alias("customer_name"),
        F.col("ticket.customer.email").alias("customer_email"),
        F.col("ticket.customer.phone").alias("customer_phone"),
        "ticket.order_id",
        "ticket.product_id",
        "ticket.subject",
        "ticket.body",
        F.col("ticket.created_at").alias("source_created_at"),
        F.when(F.col("ticket.ticket_id").isNull(), F.col("payload")).alias("unreadable_text"),
        *LINEAGE,
    )
    rows = flag_unknown(flag_unknown(rows, customers, "customer_id"), products, "product_id")
    # An order can be missing for good reasons (deleted or not loaded yet), so the ticket is kept.
    rows = flag_unknown(rows, orders, "order_id").withColumnRenamed("_known_order_id", "order_available")
    versions = F.count("*").over(Window.partitionBy("ticket_id"))
    rows = rows.withColumn(
        "_reason",
        first_reason(
            (F.col("ticket_id").isNull(), Reason.UNREADABLE),
            (versions > 1, Reason.CONFLICTING_RECORDS),
            (is_ambiguous_date(F.col("source_created_at")), Reason.AMBIGUOUS_DATE),
            (F.col("created_at").isNull(), Reason.INVALID_DATE),
            (F.col("customer_id").isNull(), Reason.MISSING_CUSTOMER_ID),
            (~F.col("_known_customer_id"), Reason.UNKNOWN_CUSTOMER_ID),
            (~F.col("_known_product_id"), Reason.UNKNOWN_PRODUCT_ID),
        ),
    ).drop("_known_customer_id", "_known_product_id")
    return CheckedRows("tickets", "ticket_id", rows, rows_in, rows_in - unique.count())


def check_policy_pages(bronze: DataFrame) -> CheckedRows:
    """Adds each policy's details, and the dates between which that version applies."""
    first_page = bronze.where("page = '1'")
    details = first_page.select(
        "_source",
        F.trim(F.split("text", "\n")[0]).alias("title"),
        F.regexp_extract("text", POLICY_DETAILS, 1).alias("policy_id"),
        F.regexp_extract("text", POLICY_DETAILS, 2).alias("version"),
        F.to_date(
            F.try_to_timestamp(F.regexp_extract("text", POLICY_DETAILS, 3), F.lit("dd MMMM yyyy"))
        ).alias("effective_from"),
        F.regexp_extract("text", POLICY_DETAILS, 4).alias("owner"),
    )
    next_version = F.lead("effective_from").over(Window.partitionBy("policy_id").orderBy("effective_from"))
    today = F.current_date()
    details = details.withColumn("effective_to", F.date_sub(next_version, 1)).withColumn(
        "is_current",
        (F.col("effective_from") <= today)
        & (F.col("effective_to").isNull() | (F.col("effective_to") >= today)),
    )
    rows = bronze.join(F.broadcast(details), "_source", "left").select(
        *("policy_id", "version", "title", "owner", "effective_from", "effective_to", "is_current"),
        F.col("page").cast("int").alias("page"),
        F.regexp_replace("text", POLICY_FOOTER, "").alias("text"),
        *LINEAGE,
    )
    rows = rows.withColumn(
        "_reason",
        first_reason(
            (F.coalesce(F.col("policy_id"), F.lit("")) == "", Reason.MISSING_POLICY_DETAILS),
            (F.col("effective_from").isNull(), Reason.INVALID_DATE),
        ),
    )
    return CheckedRows("policy_pages", "_source || ':' || page", rows, bronze.count())


def check_guidance_sections(bronze: DataFrame) -> CheckedRows:
    rows = bronze.select(
        "url", "title", "section", F.col("_source_row").alias("position"), "text", *LINEAGE
    ).withColumn("_reason", F.lit(None).cast("string"))
    return CheckedRows("guidance_sections", "url || '#' || position", rows, bronze.count())
