"""Runs pipeline steps against a temporary Postgres schema and folder."""

from collections.abc import Callable
from dataclasses import dataclass

import psycopg
from pyspark.sql import SparkSession

from knowledge_lakehouse.core.config import Settings
from knowledge_lakehouse.generator.pipeline import generate
from knowledge_lakehouse.generator.settings import GeneratorConfig, Size
from knowledge_lakehouse.ingestion.pipeline import ingest
from knowledge_lakehouse.source_db.loader import apply_changes, load_snapshot
from knowledge_lakehouse.storage.paths import DataPaths

GUIDANCE_PAGE = """<html><head><link rel="canonical" href="https://example.org/guide"></head><body><main>
<h1>Sample</h1><div class="gem-c-govspeak"><p>Made-up guidance for tests.</p></div></main></body></html>"""


@dataclass(frozen=True)
class PipelineRunner:
    spark: SparkSession
    paths: DataPaths
    settings: Settings
    conn: psycopg.Connection
    schema: str

    def prepare_files(self) -> None:
        generate(GeneratorConfig(size=Size.SMALL), self.paths.generated)
        self.paths.web_pages.mkdir()
        (self.paths.web_pages / "guide.html").write_text(GUIDANCE_PAGE)

    def load_source(self) -> None:
        self._change_source(load_snapshot)

    def change_source(self) -> None:
        self._change_source(apply_changes)

    def ingest(self) -> dict[str, dict[str, int]]:
        """Load bronze and return the counts logged by this run."""
        ingest(self.spark, self.paths, self.settings.postgres, self.schema)
        runs = self.spark.read.format("delta").load(self.paths.run_log)
        latest = runs.orderBy("started_at", ascending=False).first()
        assert latest is not None
        rows = runs.where(runs["run_id"] == latest["run_id"]).collect()
        assert all(row["status"] == "succeeded" for row in rows)
        return {row["step"]: row["counts"] for row in rows}

    def _change_source(self, step: Callable[..., None]) -> None:
        step(self.conn, self.paths.raw / "source_db")
        self.conn.commit()
