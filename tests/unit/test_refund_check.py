from datetime import date, timedelta
from typing import Any

import pytest

from knowledge_lakehouse.assistant.engine import ORDER_NUMBER
from knowledge_lakehouse.assistant.refund_check import OrderItem, explain_refund

TODAY = date(2025, 12, 31)


def explain(days: int | None = 10, **changes: Any) -> str:
    values: dict[str, Any] = {
        "product_name": "X200 Speaker",
        "category": "Speakers",
        "country": "US",
        "order_status": "delivered",
        "delivered_date": None if days is None else TODAY - timedelta(days=days),
        "policy_version": "2.0",
        "earlier_return": None,
    }
    return explain_refund(50001, [OrderItem(**(values | changes))], TODAY)


@pytest.mark.parametrize(
    ("days", "changes", "expected"),
    [
        (14, {}, "other reason: yes, refund less a 15% restocking fee until 31 December 2025"),
        (15, {}, "other reason: no, the 14-day limit ended on 30 December 2025"),
        (14, {"country": "UK"}, "other reason: yes, full refund"),
        (3, {"category": "Earbuds"}, "other reason: no, opened earbuds cannot be returned"),
        (3, {"category": "Earbuds", "country": "UK"}, "other reason: no, opened earbuds cannot be returned"),
        (30, {}, "Unopened: yes, full refund until 31 December 2025"),
        (31, {}, "can no longer be returned. The 30-day limit ended on 30 December 2025"),
        (30, {"policy_version": "1.0", "category": "Earbuds"}, "other reason: yes, full refund"),
        (31, {"policy_version": "1.0"}, "can no longer be returned"),
        (3, {"earlier_return": "refunded"}, "already refunded"),
        (3, {"earlier_return": "rejected"}, "earlier return request was rejected"),
        (None, {"order_status": "cancelled"}, "was cancelled"),
        (None, {"order_status": "shipped"}, "not been delivered yet"),
    ],
)
def test_each_rule_and_its_last_day(days: int | None, changes: dict[str, Any], expected: str) -> None:
    assert expected in explain(days, **changes)


def test_late_items_have_no_refund_option_left() -> None:
    text = explain(26 + 5)
    assert "yes" not in text
    assert "Warranty Policy" in text


@pytest.mark.parametrize(
    "wording",
    [
        "order 230456",
        "order ID 230456",
        "Order #230456",
        "order no. 230456",
        "order number: 230456",
        "order id: #230456",
    ],
)
def test_order_numbers_are_recognised_however_they_are_written(wording: str) -> None:
    found = ORDER_NUMBER.search(f"Can {wording} still be refunded?")
    assert found is not None
    assert found.group(1) == "230456"


@pytest.mark.parametrize("question", ["How many orders in 2025?", "How many orders did we get?"])
def test_a_year_is_not_an_order_number(question: str) -> None:
    assert ORDER_NUMBER.search(question) is None
