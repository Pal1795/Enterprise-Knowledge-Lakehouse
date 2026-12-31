"""Where each dataset lives on disk. Small and full data never share a folder."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DataPaths:
    root: Path
    size: str

    @property
    def generated(self) -> Path:
        return self.root / "generated" / self.size

    @property
    def raw(self) -> Path:
        """Source files the pipeline may read. The answer key sits beside this folder, not in it."""
        return self.generated / "raw"

    @property
    def truth(self) -> Path:
        """Expected results. For tests and evaluation only."""
        return self.generated / "truth"

    @property
    def web_pages(self) -> Path:
        return self.root / "web_pages"

    @property
    def lakehouse(self) -> Path:
        return self.root / "lakehouse" / self.size

    @property
    def reports(self) -> Path:
        return self.root / "reports" / self.size

    def bronze(self, table: str) -> str:
        return str(self.lakehouse / "bronze" / table)

    def silver(self, table: str) -> str:
        return str(self.lakehouse / "silver" / table)

    @property
    def gold(self) -> Path:
        return self.lakehouse / "gold.duckdb"

    @property
    def dbt_output(self) -> Path:
        return self.lakehouse / "dbt"

    @property
    def search_index(self) -> Path:
        return self.lakehouse / "search_index"

    @property
    def ticket_labels(self) -> Path:
        return self.lakehouse / "enriched" / "ticket_labels.jsonl"

    @property
    def run_log(self) -> str:
        return str(self.lakehouse / "pipeline_runs")
