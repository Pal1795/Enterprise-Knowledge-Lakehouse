"""Decides whether items on an order can be refunded. No model is involved, because the rules are exact.

The limits repeat what the Returns and Refunds Policy says. An integration test checks that they match it.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

POLICY_ID = "POL-001"


@dataclass(frozen=True)
class ReturnRules:
    any_reason_days: int  # faulty or wrong items, and unopened products
    opened_days: int
    restocking_fee_percent: int  # for opened products
    fee_free_countries: frozenset[str]
    no_opened_returns: frozenset[str]  # categories that can't be returned once opened
    sections: tuple[str, ...]  # where the policy says so


RULES = {
    "1.0": ReturnRules(30, 30, 0, frozenset(), frozenset(), ("2", "3")),
    "2.0": ReturnRules(30, 14, 15, frozenset({"UK"}), frozenset({"Earbuds"}), ("2", "3", "4", "5")),
}


@dataclass(frozen=True)
class OrderItem:
    product_name: str
    category: str
    country: str
    order_status: str
    delivered_date: date | None
    policy_version: str
    earlier_return: str | None  # refunded, rejected or None


def cited_passages(version: str) -> list[str]:
    return [f"{POLICY_ID}|{version}|{section}" for section in RULES[version].sections]


def explain_refund(order_id: int, items: Iterable[OrderItem], today: date) -> str:
    """Answer for a whole order. All its items share the order's status, dates and policy version."""
    items = list(items)
    order = items[0]
    if order.order_status == "cancelled":
        return f"Order {order_id} was cancelled, so there is nothing to return."
    if order.delivered_date is None:
        return f"Order {order_id} has not been delivered yet, so its return period has not started."
    days = (today - order.delivered_date).days
    intro = (
        f"Order {order_id} was delivered on {_day(order.delivered_date)}, {days} days before {_day(today)} "
        f"(the latest day in the data). Version {order.policy_version} of the returns policy applies."
    )
    return "\n\n".join([intro, *(_explain_item(item, order.delivered_date, today) for item in items)])


def _explain_item(item: OrderItem, delivered: date, today: date) -> str:
    title = f"**{item.product_name}**"
    if item.earlier_return == "refunded":
        return f"{title}: already refunded."
    if item.earlier_return == "rejected":
        return f"{title}: an earlier return request was rejected."

    rules = RULES[item.policy_version]
    last_day = delivered + timedelta(days=rules.any_reason_days)
    if today > last_day:
        return (
            f"{title}: can no longer be returned. The {rules.any_reason_days}-day limit ended on "
            f"{_day(last_day)}. If it is faulty, use the Warranty Policy."
        )
    lines = [
        f"- Faulty, damaged, not as described or wrong item: yes, full refund until {_day(last_day)}",
        f"- Unopened: yes, full refund until {_day(last_day)}",
        f"- Opened, any other reason: {_opened(item, rules, delivered, today)}",
    ]
    return "\n".join([f"{title}:", "", *lines])


def _opened(item: OrderItem, rules: ReturnRules, delivered: date, today: date) -> str:
    if item.category in rules.no_opened_returns:
        return f"no, opened {item.category.lower()} cannot be returned"
    last_day = delivered + timedelta(days=rules.opened_days)
    if today > last_day:
        return f"no, the {rules.opened_days}-day limit ended on {_day(last_day)}"
    has_fee = rules.restocking_fee_percent > 0 and item.country not in rules.fee_free_countries
    amount = f"refund less a {rules.restocking_fee_percent}% restocking fee" if has_fee else "full refund"
    return f"yes, {amount} until {_day(last_day)}"


def _day(value: date) -> str:
    return f"{value.day} {value:%B %Y}"
