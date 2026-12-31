from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pytest

from knowledge_lakehouse.ai.chunking import Passage
from knowledge_lakehouse.ai.search_index import SearchHit
from knowledge_lakehouse.assistant.engine import NOT_FOUND, Assistant
from knowledge_lakehouse.assistant.grounding import unsupported_numbers
from knowledge_lakehouse.assistant.reporting import QueryResult, ReportingDatabase
from knowledge_lakehouse.assistant.totals import asks_about_groups, asks_for_one_figure


@pytest.mark.parametrize(
    ("answer", "evidence", "expected"),
    [
        ("Returns were 1,234 in 30 days.", "1234 | 30", []),
        ("The rate is 21.7%.", "rate\n0.2173", []),
        ("About 64 sales.", "63.92", []),
        ("The fee is 20%.", "a 15% fee", ["20"]),
        ("The X200 Speaker leads.", "no numbers here", []),
    ],
)
def test_numbers_must_come_from_the_evidence(answer: str, evidence: str, expected: list[str]) -> None:
    assert unsupported_numbers(answer, evidence) == expected


class FakeModel:
    """Replies in order, and keeps the prompts it was given."""

    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def chat(self, system: str, user: str, *, max_tokens: int = 400) -> str:
        self.prompts.append(user)
        return str(self.replies.pop(0))

    def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int = 400
    ) -> dict[str, Any]:
        self.prompts.append(user)
        reply: dict[str, Any] = self.replies.pop(0)
        return reply


class FakeSearch:
    def __init__(self, similarity: float = 0.8) -> None:
        self.similarity = similarity
        self.filters: list[dict[str, Any] | None] = []
        self.requested: list[str] = []

    def search(self, question: str, limit: int, where: dict[str, Any] | None = None) -> list[SearchHit]:
        self.filters.append(where)
        text = "Opened headphones: 14 days, 15% fee."
        return [
            SearchHit(
                Passage("p1", text, "Returns", "2. Windows", "policy", "page 1", "2.0"), self.similarity
            )
        ]

    def get(self, passage_ids: list[str]) -> list[Passage]:
        self.requested += passage_ids
        return []


@pytest.fixture
def database(tmp_path: Path) -> ReportingDatabase:
    path = tmp_path / "gold.duckdb"
    with duckdb.connect(str(path)) as conn:
        conn.execute("""
            CREATE TABLE fct_orders AS SELECT * FROM (VALUES
                (50001, 1, DATE '2025-02-01', 'delivered', DATE '2025-02-04', '1.0'),
                (50002, 1, DATE '2025-12-31', 'placed', NULL, '2.0')
            ) t(order_id, person_id, order_date, status, delivered_date, returns_policy_version);
            CREATE TABLE fct_order_lines AS
                SELECT 1 AS order_line_id, 50001 AS order_id, 7 AS product_id, 99.5 AS line_amount;
            CREATE TABLE dim_products AS
                SELECT 7 AS product_id, 'X200 Speaker' AS product_name, 'Speakers' AS category;
            CREATE TABLE dim_customers AS SELECT 1 AS person_id, 'UK' AS country;
            CREATE TABLE fct_returns AS SELECT 1 AS order_line_id, 'approved' AS return_status WHERE false;
            COMMENT ON TABLE fct_orders IS 'One row per order.';
            CREATE SCHEMA main_staging; CREATE TABLE main_staging.stg_secret AS SELECT 1 AS x;
        """)
    return ReportingDatabase(path)


def route(source: str) -> dict[str, Any]:
    return {"source": source}


def reply(text: str, *citations: int, found: bool = True) -> dict[str, Any]:
    return {"found": found, "answer": text, "citations": list(citations)}


def test_document_answers_cite_current_policies_only(database: ReportingDatabase) -> None:
    search = FakeSearch()
    answer = Assistant(
        FakeModel(route("documents"), reply("Within 14 days [1].", 1)), search, database
    ).answer("Refund?")
    assert (answer.found, answer.text) == (True, "Within 14 days.")
    assert [hit.passage.location for hit in answer.citations] == ["page 1"]
    assert search.filters == [{"$and": [{"kind": "policy"}, {"is_current": True}]}]


def test_government_guidance_is_searched_only_when_asked_for(database: ReportingDatabase) -> None:
    search = FakeSearch()
    model = FakeModel(route("documents"), reply("Within 14 days.", 1))
    Assistant(model, search, database).answer("What does GOV.UK say about refunds?")
    assert {"kind": "guidance"} in search.filters


@pytest.mark.parametrize(
    "model_reply",
    [
        reply("Within 14 days."),
        reply("Within 14 days.", 9),
        reply("Within 45 days.", 1),
        reply("", 1, found=False),
    ],
    ids=["no citation", "citation that does not exist", "number that is not in the source", "not found"],
)
def test_unsupported_document_answers_are_withheld(
    model_reply: dict[str, Any], database: ReportingDatabase
) -> None:
    answer = Assistant(FakeModel(route("documents"), model_reply), FakeSearch(), database).answer("Refund?")
    assert not answer.found
    assert "45" not in answer.text


