"""Checks that a query covers the year or month named in the question."""

import calendar
import re

import sqlglot
from sqlglot import exp

YEAR = re.compile(r"\b(20\d\d)\b")
MONTHS = {name.lower(): number for number, name in enumerate(calendar.month_name) if name}
# A month needs a year or a word such as "in" beside it, because "may" and "march" are also ordinary words.
MONTH = re.compile(
    rf"\b(?:in|during|for|of|since|from|until)\s+({'|'.join(MONTHS)})\b|\b({'|'.join(MONTHS)})\s+20\d\d\b",
    re.IGNORECASE,
)
LATEST_MONTH = "is_latest_full_month"


class WrongPeriodError(ValueError):
    """The query does not cover the period the question asks about."""


def check_period(question: str, sql: str) -> None:
    """Raise if the SQL ignores a year or month in the question, or narrows a whole year to one month."""
    years = set(YEAR.findall(question))
    months = {MONTHS[(match[1] or match[2]).lower()] for match in MONTH.finditer(question)}
    if not years and not months:
        return
    query = sqlglot.parse_one(sql, dialect="duckdb")
    values = [literal.name.lower() for literal in query.find_all(exp.Literal)]
    for year in sorted(years):
        if not any(re.search(rf"\b{year}\b", value) for value in values):
            raise WrongPeriodError(
                f"The question is about {year}, but the query has no filter for {year}. {_year_filter(year)}"
            )
    for month in sorted(months):
        if not any(_names_month(value, month) for value in values):
            name = calendar.month_name[month]
            raise WrongPeriodError(f"The question is about {name}, but the query has no filter for {name}.")
    if years and not months and _covers_one_month(query, years):
        raise WrongPeriodError(
            f"The question is about all of {' and '.join(sorted(years))}, but the query covers one month. "
            f"{_year_filter(min(years))}"
        )


def _year_filter(year: str) -> str:
    return (
        f"Filter the date column of the table: date_column >= DATE '{year}-01-01' "
        f"AND date_column < DATE '{int(year) + 1}-01-01'."
    )


def _names_month(value: str, month: int) -> bool:
    """Whether a value such as 2025-10-01, 10 or October 2025 names the month."""
    dated = re.match(r"\d{4}-(\d{2})", value)
    if dated:
        return int(dated[1]) == month
    return value == str(month) or calendar.month_name[month].lower() in value


def _covers_one_month(query: exp.Expr, years: set[str]) -> bool:
    if any(column.name.lower() == LATEST_MONTH for column in query.find_all(exp.Column)):
        return True
    for equal in query.find_all(exp.EQ):
        dates = [literal.name for literal in equal.find_all(exp.Literal) if literal.name[:4] in years]
        by_year = "year" in equal.sql(dialect="duckdb").lower()
        if any(re.match(r"\d{4}-\d{2}", value) for value in dates) and not by_year:
            return True
    return False
