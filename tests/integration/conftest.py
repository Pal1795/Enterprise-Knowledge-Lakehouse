import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from pipeline_runner import PipelineRunner
from pyspark.sql import SparkSession

from knowledge_lakehouse.core.config import Settings
from knowledge_lakehouse.core.postgres import connect
from knowledge_lakehouse.core.spark import create_spark_session
from knowledge_lakehouse.source_db.loader import create_schema
from knowledge_lakehouse.storage.paths import DataPaths


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings.from_env()


@pytest.fixture(scope="session")
def spark(settings: Settings) -> Iterator[SparkSession]:
    session = create_spark_session("tests", settings.spark)
    yield session
    session.stop()


@pytest.fixture
def pg_schema(settings: Settings) -> Iterator[tuple[psycopg.Connection, str]]:
    """A connection using a temporary schema, so tests never touch loaded company data."""
    schema = f"test_{uuid.uuid4().hex[:8]}"
    with connect(settings.postgres, schema) as conn:
        create_schema(conn, schema)
        conn.commit()
        try:
            yield conn, schema
        finally:
            conn.rollback()
            conn.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
def runner(
    spark: SparkSession, settings: Settings, pg_schema: tuple[psycopg.Connection, str], tmp_path: Path
) -> PipelineRunner:
    conn, schema = pg_schema
    return PipelineRunner(spark, DataPaths(tmp_path, "small"), settings, conn, schema)
