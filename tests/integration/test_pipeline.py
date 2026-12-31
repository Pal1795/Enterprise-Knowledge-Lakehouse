"""Silver and gold on the small dataset: repeatable, scored, and checked against the source files."""

import json
from dataclasses import asdict

import duckdb
import pandas as pd
import pytest
from pipeline_runner import PipelineRunner
from pyspark.sql import functions as F  # noqa: N812

from knowledge_lakehouse.ai.chunking import split_policies
from knowledge_lakehouse.ai.sources import read_masked_tickets, read_policy_pages, silver_connection
from knowledge_lakehouse.ai.ticket_labels import TicketLabel
from knowledge_lakehouse.assistant.refund_check import RULES, cited_passages
from knowledge_lakehouse.evaluation.pipeline_accuracy import evaluate
from knowledge_lakehouse.evaluation.ticket_accuracy import score_masking
from knowledge_lakehouse.transforms.pipeline import transform
from knowledge_lakehouse.warehouse.dbt import DbtError, build_gold

pytestmark = pytest.mark.integration

SILVER_TABLES = (
    "customers", "customer_matches", "orders", "order_lines", "returns", "product_snapshots",
    "tickets", "policy_pages", "guidance_sections", "quarantine",
)  # fmt: skip


def silver_content(runner: PipelineRunner) -> dict[str, list[str]]:
    """Rows of every silver table as sorted text, without the columns that name the run."""
    content = {}
    for table in SILVER_TABLES:
        frame = runner.spark.read.format("delta").load(runner.paths.silver(table))
        content[table] = sorted(str(row) for row in frame.drop("_silver_run_id", "silver_run_id").collect())
    return content


def test_silver_is_repeatable_and_handles_every_planted_error(runner: PipelineRunner) -> None:
    runner.prepare_files()
    runner.load_source()
    runner.change_source()
    runner.ingest()

    transform(runner.spark, runner.paths)
    first = silver_content(runner)
    transform(runner.spark, runner.paths)
    assert silver_content(runner) == first

    scores, matching = evaluate(runner.paths)
    assert not [score for score in scores if score.handled < score.planted or score.false_alarms]
    assert matching.precision == 1.0
    assert matching.recall >= 0.85

    assert_text_is_ready_for_the_assistant(runner)
    label_two_tickets(runner)
    build_gold(runner.settings.dbt_project, runner.paths)
    assert_gold_matches_source_files(runner)
    assert_labels_are_counted(runner)
    assert_failed_build_keeps_the_last_good_version(runner)


def assert_text_is_ready_for_the_assistant(runner: PipelineRunner) -> None:
    scores = {score.kind: score for score in score_masking(runner.paths)}
    assert set(scores) == {"name", "email", "phone"}
    assert all(score.planted > 0 and score.still_visible == 0 for score in scores.values()), scores

    with silver_connection(runner.paths) as conn:
        policies = split_policies(read_policy_pages(conn))
    texts = {policy.passage_id: " ".join(policy.text.split()) for policy in policies}
    assert "Opened earbuds, any other reason | Not returnable | None" in texts["POL-001|2.0|2"]
    for version, rules in RULES.items():  # the refund check must say the same as the policy
        policy = " ".join(texts[passage_id] for passage_id in cited_passages(version))
        assert f"{rules.any_reason_days} days" in policy
        assert f"{rules.opened_days} days" in policy
        fee = rules.restocking_fee_percent
        assert (f"{fee}% restocking fee" in policy) == (fee > 0)


def label_two_tickets(runner: PipelineRunner) -> None:
    with silver_connection(runner.paths) as conn:
        tickets = read_masked_tickets(conn)[:2]
    labels = [TicketLabel(ticket.ticket_id, "no_power", "test", "1", "hash") for ticket in tickets]
    runner.paths.ticket_labels.parent.mkdir(parents=True, exist_ok=True)
    runner.paths.ticket_labels.write_text("".join(json.dumps(asdict(label)) + "\n" for label in labels))


def assert_labels_are_counted(runner: PipelineRunner) -> None:
    with duckdb.connect(str(runner.paths.gold), read_only=True) as conn:
        counted = conn.execute("SELECT sum(tickets) FROM mart_product_ticket_topics").fetchall()
        labelled = conn.execute("SELECT count(ticket_topic) FROM fct_tickets").fetchall()
    assert counted == labelled == [(2,)]


def assert_gold_matches_source_files(runner: PipelineRunner) -> None:
    """Recalculate last month's returns from Postgres and the answer key, without Spark or dbt."""
    rows = runner.conn.execute(
        "SELECT r.order_line_id::text, l.order_id::text, l.product_id FROM returns r "
        "JOIN order_lines l USING (order_line_id) WHERE r.requested_at >= '2025-12-01'"
    ).fetchall()
    source = pd.DataFrame(rows, columns=["order_line_id", "order_id", "product_id"])
    key = pd.read_csv(runner.paths.truth / "answer_key.csv", dtype=str)
    bad_orders = key[key["error_type"].isin(["missing_customer_id", "unknown_customer_id"])]["record_id"]
    bad_lines = key[key["source"] == "postgres.order_lines"]["record_id"]
    valid = source[~source["order_id"].isin(bad_orders) & ~source["order_line_id"].isin(bad_lines)]
    expected = valid.groupby("product_id").size().to_dict()

    with duckdb.connect(str(runner.paths.gold), read_only=True) as gold:
        in_gold = gold.execute(
            "SELECT product_id, return_requests FROM mart_monthly_product_activity "
            "WHERE is_latest_full_month AND return_requests > 0"
        ).fetchall()
    assert expected
    assert dict(in_gold) == expected


def assert_failed_build_keeps_the_last_good_version(runner: PipelineRunner) -> None:
    """Break a rule in silver: dbt must refuse it, and the live file must not change."""
    before = runner.paths.gold.read_bytes()
    orders = runner.spark.read.format("delta").load(runner.paths.silver("orders"))
    broken = orders.withColumn("status", F.lit("teleported"))
    broken.write.format("delta").mode("overwrite").save(runner.paths.silver("orders"))
    with pytest.raises(DbtError):
        build_gold(runner.settings.dbt_project, runner.paths)
    assert runner.paths.gold.read_bytes() == before
