"""Command line entry point: `lakehouse <command>`."""

import argparse
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from pyspark.sql import SparkSession

from knowledge_lakehouse.ai.pipeline import build_index, label
from knowledge_lakehouse.assistant.factory import build_assistant
from knowledge_lakehouse.core.config import Settings
from knowledge_lakehouse.core.log import configure_logging
from knowledge_lakehouse.core.postgres import connect
from knowledge_lakehouse.core.spark import create_spark_session
from knowledge_lakehouse.evaluation import assistant_report
from knowledge_lakehouse.evaluation.assistant_accuracy import (
    evaluate_assistant,
    load_questions,
)
from knowledge_lakehouse.evaluation.pipeline_accuracy import write_report
from knowledge_lakehouse.generator.pipeline import generate
from knowledge_lakehouse.generator.settings import GeneratorConfig, Size
from knowledge_lakehouse.ingestion.pipeline import ingest
from knowledge_lakehouse.ingestion.web import download_pages
from knowledge_lakehouse.source_db.loader import apply_changes, create_schema, load_snapshot, schema_name
from knowledge_lakehouse.storage.paths import DataPaths
from knowledge_lakehouse.transforms.pipeline import transform
from knowledge_lakehouse.warehouse.dbt import build_gold, generate_docs

Command = Callable[[argparse.Namespace, Settings, DataPaths], None]


def main(argv: Sequence[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    configure_logging()
    settings = Settings.from_env()
    run: Command = args.run
    run(args, settings, DataPaths(settings.data_dir, args.size))


def _generate(args: argparse.Namespace, settings: Settings, paths: DataPaths) -> None:
    generate(GeneratorConfig(size=Size(args.size)), paths.generated)


def _source_db(args: argparse.Namespace, settings: Settings, paths: DataPaths) -> None:
    schema = schema_name(args.size)
    step = {"load": load_snapshot, "apply-changes": apply_changes}[args.action]
    with connect(settings.postgres, schema) as conn:
        create_schema(conn, schema)
        step(conn, paths.raw / "source_db")


def _ingest(args: argparse.Namespace, settings: Settings, paths: DataPaths) -> None:
    download_pages(paths.web_pages, refresh=args.refresh_web)
    with _spark("ingest", settings) as spark:
        ingest(spark, paths, settings.postgres, schema_name(args.size))


def _transform(args: argparse.Namespace, settings: Settings, paths: DataPaths) -> None:
    with _spark("transform", settings) as spark:
        transform(spark, paths)


def _gold(args: argparse.Namespace, settings: Settings, paths: DataPaths) -> None:
    build_gold(settings.dbt_project, paths)


def _docs(args: argparse.Namespace, settings: Settings, paths: DataPaths) -> None:
    print(f"Documentation: {generate_docs(settings.dbt_project, paths)}")


def _label(args: argparse.Namespace, settings: Settings, paths: DataPaths) -> None:
    label(paths, settings.models, args.limit)


def _index(args: argparse.Namespace, settings: Settings, paths: DataPaths) -> None:
    build_index(paths, settings.models)


def _evaluate(args: argparse.Namespace, settings: Settings, paths: DataPaths) -> None:
    print(write_report(paths))


def _evaluate_assistant(args: argparse.Namespace, settings: Settings, paths: DataPaths) -> None:
    questions = [q for q in load_questions(args.questions) if args.group in (q.group, "all")]
    results = evaluate_assistant(build_assistant(paths, settings.models), questions, paths.gold)
    print(assistant_report.write_report(results, paths, settings.models))


@contextmanager
def _spark(name: str, settings: Settings) -> Iterator[SparkSession]:
    spark = create_spark_session(name, settings.spark)
    try:
        yield spark
    finally:
        spark.stop()


def _parser() -> argparse.ArgumentParser:
    size = argparse.ArgumentParser(add_help=False)
    size.add_argument("--size", choices=[s.value for s in Size], default=Size.SMALL.value)

    parser = argparse.ArgumentParser(prog="lakehouse", description="Enterprise Knowledge Lakehouse")
    commands = parser.add_subparsers(required=True)

    def add(name: str, run: Command, description: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, parents=[size], help=description)
        command.set_defaults(run=run)
        return command

    add("generate", _generate, "create the made-up company data")
    source_db = add("source-db", _source_db, "fill the Postgres sales system")
    source_db.add_argument("action", choices=["load", "apply-changes"])
    ingest_command = add("ingest", _ingest, "load all sources into bronze")
    ingest_command.add_argument("--refresh-web", action="store_true", help="download the web pages again")
    add("transform", _transform, "build the silver tables")
    add("gold", _gold, "build and test the gold tables with dbt")
    add("docs", _docs, "create the dbt documentation page")
    label_command = add("label", _label, "label what support tickets are about")
    label_command.add_argument("--limit", type=int, default=600, help="most tickets to label in this run")
    add("index", _index, "update the search index")
    add("evaluate", _evaluate, "score the silver tables against the answer key")
    assistant = add("evaluate-assistant", _evaluate_assistant, "ask the evaluation questions and score them")
    assistant.add_argument("--group", choices=["practice", "test", "all"], default="all")
    assistant.add_argument("--questions", type=Path, default=Path("evaluation/questions.yaml"))
    return parser


if __name__ == "__main__":
    main()
