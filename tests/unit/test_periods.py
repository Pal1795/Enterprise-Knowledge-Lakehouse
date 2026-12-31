import pytest

from knowledge_lakehouse.assistant.periods import WrongPeriodError, check_period


@pytest.mark.parametrize(
    ("question", "condition"),
    [
        ("Refunds in 2025?", "d >= DATE '2025-01-01' AND d < DATE '2026-01-01'"),
        ("Refunds in 2025?", "year(d) = 2025"),
        ("Refunds in 2025?", "date_trunc('year', d) = DATE '2025-01-01'"),
        ("Refunds in October 2025?", "month_start = DATE '2025-10-01'"),
        ("Refunds in October 2025?", "year(d) = 2025 AND month(d) = 10"),
        ("Refunds in October 2025?", "strftime(d, '%B %Y') = 'October 2025'"),
        ("Refunds in October 2025?", "d BETWEEN '2025-10-01' AND '2025-10-31'"),
        ("Refunds in the second quarter of 2025?", "d >= '2025-04-01' AND d < '2025-07-01'"),
        ("Compare 2024 and 2025", "year(d) IN (2024, 2025)"),
        ("Returns last month?", "is_latest_full_month"),
        ("May a customer return this? How many did?", "status = 'refunded'"),
    ],
)
def test_the_right_period_is_accepted(question: str, condition: str) -> None:
    check_period(question, f"SELECT sum(a) FROM t WHERE {condition}")  # noqa: S608 - only parsed, never run


@pytest.mark.parametrize(
    ("question", "condition"),
    [
        ("Refunds in 2025?", "status = 'rejected'"),
        ("Refunds in 2025?", "is_latest_full_month"),
        ("Refunds in 2025?", "month_start = DATE '2025-12-01'"),
        ("Refunds in 2025?", "year(d) = 2024"),
        ("Refunds in October 2025?", "month_start = DATE '2025-12-01'"),
        ("Refunds in October 2025?", "year(d) = 2025"),
        ("Refunds in May?", "year(d) = 2025"),
        ("Compare 2024 and 2025", "year(d) = 2025"),
    ],
)
def test_the_wrong_period_is_refused(question: str, condition: str) -> None:
    with pytest.raises(WrongPeriodError):
        check_period(question, f"SELECT sum(a) AS total_2025 FROM t WHERE {condition}")  # noqa: S608
