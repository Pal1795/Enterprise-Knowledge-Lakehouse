-include .env
export

.DEFAULT_GOAL := help
.PHONY: help setup up down generate seed changes ingest transform gold docs evaluate pipeline label index app evaluate-assistant format lint test test-integration \
	airflow airflow-run test-airflow
SIZE ?= small
TICKETS ?= 600
TEST_WORKERS ?= 3
CHATBOT ?= false

# Airflow has its own Python environment. Its page needs no login, so it answers only on this computer.
AIRFLOW = cd orchestration && \
	AIRFLOW_HOME="$(CURDIR)/orchestration/.airflow" \
	AIRFLOW__CORE__DAGS_FOLDER="$(CURDIR)/orchestration/dags" \
	AIRFLOW__CORE__LOAD_EXAMPLES=false \
	AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=false \
	AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_ALL_ADMINS=true \
	AIRFLOW__API__HOST=127.0.0.1 \
	OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES \
	uv run --locked airflow

help:              ## show this list
	@grep -hE '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*##/ -/'

setup:             ## install the locked Python environment
	uv sync --locked

up:                ## start Postgres and wait until it is ready
	docker compose up -d --wait

down:              ## stop Postgres (its data is kept)
	docker compose stop

generate:          ## create the made-up company data (SIZE=small|full)
	uv run lakehouse generate --size $(SIZE)

seed: up           ## load the first snapshot into Postgres, replacing what is there
	uv run lakehouse source-db load --size $(SIZE)

changes: up        ## apply the later inserts, updates and deletes to Postgres
	uv run lakehouse source-db apply-changes --size $(SIZE)

ingest: up         ## load new and changed source data into bronze
	uv run lakehouse ingest --size $(SIZE)

transform:         ## build the silver tables from bronze
	uv run lakehouse transform --size $(SIZE)

gold:              ## build and test the gold tables with dbt
	uv run lakehouse gold --size $(SIZE)

docs:              ## create the dbt documentation page
	uv run lakehouse docs --size $(SIZE)

evaluate:          ## score the silver tables against the answer key
	uv run lakehouse evaluate --size $(SIZE)

pipeline:          ## everything above in order, including a second load that picks up changes
	$(MAKE) generate seed ingest changes SIZE=$(SIZE)
	$(MAKE) ingest transform gold evaluate SIZE=$(SIZE)

label:             ## label up to TICKETS support tickets with the local model
	uv run lakehouse label --size $(SIZE) --limit $(TICKETS)

index:             ## update the search index of policies, guidance and labelled tickets
	uv run lakehouse index --size $(SIZE)

app:               ## open the chat page
	LAKEHOUSE_APP_SIZE=$(SIZE) uv run streamlit run src/knowledge_lakehouse/app/chat_page.py --server.address 127.0.0.1 --browser.gatherUsageStats false

evaluate-assistant: ## ask the assistant the evaluation questions and score the answers
	uv run lakehouse evaluate-assistant --size $(SIZE)

airflow: up        ## open Airflow at http://localhost:8080 (stop it with Ctrl+C)
	$(AIRFLOW) standalone

airflow-run:       ## start one pipeline run in Airflow (SIZE=small|full, CHATBOT=true|false, TICKETS=n)
	$(AIRFLOW) dags trigger knowledge_lakehouse \
		--conf '{"size": "$(SIZE)", "chatbot": $(CHATBOT), "tickets": $(TICKETS)}'

format:            ## format the code
	uv run ruff format .
	uv run ruff check --fix .

lint:              ## check formatting, lint rules and types
	uv run ruff format --check .
	uv run ruff check .
	uv run mypy

test:              ## fast tests, no Docker or Java
	uv run pytest -q -m "not integration"

test-airflow:      ## check the Airflow workflow without running it
	cd orchestration && uv run --locked pytest -q

test-integration: up ## tests that use Postgres, Spark, DuckDB and dbt
	LAKEHOUSE_SPARK_MASTER="local[2]" LAKEHOUSE_SPARK_DRIVER_MEMORY=1g \
		uv run pytest -q -m integration -n $(TEST_WORKERS) --dist loadfile
