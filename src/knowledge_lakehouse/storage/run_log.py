"""Records every pipeline step in the `pipeline_runs` Delta table, including failed ones."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from pyspark.sql import SparkSession

SCHEMA = (
    "run_id string, step string, status string, started_at timestamp, finished_at timestamp, "
    "counts map<string, bigint>, error string"
)

logger = logging.getLogger(__name__)


@dataclass
class Step:
    """Filled in by the step while it runs."""

    counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class RunLog:
    spark: SparkSession
    path: str
    run_id: str = field(default_factory=lambda: uuid4().hex[:12])

    @contextmanager
    def step(self, name: str) -> Iterator[Step]:
        step, started_at = Step(), datetime.now(UTC)
        try:
            yield step
        except Exception as error:
            self._write(name, "failed", started_at, step, f"{type(error).__name__}: {error}"[:1000])
            logger.error("%s failed", name)
            raise
        self._write(name, "succeeded", started_at, step, None)
        logger.info("%s: %s", name, ", ".join(f"{key}={value}" for key, value in step.counts.items()))

    def _write(self, name: str, status: str, started_at: datetime, step: Step, error: str | None) -> None:
        row = (self.run_id, name, status, started_at, datetime.now(UTC), step.counts, error)
        self.spark.createDataFrame([row], SCHEMA).coalesce(1).write.format("delta").mode("append").save(
            self.path
        )
