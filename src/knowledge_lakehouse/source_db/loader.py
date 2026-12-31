"""Loads the first snapshot into Postgres, then applies later changes."""

import logging
from importlib.resources import files
from pathlib import Path

import psycopg
from psycopg import sql

TABLES = {  # table: primary key, parents before children
    "customers": "customer_id",
    "orders": "order_id",
    "order_lines": "order_line_id",
    "returns": "return_id",
}

logger = logging.getLogger(__name__)


def schema_name(size: str) -> str:
    """Each data size has its own Postgres schema, so loading one never replaces the other."""
    return f"sales_{size}"


def create_schema(conn: psycopg.Connection, schema: str) -> None:
    conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))


def load_snapshot(conn: psycopg.Connection, source: Path) -> None:
    """Recreate the tables from the first snapshot. This replaces any existing rows."""
    _require(source / "initial")
    conn.execute(files(__package__).joinpath("schema.sql").read_bytes())
    for table in TABLES:
        rows = _copy_csv(conn, source / "initial" / f"{table}.csv", table)
        logger.info("Loaded %d rows into %s", rows, table)


def apply_changes(conn: psycopg.Connection, source: Path) -> None:
    """Apply inserts, updates and deletes. Running it twice gives the same result as once."""
    _require(source / "changes")
    for table, key in TABLES.items():
        staging = f"staging_{table}"
        conn.execute(
            sql.SQL("CREATE TEMP TABLE {} (LIKE {}) ON COMMIT DROP").format(
                sql.Identifier(staging), sql.Identifier(table)
            )
        )
        rows = _copy_csv(conn, source / "changes" / f"{table}_upserts.csv", staging)
        conn.execute(_upsert_statement(conn, staging, table, key))
        logger.info("Inserted or updated %d rows in %s", rows, table)

    conn.execute("CREATE TEMP TABLE deleted_orders (order_id bigint) ON COMMIT DROP")
    _copy_csv(conn, source / "changes" / "orders_deletes.csv", "deleted_orders")
    deleted = conn.execute("DELETE FROM orders USING deleted_orders d WHERE orders.order_id = d.order_id")
    logger.info("Deleted %d orders and their lines", deleted.rowcount)


def _upsert_statement(conn: psycopg.Connection, staging: str, table: str, key: str) -> sql.Composed:
    query = sql.SQL("SELECT * FROM {} LIMIT 0").format(sql.Identifier(table))
    columns = [column.name for column in conn.execute(query).description or []]
    updates = sql.SQL(", ").join(
        sql.SQL("{0} = EXCLUDED.{0}").format(sql.Identifier(column)) for column in columns if column != key
    )
    return sql.SQL("INSERT INTO {} SELECT * FROM {} ON CONFLICT ({}) DO UPDATE SET {}").format(
        sql.Identifier(table), sql.Identifier(staging), sql.Identifier(key), updates
    )


def _copy_csv(conn: psycopg.Connection, path: Path, table: str) -> int:
    with path.open(encoding="utf-8") as file:
        header = file.readline().strip().split(",")
    statement = sql.SQL("COPY {} ({}) FROM STDIN WITH (FORMAT csv, HEADER true)").format(
        sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, header))
    )
    with conn.cursor() as cursor:
        with cursor.copy(statement) as copy, path.open("rb") as content:
            while block := content.read(1 << 20):
                copy.write(block)
        return cursor.rowcount


def _require(folder: Path) -> None:
    if not folder.is_dir():
        raise FileNotFoundError(f"{folder} does not exist. Run `make generate` for this size first.")
