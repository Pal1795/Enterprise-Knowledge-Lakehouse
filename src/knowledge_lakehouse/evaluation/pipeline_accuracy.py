"""Compares the silver tables with the answer key.

Reads Delta through DuckDB rather than Spark, so the check doesn't rely on the code it is checking.
"""

import json
from dataclasses import asdict, dataclass

import duckdb

from knowledge_lakehouse.storage.paths import DataPaths

QUARANTINE_REASONS = {  # (source, error type) to the silver table where the row should be rejected
    ("postgres.orders", "missing_customer_id"): "orders",
    ("postgres.orders", "unknown_customer_id"): "orders",
    ("postgres.order_lines", "unknown_product_id"): "order_lines",
    ("csv.products", "ambiguous_date"): "product_snapshots",
    ("json.tickets", "ambiguous_date"): "tickets",
    ("json.tickets", "missing_customer_id"): "tickets",
    ("json.tickets", "unknown_product_id"): "tickets",
}
SILVER_TABLES = (
    "customers", "customer_matches", "orders", "order_lines", "returns", "product_snapshots",
    "tickets", "policy_pages", "quarantine",
)  # fmt: skip

# How the answer key identifies a product row, such as 2024-03:P0012.
SNAPSHOT_ID = "strftime(snapshot_month, '%Y-%m') || ':' || product_id"


@dataclass(frozen=True)
class Score:
    source: str
    error_type: str
    planted: int
    handled: int
    false_alarms: int | None = None  # None where a false alarm has no clear meaning


@dataclass(frozen=True)
class MatchingScore:
    true_pairs: int
    found_pairs: int
    correct_pairs: int
    true_pairs_for_review: int
    pairs_for_review: int

    @property
    def precision(self) -> float:
        return self.correct_pairs / self.found_pairs if self.found_pairs else 0.0

    @property
    def recall(self) -> float:
        return self.correct_pairs / self.true_pairs if self.true_pairs else 0.0


def evaluate(paths: DataPaths) -> tuple[list[Score], MatchingScore]:
    with duckdb.connect() as conn:
        conn.execute("INSTALL delta; LOAD delta")
        conn.execute("SET TimeZone = 'UTC'")
        for table in SILVER_TABLES:
            conn.execute(f"CREATE VIEW {table} AS SELECT * FROM delta_scan('{paths.silver(table)}')")
        conn.execute(
            "CREATE TABLE answer_key AS "
            f"FROM read_csv('{paths.truth / 'answer_key.csv'}', all_varchar = true)"
        )
        scores = [
            *(_score_quarantine(conn, *error, table) for error, table in QUARANTINE_REASONS.items()),
            *_score_repairs(conn),
            *_score_duplicates(conn),
            *_score_source_changes(conn),
            _score_policy_versions(conn),
        ]
        return sorted(scores, key=lambda s: (s.source, s.error_type)), _score_matching(conn)


def _score_quarantine(conn: duckdb.DuckDBPyConnection, source: str, error_type: str, table: str) -> Score:
    row = _one_row(
        conn,
        """
        WITH planted AS (SELECT record_id FROM answer_key WHERE source = $1 AND error_type = $2),
        caught AS (SELECT record_id FROM quarantine WHERE table_name = $3 AND reason = $2)
        SELECT (SELECT count(*) FROM planted),
               (SELECT count(*) FROM planted WHERE record_id IN (FROM caught)),
               (SELECT count(*) FROM caught WHERE record_id NOT IN (FROM planted))
        """,
        [source, error_type, table],
    )
    return Score(source, error_type, *row)


def _score_repairs(conn: duckdb.DuckDBPyConnection) -> list[Score]:
    """Dates and amounts that should have been repaired to their original value."""
    repaired = {
        (
            "csv.products",
            "mixed_date_format",
        ): f"SELECT {SNAPSHOT_ID}, launch_date::varchar AS value FROM product_snapshots",
        (
            "csv.products",
            "amount_format",
        ): f"SELECT {SNAPSHOT_ID}, list_price::varchar AS value FROM product_snapshots",
        ("json.tickets", "mixed_date_format"): "SELECT ticket_id, created_at::date::varchar FROM tickets",
    }
    scores = []
    for (source, error_type), query in repaired.items():
        row = _one_row(
            conn,
            f"""
            WITH silver(record_id, value) AS ({query})
            SELECT count(DISTINCT k.record_id),
                   count(DISTINCT k.record_id) FILTER (s.value = split_part(k.original_value, 'T', 1))
            FROM answer_key k LEFT JOIN silver s USING (record_id)
            WHERE k.source = $1 AND k.error_type = $2
            """,
            [source, error_type],
        )
        scores.append(Score(source, error_type, *row))
    row = _one_row(
        conn,
        """
        SELECT 1, (count(*) > 0 AND count(list_price) = count(*))::int
        FROM product_snapshots
        WHERE strftime(snapshot_month, '%Y-%m') >=
              (SELECT record_id FROM answer_key WHERE error_type = 'column_renamed')
        """,
    )
    return [*scores, Score("csv.products", "column_renamed", *row)]


