"""Search index in Chroma. Only new or changed passages are embedded again."""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import chromadb
from chromadb.config import Settings as ChromaSettings

from knowledge_lakehouse.ai.chunking import Passage

COLLECTION = "passages"
BATCH_SIZE = 32


class Embedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


@dataclass(frozen=True)
class SearchHit:
    passage: Passage
    similarity: float  # 1 means the same direction, 0 means unrelated


class SearchIndex:
    def __init__(self, folder: Path, embedder: Embedder, model_name: str) -> None:
        self._embedder = embedder
        self._model_name = model_name
        client = chromadb.PersistentClient(str(folder), ChromaSettings(anonymized_telemetry=False))
        self._collection = client.get_or_create_collection(
            COLLECTION, embedding_function=None, configuration={"hnsw": {"space": "cosine"}}
        )

    def sync(self, passages: Sequence[Passage]) -> dict[str, int]:
        """Make the index match `passages`: embed new and changed ones, and remove the rest."""
        wanted = {passage.passage_id: passage for passage in passages}
        if len(wanted) != len(passages):
            raise ValueError("Passage IDs must be unique")
        stored = self._collection.get(include=["metadatas"])
        fingerprints = {
            passage_id: (metadata or {}).get("fingerprint")
            for passage_id, metadata in zip(stored["ids"], stored["metadatas"] or [], strict=True)
        }
        pending = [p for p in wanted.values() if fingerprints.get(p.passage_id) != self._fingerprint(p)]
        for start in range(0, len(pending), BATCH_SIZE):
            batch = pending[start : start + BATCH_SIZE]
            self._collection.upsert(
                ids=[p.passage_id for p in batch],
                documents=[p.text for p in batch],
                embeddings=self._embedder.embed_documents([p.text_to_embed for p in batch]),  # type: ignore[arg-type]
                metadatas=[self._metadata(p) for p in batch],
            )
        removed = sorted(set(fingerprints) - set(wanted))
        if removed:
            self._collection.delete(ids=removed)
        return {"embedded": len(pending), "unchanged": len(wanted) - len(pending), "removed": len(removed)}

    def search(self, question: str, limit: int, where: dict[str, Any] | None = None) -> list[SearchHit]:
        result = self._collection.query(
            query_embeddings=[self._embedder.embed_query(question)],  # type: ignore[arg-type]
            n_results=limit,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        rows = zip(
            result["ids"][0],
            (result["documents"] or [[]])[0],
            (result["metadatas"] or [[]])[0],
            (result["distances"] or [[]])[0],
            strict=True,
        )
        return [
            SearchHit(self._to_passage(passage_id, text, dict(metadata)), 1 - distance)
            for passage_id, text, metadata, distance in rows
        ]

    def get(self, passage_ids: list[str]) -> list[Passage]:
        """Passages by ID, in the order asked for."""
        result = self._collection.get(ids=passage_ids, include=["documents", "metadatas"])
        rows = zip(result["ids"], result["documents"] or [], result["metadatas"] or [], strict=True)
        found = {
            passage_id: self._to_passage(passage_id, text, dict(meta)) for passage_id, text, meta in rows
        }
        return [found[passage_id] for passage_id in passage_ids if passage_id in found]

    def _fingerprint(self, passage: Passage) -> str:
        """Changes when the text, its details or the embedding model change."""
        return hashlib.sha256(f"{self._model_name}\n{passage!r}".encode()).hexdigest()

    def _metadata(self, passage: Passage) -> dict[str, str | bool]:
        return {
            "title": passage.title,
            "section": passage.section,
            "kind": passage.kind,
            "location": passage.location,
            "version": passage.version,
            "is_current": passage.is_current,
            "fingerprint": self._fingerprint(passage),
        }

    @staticmethod
    def _to_passage(passage_id: str, text: str, metadata: dict[str, Any]) -> Passage:
        fields = ("title", "section", "kind", "location", "version", "is_current")
        return Passage(passage_id, text, **{name: metadata[name] for name in fields})
