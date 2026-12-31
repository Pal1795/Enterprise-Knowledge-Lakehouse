from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from knowledge_lakehouse.ai.chunking import Passage
from knowledge_lakehouse.ai.ollama import ModelUnavailableError
from knowledge_lakehouse.ai.search_index import SearchHit
from knowledge_lakehouse.app import chat_page
from knowledge_lakehouse.assistant.engine import Answer
from knowledge_lakehouse.assistant.reporting import QueryResult

SCRIPT = "from knowledge_lakehouse.app.chat_page import main; main()"


class FakeAssistant:
    def answer(self, question: str) -> Answer:
        if "broken" in question:
            raise ModelUnavailableError("Ollama is not running.")
        passage = Passage("p", "Policy words.", "Returns Policy", "2. Windows", "policy", "page 1", "2.0")
        query = QueryResult("SELECT 1 AS n", ["n"], [(1,)])
        return Answer(f"Reply to: {question}", True, "both", [SearchHit(passage, 0.9)], query=query)


@pytest.fixture
def page(monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.setattr(chat_page, "load_assistant", lambda size: FakeAssistant())
    return AppTest.from_string(SCRIPT, default_timeout=20).run()


def test_answers_show_their_sources_and_stay_in_the_history(page: AppTest) -> None:
    page.chat_input[0].set_value("First?").run()
    page.chat_input[0].set_value("Second?").run()
    text = [element.value for element in page.markdown]
    assert "Reply to: First?" in text
    assert "Reply to: Second?" in text
    assert "**Returns Policy**, version 2.0, 2. Windows (page 1)" in text
    assert page.code[0].value == "SELECT 1 AS n"
    assert not page.exception


def test_an_example_question_can_be_clicked(page: AppTest) -> None:
    page.sidebar.button[0].click().run()
    assert f"Reply to: {chat_page.EXAMPLES[0]}" in [element.value for element in page.markdown]


def test_a_stopped_model_gives_a_clear_message(page: AppTest) -> None:
    page.chat_input[0].set_value("broken").run()
    assert "Something went wrong: Ollama is not running." in [element.value for element in page.markdown]
    assert not page.exception


def test_the_page_can_be_run_as_a_script() -> None:
    assert Path(chat_page.__file__).read_text("utf-8").rstrip().endswith("main()")
