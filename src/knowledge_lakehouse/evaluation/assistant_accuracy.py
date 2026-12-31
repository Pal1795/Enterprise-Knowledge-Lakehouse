"""Asks the assistant every evaluation question and scores search, SQL and answers separately."""

import logging
import re
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import yaml

from knowledge_lakehouse.assistant.engine import Answer, Assistant
from knowledge_lakehouse.assistant.grounding import unsupported_numbers

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Question:
    id: str
    group: str
    kind: str
    question: str
    passages: tuple[str, ...] = ()
    mentions: tuple[str, ...] = ()
    avoids: tuple[str, ...] = ()
    sql: str = ""
    expect_found: bool = True

    @property
    def is_answerable(self) -> bool:
        return self.expect_found and self.kind != "none"


@dataclass(frozen=True)
class Result:
    id: str
    group: str
    kind: str
    question: str
    seconds: float
    answer: str
    generated_sql: str
    search_ok: bool | None  # None where the step isn't needed
    sql_ok: bool | None
    answer_ok: bool


def load_questions(path: Path) -> list[Question]:
    return [Question(**entry) for entry in yaml.safe_load(path.read_text("utf-8"))["questions"]]


def evaluate_assistant(assistant: Assistant, questions: list[Question], gold: Path) -> list[Result]:
    with duckdb.connect(str(gold), read_only=True) as conn:
        expected = {q.id: conn.execute(q.sql).fetchone() or () for q in questions if q.sql}
    results = []
    for number, question in enumerate(questions, start=1):
        started = time.perf_counter()
        answer = assistant.answer(question.question)
        seconds = round(time.perf_counter() - started, 1)
        results.append(score(question, answer, expected.get(question.id, ()), seconds))
        logger.info("%d/%d %s: %s", number, len(questions), question.id, _verdict(results[-1]))
    return results


def score(question: Question, answer: Answer, expected: tuple[Any, ...], seconds: float) -> Result:
    if question.is_answerable:
        text = answer.text.lower()
        mentions = all(any(option in text for option in entry.split("|")) for entry in question.mentions)
        mentions = mentions and not any(claim in text for claim in question.avoids)
        answer_ok = answer.found and mentions and all(states(answer.text, value) for value in expected)
    else:
        answer_ok = not answer.found
    table = answer.query.as_text() if answer.query else ""
    return Result(
        id=question.id,
        group=question.group,
        kind=question.kind,
        question=question.question,
        seconds=seconds,
        answer=answer.text,
        generated_sql=answer.query.sql if answer.query else "",
        search_ok=any(hit.passage.passage_id in question.passages for hit in answer.searched)
        if question.passages
        else None,
        sql_ok=all(states(table, value) for value in expected) if question.sql else None,
        answer_ok=answer_ok,
    )


def states(text: str, value: Any) -> bool:
    """Whether the text contains a value, allowing for rounding, percentages and written-out names."""
    if isinstance(value, int | float | Decimal):
        found = re.findall(r"\d[\d,]*(?:\.\d+)?", text)
        return any(not unsupported_numbers(number, str(value)) for number in found)
    return str(value).replace("_", " ").lower() in text.replace("_", " ").lower()


def summarise(results: list[Result]) -> dict[str, str]:
    def share(values: list[bool | None]) -> str:
        known = [value for value in values if value is not None]
        return f"{sum(known)} of {len(known)}"

    return {
        "search": share([r.search_ok for r in results]),
        "sql": share([r.sql_ok for r in results]),
        "answers": share([r.answer_ok for r in results]),
        "median_seconds": str(sorted(r.seconds for r in results)[len(results) // 2]) if results else "",
    }


def _verdict(result: Result) -> str:
    return f"{'correct' if result.answer_ok else 'WRONG'} in {result.seconds}s"
