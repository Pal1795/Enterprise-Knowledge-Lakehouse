"""Checks SQL written by the model before it runs."""

from collections.abc import Collection

import sqlglot
from sqlglot import exp

MAX_ROWS = 50
# Everything a reporting question needs. A function that isn't listed, such as read_csv, is refused.
ALLOWED_FUNCTIONS = frozenset(
    {
        "abs", "avg", "cast", "ceil", "coalesce", "concat", "count", "date_diff", "date_part",
        "date_trunc", "extract", "floor", "greatest", "least", "lower", "max", "median", "min", "month",
        "nullif", "quarter", "rank", "round", "row_number", "strftime", "sum", "trim", "upper", "year",
    }
)  # fmt: skip


# Shares of different totals. Adding or averaging them gives a wrong rate for the group.
RATE_COLUMNS = frozenset({"return_rate", "share_of_labelled_tickets"})


class UnsafeSqlError(ValueError):
    """The query is not a simple read of the approved tables, or it would give a misleading figure."""


def check_sql(sql: str, tables: Collection[str]) -> str:
    """Return the query with a row limit, or raise if it does anything but read approved tables."""
    try:
        statements = [s for s in sqlglot.parse(sql, dialect="duckdb") if s is not None]
    except sqlglot.errors.SqlglotError as error:
        raise UnsafeSqlError(f"The SQL could not be read: {str(error)[:200]}") from error
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise UnsafeSqlError("Only a single SELECT statement is allowed.")
    query = statements[0]

    # Names defined by WITH are allowed as tables, because their own queries are checked too.
    allowed = {name.lower() for name in tables} | {
        cte.alias_or_name.lower() for cte in query.find_all(exp.CTE)
    }
    for table in query.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier) or table.db or table.catalog:
            raise UnsafeSqlError(f"Not an approved table: {table.sql(dialect='duckdb')}")
        if table.name.lower() not in allowed:
            raise UnsafeSqlError(f"Not an approved table: {table.name}")
    for function in query.find_all(exp.Func):
        if isinstance(function, exp.Case | exp.If | exp.And | exp.Or):
            continue  # parts of the language that the parser treats as functions
        name = _function_name(function)
        if name not in ALLOWED_FUNCTIONS:
            raise UnsafeSqlError(f"Not an approved function: {name}")
        if isinstance(function, exp.AggFunc) and not isinstance(function, exp.Count):
            _refuse_rates(function)
    return exp.select("*").from_(query.subquery("result")).limit(MAX_ROWS).sql(dialect="duckdb")


def without_limit(sql: str) -> str:
    """The query without its outer LIMIT, which could hide that it returns more than one row."""
    query = sqlglot.parse_one(sql, dialect="duckdb")
    query.set("limit", None)
    return query.sql(dialect="duckdb")


def check_group_rates(sql: str) -> None:
    """Refuse a product's own rate in an answer about a category or brand."""
    query = sqlglot.parse_one(sql, dialect="duckdb")
    calculated = {
        alias.alias.lower() for alias in query.find_all(exp.Alias) if not isinstance(alias.this, exp.Column)
    }
    for select in query.find_all(exp.Select):
        for item in select.expressions:
            column = item.unalias()
            if isinstance(column, exp.Column) and column.name.lower() in RATE_COLUMNS - calculated:
                raise UnsafeSqlError(_rate_advice(column.name))


def _rate_advice(column: str) -> str:
    return (
        f"{column} belongs to a single row. For a group, calculate the rate from its totals with GROUP BY, "
        "such as sum(return_requests) / sum(lines_sold) AS return_rate."
    )


def _refuse_rates(function: exp.AggFunc) -> None:
    for column in function.find_all(exp.Column):
        if column.name.lower() in RATE_COLUMNS:
            raise UnsafeSqlError(_rate_advice(column.name))


def _function_name(function: exp.Func) -> str:
    """The name as DuckDB writes it. The parser uses its own names, such as TimestampTrunc."""
    if isinstance(function, exp.Anonymous):
        return str(function.this).lower()
    return function.sql(dialect="duckdb").split("(", maxsplit=1)[0].strip().lower()
