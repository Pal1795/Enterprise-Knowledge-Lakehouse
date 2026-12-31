"""Checks the files on disk against the answer key, without using the generator's own functions."""

import json
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import pandas as pd
import pdfplumber
import pytest
from conftest import Generated

from knowledge_lakehouse.generator.pipeline import generate

INITIAL, CHANGES = "raw/source_db/initial", "raw/source_db/changes"


@pytest.fixture(scope="module")
def tickets(generated: Generated) -> list[dict[str, Any]]:
    files = sorted((generated.folder / "raw/tickets").glob("*.jsonl"))
    return [json.loads(line) for file in files for line in file.read_text("utf-8").splitlines()]


def product_files(generated: Generated) -> dict[str, pd.DataFrame]:
    names = sorted(p.name for p in (generated.folder / "raw/products").glob("*.csv"))
    return {name[9:16]: generated.csv(f"raw/products/{name}") for name in names}


def all_rows(generated: Generated, table: str) -> pd.DataFrame:
    """The final state, before deletes: changed rows replace earlier ones."""
    rows = pd.concat(
        [generated.csv(f"{INITIAL}/{table}.csv"), generated.csv(f"{CHANGES}/{table}_upserts.csv")]
    )
    return rows.drop_duplicates(rows.columns[0], keep="last")


def test_same_seed_gives_identical_files(generated: Generated, tmp_path: Path) -> None:
    generate(generated.config, tmp_path / "again")
    assert (tmp_path / "again/manifest.json").read_text() == (generated.folder / "manifest.json").read_text()


def test_different_seed_gives_different_files(generated: Generated, tmp_path: Path) -> None:
    generate(replace(generated.config, seed=1), tmp_path / "other")
    assert (tmp_path / "other/manifest.json").read_text() != (generated.folder / "manifest.json").read_text()


def test_bad_customer_ids_in_orders_match_the_key(generated: Generated) -> None:
    orders = all_rows(generated, "orders")
    known = set(all_rows(generated, "customers")["customer_id"])
    missing = orders[orders["customer_id"] == ""]
    unknown = orders[(orders["customer_id"] != "") & ~orders["customer_id"].isin(known)]
    assert set(missing["order_id"]) == set(
        generated.key("postgres.orders", "missing_customer_id")["record_id"]
    )
    assert set(unknown["order_id"]) == set(
        generated.key("postgres.orders", "unknown_customer_id")["record_id"]
    )


def test_bad_product_ids_in_lines_match_the_key(generated: Generated) -> None:
    lines = all_rows(generated, "order_lines")
    known = set(product_files(generated)["2025-12"]["product_id"])
    unknown = lines[~lines["product_id"].isin(known)]
    assert set(unknown["order_line_id"]) == set(
        generated.key("postgres.order_lines", "unknown_product_id")["record_id"]
    )


def test_duplicate_customers_share_something_with_the_original(generated: Generated) -> None:
    customers = all_rows(generated, "customers").set_index("customer_id")
    key = generated.key("postgres.customers", "duplicate_customer")
    assert len(key) == round(generated.config.rates.duplicate_customer * generated.config.volumes.customers)
    for row in key.itertuples():
        second, first = customers.loc[row.record_id], customers.loc[row.original_value]
        assert (second["street"], second["postcode"]) == (first["street"], first["postcode"])


def test_later_changes_match_the_key(generated: Generated) -> None:
    initial = set(generated.csv(f"{INITIAL}/orders.csv")["order_id"])
    changed = set(generated.csv(f"{CHANGES}/orders_upserts.csv")["order_id"])
    deleted = set(generated.csv(f"{CHANGES}/orders_deletes.csv")["order_id"])
    assert changed & initial == set(generated.key("postgres.orders", "order_updated_after_load")["record_id"])
    assert deleted == set(generated.key("postgres.orders", "order_deleted_after_load")["record_id"])
    assert deleted <= initial
    assert not deleted & changed
    assert changed - initial, "some orders should be new"


def test_first_load_contains_nothing_from_the_future(generated: Generated) -> None:
    for table in ("customers", "orders", "order_lines", "returns"):
        rows = generated.csv(f"{INITIAL}/{table}.csv")
        assert pd.to_datetime(rows["updated_at"]).max() < generated.config.snapshot, table


