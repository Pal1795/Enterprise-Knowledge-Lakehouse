"""Read-only access to the gold tables."""

import re
import threading
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cached_property
from pathlib import Path
from typing import Any

import duckdb

from knowledge_lakehouse.assistant.sql_guard import check_group_rates, check_sql, without_limit

TIMEOUT_SECONDS = 10.0
RATE_NAME = re.compile(r"rate|share|percent|pct", re.IGNORECASE)
TIMES_100 = re.compile(r"\*\s*100(?:\.0+)?\b|\b100(?:\.0+)?\s*\*")
# A second barrier behind the SQL check: no files, no network, and no changing these settings.
LOCKED_DOWN: dict[str, str | bool | int | float | list[str]] = {
    "enable_external_access": False,
    "lock_configuration": True,
}

ORDER_FACTS = """
SELECT o.order_id, o.order_date, o.status AS order_status, o.delivered_date,
       p.product_name, p.category, l.line_amount, c.country,
       o.returns_policy_version,
       r.return_status AS earlier_return
FROM fct_orders o
JOIN fct_order_lines l USING (order_id)
JOIN dim_products p USING (product_id)
JOIN dim_customers c ON c.person_id = o.person_id
LEFT JOIN fct_returns r USING (order_line_id)
WHERE o.order_id = ?
ORDER BY l.order_line_id
""".strip()


class NoMatchError(ValueError):
    """The query ran, but its filters matched nothing."""


class SeveralRowsError(ValueError):
    """The question asks for one figure, but the query returns several rows."""


class QueryTimeoutError(RuntimeError):
    """The query took too long and was stopped."""


@dataclass(frozen=True)
class QueryResult:
    sql: str
    columns: list[str]
    rows: list[tuple[Any, ...]]

    def as_text(self) -> str:
        """Compact table for the model to read."""
        lines = [" | ".join(self.columns)]
        lines += [" | ".join(self.display_row(row)) for row in self.rows]
        return "\n".join(lines)

    def display_row(self, row: tuple[Any, ...]) -> list[str]:
        is_percentage = bool(TIMES_100.search(self.sql))
        return [
            _display(column, value, is_percentage=is_percentage)
            for column, value in zip(self.columns, row, strict=True)
        ]


def _display(column: str, value: Any, *, is_percentage: bool) -> str:
    """Rates become percentages here, because the model may copy 0.2173 as 0.2173%.

    Column names can't be trusted: the model may call a value from 0 to 1 a "percent". The SQL shows whether
    it was already multiplied by 100.
    """
    if value is None:
        return ""
    if isinstance(value, float | Decimal) and RATE_NAME.search(column):
        if is_percentage:
            return f"{value:.2f}%"
        if 0 <= value <= 1:
            return f"{value * 100:.2f}%"
    if isinstance(value, float):
        return str(round(value, 4))
    return str(value)


class ReportingDatabase:
    def __init__(self, path: Path) -> None:
        if not path.exists():
            raise FileNotFoundError(f"{path} does not exist. Run `make pipeline` first.")
        self._path = path

    @cached_property
    def tables(self) -> list[str]:
        rows = self._run("SELECT table_name FROM duckdb_tables() WHERE schema_name = 'main' ORDER BY 1").rows
        return [row[0] for row in rows]

    @cached_property
    def data_ends_on(self) -> date:
        """The assistant's "today": the last day in the data."""
        last_day: date = self._run("SELECT max(order_date) FROM fct_orders").rows[0][0]
        return last_day

    @cached_property
    def description(self) -> str:
        """Tables and columns with the descriptions that dbt saved in the database."""
        columns = self._run(
            "SELECT table_name, column_name, data_type, comment FROM duckdb_columns() "
            "WHERE schema_name = 'main' ORDER BY table_name, column_index"
        ).rows
        comments = dict(self._run("SELECT table_name, comment FROM duckdb_tables()").rows)
        lines = []
        for table in self.tables:
            lines.append(f"{table}: {comments.get(table) or ''}")
            lines += [
                f"  {name} {kind.lower()}: {comment or ''}"
                for owner, name, kind, comment in columns
                if owner == table
            ]
        categories = [
            row[0] for row in self._run("SELECT DISTINCT category FROM dim_products ORDER BY 1").rows
        ]
        lines.append(f"Values of category: {', '.join(categories)}")
        return "\n".join(lines)

    def run_checked(self, sql: str, *, one_row: bool = False, about_groups: bool = False) -> QueryResult:
        """Check SQL from the model, then run it. The result keeps the SQL as the model wrote it."""
        checked = check_sql(sql, self.tables)
        if about_groups:
            check_group_rates(sql)
        if one_row:
            rows = self._run(check_sql(without_limit(sql), self.tables)).rows
            if len(rows) > 1:
                raise SeveralRowsError(
                    "The question asks for one figure, but this returns several rows. Add them up with sum() "
                    "or count(*), without GROUP BY or LIMIT."
                )
        result = self._run(checked)
        if all(value is None for row in result.rows for value in row):
            raise NoMatchError(
                "No rows matched. Check the filters against the values in the column descriptions."
            )
        return QueryResult(sql, result.columns, result.rows)

    def order_facts(self, order_id: int) -> QueryResult:
        return self._run(ORDER_FACTS, [order_id])

    def _run(self, sql: str, parameters: list[Any] | None = None) -> QueryResult:
        with duckdb.connect(str(self._path), read_only=True, config=LOCKED_DOWN) as conn:
            timer = threading.Timer(TIMEOUT_SECONDS, conn.interrupt)
            timer.start()
            try:
                cursor = conn.execute(sql, parameters or [])
                rows = cursor.fetchall()
                return QueryResult(sql, [column[0] for column in cursor.description or []], rows)
            except duckdb.InterruptException as error:
                raise QueryTimeoutError(f"The query took more than {TIMEOUT_SECONDS:.0f} seconds.") from error
            finally:
                timer.cancel()
