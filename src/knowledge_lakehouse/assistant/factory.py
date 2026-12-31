"""Connects the assistant to the real model, index and database."""

from knowledge_lakehouse.ai.ollama import OllamaClient
from knowledge_lakehouse.ai.search_index import SearchIndex
from knowledge_lakehouse.assistant.engine import Assistant
from knowledge_lakehouse.assistant.reporting import ReportingDatabase
from knowledge_lakehouse.core.config import ModelSettings
from knowledge_lakehouse.storage.paths import DataPaths


def build_assistant(paths: DataPaths, models: ModelSettings) -> Assistant:
    client = OllamaClient(models)
    index = SearchIndex(paths.search_index, client, models.embedding_model)
    return Assistant(client, index, ReportingDatabase(paths.gold))