def test_sales_records_agree_with_each_other(generated: Generated) -> None:
    orders = all_rows(generated, "orders").set_index("order_id")
    lines = all_rows(generated, "order_lines")
    returns = all_rows(generated, "returns").merge(lines, on="order_line_id")
    totals = lines.assign(amount=lines["line_amount"].astype(float)).groupby("order_id")["amount"].sum()
    pd.testing.assert_series_equal(
        totals.round(2),
        orders["total_amount"].astype(float),
        check_names=False,
        check_index=True,
        check_like=True,
    )
    delivered = pd.to_datetime(returns["order_id"].map(orders["delivered_at"]))
    assert (pd.to_datetime(returns["requested_at"]) > delivered).all()
    assert (returns["refund_amount"].astype(float) <= returns["line_amount"].astype(float)).all()


def test_product_file_errors_match_the_key(generated: Generated) -> None:
    found: dict[str, list[str]] = {"amount": [], "date": [], "duplicate": []}
    for month, frame in product_files(generated).items():
        price = "unit_price" if month >= generated.config.price_column_renamed_from else "list_price"
        assert price in frame.columns
        ids = month + ":" + frame["product_id"]
        found["amount"] += ids[~frame[price].str.fullmatch(r"\d+\.\d{2}")].tolist()
        found["date"] += ids[~frame["launch_date"].str.fullmatch(r"\d{4}-\d{2}-\d{2}")].tolist()
        found["duplicate"] += ids[frame.duplicated()].tolist()
    key = generated.csv("truth/answer_key.csv").query("source == 'csv.products'")
    dates = key[key["error_type"].isin(["mixed_date_format", "ambiguous_date"])]
    assert Counter(found["amount"]) == Counter(key.query("error_type == 'amount_format'")["record_id"])
    assert Counter(found["date"]) == Counter(dates["record_id"])
    assert Counter(found["duplicate"]) == Counter(key.query("error_type == 'exact_duplicate'")["record_id"])


def test_ticket_errors_match_the_key(generated: Generated, tickets: list[dict[str, Any]]) -> None:
    counts = Counter(json.dumps(ticket) for ticket in tickets)
    repeated = {json.loads(text)["ticket_id"] for text, count in counts.items() if count > 1}
    missing = {t["ticket_id"] for t in tickets if t["customer"]["id"] is None}
    odd_dates = {
        t["ticket_id"] for t in tickets if not re.fullmatch(r"\d{4}-\d\d-\d\dT[\d:]{8}Z", t["created_at"])
    }
    key = generated.csv("truth/answer_key.csv").query("source == 'json.tickets'")
    by_type = key.groupby("error_type")["record_id"].agg(set)
    assert repeated == by_type["exact_duplicate"]
    assert missing == by_type["missing_customer_id"]
    assert odd_dates == by_type.get("mixed_date_format", set()) | by_type.get("ambiguous_date", set())


def test_ambiguous_dates_really_are_ambiguous(generated: Generated) -> None:
    key = generated.csv("truth/answer_key.csv")
    slashes = key[key["changed_value"].str.fullmatch(r"\d\d/\d\d/\d{4}")]
    first, second = (
        slashes["changed_value"].str[:2].astype(int),
        slashes["changed_value"].str[3:5].astype(int),
    )
    ambiguous = (first <= 12) & (second <= 12) & (first != second)
    assert (ambiguous == (slashes["error_type"] == "ambiguous_date")).all()


def test_personal_data_list_is_complete(generated: Generated, tickets: list[dict[str, Any]]) -> None:
    listed = generated.csv("truth/ticket_personal_data.csv").groupby("ticket_id")["kind"].agg(set)
    for ticket in tickets:
        found = {kind for kind in ("name", "email", "phone") if ticket["customer"][kind] in ticket["body"]}
        assert found == listed.get(ticket["ticket_id"], set()), ticket["ticket_id"]


def test_every_ticket_has_a_label_and_no_unfilled_text(
    generated: Generated, tickets: list[dict[str, Any]]
) -> None:
    labels = generated.csv("truth/ticket_labels.csv")
    assert {t["ticket_id"] for t in tickets} == set(labels["ticket_id"])
    assert not [t for t in tickets if "{" in t["body"] or "{" in t["subject"]]


def test_policy_pdfs_are_readable_and_versions_recorded(generated: Generated) -> None:
    files = sorted((generated.folder / "raw/policies").glob("*.pdf"))
    assert len(files) == 14
    for file in files:
        with pdfplumber.open(file) as pdf:
            text = "\n".join(page.extract_text() for page in pdf.pages)
        assert re.search(r"Policy POL-\d{3} \| Version \d\.\d \| Effective", text), file.name
        assert "##" not in text
    outdated = generated.key("pdf.policies", "outdated_policy_version")["record_id"]
    assert set(outdated) == {"returns-and-refunds_v1", "warranty_v1"}
