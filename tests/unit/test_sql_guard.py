import duckdb
import pytest

from knowledge_lakehouse.assistant.sql_guard import MAX_ROWS, UnsafeSqlError, check_group_rates, check_sql

TABLES = ["fct_orders", "dim_products"]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) AS orders FROM fct_orders",
        "SELECT date_trunc('month', order_date) AS m, sum(amount) FROM fct_orders GROUP BY 1 ORDER BY 1;",
        "WITH big AS (SELECT * FROM fct_orders WHERE amount > 10) SELECT count(*) FROM big",
        "SELECT CASE WHEN amount > 5 AND amount < 9 THEN 'a' ELSE 'b' END FROM fct_orders",
        "SELECT round(avg(amount), 2), count(DISTINCT order_id) FROM fct_orders WHERE order_date IS NOT NULL",
        "SELECT strftime(order_date, '%Y-%m'), coalesce(amount, 0), amount::INTEGER FROM fct_orders",
        "SELECT order_id, rank() OVER (ORDER BY amount DESC) FROM fct_orders",
        "SELECT sum(amount) / sum(order_id) AS return_rate FROM fct_orders",
        "SELECT extract(year FROM order_date), year(order_date), month(order_date) FROM fct_orders",
        "SELECT date_diff('day', order_date, DATE '2025-01-01') FROM fct_orders",
    ],
)
def test_normal_questions_are_allowed_and_run(sql: str) -> None:
    with duckdb.connect() as conn:
        conn.execute("CREATE TABLE fct_orders (order_id INTEGER, order_date DATE, amount DOUBLE)")
        conn.execute(check_sql(sql, TABLES)).fetchall()


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE fct_orders",
        "DELETE FROM fct_orders",
        "SELECT 1; DROP TABLE fct_orders",
        "ATTACH 'other.duckdb'",
        "COPY fct_orders TO 'out.csv'",
        "PRAGMA database_list",
        "SET enable_external_access = true",
        "SELECT * FROM customers_private",
        "SELECT * FROM main_staging.stg_customers",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM read_csv('/etc/passwd')",
        "SELECT * FROM '/etc/passwd'",
        "SELECT * FROM duckdb_settings()",
        "SELECT getenv('HOME') FROM fct_orders",
        "SELECT (SELECT max(secret) FROM hidden) FROM fct_orders",
        "WITH x AS (SELECT * FROM hidden) SELECT * FROM x",
        "SELECT * FROM fct_orders UNION ALL SELECT * FROM hidden",
        "SELECT category, any_value(order_id) FROM fct_orders GROUP BY category",
        "SELECT avg(return_rate) FROM dim_products",
        "SELECT category, max(p.return_rate) FROM dim_products p GROUP BY category",
        "SELECT sum(share_of_labelled_tickets) FROM dim_products",
        "this is not sql",
        "",
    ],
)
def test_everything_else_is_refused(sql: str) -> None:
    with pytest.raises(UnsafeSqlError):
        check_sql(sql, TABLES)


def test_the_number_of_rows_is_limited() -> None:
    with duckdb.connect() as conn:
        conn.execute("CREATE TABLE fct_orders AS SELECT range AS order_id FROM range(500)")
        rows = conn.execute(check_sql("SELECT * FROM fct_orders LIMIT 400", TABLES)).fetchall()
    assert len(rows) == MAX_ROWS


def test_a_group_rate_must_be_calculated_from_totals() -> None:
    with pytest.raises(UnsafeSqlError):
        check_group_rates("SELECT p.category, m.return_rate AS rate FROM m JOIN p USING (product_id) LIMIT 1")
    check_group_rates(
        "SELECT category, sum(a) / sum(b) AS return_rate FROM m GROUP BY 1 ORDER BY return_rate"
    )
    check_group_rates("WITH x AS (SELECT sum(a) / sum(b) AS return_rate FROM m) SELECT return_rate FROM x")
