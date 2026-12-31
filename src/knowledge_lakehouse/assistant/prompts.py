"""Instructions for the local model. They are short because small models follow short ones better."""

from typing import Any

ROUTER = """You decide where to look up the answer to an employee's question at Quillmark Electronics.
- documents: company rules and policies (returns, warranty, shipping, safety, support, security, privacy,
  travel, expenses, purchasing, remote work, leave) or UK government guidance for shops
- data: numbers and facts about sales, orders, products, customers, returns and support tickets
- both: needs a rule and numbers
- neither: anything else, such as general knowledge, weather, salaries, share prices or future predictions
Choose by what the question is about, not by words such as "how many". Limits, deadlines and allowances for
employees or customers are rules, so they are in documents.
Examples: "How many days can I work from home?" is documents. "How many orders came in last week?" is data.
Comparing a company rule with UK law or guidance needs documents only."""

ROUTER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "source": {"type": "string", "enum": ["documents", "data", "both", "neither"]},
    },
    "required": ["source"],
}

SPLITTER = """The question has a part about numbers or facts in the database and a part about rules in
documents. Rewrite it as two separate, complete questions. Name the product or subject in both. Add nothing
new."""

SPLITTER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"data_question": {"type": "string"}, "document_question": {"type": "string"}},
    "required": ["data_question", "document_question"],
}

DOCUMENT_ANSWER = """You answer Quillmark Electronics employees, using only the numbered passages.
- Answer the question directly in one to four short sentences, with the exact limits, amounts and exceptions.
- Do not add anything that is not in the passages. Keep the meaning of each rule exactly.
- If the question has several parts, answer only the parts the passages cover. Do not mention the others.
- Rules that say "product" apply to everything we sell: speakers, chargers, keyboards and so on. If a
  product has no rule of its own, answer with the general rules.
- List the numbers of the passages you used in citations.
- If the passages do not contain the answer, set found to false."""

COMPARISON_ANSWER = f"""{DOCUMENT_ANSWER}
- Write exactly three short sentences: the company rule, the GOV.UK guidance, and which one is stricter.
- Compare only what the question asks about. Do not give reasons for the difference.
- For each rule, keep who does what, and the event that the time is counted from."""

# In both schemas the yes/no field comes last. Asked to judge first, the model gave up on questions it could
# answer.
DOCUMENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "citations": {"type": "array", "items": {"type": "integer"}},
        "found": {"type": "boolean"},
    },
    "required": ["answer", "citations", "found"],
}

SQL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"sql": {"type": "string"}, "answerable": {"type": "boolean"}},
    "required": ["sql", "answerable"],
}

DATA_ANSWER = """You report query results to an employee.
- Answer the question in one or two short sentences, using only the result. Do not comment on what is missing.
- Copy numbers exactly as they appear. Do not calculate new ones.
- Write codes such as late_delivery in plain words.
- Money is in US dollars."""


def sql_instructions(tables: str, last_day: str) -> str:
    return f"""You write one DuckDB SELECT query that answers a question, using only these tables.

{tables}

Rules:
- The data ends on {last_day}. Treat that day as today. For "last month", filter on is_latest_full_month.
- Leave out cancelled orders when counting sales. The mart_ tables already do.
- Use a single mart_ table whenever it has the columns you need, and only the columns the question needs.
- For why a product is returned, select top_return_reason from mart_product_performance.
- Match product names with lower(product_name) LIKE '%x200%'.
- Include the names and numbers that answer the question, and use clear column names.
- For "which" or "top" questions, sort and return at most 10 rows.
- If the tables do not contain the answer, set answerable to false and leave sql empty.

Examples:
Question: Which products had the most returns last month?
SQL: SELECT product_name, return_requests FROM mart_monthly_product_activity WHERE is_latest_full_month
ORDER BY return_requests DESC LIMIT 5
Question: How many orders did we get in March 2025?
SQL: SELECT count(*) AS orders FROM fct_orders WHERE date_trunc('month', order_date) = DATE '2025-03-01'
AND NOT is_cancelled"""  # noqa: S608 - this is a prompt; the SQL that comes back is checked before it runs
