"""Decides where to look, gathers evidence, and writes an answer with its sources."""

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import duckdb

from knowledge_lakehouse.ai.chunking import Passage
from knowledge_lakehouse.ai.ollama import InvalidModelOutputError
from knowledge_lakehouse.ai.search_index import SearchHit
from knowledge_lakehouse.assistant import prompts
from knowledge_lakehouse.assistant.grounding import unsupported_numbers
from knowledge_lakehouse.assistant.periods import WrongPeriodError, check_period
from knowledge_lakehouse.assistant.refund_check import OrderItem, cited_passages, explain_refund
from knowledge_lakehouse.assistant.reporting import (
    NoMatchError,
    QueryResult,
    QueryTimeoutError,
    ReportingDatabase,
    SeveralRowsError,
)
from knowledge_lakehouse.assistant.sql_guard import UnsafeSqlError
from knowledge_lakehouse.assistant.totals import asks_about_groups, asks_for_one_figure

NOT_FOUND = "I couldn't find the answer in the company's policies or data."
ORDER_NUMBER = re.compile(r"\border\s*(?:id|number|num\.?|no\.?)?\s*[:#]?\s*#?(\d{4,9})\b", re.IGNORECASE)
GUIDANCE_WORDS = re.compile(r"\bgov(?:\.uk|ernment)\b|\blaws?\b|\blegal(?:ly)?\b|\bguidance\b", re.IGNORECASE)
PASSAGE_NUMBER = re.compile(r"\s*\[\d+\]")  # sources are listed separately
REFUND_WORDS = re.compile(r"refund|return|send(?:ing)? .*back|money back", re.IGNORECASE)
MIN_SIMILARITY = 0.55  # passages below this are treated as unrelated
POLICY_PASSAGES = 6
GUIDANCE_PASSAGES = 3
SQL_ATTEMPTS = 3
# Problems the model can fix if it is told what went wrong.
SQL_ERRORS = (
    UnsafeSqlError, SeveralRowsError, NoMatchError, WrongPeriodError, QueryTimeoutError, duckdb.Error,
)  # fmt: skip


logger = logging.getLogger(__name__)


class ChatModel(Protocol):
    def chat(self, system: str, user: str, *, max_tokens: int = 400) -> str: ...

    def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int = 400
    ) -> dict[str, Any]: ...


class PassageSearch(Protocol):
    def search(self, question: str, limit: int, where: dict[str, Any] | None = None) -> list[SearchHit]: ...

    def get(self, passage_ids: list[str]) -> list[Passage]: ...


@dataclass(frozen=True)
class Answer:
    text: str
    found: bool
    route: str
    citations: list[SearchHit] = field(default_factory=list)
    searched: list[SearchHit] = field(default_factory=list)  # everything the search returned
    query: QueryResult | None = None


NO_ANSWER = Answer(NOT_FOUND, found=False, route="neither")


