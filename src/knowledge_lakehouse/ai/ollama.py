"""Small client for the local Ollama server. Nothing is sent outside this computer."""

import json
from dataclasses import dataclass
from typing import Any

import requests

from knowledge_lakehouse.core.config import ModelSettings


class ModelUnavailableError(RuntimeError):
    """Ollama is not running, or a model has not been downloaded."""


class InvalidModelOutputError(RuntimeError):
    """The model did not return the requested structure."""


@dataclass(frozen=True)
class OllamaClient:
    settings: ModelSettings

    def chat(self, system: str, user: str, *, max_tokens: int = 400) -> str:
        return self._chat(system, user, max_tokens, None)

    def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int = 400
    ) -> dict[str, Any]:
        """Ask for an answer that follows a JSON schema."""
        text = self._chat(system, user, max_tokens, schema)
        try:
            result = json.loads(text)
        except json.JSONDecodeError as error:
            raise InvalidModelOutputError(f"Expected JSON but got: {text[:200]}") from error
        if not isinstance(result, dict):
            raise InvalidModelOutputError(f"Expected a JSON object but got: {text[:200]}")
        return result

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([f"search_document: {text}" for text in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._embed([f"search_query: {text}"])[0]

    def _chat(self, system: str, user: str, max_tokens: int, schema: dict[str, Any] | None) -> str:
        body: dict[str, Any] = {
            "model": self.settings.chat_model,
            "stream": False,
            "think": False,
            "keep_alive": "10m",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"temperature": 0, "seed": 1, "num_ctx": 8192, "num_predict": max_tokens}
            | self._processor_options(),
        }
        if schema:
            body["format"] = schema
        content: str = self._post("chat", body)["message"]["content"]
        return content.strip()

    def _embed(self, texts: list[str]) -> list[list[float]]:
        body = {
            "model": self.settings.embedding_model,
            "input": texts,
            "truncate": False,
            "options": self._processor_options(),
        }
        embeddings: list[list[float]] = self._post("embed", body)["embeddings"]
        return embeddings

    def _processor_options(self) -> dict[str, int]:
        return {} if self.settings.use_gpu else {"num_gpu": 0}

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = requests.post(
                f"{self.settings.url}/api/{path}", json=body, timeout=self.settings.timeout_seconds
            )
        except requests.Timeout as error:
            raise ModelUnavailableError(
                f"{body['model']} took longer than {self.settings.timeout_seconds} seconds."
            ) from error
        except requests.ConnectionError as error:
            raise ModelUnavailableError("Ollama is not running. Start it with `ollama serve`.") from error
        if response.status_code == requests.codes.not_found:
            raise ModelUnavailableError(f"Run `ollama pull {body['model']}` first.")
        if not response.ok:
            raise ModelUnavailableError(f"Ollama error {response.status_code}: {response.text[:200]}")
        result: dict[str, Any] = response.json()
        return result
