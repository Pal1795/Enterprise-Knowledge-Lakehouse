"""Reads the clean text the AI steps need from silver. Uses DuckDB, so Spark isn't running beside a model."""

from collections.abc import Iterator
from contextlib import contextmanager

import duckdb

from knowledge_lakehouse.ai.chunking import GuidanceSection, Passage, PolicyPage
from knowledge_lakehouse.ai.masking import mask
from knowledge_lakehouse.ai.ticket_labels import MaskedTicket, TicketLabel
from knowledge_lakehouse.storage.paths import DataPaths


@contextmanager
def silver_connection(paths: DataPaths) -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect() as conn:
        conn.execute("INSTALL delta; LOAD delta")
        for table in (
            "policy_pages",
            "guidance_sections",
            "tickets",
            "product_snapshots",
            "returns",
            "order_lines",
        ):
            conn.execute(f"CREATE VIEW {table} AS SELECT * FROM delta_scan('{paths.silver(table)}')")  # noqa: S608
        yield conn


def read_policy_pages(conn: duckdb.DuckDBPyConnection) -> list[PolicyPage]:
    rows = conn.execute(
        "SELECT policy_id, title, version, effective_from, is_current, page, text FROM policy_pages"
    ).fetchall()
    return [PolicyPage(*row) for row in rows]


def read_guidance(conn: duckdb.DuckDBPyConnection) -> list[GuidanceSection]:
    rows = conn.execute(
        "SELECT url, title, section, text FROM guidance_sections ORDER BY url, position"
    ).fetchall()
    return [GuidanceSection(*row) for row in rows]


def read_masked_tickets(conn: duckdb.DuckDBPyConnection) -> list[MaskedTicket]:
    """Tickets without personal data. Products with the most returns come first, as they matter most."""
    rows = conn.execute(
        """
        WITH names AS (SELECT product_id, arg_max(product_name, snapshot_month) AS name
                       FROM product_snapshots GROUP BY product_id),
        returned AS (SELECT product_id, count(*) AS returns
                     FROM returns JOIN order_lines USING (order_line_id) GROUP BY product_id)
        SELECT t.ticket_id, n.name, t.body, t.customer_name
        FROM tickets t JOIN names n USING (product_id) LEFT JOIN returned r USING (product_id)
        ORDER BY coalesce(r.returns, 0) DESC, t.product_id, t.ticket_id
        """
    ).fetchall()
    return [MaskedTicket(ticket_id, product, mask(body, name)) for ticket_id, product, body, name in rows]


def ticket_passages(tickets: list[MaskedTicket], labels: dict[str, TicketLabel]) -> list[Passage]:
    return [
        Passage(
            passage_id=f"ticket|{ticket.ticket_id}",
            text=ticket.text,
            title=ticket.product_name,
            section=labels[ticket.ticket_id].label.replace("_", " "),
            kind="ticket",
            location=ticket.ticket_id,
        )
        for ticket in tickets
        if ticket.ticket_id in labels
    ]
