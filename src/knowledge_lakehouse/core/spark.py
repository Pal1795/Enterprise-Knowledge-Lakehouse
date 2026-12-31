"""Spark session with Delta Lake and the Postgres driver."""

import os
from pathlib import Path

from delta import configure_spark_with_delta_pip
from pyspark.sql import DataFrame, SparkSession

from knowledge_lakehouse.core.config import PostgresSettings, SparkSettings

POSTGRES_DRIVER = "org.postgresql:postgresql:42.7.4"
HOMEBREW_JAVA_HOME = Path("/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home")

SPARK_OPTIONS = {
    "spark.driver.bindAddress": "127.0.0.1",
    "spark.driver.host": "127.0.0.1",
    "spark.sql.shuffle.partitions": "8",  # the default of 200 suits a cluster, not a laptop
    "spark.databricks.delta.snapshotPartitions": "2",  # default 50; our table logs are small
    "spark.sql.session.timeZone": "UTC",
    # Postgres timestamps have no zone; without this, the driver would read them in the Mac's local time.
    "spark.driver.extraJavaOptions": "-Duser.timezone=UTC",
    "spark.ui.enabled": "false",
    "spark.ui.showConsoleProgress": "false",
    "spark.sql.extensions": "io.delta.sql.DeltaSparkSessionExtension",
    "spark.sql.catalog.spark_catalog": "org.apache.spark.sql.delta.catalog.DeltaCatalog",
}


def create_spark_session(app_name: str, settings: SparkSettings) -> SparkSession:
    # Homebrew does not register its Java with macOS, so point Spark at it unless JAVA_HOME is set.
    if "JAVA_HOME" not in os.environ and HOMEBREW_JAVA_HOME.exists():
        os.environ["JAVA_HOME"] = str(HOMEBREW_JAVA_HOME)

    builder = (
        SparkSession.builder.appName(app_name)
        .master(settings.master)
        .config("spark.driver.memory", settings.driver_memory)
    )
    for key, value in SPARK_OPTIONS.items():
        builder = builder.config(key, value)
    spark = configure_spark_with_delta_pip(builder, extra_packages=[POSTGRES_DRIVER]).getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    return spark


def read_postgres(spark: SparkSession, query: str, settings: PostgresSettings) -> DataFrame:
    return (
        spark.read.format("jdbc")
        .option("url", settings.jdbc_url)
        .option("driver", "org.postgresql.Driver")
        .option("user", settings.user)
        .option("password", settings.password)
        .option("query", query)
        .load()
    )
