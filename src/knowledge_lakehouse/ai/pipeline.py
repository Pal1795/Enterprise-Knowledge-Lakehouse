"""AI preparation steps: label tickets, then build the search index."""

import logging

from knowledge_lakehouse.ai.chunking import split_guidance, split_policies
from knowledge_lakehouse.ai.ollama import OllamaClient
from knowledge_lakehouse.ai.search_index import SearchIndex
from knowledge_lakehouse.ai.sources import (
    read_guidance,
    read_masked_tickets,
    read_policy_pages,
    silver_connection,
    ticket_passages,
)
from knowledge_lakehouse.ai.ticket_labels import label_tickets, read_labels
from knowledge_lakehouse.core.config import ModelSettings
from knowledge_lakehouse.storage.paths import DataPaths

logger = logging.getLogger(__name__)


def label(paths: DataPaths, models: ModelSettings, limit: int) -> None:
    with silver_connection(paths) as conn:
        tickets = read_masked_tickets(conn)
    counts = label_tickets(tickets, OllamaClient(models), paths.ticket_labels, limit)
    logger.info("Tickets: %s", counts)


def build_index(paths: DataPaths, models: ModelSettings) -> None:
    with silver_connection(paths) as conn:
        tickets = read_masked_tickets(conn)
        passages = [
            *split_policies(read_policy_pages(conn)),
            *split_guidance(read_guidance(conn)),
            *ticket_passages(tickets, read_labels(paths.ticket_labels)),
        ]
    index = SearchIndex(paths.search_index, OllamaClient(models), models.embedding_model)
    logger.info("Search index: %s", index.sync(passages))