def test_weak_search_results_are_not_given_to_the_model(database: ReportingDatabase) -> None:
    model = FakeModel(route("documents"))
    assert not Assistant(model, FakeSearch(similarity=0.3), database).answer("Moon?").found
    assert len(model.prompts) == 1


def test_an_order_uses_the_policy_version_from_when_it_was_placed(database: ReportingDatabase) -> None:
    search = FakeSearch()
    answer = Assistant(FakeModel(), search, database).answer("Can order #50001 still be refunded?")
    assert answer.found
    assert "**X200 Speaker**: can no longer be returned" in answer.text
    assert search.requested == ["POL-001|1.0|2", "POL-001|1.0|3"]


def test_other_questions_about_an_order_use_the_data(database: ReportingDatabase) -> None:
    sql = {"answerable": True, "sql": "SELECT delivered_date FROM fct_orders WHERE order_id = 50001"}
    model = FakeModel(route("data"), sql, "It was delivered on 2025-02-04.")
    assert Assistant(model, FakeSearch(), database).answer("When was order 50001 delivered?").route == "data"


def test_an_unknown_order_is_reported_without_asking_the_model(database: ReportingDatabase) -> None:
    answer = Assistant(FakeModel(), FakeSearch(), database).answer("Can order 99999 be refunded?")
    assert not answer.found
    assert "99999" in answer.text


def test_policies_are_searched_when_the_data_has_no_answer(database: ReportingDatabase) -> None:
    model = FakeModel(route("data"), {"answerable": False, "sql": ""}, reply("Within 14 days.", 1))
    answer = Assistant(model, FakeSearch(), database).answer("How many days do I have?")
    assert (answer.text, answer.route) == ("Within 14 days.", "documents")


def test_failed_sql_gets_one_more_try(database: ReportingDatabase) -> None:
    model = FakeModel(
        route("data"),
        {"answerable": True, "sql": "SELECT * FROM main_staging.stg_secret"},
        {"answerable": True, "sql": "SELECT count(*) AS orders FROM fct_orders"},
        "There are 2 orders.",
    )
    answer = Assistant(model, FakeSearch(), database).answer("How many orders?")
    assert answer.text == "There are 2 orders."
    assert answer.query is not None
    assert answer.query.rows == [(2,)]
    assert "Not an approved table" in model.prompts[2]


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("How many returns did we get in May?", True),
        ("What were total sales in 2025?", True),
        ("What is the return rate of the X200?", True),
        ("How many returns did each category get?", False),
        ("How many orders came in by month?", False),
        ("Which product had the most returns?", False),
        ("Why are customers returning the X200?", False),
    ],
)
def test_recognising_questions_for_one_figure(question: str, expected: bool) -> None:
    assert asks_for_one_figure(question) is expected


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Which product category has the highest return rate?", True),
        ("Compare the return rates of our brands", True),
        ("Which products in the Speakers category have the highest return rate?", False),
        ("What is the return rate of the X200?", False),
    ],
)
def test_recognising_questions_about_groups(question: str, expected: bool) -> None:
    assert asks_about_groups(question) is expected


@pytest.mark.parametrize(
    "sql", ["SELECT order_id FROM fct_orders", "SELECT order_id FROM fct_orders LIMIT 1"]
)
def test_one_row_of_many_is_not_reported_as_the_total(sql: str, database: ReportingDatabase) -> None:
    single = {"sql": sql, "answerable": True}
    total = {"sql": "SELECT count(*) AS orders FROM fct_orders", "answerable": True}
    model = FakeModel(route("data"), single, total, "There are 2 orders.")
    answer = Assistant(model, FakeSearch(), database).answer("How many orders are there?")
    assert answer.text == "There are 2 orders."
    assert "Add them up" in model.prompts[2]


def test_the_model_sees_all_its_failed_attempts(database: ReportingDatabase) -> None:
    first = {"sql": "SELECT order_id FROM fct_orders", "answerable": True}
    second = {"sql": "SELECT missing_column FROM fct_orders", "answerable": True}
    third = {"sql": "SELECT count(*) AS orders FROM fct_orders", "answerable": True}
    model = FakeModel(route("data"), first, second, third, "There are 2 orders.")
    Assistant(model, FakeSearch(), database).answer("How many orders are there?")
    assert "SELECT order_id" in model.prompts[3]
    assert "missing_column" in model.prompts[3]


def test_no_figure_is_given_if_the_total_keeps_failing(database: ReportingDatabase) -> None:
    single = {"sql": "SELECT order_id FROM fct_orders", "answerable": True}
    model = FakeModel(route("data"), single, single, single, reply("", found=False))
    answer = Assistant(model, FakeSearch(), database).answer("How many orders are there?")
    assert not answer.found


