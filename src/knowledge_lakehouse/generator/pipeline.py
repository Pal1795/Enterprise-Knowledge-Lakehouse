"""Creates all made-up company data in one run."""

import logging
import shutil
from pathlib import Path
from typing import Any

from knowledge_lakehouse.generator import (
    customers,
    errors,
    policies,
    products,
    sales,
    snapshot,
    tickets,
    writers,
)
from knowledge_lakehouse.generator.answer_key import AnswerKey
from knowledge_lakehouse.generator.settings import GeneratorConfig

TICKETS_PER_FILE = 500

logger = logging.getLogger(__name__)


def generate(config: GeneratorConfig, target: Path) -> None:
    """Write everything to `target`, replacing an earlier run only once the new one is complete."""
    staging = target.with_name(f".{target.name}.partial")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    _generate_into(staging, config)
    shutil.rmtree(target, ignore_errors=True)
    staging.rename(target)
    logger.info("Wrote %s data to %s", config.size, target)


def _generate_into(folder: Path, config: GeneratorConfig) -> None:
    key = AnswerKey()
    catalog = products.generate_catalog(config)
    people = customers.generate_people(config)

    orders = sales.generate_orders(config)
    lines = sales.generate_order_lines(orders, catalog, config)
    orders["total_amount"] = lines.groupby("order_id")["line_amount"].sum().round(2).to_numpy()
    customer_records, orders["customer_id"] = customers.assign_customer_records(people, orders, config, key)
    returns = sales.generate_returns(orders, lines, people, catalog, config)
    returns["customer_id"] = returns["order_id"].map(orders.set_index("order_id")["customer_id"])
    logger.info(
        "Created %d orders, %d lines, %d returns, %d customer records",
        len(orders), len(lines), len(returns), len(customer_records),
    )  # fmt: skip

    support = tickets.generate_tickets(orders, lines, returns, customer_records, catalog, config)
    ticket_order_ids = {ticket["order_id"] for ticket in support.records}
    tables = {
        "customers": customer_records,
        "orders": errors.plant_order_errors(orders, config, key),
        "order_lines": errors.plant_order_line_errors(lines, config, key),
        "returns": returns,
    }
    database = snapshot.split_at_snapshot(tables, ticket_order_ids, config, key)
    product_files = errors.plant_product_file_errors(products.monthly_files(catalog, config), config, key)
    ticket_records = errors.plant_ticket_errors(support.records, config, key)
    policy_documents = policies.load_policies()
    policies.record_outdated_versions(policy_documents, key)

    raw, truth = folder / "raw", folder / "truth"
    _write_database(database, raw / "source_db")
    for month, frame in product_files.items():
        writers.write_csv(frame, raw / "products" / f"products_{month}.csv")
    _write_tickets(ticket_records, raw / "tickets", config)
    (raw / "policies").mkdir()
    for policy in policy_documents:
        policies.write_policy_pdf(policy, raw / "policies")
    writers.write_csv(key.to_frame(), truth / "answer_key.csv")
    writers.write_csv(support.labels, truth / "ticket_labels.csv")
    writers.write_csv(support.personal_data, truth / "ticket_personal_data.csv")
    writers.write_manifest(folder)


def _write_database(database: snapshot.SourceDatabase, folder: Path) -> None:
    for name, frame in database.initial.items():
        writers.write_csv(frame, folder / "initial" / f"{name}.csv")
    for name, frame in database.upserts.items():
        writers.write_csv(frame, folder / "changes" / f"{name}_upserts.csv")
    writers.write_csv(database.deleted_orders, folder / "changes" / "orders_deletes.csv")


def _write_tickets(records: list[dict[str, Any]], folder: Path, config: GeneratorConfig) -> None:
    # Shuffled, so a file's position can't be used to settle an ambiguous date.
    order = config.rng("ticket_files").permutation(len(records))
    shuffled = [records[position] for position in order]
    for number, start in enumerate(range(0, len(shuffled), TICKETS_PER_FILE), start=1):
        writers.write_json_lines(
            shuffled[start : start + TICKETS_PER_FILE], folder / f"tickets_{number:03d}.jsonl"
        )
