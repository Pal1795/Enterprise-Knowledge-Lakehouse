"""Loads generated data into a temporary Postgres schema."""

from pathlib import Path

import psycopg
import pytest

from knowledge_lakehouse.generator.pipeline import generate
from knowledge_lakehouse.generator.settings import GeneratorConfig, Size
from knowledge_lakehouse.source_db.loader import TABLES, apply_changes, load_snapshot

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("source_db") / "small"
    generate(GeneratorConfig(size=Size.SMALL), folder)
    return folder / "raw" / "source_db"


def fingerprint(conn: psycopg.Connection) -> dict[str, tuple[int, str]]:
    """Row count and content hash of each table."""
    result = {}
    for table, key in TABLES.items():
        query = f"SELECT count(*), md5(string_agg(t::text, '|' ORDER BY {key})) FROM {table} t"  # noqa: S608
        row = conn.execute(query).fetchone()
        assert row is not None
        result[table] = (row[0], row[1])
    return result


def count_rows(path: Path) -> int:
    return len(path.read_text("utf-8").splitlines()) - 1


def test_load_and_changes_are_repeatable(pg_schema: tuple[psycopg.Connection, str], source: Path) -> None:
    conn, _ = pg_schema
    load_snapshot(conn, source)
    conn.commit()
    first = fingerprint(conn)
    for table in TABLES:
        assert first[table][0] == count_rows(source / "initial" / f"{table}.csv")

    apply_changes(conn, source)
    conn.commit()
    changed = fingerprint(conn)
    assert changed["orders"] != first["orders"]
    deleted = (source / "changes" / "orders_deletes.csv").read_text().split()[1:]
    remaining = conn.execute(
        "SELECT count(*) FROM orders WHERE order_id = ANY(%s)", ([int(i) for i in deleted],)
    )
    assert remaining.fetchone() == (0,)

    apply_changes(conn, source)
    conn.commit()
    assert fingerprint(conn) == changed

    load_snapshot(conn, source)
    conn.commit()
    assert fingerprint(conn) == first


def test_missing_files_give_a_clear_error(pg_schema: tuple[psycopg.Connection, str], tmp_path: Path) -> None:
    conn, _ = pg_schema
    with pytest.raises(FileNotFoundError, match="make generate"):
        load_snapshot(conn, tmp_path)
