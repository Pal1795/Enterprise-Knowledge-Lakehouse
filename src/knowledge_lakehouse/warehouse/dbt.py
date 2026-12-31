"""Builds, tests and documents the gold tables with dbt."""

import os
import subprocess
import sys
from pathlib import Path

from knowledge_lakehouse.storage.paths import DataPaths


class DbtError(RuntimeError):
    """dbt reported a failed model or test."""


def build_gold(project: Path, paths: DataPaths) -> None:
    """Build and test gold in a separate file, and replace the live one only if everything passes."""
    # The file keeps its name because DuckDB uses it as the database name inside saved views.
    candidate = paths.dbt_output / paths.gold.name
    candidate.unlink(missing_ok=True)
    _run_dbt(project, paths, candidate, "build")
    candidate.replace(paths.gold)


def generate_docs(project: Path, paths: DataPaths) -> Path:
    """Create a single-page description of the gold tables and how they depend on each other."""
    _run_dbt(project, paths, paths.gold, "docs", "generate", "--static")
    return paths.dbt_output / "target" / "static_index.html"


def _run_dbt(project: Path, paths: DataPaths, database: Path, *command: str) -> None:
    if not (project / "dbt_project.yml").exists():
        raise FileNotFoundError(f"No dbt project in {project}. Run this from the repository folder.")
    paths.dbt_output.mkdir(parents=True, exist_ok=True)
    paths.ticket_labels.parent.mkdir(parents=True, exist_ok=True)
    paths.ticket_labels.touch()  # dbt can read an empty file, but not a missing one
    options = {
        "--project-dir": project,
        "--profiles-dir": project,
        "--target-path": paths.dbt_output / "target",
        "--log-path": paths.dbt_output / "logs",
    }
    dbt = Path(sys.executable).with_name("dbt")
    result = subprocess.run(  # noqa: S603 - fixed program and arguments
        [str(dbt), *command, *(str(part) for option in options.items() for part in option)],
        env={
            **os.environ,
            "LAKEHOUSE_SILVER_DIR": str(paths.lakehouse / "silver"),
            "LAKEHOUSE_GOLD_PATH": str(database),
            "LAKEHOUSE_LABELS_FILE": str(paths.ticket_labels),
        },
        check=False,
    )
    if result.returncode:
        raise DbtError(f"dbt {' '.join(command)} failed. The messages above say which model or test.")