def test_a_wrong_number_is_replaced_by_the_result_itself(database: ReportingDatabase) -> None:
    sql = {"answerable": True, "sql": "SELECT count(*) AS orders FROM fct_orders"}
    answer = Assistant(FakeModel(route("data"), sql, "There are 7."), FakeSearch(), database).answer(
        "How many?"
    )
    assert "| 2 |" in answer.text
    assert "7" not in answer.text


def test_mixed_answers_keep_the_sources_apart(database: ReportingDatabase) -> None:
    sql = {"answerable": True, "sql": "SELECT count(*) AS orders FROM fct_orders"}
    split = {"data_question": "How many orders?", "document_question": "What is the window?"}
    model = FakeModel(route("both"), split, sql, "There are 2 orders.", reply("Within 14 days.", 1))
    answer = Assistant(model, FakeSearch(), database).answer("How many orders, and what is the window?")
    assert answer.text.index("From the data") < answer.text.index("From the documents")
    assert answer.citations
    assert answer.query
    assert "window" not in model.prompts[2]
    assert "How many" not in model.prompts[4]


def test_a_mixed_answer_says_when_one_half_is_missing(database: ReportingDatabase) -> None:
    split = {"data_question": "Stock?", "document_question": "What is the window?"}
    model = FakeModel(route("both"), split, {"sql": "", "answerable": False}, reply("Within 14 days.", 1))
    answer = Assistant(model, FakeSearch(), database).answer("Stock, and the window?")
    assert NOT_FOUND in answer.text
    assert "Within 14 days." in answer.text


def test_rates_are_shown_as_percentages() -> None:
    result = QueryResult("", ["return_rate", "days", "share"], [(0.2173, 1, Decimal("0.5")), (None, 0, 1.0)])
    assert result.as_text().splitlines()[1:] == ["21.73% | 1 | 50.00%", " | 0 | 100.00%"]
    assert unsupported_numbers("The rate is 0.2173%.", result.as_text()) == ["0.2173"]


@pytest.mark.parametrize(
    ("sql", "column", "value", "expected"),
    [
        ("SELECT sum(a) * 100.0 / sum(b)", "return_rate_percent", 7.677576601671309, "7.68%"),
        ("SELECT 100 * sum(a) / sum(b)", "return_rate", 0.5, "0.50%"),
        ("SELECT sum(a) / sum(b)", "return_rate_percent", 0.0768, "7.68%"),
        ("SELECT return_rate", "return_rate", 0.2173, "21.73%"),
        ("SELECT avg(a)", "average", 2.123456789, "2.1235"),
    ],
)
def test_rates_are_read_correctly_whatever_the_column_is_called(
    sql: str, column: str, value: float, expected: str
) -> None:
    assert QueryResult(sql, [column], [(value,)]).as_text().splitlines()[1] == expected


def test_a_query_for_the_wrong_year_is_tried_again(database: ReportingDatabase) -> None:
    every_year = {"sql": "SELECT count(*) AS orders FROM fct_orders", "answerable": True}
    right = {
        "sql": "SELECT count(*) AS n FROM fct_orders WHERE order_date < '2024-05-01'",
        "answerable": True,
    }
    model = FakeModel(route("data"), every_year, right, "There were 0 orders.")
    assert Assistant(model, FakeSearch(), database).answer("How many orders in 2024?").found
    assert "no filter for 2024" in model.prompts[2]


def test_an_empty_total_is_tried_again(database: ReportingDatabase) -> None:
    empty = {"sql": "SELECT sum(order_id) FROM fct_orders WHERE order_id = 1", "answerable": True}
    right = {"sql": "SELECT count(*) AS orders FROM fct_orders", "answerable": True}
    model = FakeModel(route("data"), empty, right, "There are 2 orders.")
    assert Assistant(model, FakeSearch(), database).answer("How many orders?").text == "There are 2 orders."
    assert "No rows matched" in model.prompts[2]


def test_other_questions_are_declined(database: ReportingDatabase) -> None:
    assert not Assistant(FakeModel(route("neither")), FakeSearch(), database).answer("Weather?").found


def test_only_main_tables_are_described(database: ReportingDatabase) -> None:
    assert "One row per order." in database.description
    assert "stg_secret" not in database.description
    assert "Values of category: Speakers" in database.description
    with pytest.raises(duckdb.Error):
        database._run("CREATE TABLE x AS SELECT 1")
    with pytest.raises(duckdb.Error):
        database._run("SELECT * FROM read_csv('/etc/hosts')")


def test_two_people_can_ask_at_the_same_time(database: ReportingDatabase) -> None:
    with ThreadPoolExecutor(4) as pool:
        results = list(
            pool.map(lambda _: database.run_checked("SELECT count(*) FROM fct_orders").rows, range(20))
        )
    assert results == [[(2,)]] * 20
