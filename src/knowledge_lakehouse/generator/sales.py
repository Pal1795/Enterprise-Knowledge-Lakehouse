"""Orders, order lines and returns."""

from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from knowledge_lakehouse.generator.products import Catalog
from knowledge_lakehouse.generator.refund_rules import ReturnRequest, refund_share
from knowledge_lakehouse.generator.settings import GeneratorConfig

FIRST_ORDER_ID = 47_001
SEASON = {11: 1.6, 12: 1.8}  # busier months; every other month counts as 1
CANCELLED_SHARE = 0.03
LATE_SHARE = 0.10
REASONS = ["faulty", "changed_mind", "not_as_described", "damaged_on_arrival", "wrong_item"]
REASON_SHARES = [0.35, 0.35, 0.10, 0.12, 0.08]
PROBLEM_PRODUCT_REASON_SHARES = [0.75, 0.12, 0.05, 0.05, 0.03]
PROBLEM_PRODUCT_RETURN_RATE = 0.10  # products above this are mostly returned because they are faulty


def generate_orders(config: GeneratorConfig) -> pd.DataFrame:
    """Orders in time order. `person` is the buyer; totals are added once lines exist."""
    rng = config.rng("orders")
    count = config.volumes.orders
    ordered_at = _order_times(config, count, rng)
    activity = rng.lognormal(0, 0.7, size=config.volumes.customers)
    late = rng.random(count) < LATE_SHARE
    days = np.where(late, rng.integers(8, 16, size=count), rng.integers(2, 7, size=count))
    delivered_at = pd.Series(ordered_at + pd.to_timedelta(days, unit="D"))
    cancelled = rng.random(count) < CANCELLED_SHARE
    arrived = ~cancelled & (delivered_at <= config.end)
    next_day = pd.Series(ordered_at + pd.Timedelta(days=1))
    shipped_at = next_day.where(next_day <= config.end, config.end)
    return pd.DataFrame(
        {
            "order_id": np.arange(FIRST_ORDER_ID, FIRST_ORDER_ID + count),
            "person": rng.choice(config.volumes.customers, size=count, p=activity / activity.sum()),
            "channel": rng.choice(["web", "phone", "business"], size=count, p=[0.85, 0.07, 0.08]),
            "status": np.select([cancelled, arrived], ["cancelled", "delivered"], default="shipped"),
            "ordered_at": ordered_at,
            "delivered_at": delivered_at.where(arrived),
            "updated_at": delivered_at.where(arrived, shipped_at),
        }
    )


def _order_times(config: GeneratorConfig, count: int, rng: np.random.Generator) -> pd.DatetimeIndex:
    days = pd.date_range(config.start, config.end, freq="D")
    weights = (
        np.linspace(1.0, 1.4, len(days))  # steady growth
        * np.array([SEASON.get(month, 1.0) for month in days.month])
        * np.where(days.dayofweek >= 5, 1.2, 1.0)
    )
    chosen = days[rng.choice(len(days), size=count, p=weights / weights.sum())]
    return (chosen + pd.to_timedelta(rng.integers(0, 86_400, size=count), unit="s")).sort_values()


def generate_order_lines(orders: pd.DataFrame, catalog: Catalog, config: GeneratorConfig) -> pd.DataFrame:
    rng = config.rng("order_lines")
    lines_per_order = np.clip(1 + rng.poisson(1.1, size=len(orders)), 1, 5)
    lines = orders.loc[orders.index.repeat(lines_per_order), ["order_id", "ordered_at", "channel"]]
    lines = lines.reset_index(drop=True)
    month = (lines["ordered_at"].dt.year - config.start.year) * 12 + lines["ordered_at"].dt.month - 1
    month_numbers = month.to_numpy()
    product_rows = _choose_products(month_numbers, catalog, config, rng)

    quantity = rng.choice([1, 2, 3], size=len(lines), p=[0.85, 0.11, 0.04])
    business = (lines["channel"] == "business").to_numpy()
    quantity = np.where(business, quantity * rng.integers(2, 11, size=len(lines)), quantity)
    lines["product_id"] = catalog.products["product_id"].to_numpy()[product_rows]
    lines["quantity"] = quantity
    lines["unit_price"] = catalog.prices[product_rows, month_numbers]
    lines["line_amount"] = (lines["quantity"] * lines["unit_price"]).round(2)
    lines["updated_at"] = lines["ordered_at"]
    lines = lines.drop_duplicates(["order_id", "product_id"], ignore_index=True)
    lines.insert(0, "order_line_id", np.arange(1, len(lines) + 1))
    result: pd.DataFrame = lines.drop(columns=["ordered_at", "channel"])
    return result


def _choose_products(
    month_numbers: npt.NDArray[np.int32], catalog: Catalog, config: GeneratorConfig, rng: np.random.Generator
) -> npt.NDArray[np.int64]:
    """Row number of the product on each line, chosen by popularity from those launched that month."""
    popularity = catalog.products["popularity"].to_numpy()
    launch_dates = catalog.products["launch_date"]
    chosen = np.zeros(len(month_numbers), dtype=np.int64)
    for number, month in enumerate(config.months):
        in_month = month_numbers == number
        weights = popularity * (launch_dates <= month).to_numpy()
        chosen[in_month] = rng.choice(len(weights), size=int(in_month.sum()), p=weights / weights.sum())
    return chosen


def generate_returns(
    orders: pd.DataFrame,
    lines: pd.DataFrame,
    people: pd.DataFrame,
    catalog: Catalog,
    config: GeneratorConfig,
) -> pd.DataFrame:
    """Whole-line returns, accepted or rejected by the policy in force when the order was placed."""
    rng = config.rng("returns")
    delivered = orders.loc[
        orders["status"] == "delivered", ["order_id", "person", "ordered_at", "delivered_at"]
    ]
    sold = lines.merge(delivered, on="order_id").merge(
        catalog.products[["product_id", "category", "return_rate"]], on="product_id"
    )
    returned = sold[rng.random(len(sold)) < sold["return_rate"]].reset_index(drop=True)
    count = len(returned)
    returned["days"] = rng.triangular(1, 6, 36, size=count).astype(int)
    returned["requested_at"] = returned["delivered_at"] + pd.to_timedelta(returned["days"], unit="D")
    problem_product = (returned["return_rate"] > PROBLEM_PRODUCT_RETURN_RATE).to_numpy()
    returned["reason"] = np.where(
        problem_product,
        rng.choice(REASONS, size=count, p=PROBLEM_PRODUCT_REASON_SHARES),
        rng.choice(REASONS, size=count, p=REASON_SHARES),
    )
    returned["opened"] = np.where(
        returned["reason"] == "changed_mind", rng.random(count) < 0.5, returned["reason"] != "wrong_item"
    )
    returned["country"] = people["country"].to_numpy()[returned["person"]]
    shares = np.array([refund_share(_request(row)) for row in returned.to_dict("records")])
    returned["status"] = np.where(shares > 0, "refunded", "rejected")
    returned["refund_amount"] = (returned["line_amount"] * shares).round(2)

    returned = returned[returned["requested_at"] <= config.end].sort_values(["requested_at", "order_line_id"])
    result: pd.DataFrame = returned.reset_index(drop=True)
    result["return_id"] = np.arange(1, len(result) + 1)
    result["updated_at"] = result["requested_at"]
    return result


def _request(row: dict[Any, Any]) -> ReturnRequest:
    return ReturnRequest(
        order_date=row["ordered_at"].date(),
        days_since_delivery=row["days"],
        country=row["country"],
        category=row["category"],
        reason=row["reason"],
        opened=row["opened"],
    )