def _score_duplicates(conn: duckdb.DuckDBPyConnection) -> list[Score]:
    """A repeated row should appear exactly once in silver."""
    ids = {
        "csv.products": f"SELECT {SNAPSHOT_ID} FROM product_snapshots",
        "json.tickets": "SELECT ticket_id FROM tickets",
    }
    scores = []
    for source, query in ids.items():
        row = _one_row(
            conn,
            f"""
            WITH silver(record_id) AS ({query}),
            counted AS (SELECT record_id, count(*) AS copies FROM silver GROUP BY record_id)
            SELECT count(*), count(*) FILTER (copies = 1)
            FROM answer_key LEFT JOIN counted USING (record_id)
            WHERE source = $1 AND error_type = 'exact_duplicate'
            """,
            [source],
        )
        scores.append(Score(source, "exact_duplicate", *row))
    return scores


def _score_source_changes(conn: duckdb.DuckDBPyConnection) -> list[Score]:
    updated = _one_row(
        conn,
        """
        SELECT count(*), count(*) FILTER (
            o.status = k.changed_value
            -- An order that also has a bad customer ID is rightly in quarantine, with its new status.
            OR json_extract_string(q.record, '$.status') = k.changed_value)
        FROM answer_key k
        LEFT JOIN orders o ON o.order_id::varchar = k.record_id
        LEFT JOIN quarantine q ON q.table_name = 'orders' AND q.record_id = k.record_id
        WHERE k.error_type = 'order_updated_after_load'
        """,
    )
    deleted = _one_row(
        conn,
        """
        SELECT count(*), count(*) FILTER (
            k.record_id NOT IN (SELECT order_id::varchar FROM orders)
            AND k.record_id NOT IN (SELECT record_id FROM quarantine WHERE table_name = 'orders'))
        FROM answer_key k WHERE k.error_type = 'order_deleted_after_load'
        """,
    )
    source = "postgres.orders"
    return [
        Score(source, "order_updated_after_load", *updated),
        Score(source, "order_deleted_after_load", *deleted),
    ]


def _score_policy_versions(conn: duckdb.DuckDBPyConnection) -> Score:
    row = _one_row(
        conn,
        """
        WITH outdated AS (SELECT record_id || '.pdf' AS file FROM answer_key WHERE source = 'pdf.policies'),
        files AS (
            SELECT _source AS file, bool_or(is_current) AS is_current FROM policy_pages GROUP BY _source)
        SELECT (SELECT count(*) FROM outdated),
               count(*) FILTER (NOT is_current AND file IN (FROM outdated)),
               count(*) FILTER (NOT is_current AND file NOT IN (FROM outdated))
        FROM files
        """,
    )
    return Score("pdf.policies", "outdated_policy_version", *row)


def _score_matching(conn: duckdb.DuckDBPyConnection) -> MatchingScore:
    """Counts pairs by final `person_id`, so records linked through a third one are included."""
    row = _one_row(
        conn,
        """
        WITH truth AS (
            SELECT least(original_value::bigint, record_id::bigint) AS a,
                   greatest(original_value::bigint, record_id::bigint) AS b
            FROM answer_key WHERE error_type = 'duplicate_customer'),
        found AS (
            SELECT x.customer_id AS a, y.customer_id AS b
            FROM customers x JOIN customers y ON x.person_id = y.person_id AND x.customer_id < y.customer_id),
        review AS (
            SELECT customer_id AS a, other_customer_id AS b FROM customer_matches WHERE decision = 'review')
        SELECT (SELECT count(*) FROM truth),
               (SELECT count(*) FROM found),
               (SELECT count(*) FROM found JOIN truth USING (a, b)),
               (SELECT count(*) FROM review JOIN truth USING (a, b)),
               (SELECT count(*) FROM review)
        """,
    )
    return MatchingScore(*row)


def _one_row(
    conn: duckdb.DuckDBPyConnection, query: str, parameters: list[str] | None = None
) -> tuple[int, ...]:
    row = conn.execute(query, parameters or []).fetchone()
    if row is None:
        raise RuntimeError("The query returned no rows")
    return row


def format_report(scores: list[Score], matching: MatchingScore, size: str) -> str:
    lines = [
        f"# Pipeline accuracy: {size} data",
        "",
        "Measured against the planted errors in the answer key. The data is made up, so expect lower",
        "results on real data.",
        "",
        "| Source | Error | Planted | Handled | False alarms |",
        "|---|---|---:|---:|---:|",
    ]
    for s in scores:
        alarms = "n/a" if s.false_alarms is None else f"{s.false_alarms:,}"
        lines.append(f"| {s.source} | {s.error_type} | {s.planted:,} | {s.handled:,} | {alarms} |")
    lines += [
        "",
        "## Customer matching",
        "",
        "| Measure | Result |",
        "|---|---:|",
        f"| Pairs that are really the same person | {matching.true_pairs:,} |",
        f"| Pairs merged | {matching.found_pairs:,} |",
        f"| Merged correctly | {matching.correct_pairs:,} |",
        f"| Precision (merges that were right) | {matching.precision:.1%} |",
        f"| Recall (real pairs that were merged) | {matching.recall:.1%} |",
        f"| Pairs sent to review | {matching.pairs_for_review:,} |",
        f"| Of those, really the same person | {matching.true_pairs_for_review:,} |",
    ]
    return "\n".join(lines) + "\n"


def write_report(paths: DataPaths) -> str:
    scores, matching = evaluate(paths)
    report = format_report(scores, matching, paths.size)
    paths.reports.mkdir(parents=True, exist_ok=True)
    (paths.reports / "pipeline_accuracy.md").write_text(report, encoding="utf-8")
    details = {"scores": [asdict(s) for s in scores], "customer_matching": asdict(matching)}
    (paths.reports / "pipeline_accuracy.json").write_text(
        json.dumps(details, indent=2) + "\n", encoding="utf-8"
    )
    return report
