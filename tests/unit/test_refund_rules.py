from datetime import date

import pytest

from knowledge_lakehouse.generator.refund_rules import ReturnRequest, refund_share

V1, V2 = date(2025, 2, 28), date(2025, 3, 1)


@pytest.mark.parametrize(
    ("order_date", "days", "country", "category", "reason", "opened", "expected"),
    [
        (V1, 30, "US", "Headphones", "changed_mind", True, 1.0),
        (V1, 31, "US", "Headphones", "faulty", True, 0.0),
        (V1, 10, "US", "Earbuds", "changed_mind", True, 1.0),
        (V2, 14, "US", "Headphones", "changed_mind", True, 0.85),
        (V2, 15, "US", "Headphones", "changed_mind", True, 0.0),
        (V2, 14, "UK", "Headphones", "changed_mind", True, 1.0),
        (V2, 15, "UK", "Headphones", "changed_mind", True, 0.0),
        (V2, 5, "UK", "Earbuds", "changed_mind", True, 0.0),
        (V2, 30, "US", "Earbuds", "faulty", True, 1.0),
        (V2, 30, "US", "Speakers", "changed_mind", False, 1.0),
        (V2, 31, "US", "Speakers", "changed_mind", False, 0.0),
    ],
)
def test_refund_share_follows_the_policy(
    order_date: date, days: int, country: str, category: str, reason: str, opened: bool, expected: float
) -> None:
    request = ReturnRequest(order_date, days, country, category, reason, opened)
    assert refund_share(request) == pytest.approx(expected)
