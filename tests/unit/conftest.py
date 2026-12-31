from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import pytest

from knowledge_lakehouse.generator.pipeline import generate
from knowledge_lakehouse.generator.settings import GeneratorConfig, Size


@dataclass(frozen=True)
class Generated:
    config: GeneratorConfig
    folder: Path

    def csv(self, path: str) -> pd.DataFrame:
        """Every value as text, exactly as written."""
        return pd.read_csv(self.folder / path, dtype=str, keep_default_na=False)

    def key(self, source: str, error_type: str) -> pd.DataFrame:
        key = self.csv("truth/answer_key.csv")
        return key[(key["source"] == source) & (key["error_type"] == error_type)]


@pytest.fixture(scope="session")
def generated(tmp_path_factory: pytest.TempPathFactory) -> Generated:
    config = GeneratorConfig(size=Size.SMALL)
    folder = tmp_path_factory.mktemp("generated") / "small"
    generate(config, folder)
    return Generated(config, folder)
