"""Plants errors in clean data and records each one in the answer key.

A record gets at most one error here, so every result can be traced to a single cause.
"""

import copy
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from knowledge_lakehouse.generator.answer_key import AnswerKey, ErrorType, PlantedError
from knowledge_lakehouse.generator.settings import GeneratorConfig

UNKNOWN_CUSTOMER_START = 9_000_000
UNKNOWN_PRODUCT_START = 9_000


def plant_order_errors(orders: pd.DataFrame, config: GeneratorConfig, key: AnswerKey) -> pd.DataFrame:
    rates = config.rates
    missing, unknown = _separate_rows(
        len(orders), [rates.missing_customer, rates.unknown_id], config.rng("order_errors")
    )
    orders = orders.astype({"customer_id": "Int64"})
    for rows, error_type in (
        (missing, ErrorType.MISSING_CUSTOMER_ID),
        (unknown, ErrorType.UNKNOWN_CUSTOMER_ID),
    ):
        for number, row in enumerate(rows):
            original = str(orders.at[row, "customer_id"])
            value = pd.NA if error_type is ErrorType.MISSING_CUSTOMER_ID else UNKNOWN_CUSTOMER_START + number
            orders.at[row, "customer_id"] = value
            changed = "" if value is pd.NA else str(value)
            key.add(
                PlantedError(
                    "postgres.orders", str(orders.at[row, "order_id"]), error_type, original, changed
                )
            )
    return orders


def plant_order_line_errors(lines: pd.DataFrame, config: GeneratorConfig, key: AnswerKey) -> pd.DataFrame:
    lines = lines.copy()
    (rows,) = _separate_rows(len(lines), [config.rates.unknown_id], config.rng("order_line_errors"))
    for number, row in enumerate(rows):
        original, changed = str(lines.at[row, "product_id"]), _unknown_product(number)
        lines.at[row, "product_id"] = changed
        record_id = str(lines.at[row, "order_line_id"])
        key.add(
            PlantedError("postgres.order_lines", record_id, ErrorType.UNKNOWN_PRODUCT_ID, original, changed)
        )
    return lines


def plant_product_file_errors(
    exports: dict[str, pd.DataFrame], config: GeneratorConfig, key: AnswerKey
) -> dict[str, pd.DataFrame]:
    source = "csv.products"
    rng = config.rng("product_file_errors")
    rates = config.rates
    rows = pd.concat(exports, names=["month", "row"]).reset_index(level="month").reset_index(drop=True)
    record_ids = rows["month"] + ":" + rows["product_id"]
    prices, dates, repeats = _separate_rows(
        len(rows), [rates.amount_format, rates.date_format, rates.exact_duplicate], rng
    )
    for row in prices:
        original = str(rows.at[row, "list_price"])
        changed = str(
            rng.choice([f"${original}", f"USD {original}", f"{original} USD", original.replace(".", ",")])
        )
        rows.at[row, "list_price"] = changed
        key.add(PlantedError(source, record_ids[row], ErrorType.AMOUNT_FORMAT, original, changed))
    for row in dates:
        original = str(rows.at[row, "launch_date"])
        changed, error_type = _reformat_date(pd.Timestamp(original), rng)
        rows.at[row, "launch_date"] = changed
        key.add(PlantedError(source, record_ids[row], error_type, original, changed))
    for row in repeats:
        key.add(PlantedError(source, record_ids[row], ErrorType.EXACT_DUPLICATE))

    rows = pd.concat([rows, rows.loc[repeats]])
    files = {str(month): group.drop(columns="month") for month, group in rows.groupby("month", sort=True)}
    renamed_from = config.price_column_renamed_from
    key.add(PlantedError(source, renamed_from, ErrorType.COLUMN_RENAMED, "list_price", "unit_price"))
    return {
        month: frame.rename(columns={"list_price": "unit_price"}) if month >= renamed_from else frame
        for month, frame in files.items()
    }


def plant_ticket_errors(
    tickets: list[dict[str, Any]], config: GeneratorConfig, key: AnswerKey
) -> list[dict[str, Any]]:
    source = "json.tickets"
    rng = config.rng("ticket_errors")
    rates = config.rates
    tickets = copy.deepcopy(tickets)
    missing, unknown, dates, repeats = _separate_rows(
        len(tickets),
        [rates.missing_customer, rates.unknown_id, rates.date_format, rates.exact_duplicate],
        rng,
    )
    for row in missing:
        original = str(tickets[row]["customer"]["id"])
        tickets[row]["customer"]["id"] = None
        key.add(PlantedError(source, tickets[row]["ticket_id"], ErrorType.MISSING_CUSTOMER_ID, original))
    for number, row in enumerate(unknown):
        original, changed = tickets[row]["product_id"], _unknown_product(number)
        tickets[row]["product_id"] = changed
        key.add(
            PlantedError(source, tickets[row]["ticket_id"], ErrorType.UNKNOWN_PRODUCT_ID, original, changed)
        )
    for row in dates:
        original = tickets[row]["created_at"]
        changed, error_type = _reformat_date(pd.Timestamp(original), rng)
        tickets[row]["created_at"] = changed
        key.add(PlantedError(source, tickets[row]["ticket_id"], error_type, original, changed))
    for row in repeats:
        key.add(PlantedError(source, tickets[row]["ticket_id"], ErrorType.EXACT_DUPLICATE))
    return tickets + [copy.deepcopy(tickets[row]) for row in repeats]


def _separate_rows(count: int, rates: list[float], rng: np.random.Generator) -> list[npt.NDArray[np.int64]]:
    """Pick rows for each rate, at least one each, with no row picked twice."""
    sizes = [max(1, round(rate * count)) for rate in rates]
    picked = rng.choice(count, size=sum(sizes), replace=False)
    return [np.sort(part) for part in np.split(picked, np.cumsum(sizes)[:-1])]


def _reformat_date(value: pd.Timestamp, rng: np.random.Generator) -> tuple[str, ErrorType]:
    """Write a date another way. 03/04/2025 is ambiguous: US and UK readers disagree on the month."""
    style = str(rng.choice(["%d %b %Y", "%m/%d/%Y", "%d/%m/%Y"]))
    ambiguous = "/" in style and value.day <= 12 and value.day != value.month
    return value.strftime(style), ErrorType.AMBIGUOUS_DATE if ambiguous else ErrorType.MIXED_DATE_FORMAT


def _unknown_product(number: int) -> str:
    return f"P{UNKNOWN_PRODUCT_START + number}"
