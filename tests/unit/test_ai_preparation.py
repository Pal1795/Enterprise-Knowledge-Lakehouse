from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from knowledge_lakehouse.ai.chunking import (
    GuidanceSection,
    Passage,
    PolicyPage,
    split_guidance,
    split_policies,
)
from knowledge_lakehouse.ai.masking import mask
from knowledge_lakehouse.ai.ollama import InvalidModelOutputError
from knowledge_lakehouse.ai.search_index import SearchIndex
from knowledge_lakehouse.ai.ticket_labels import MaskedTicket, label_tickets, read_labels
from knowledge_lakehouse.core.config import Settings


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Write to jo.lee+shop@mail.example.com.", "Write to [email]."),
        ("Call +44 20 7946 0958 today", "Call [phone] today"),
        ("Call (555) 010-4477 today", "Call ([phone] today"),
        ("Thanks, JO LEE", "Thanks, [name]"),
        ("Order 48213, 30 days, $1,299.00", "Order 48213, 30 days, $1,299.00"),
        ("The jo leeway stays", "The jo leeway stays"),
    ],
)
def test_masking(text: str, expected: str) -> None:
    assert mask(text, "Jo Lee") == expected


def policy(page: int, text: str, version: str = "2.0", is_current: bool = True) -> PolicyPage:
    return PolicyPage("POL-001", "Returns", version, date(2025, 3, 1), is_current, page, text)


def test_policy_sections_keep_their_page_and_continue_over_page_breaks() -> None:
    passages = split_policies(
        [
            policy(2, "end of two\n3. Third part\nthree"),
            policy(1, "Returns\n1. First part\none\n2. Second part\ntwo"),
        ]
    )
    assert [(p.section, p.location, p.text) for p in passages] == [
        ("1. First part", "page 1", "one"),
        ("2. Second part", "page 1", "two\nend of two"),
        ("3. Third part", "page 2", "three"),
    ]


def test_policy_versions_are_separate_passages() -> None:
    passages = split_policies(
        [policy(1, "1. Windows\nnew"), policy(1, "1. Windows\nold", version="1.0", is_current=False)]
    )
    assert {(p.version, p.is_current, p.text) for p in passages} == {
        ("2.0", True, "new"),
        ("1.0", False, "old"),
    }
    assert len({p.passage_id for p in passages}) == 2


def test_long_guidance_is_split_without_losing_lines() -> None:
    lines = [f"Line {number} " + "x" * 90 for number in range(30)]
    passages = split_guidance([GuidanceSection("https://example.com", "Refunds", "Rules", "\n".join(lines))])
    assert len(passages) > 1
    assert "\n".join(p.text for p in passages).splitlines() == lines


class FakeEmbedder:
    """Counts words from a tiny vocabulary, and records what it was asked to embed."""

    WORDS = ("refund", "leave", "hotel")

    def __init__(self) -> None:
        self.embedded: list[str] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.embedded += texts
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return [float(text.lower().count(word)) + 0.01 for word in self.WORDS]


def passage(passage_id: str, text: str, is_current: bool = True) -> Passage:
    return Passage(passage_id, text, "Title", "Section", "policy", "page 1", "1.0", is_current)


def test_the_index_embeds_only_changes_and_removes_deleted_passages(tmp_path: Path) -> None:
    embedder = FakeEmbedder()
    index = SearchIndex(tmp_path, embedder, "model-a")
    refund, leave, hotel = passage("a", "refund"), passage("b", "leave"), passage("c", "hotel")
    assert index.sync([refund, leave, hotel]) == {"embedded": 3, "unchanged": 0, "removed": 0}
    assert index.sync([refund, leave, hotel]) == {"embedded": 0, "unchanged": 3, "removed": 0}

    changed = replace(leave, text="leave leave")
    assert index.sync([refund, changed]) == {"embedded": 1, "unchanged": 1, "removed": 1}
    assert [hit.passage for hit in index.search("hotel leave", 5)] == [changed, refund]

    assert index.get(["b", "missing", "a"]) == [changed, refund]

    assert SearchIndex(tmp_path, embedder, "model-b").sync([refund, changed])["embedded"] == 2


def test_search_can_leave_out_outdated_policies(tmp_path: Path) -> None:
    index = SearchIndex(tmp_path, FakeEmbedder(), "model")
    index.sync([passage("old", "refund refund", is_current=False), passage("new", "refund")])
    assert [hit.passage.passage_id for hit in index.search("refund", 5, {"is_current": True})] == ["new"]


class FakeLabeller:
    def __init__(self, *replies: dict[str, str] | None) -> None:
        self.settings = Settings.from_env().models
        self.replies = list(replies)
        self.seen: list[str] = []

    def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int = 400
    ) -> dict[str, Any]:
        self.seen.append(user)
        reply = self.replies.pop(0)
        if reply is None:
            raise InvalidModelOutputError("not JSON")
        return reply


def test_tickets_are_labelled_once_and_failures_are_retried(tmp_path: Path) -> None:
    target = tmp_path / "enriched" / "labels.jsonl"
    tickets = [MaskedTicket(f"T{n}", "X200 Speaker", f"text {n}") for n in range(4)]

    first: Any = FakeLabeller({"1": "no_power", "2": "not_a_label"})
    assert label_tickets(tickets, first, target, limit=3) == {"labelled": 1, "failed": 2, "total_labels": 1}

    broken: Any = FakeLabeller(None)
    assert label_tickets(tickets, broken, target, limit=10)["failed"] == 3

    second: Any = FakeLabeller({"1": "poor_sound", "2": "other", "3": "how_to_use"})
    label_tickets(tickets, second, target, limit=10)
    assert second.seen == ["Ticket 1: text 1\n\nTicket 2: text 2\n\nTicket 3: text 3"]

    changed = [replace(tickets[0], text="new text"), *tickets[1:3]]
    third: Any = FakeLabeller({"1": "battery_drain"})
    label_tickets(changed, third, target, limit=10)
    assert {k: v.label for k, v in read_labels(target).items()} == {
        "T0": "battery_drain", "T1": "poor_sound", "T2": "other",
    }  # fmt: skip


def test_tickets_are_sent_in_batches(tmp_path: Path) -> None:
    tickets = [MaskedTicket(f"T{n:02}", "X200 Speaker", f"text {n}") for n in range(12)]
    full_batch = {str(n): "other" for n in range(1, 11)}
    model: Any = FakeLabeller(full_batch, {"1": "no_power", "2": "no_power"})
    label_tickets(tickets, model, tmp_path / "labels.jsonl", limit=12)
    labels = read_labels(tmp_path / "labels.jsonl")
    assert (labels["T09"].label, labels["T10"].label) == ("other", "no_power")
