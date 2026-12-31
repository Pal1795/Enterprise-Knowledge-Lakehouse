"""Cleaning and matching rules on small hand-written examples."""

from pathlib import Path

import pytest
from pyspark.sql import SparkSession
from pyspark.sql import functions as F  # noqa: N812

from knowledge_lakehouse.storage.paths import DataPaths
from knowledge_lakehouse.transforms.checks import CheckedRows, ReconciliationError, save
from knowledge_lakehouse.transforms.customer_matching import find_matches
from knowledge_lakehouse.transforms.parsing import is_ambiguous_date, parse_amount, parse_timestamp

pytestmark = pytest.mark.integration

CUSTOMER_COLUMNS = "customer_id bigint, first_name string, last_name string, email string, phone string, street string, postcode string"  # noqa: E501
HOME = ("5 Mill Lane", "LS1 2DN")


def test_dates(spark: SparkSession) -> None:
    expected = {
        "2025-03-04": "2025-03-04",
        "2025-03-04T10:22:00Z": "2025-03-04",
        "5 Mar 2025": "2025-03-05",
        "25/04/2025": "2025-04-25",
        "04/25/2025": "2025-04-25",
        "04/04/2025": "2025-04-04",
        "03/04/2025": None,
        "31/31/2025": None,
        "2025-02-30": None,
        "soon": None,
        "": None,
    }
    frame = spark.createDataFrame([(text,) for text in expected], "text string")
    rows = frame.select("text", parse_timestamp(F.col("text")).cast("date").cast("string")).collect()
    assert {row[0]: row[1] for row in rows} == expected
    ambiguous = frame.where(is_ambiguous_date(F.col("text"))).collect()
    assert [row[0] for row in ambiguous] == ["03/04/2025"]


def test_amounts(spark: SparkSession) -> None:
    expected = {
        "129.99": "129.99",
        "$1,299.00": "1299.00",
        "USD 49.99": "49.99",
        "49.99 USD": "49.99",
        "49,99": "49.99",
        "1,299": "1299.00",
        "-5.00": "-5.00",
        "free": None,
        "": None,
    }
    frame = spark.createDataFrame([(text,) for text in expected], "text string")
    rows = frame.select("text", parse_amount(F.col("text")).cast("string")).collect()
    assert {row[0]: row[1] for row in rows} == expected


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        pytest.param(
            ("Ivan", "Pearson", "ivan@a.com", "1", *HOME),
            ("IVAN", "PEARSON", "IVAN@a.com", "2", "9 Elm Street", "10001"),
            ("match", "same_email_and_name"),
            id="same email, moved house",
        ),
        pytest.param(
            ("Robert", "Byrne", "r@a.com", "1", *HOME),
            ("Bob", "Byrnne", "bob@b.com", "1", *HOME),
            ("match", "same_phone_address_and_name"),
            id="nickname and typo, same phone and address",
        ),
        pytest.param(
            ("Diego", "Park", "d@a.com", "1", *HOME),
            ("D.", "Park", "x@b.com", "2", *HOME),
            ("review", "same_address_and_initial"),
            id="only an initial at the same address",
        ),
        pytest.param(
            ("Aisha", "Parsons", "a@a.com", "1", *HOME),
            ("Amir", "Parsons", "b@a.com", "1", *HOME),
            None,
            id="family members sharing a phone",
        ),
        pytest.param(
            ("Graham", "Henry", "g@a.com", "1", *HOME),
            ("Graham", "Henry", "h@a.com", "2", "1 Oak Street", "60637"),
            None,
            id="same name, nothing else in common",
        ),
        pytest.param(
            ("Mei", "Kim", "m@a.com", "1", *HOME),
            ("Mei", "Lim", "l@a.com", "1", *HOME),
            None,
            id="short surnames must be equal",
        ),
        pytest.param(
            ("Ana", "Costa", "shared@a.com", "1", *HOME),
            ("Paulo", "Costa", "shared@a.com", "1", *HOME),
            ("review", "same_email_different_name"),
            id="couple sharing an email",
        ),
    ],
)
def test_customer_pairs(
    spark: SparkSession, first: tuple[str, ...], second: tuple[str, ...], expected: tuple[str, str] | None
) -> None:
    customers = spark.createDataFrame([(1, *first), (2, *second)], CUSTOMER_COLUMNS)
    rows = find_matches(spark, customers).select("decision", "rule").collect()
    assert [tuple(row) for row in rows] == ([expected] if expected else [])


def test_lost_or_extra_rows_stop_the_run(spark: SparkSession, tmp_path: Path) -> None:
    rows = spark.sql("SELECT 1 AS id, NULL AS _reason, 'x' AS _source, 'r' AS _run_id").withColumn(
        "_reason", F.col("_reason").cast("string")
    )
    paths = DataPaths(tmp_path, "test")
    assert save(spark, CheckedRows("sample", "id", rows, rows_in=1), paths, "run")["rows_out"] == 1
    with pytest.raises(ReconciliationError, match="2 rows in, but 1 out"):
        save(spark, CheckedRows("sample", "id", rows, rows_in=2), paths, "run")
