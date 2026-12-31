"""Splits the sales database into what the first load sees and what changes afterwards."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from knowledge_lakehouse.generator.answer_key import AnswerKey, ErrorType, PlantedError
from knowledge_lakehouse.generator.settings import GeneratorConfig

SOURCE = "postgres.orders"
OUTPUT_COLUMNS = {
    "customers": [
        "customer_id", "first_name", "last_name", "email", "phone",
        "street", "city", "postcode", "country", "created_at", "updated_at",
    ],
    "orders": [
        "order_id", "customer_id", "channel", "status", "ordered_at", "delivered_at",
        "total_amount", "updated_at",
    ],
    "order_lines": [
        "order_line_id", "order_id", "product_id", "quantity", "unit_price", "line_amount", "updated_at",
    ],
    "returns": [
        "return_id", "order_line_id", "requested_at", "reason", "opened", "status",
        "refund_amount", "updated_at",
    ],
}  # fmt: skip


@dataclass(frozen=True)
class SourceDatabase:
    initial: dict[str, pd.DataFrame]
    upserts: dict[str, pd.DataFrame]
    deleted_orders: pd.DataFrame


def split_at_snapshot(
    tables: dict[str, pd.DataFrame], ticket_order_ids: set[int], config: GeneratorConfig, key: AnswerKey
) -> SourceDatabase:
    """`tables` holds the final state. Orders open at the snapshot get an earlier status in the first load."""
    cutoff = config.snapshot
    orders = tables["orders"]
    existed = orders["ordered_at"] < cutoff
    changed_later = existed & (orders["updated_at"] >= cutoff)
    deleted = _choose_deleted_orders(tables, existed & ~changed_later, ticket_order_ids, config, key)
    for order_id, status in orders.loc[changed_later, ["order_id", "status"]].itertuples(index=False):
        earlier = _earlier_status(status)
        key.add(PlantedError(SOURCE, str(order_id), ErrorType.ORDER_UPDATED_AFTER_LOAD, earlier, status))

    earlier_orders = orders[existed].copy()
    was_open = changed_later[existed]
    earlier_orders.loc[was_open, "status"] = earlier_orders.loc[was_open, "status"].map(_earlier_status)
    earlier_orders.loc[was_open, "delivered_at"] = pd.NaT
    earlier_orders.loc[was_open, "updated_at"] = earlier_orders.loc[was_open, "ordered_at"]

    lines, returns, customers = tables["order_lines"], tables["returns"], tables["customers"]
    old_lines = lines["updated_at"] < cutoff
    old_returns = returns["requested_at"] < cutoff
    old_customers = customers["created_at"] < cutoff
    initial = {
        "customers": customers[old_customers],
        "orders": earlier_orders,
        "order_lines": lines[old_lines],
        "returns": returns[old_returns],
    }
    upserts = {
        "customers": customers[~old_customers],
        "orders": orders[~existed | changed_later],
        "order_lines": lines[~old_lines],
        "returns": returns[~old_returns],
    }
    return SourceDatabase(_select_columns(initial), _select_columns(upserts), deleted)


def _choose_deleted_orders(
    tables: dict[str, pd.DataFrame],
    settled: pd.Series,
    ticket_order_ids: set[int],
    config: GeneratorConfig,
    key: AnswerKey,
) -> pd.DataFrame:
    """Orders removed after the first load. None has a return, a ticket or another planted error."""
    orders, lines = tables["orders"], tables["order_lines"]
    bad_lines = {int(line_id) for line_id in key.record_ids("postgres.order_lines")}
    in_use = (
        set(tables["returns"]["order_id"])
        | ticket_order_ids
        | {int(order_id) for order_id in key.record_ids(SOURCE)}
        | set(lines.loc[lines["order_line_id"].isin(bad_lines), "order_id"])
    )
    free = orders.loc[settled & ~orders["order_id"].isin(in_use), "order_id"].to_numpy()
    count = max(1, round(config.rates.deleted_order * len(orders)))
    chosen = np.sort(config.rng("deleted_orders").choice(free, size=count, replace=False))
    for order_id in chosen:
        key.add(PlantedError(SOURCE, str(order_id), ErrorType.ORDER_DELETED_AFTER_LOAD))
    return pd.DataFrame({"order_id": chosen})


def _earlier_status(final_status: str) -> str:
    return "shipped" if final_status == "delivered" else "processing"


def _select_columns(tables: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    return {name: frame[OUTPUT_COLUMNS[name]] for name, frame in tables.items()}
