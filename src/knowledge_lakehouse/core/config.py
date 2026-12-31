"""Runtime settings, read from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Self


@dataclass(frozen=True)
class PostgresSettings:
    host: str
    port: int
    database: str
    user: str
    password: str

    @property
    def jdbc_url(self) -> str:
        return f"jdbc:postgresql://{self.host}:{self.port}/{self.database}"


@dataclass(frozen=True)
class SparkSettings:
    master: str
    driver_memory: str


@dataclass(frozen=True)
class ModelSettings:
    url: str
    chat_model: str
    embedding_model: str
    timeout_seconds: int
    use_gpu: bool


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    dbt_project: Path
    postgres: PostgresSettings
    spark: SparkSettings
    models: ModelSettings

    @classmethod
    def from_env(cls) -> Self:
        env = os.environ.get
        return cls(
            data_dir=Path(env("LAKEHOUSE_DATA_DIR", "data")).resolve(),
            dbt_project=Path(env("LAKEHOUSE_DBT_PROJECT", "warehouse")).resolve(),
            postgres=PostgresSettings(
                host=env("LAKEHOUSE_PG_HOST", "127.0.0.1"),
                port=int(env("LAKEHOUSE_PG_PORT", "5433")),
                database=env("LAKEHOUSE_PG_DATABASE", "shop"),
                user=env("LAKEHOUSE_PG_USER", "shop"),
                password=env("LAKEHOUSE_PG_PASSWORD", "shop"),
            ),
            spark=SparkSettings(
                master=env("LAKEHOUSE_SPARK_MASTER", "local[6]"),
                driver_memory=env("LAKEHOUSE_SPARK_DRIVER_MEMORY", "4g"),
            ),
            models=ModelSettings(
                url=env("LAKEHOUSE_OLLAMA_URL", "http://127.0.0.1:11434"),
                chat_model=env("LAKEHOUSE_CHAT_MODEL", "qwen3.5:4b-q4_K_M"),
                embedding_model=env("LAKEHOUSE_EMBEDDING_MODEL", "nomic-embed-text"),
                timeout_seconds=int(env("LAKEHOUSE_MODEL_TIMEOUT", "180")),
                use_gpu=env("LAKEHOUSE_MODEL_USE_GPU", "true").lower() == "true",
            ),
        )
