# Enterprise Knowledge Lakehouse

An employee chatbot and the data platform behind it, for a **fictional** consumer electronics company. All company data is
made up.

An employee can ask "Can the customer still return order 228073?", "What were our sales in March?" or "How much can I
claim for home office furniture?" and see where each answer comes from. Everything runs on one computer, with open-source tools
and local models.

**What it shows**

- **Data engineering:** five kinds of sources, incremental loading, a Bronze, Silver and Gold lakehouse, rejected rows kept with
  the reason, customer matching, and tables that go live only after every test passes.
- **AI engineering:** personal details masked before any model sees them, search over documents, generated SQL that is checked
  before it runs, and answers scored on questions kept apart from tuning.
- **Operations:** an Airflow workflow that recovers from failures, locked environments, and one command per step.

## What it looks like

**Data and policy in one answer,** with the policy text and the SQL behind it.

<img src="docs/images/chat-data-and-policy.png" width="560" alt="The chatbot says there were 771 returns in April 2025 and that the company pays postage for faulty products, with both sources shown">

<details>
<summary>More examples: an order refund, a sales figure and a policy question</summary>

**An order refund.** Code applies the policy to the order's own dates; the model doesn't decide.

<img src="docs/images/chat-order-refund.png" width="560" alt="The chatbot lists which refunds are still possible for order 230456, with the policy sections and order data">

**A sales figure,** with the SQL that produced it.

<img src="docs/images/chat-sales.png" width="560" alt="The chatbot gives total sales for March 2024, with the SQL query and its result">

**A policy question,** with the passage the answer came from.

<img src="docs/images/chat-policy.png" width="560" alt="The chatbot explains the refund policy for opened headphones and shows the policy text">

</details>

## Quick start

You need Docker (running), [uv](https://docs.astral.sh/uv/) and Java 17 (`brew install openjdk@17` on a Mac; elsewhere,
set `JAVA_HOME`). It has been run only on an Apple M1 Pro Mac.

```
make setup              # install the locked Python environment
make pipeline           # create data, load it, clean it, build reporting tables and score the result
make docs               # create the dbt documentation page
make test               # fast tests
make test-integration   # tests with Postgres, Spark, DuckDB and dbt
make down               # stop Postgres
```

`make pipeline` uses the small dataset. Add `SIZE=full` for 200,000 orders, which takes about 2.5 minutes on that Mac. The
first run also downloads packages and three GOV.UK pages.

### Chatbot

Install [Ollama](https://ollama.com) and start it with `ollama serve`. The two models need about 3.6 GB of disk space.

```
ollama pull qwen3.5:4b-q4_K_M
ollama pull nomic-embed-text
make label SIZE=full TICKETS=600   # label support tickets, about 10 minutes on that Mac
make gold SIZE=full                # add the labels to the reporting tables
make index SIZE=full               # build the search index
make app SIZE=full                 # open the chat page
```

If answers are very slow, see the last setting in [.env.example](.env.example).

### Airflow

Airflow runs the same commands in order, repeats a failed step, and can resume from the step that failed. It has its own
Python environment, and nothing is scheduled: you start each run. First create the source data with
`make generate seed`.

```
make airflow                      # open http://localhost:8080 and keep this running
make airflow-run                  # in a second terminal: start one run
make airflow-run CHATBOT=true     # also label tickets and update the search index (needs Ollama)
```

Each run with `CHATBOT=true` labels up to 600 more tickets. Add `TICKETS=0` to keep the labels you have.

`make help` lists every command.

## How it works

```mermaid
flowchart TD
    A[(Postgres sales system)] --> B
    C[Product CSVs, ticket JSON, policy PDFs] --> B
    D[GOV.UK pages] --> B
    B["<b>Bronze</b> · Delta<br/>data as received, with its origin"] -->|"PySpark: parse, check, match customers"| S["<b>Silver</b> · Delta<br/>clean tables"]
    B -->|rejected rows, with the reason| Q[Quarantine]
    S -->|"dbt: model and test"| G["<b>Gold</b> · DuckDB<br/>facts, dimensions, product summaries"]
    S -->|mask personal details| L[Ticket labels<br/>local model]
    L --> G
    S -->|policies and guidance| X[(Chroma search index)]
    L --> X
    G -->|checked SQL| H[Chatbot]
    X -->|passages with sources| H
```

Airflow runs the steps from Bronze to the search index.

The index holds policies, guidance and masked tickets. The assistant chooses a source, gathers evidence and answers with
its sources. An answer without a valid citation, or with a number that isn't in the evidence, is withheld.

## Results

On the full dataset, every planted data error was handled as intended, with no false alarms among rejected rows. Customer matching merged 1,733
pairs of records, 1,732 of them correctly (99.9% precision), and found 86.6% of the real duplicates. Most of the rest went to
a review list. See the [full report](docs/results/pipeline-accuracy.md).

The reporting tables have 112 data tests and 4 unit tests. They go live only if all of them pass.

| Question | Answer from the made-up data |
|---|---|
| Which products had the most returns last month? | X200 Speaker (101), then AeroFit Lite Earbuds and VoltPack 20K Power Bank (50 each) |
| Which product has the highest return rate? | X200 Speaker, 21.7% of order lines. Three quarters of those returns are for faults. |

### Chatbot

On 30 new test questions, **24 answers** were right, both by the automatic check and when read by hand.

| Step | Result |
|---|---|
| Right passage found | 16 of 16 |
| SQL result right | 9 of 12 |
| Names, emails and phone numbers hidden in tickets | 4,203 of 4,203 |
| Ticket labels right, on wordings kept apart | 101 of 107 |

Policy questions and order refunds are its strong side: 13 of 15 were right. Rankings are the weak side: asked which product or
category had the most of something, the small model sometimes compares single months instead of totals. The page shows the SQL
and the sources with every answer. See the [full report](docs/results/assistant-accuracy.md), including every known mistake.

The errors were planted by this project's own generator, so expect lower results on real data. This much data doesn't need
Spark either; it is used here to show how the same pipeline is built at a larger scale.

## Repository

```
src/knowledge_lakehouse/
  core/         settings, logging, Postgres and Spark connections
  generator/    made-up data, planted errors and answer key
    content/    names, ticket wording, catalogue rules and policy text
  source_db/    Postgres schema and loader
  ingestion/    bronze: database, file and web loaders
  transforms/   silver: parsing, checks and customer matching
  storage/      table locations and run log
  warehouse/    runs dbt and publishes gold
  ai/           masking, splitting, ticket labels and the search index
  assistant/    chooses sources, checks SQL and writes answers
  app/          Streamlit chat page
  evaluation/   scores the pipeline and the assistant
  cli.py        the `lakehouse` command
orchestration/      Airflow workflow, with its own environment and tests
evaluation/         questions for scoring the assistant
warehouse/          dbt project: models, tests and saved queries
tests/unit/         no Docker or Java needed
tests/integration/  real services
docs/               decisions and data dictionary
```

## Documentation

- [Decisions](docs/decisions.md): what was chosen, the alternatives and why
- [Data dictionary](docs/data-dictionary.md): every generated file and table

## Licence

The code is available under the [MIT licence](LICENSE).

### Data

The pipeline downloads guidance from GOV.UK, which contains public sector information licensed under the
[Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). The downloaded
pages are not stored in this repository.