class Assistant:
    def __init__(self, model: ChatModel, index: PassageSearch, database: ReportingDatabase) -> None:
        self._model = model
        self._index = index
        self._database = database

    def answer(self, question: str) -> Answer:
        order = ORDER_NUMBER.search(question)
        if order and REFUND_WORDS.search(question):
            return self._answer_about_refund(int(order[1]))
        choice = self._model.chat_json(prompts.ROUTER, question, prompts.ROUTER_SCHEMA, max_tokens=40)
        source = choice.get("source")
        with_guidance = bool(GUIDANCE_WORDS.search(question))
        if source == "documents":
            return self._answer_from_documents(question, with_guidance)
        if source == "data":
            answer = self._answer_from_data(question)
            # The model sometimes picks the wrong source, so check the policies before giving up.
            return answer if answer.found else self._answer_from_documents(question, with_guidance)
        if source == "both":
            return self._answer_from_both(question, with_guidance)
        return NO_ANSWER

    def _answer_from_both(self, question: str, with_guidance: bool) -> Answer:
        """Give each source only its own half, so that neither comments on the other's."""
        parts = self._model.chat_json(prompts.SPLITTER, question, prompts.SPLITTER_SCHEMA, max_tokens=120)
        return _combine(
            self._answer_from_data(parts.get("data_question") or question),
            self._answer_from_documents(parts.get("document_question") or question, with_guidance),
        )

    def _answer_from_documents(self, question: str, with_guidance: bool) -> Answer:
        current_policies = {"$and": [{"kind": "policy"}, {"is_current": True}]}
        hits = self._index.search(question, POLICY_PASSAGES, current_policies)
        if with_guidance:
            hits += self._index.search(question, GUIDANCE_PASSAGES, {"kind": "guidance"})
        relevant = [hit for hit in hits if hit.similarity >= MIN_SIMILARITY]
        if not relevant:
            return Answer(NOT_FOUND, found=False, route="documents", searched=hits)
        prompt = f"{_number_passages(relevant)}\n\nQuestion: {question}"
        instructions = prompts.COMPARISON_ANSWER if with_guidance else prompts.DOCUMENT_ANSWER
        return self._cited_answer(instructions, prompt, relevant)

    def _answer_about_refund(self, order_id: int) -> Answer:
        """Look the order up with fixed SQL and apply the policy version from when it was placed."""
        facts = self._database.order_facts(order_id)
        if not facts.rows:
            text = f"I couldn't find order {order_id}. It may not exist, or its details may be incomplete."
            return Answer(text, found=False, route="order", query=facts)
        rows = [dict(zip(facts.columns, row, strict=True)) for row in facts.rows]
        items = [
            OrderItem(
                product_name=row["product_name"],
                category=row["category"],
                country=row["country"],
                order_status=row["order_status"],
                delivered_date=row["delivered_date"],
                policy_version=row["returns_policy_version"],
                earlier_return=row["earlier_return"],
            )
            for row in rows
        ]
        text = explain_refund(order_id, items, self._database.data_ends_on)
        rules = [SearchHit(p, 1.0) for p in self._index.get(cited_passages(items[0].policy_version))]
        return Answer(text, found=True, route="order", citations=rules, searched=rules, query=facts)

    def _cited_answer(self, instructions: str, prompt: str, hits: list[SearchHit]) -> Answer:
        """Ask for an answer with citations. One without a valid citation counts as not found."""
        result = self._model.chat_json(instructions, prompt, prompts.DOCUMENT_SCHEMA)
        numbers = dict.fromkeys(result.get("citations") or [])
        cited = [hits[number - 1] for number in numbers if 1 <= number <= len(hits)]
        text = PASSAGE_NUMBER.sub("", str(result.get("answer") or "")).strip()
        unknown = unsupported_numbers(text, prompt)
        if not (result.get("found") and cited and text) or unknown:
            logger.warning(
                "Answer withheld: found=%s, cited=%d, unknown numbers=%s, text=%s",
                result.get("found"), len(cited), unknown, text[:300],
            )  # fmt: skip
            return Answer(NOT_FOUND, found=False, route="documents", searched=hits)
        return Answer(text, found=True, route="documents", citations=cited, searched=hits)

    def _answer_from_data(self, question: str) -> Answer:
        result = self._query(question)
        if result is None or not result.rows:
            return Answer(NOT_FOUND, found=False, route="data", query=result)
        evidence = f"Question: {question}\n\nResult:\n{result.as_text()}"
        text = self._model.chat(prompts.DATA_ANSWER, evidence, max_tokens=200)
        if not text or unsupported_numbers(text, evidence):
            text = "Here is the result:\n\n" + _markdown_table(result)
        return Answer(text, found=True, route="data", query=result)

    def _query(self, question: str) -> QueryResult | None:
        """Have the model write SQL. If it fails, show the model the error and let it try again."""
        instructions = prompts.sql_instructions(self._database.description, str(self._database.data_ends_on))
        prompt = f"Question: {question}"
        for _ in range(SQL_ATTEMPTS):
            try:
                reply = self._model.chat_json(instructions, prompt, prompts.SQL_SCHEMA)
                sql = str(reply.get("sql") or "").strip()
                if not reply.get("answerable") or not sql:
                    return None
                result = self._database.run_checked(
                    sql, one_row=asks_for_one_figure(question), about_groups=asks_about_groups(question)
                )
                check_period(question, sql)
                return result
            except InvalidModelOutputError as error:
                prompt += f"\n\nYour reply was not valid JSON: {error}"
            except SQL_ERRORS as error:
                logger.warning("SQL from the model failed: %s | %s", str(error)[:300], " ".join(sql.split()))
                # Keep earlier attempts in the prompt, or the model may go back to its first mistake.
                prompt += (
                    f"\n\nThis SQL was wrong:\n{sql}\nReason: {str(error)[:300]}\nWrite a different query."
                )
        return None


def _combine(data: Answer, documents: Answer) -> Answer:
    """Keep the two sources apart, and say so if one of them had no answer."""
    text = f"**From the data**\n\n{data.text}\n\n**From the documents**\n\n{documents.text}"
    found = data.found or documents.found
    return Answer(
        text if found else NOT_FOUND,
        found=found,
        route="both",
        citations=documents.citations,
        searched=documents.searched,
        query=data.query,
    )


def _number_passages(hits: list[SearchHit]) -> str:
    return "\n\n".join(
        f"[{number}] {hit.passage.title}, {hit.passage.section}\n{hit.passage.text}"
        for number, hit in enumerate(hits, start=1)
    )


def _markdown_table(result: QueryResult) -> str:
    rows = [result.columns, ["---"] * len(result.columns), *map(result.display_row, result.rows[:10])]
    return "\n".join("| " + " | ".join(row) + " |" for row in rows)
