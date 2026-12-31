"""Loads source files into bronze. Each file is loaded once, unless its content changes."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from delta.tables import DeltaTable
from pyspark.sql import SparkSession
from pyspark.sql import functions as F  # noqa: N812

Record = dict[str, str | None]


@dataclass(frozen=True)
class FileSource:
    name: str
    pattern: str
    columns: tuple[str, ...]
    parse: Callable[[Path], list[Record]]
    mirrors_folder: bool = False  # also drop rows of files that are no longer in the folder
    parser_version: int = 1  # raise it when the parser changes, so unchanged files are read again


def load_files(
    spark: SparkSession, source: FileSource, folder: Path, target: str, run_id: str
) -> dict[str, int]:
    """Load new and changed files. All values stay as text; silver decides what they mean."""
    checksums = {
        path.name: _checksum(path, source.parser_version) for path in sorted(folder.glob(source.pattern))
    }
    if not checksums:
        raise FileNotFoundError(f"No {source.pattern} files in {folder}")
    loaded = _loaded_checksums(spark, target)
    pending = [name for name, checksum in checksums.items() if loaded.get(name) != checksum]
    removed = sorted(set(loaded) - set(checksums)) if source.mirrors_folder else []

    rows = [
        (*(record[column] for column in source.columns), name, number, checksums[name])
        for name in pending
        for number, record in enumerate(source.parse(folder / name), start=1)
    ]
    if rows or removed:
        _replace_files(spark, source, rows, [*pending, *removed], target, run_id, is_new_table=not loaded)
    return {
        "files_loaded": len(pending),
        "files_unchanged": len(checksums) - len(pending),
        "files_removed": len(removed),
        "rows_loaded": len(rows),
    }


def _replace_files(
    spark: SparkSession,
    source: FileSource,
    rows: list[tuple[str | int | None, ...]],
    names: list[str],
    target: str,
    run_id: str,
    *,
    is_new_table: bool,
) -> None:
    """Swap all rows of the named files in one transaction, so a failure can't leave half a file."""
    text_columns = ", ".join(f"{column} string" for column in source.columns)
    frame = (
        spark.createDataFrame(rows, f"{text_columns}, _source string, _source_row int, _checksum string")
        .withColumn("_run_id", F.lit(run_id))
        .withColumn("_loaded_at", F.current_timestamp())
        .coalesce(1)
    )
    writer = frame.write.format("delta").mode("overwrite")
    if not is_new_table:
        quoted = ", ".join("'" + name.replace("'", "''") + "'" for name in names)
        # Rows of removed files have no replacement, so Delta simply deletes them.
        writer = writer.option("replaceWhere", f"_source IN ({quoted})")
    writer.save(target)


def _loaded_checksums(spark: SparkSession, target: str) -> dict[str, str]:
    if not DeltaTable.isDeltaTable(spark, target):
        return {}
    rows = spark.read.format("delta").load(target).select("_source", "_checksum").distinct().collect()
    return {row["_source"]: row["_checksum"] for row in rows}


def _checksum(path: Path, parser_version: int) -> str:
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    return checksum if parser_version == 1 else f"{checksum}-v{parser_version}"
