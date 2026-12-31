from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from knowledge_lakehouse.ai.chunking import Passage
from knowledge_lakehouse.ai.search_index import SearchHit
from knowledge_lakehouse.assistant.engine import NO_ANSWER, Answer
from knowledge_lakehouse.assistant.reporting import QueryResult
from knowledge_lakehouse.evaluation.assistant_accuracy import Question, load_questions, score, states

QUESTIONS = Path(__file__).parents[2] / "evaluation" / "questions.yaml"


def test_the_question_set_is_complete() -> None:
    questions = load_questions(QUESTIONS)
    assert len({q.id for q in questions}) == len({q.question for q in questions}) == len(questions)
    assert len([q for q in questions if q.group == "test"]) >= 30
    assert {q.kind for q in questions} == {"documents", "data", "order", "both", "none"}
    for question in questions:
        assert question.is_answerable == bool(question.mentions or question.sql), question.id


@pytest.mark.parametrize(
    ("text", "value", "expected"),
    [
        ("There were 1,234 orders.", 1234, True),
        ("There were 1,235 orders.", 1234, False),
        ("The rate is 21.7%.", 0.2173, True),
        ("Sales were $63.9.", Decimal("63.92"), True),
        ("Mostly battery drain.", "battery_drain", True),
        ("Mostly poor sound.", "battery_drain", False),
        ("No numbers.", 5, False),
    ],
)
def test_matching_an_expected_value(text: str, value: Any, expected: bool) -> None:
    assert states(text, value) is expected


def test_search_sql_and_answer_are_scored_separately() -> None:
    question = Question("Q", "test", "both", "?", passages=("p1",), mentions=("14|fourteen",), sql="SELECT 1")
    hit = SearchHit(Passage("p1", "", "", "", "policy", "page 1"), 0.9)
    query = QueryResult("SELECT 7", ["orders"], [(7,)])
    right = Answer("7 orders, 14 days", found=True, route="both", searched=[hit], query=query)
    result = score(question, right, (7,), 1.0)
    assert (result.search_ok, result.sql_ok, result.answer_ok) == (True, True, True)

    result = score(question, Answer("7 orders", found=True, route="both", query=query), (7,), 1.0)
    assert (result.search_ok, result.sql_ok, result.answer_ok) == (False, True, False)


def test_a_false_claim_makes_an_answer_wrong() -> None:
    question = Question("Q", "test", "order", "?", mentions=("too late",), avoids=("regardless",))
    assert score(question, Answer("Too late.", True, "order"), (), 1.0).answer_ok
    assert not score(question, Answer("Too late, but regardless...", True, "order"), (), 1.0).answer_ok


def test_declining_is_right_only_for_questions_without_an_answer() -> None:
    unanswerable = Question("Q", "test", "none", "?")
    assert score(unanswerable, NO_ANSWER, (), 1.0).answer_ok
    assert not score(unanswerable, Answer("Sunny", found=True, route="data"), (), 1.0).answer_ok
    assert not score(Question("Q", "test", "documents", "?", mentions=("14",)), NO_ANSWER, (), 1.0).answer_ok
