"""Labels what each ticket is about, using the local model.

Labels are saved with the model and label version that produced them. A ticket is labelled again only if
its text, the model or the labels change, so an interrupted run continues where it stopped.
"""

import hashlib
import json
import logging
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from importlib.resources import files
from pathlib import Path

import yaml

from knowledge_lakehouse.ai.ollama import InvalidModelOutputError, OllamaClient

BATCH_SIZE = 10  # the instructions are read once per batch instead of once per ticket

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MaskedTicket:
    ticket_id: str
    product_name: str
    text: str


@dataclass(frozen=True)
class TicketLabel:
    ticket_id: str
    label: str
    model: str
    labels_version: str
    text_hash: str


@dataclass(frozen=True)
class LabelGuide:
    version: str
    labels: dict[str, str]

    @property
    def instructions(self) -> str:
        options = "\n".join(f"- {name}: {meaning}" for name, meaning in self.labels.items())
        return f"You sort customer support tickets. Pick the one label that fits each ticket best.\n{options}"


def load_label_guide() -> LabelGuide:
    return LabelGuide(**yaml.safe_load(files(__package__).joinpath("labels.yaml").read_text("utf-8")))


def label_tickets(
    tickets: Sequence[MaskedTicket], client: OllamaClient, target: Path, limit: int
) -> dict[str, int]:
    """Label up to `limit` tickets that have no up-to-date label yet, in the order given."""
    guide = load_label_guide()
    model = client.settings.chat_model
    current = {ticket.ticket_id: _hash(ticket.text) for ticket in tickets}
    labels = {
        ticket_id: label
        for ticket_id, label in read_labels(target).items()
        if (label.text_hash, label.model, label.labels_version)
        == (current.get(ticket_id), model, guide.version)
    }
    pending = [ticket for ticket in tickets if ticket.ticket_id not in labels][:limit]
    failed = 0
    for start in range(0, len(pending), BATCH_SIZE):
        batch = pending[start : start + BATCH_SIZE]
        for ticket, label in zip(batch, _choose_labels(batch, guide, client), strict=True):
            if label is None:
                failed += 1
            else:
                labels[ticket.ticket_id] = TicketLabel(
                    ticket.ticket_id, label, model, guide.version, current[ticket.ticket_id]
                )
        _write_labels(labels, target)
        logger.info("Labelled %d of %d tickets", start + len(batch), len(pending))
    _write_labels(labels, target)
    return {"labelled": len(pending) - failed, "failed": failed, "total_labels": len(labels)}


def _choose_labels(
    batch: Sequence[MaskedTicket], guide: LabelGuide, client: OllamaClient
) -> list[str | None]:
    """One label for each ticket, or None where the model gave no valid one."""
    numbers = [str(number) for number in range(1, len(batch) + 1)]
    schema = {
        "type": "object",
        "properties": {number: {"type": "string", "enum": list(guide.labels)} for number in numbers},
        "required": numbers,
    }
    tickets = "\n\n".join(f"Ticket {number}: {t.text}" for number, t in zip(numbers, batch, strict=True))
    try:
        reply = client.chat_json(guide.instructions, tickets, schema, max_tokens=20 * len(batch))
    except InvalidModelOutputError:
        return [None] * len(batch)
    return [reply[number] if reply.get(number) in guide.labels else None for number in numbers]


def read_labels(path: Path) -> dict[str, TicketLabel]:
    if not path.exists():
        return {}
    labels = [TicketLabel(**json.loads(line)) for line in path.read_text("utf-8").splitlines()]
    return {label.ticket_id: label for label in labels}


def _write_labels(labels: dict[str, TicketLabel], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.write_text(
        "".join(json.dumps(asdict(labels[ticket_id])) + "\n" for ticket_id in sorted(labels)),
        encoding="utf-8",
    )
    partial.replace(path)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]
