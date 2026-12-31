"""The returns policy as code. It must agree with returns-and-refunds_v1.md and _v2.md."""

from dataclasses import dataclass
from datetime import date

VERSION_2_FROM = date(2025, 3, 1)
SELLER_AT_FAULT = frozenset({"faulty", "damaged_on_arrival", "not_as_described", "wrong_item"})
RETURN_WINDOW_DAYS = 30
OPENED_WINDOW_DAYS = 14
RESTOCKING_FEE = 0.15


@dataclass(frozen=True)
class ReturnRequest:
    order_date: date
    days_since_delivery: int
    country: str
    category: str
    reason: str
    opened: bool


def refund_share(request: ReturnRequest) -> float:
    """Share of the price to refund: 0 means the return is rejected."""
    if request.days_since_delivery > RETURN_WINDOW_DAYS:
        return 0.0
    if request.order_date < VERSION_2_FROM:
        return 1.0
    if request.reason in SELLER_AT_FAULT or not request.opened:
        return 1.0
    if request.category == "Earbuds" or request.days_since_delivery > OPENED_WINDOW_DAYS:
        return 0.0
    return 1.0 if request.country == "UK" else 1.0 - RESTOCKING_FEE
