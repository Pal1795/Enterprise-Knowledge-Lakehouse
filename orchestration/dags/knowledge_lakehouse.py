"""Runs the lakehouse steps in order. Started by hand: there is no schedule.

Each task calls a `lakehouse` command in the project's own Python environment. Airflow never shares
packages with Spark or dbt, and every step can also be run without Airflow. Every step is safe to repeat.
"""

from datetime import timedelta
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import Param, dag, get_current_context, task

REPOSITORY = Path(__file__).resolve().parents[2]


def lakehouse(
    command: str, *, timeout: timedelta, retries: int = 1, trigger_rule: str = "all_success"
) -> BashOperator:
    """A task that runs one command. Settings are passed as variables, never pasted into the shell."""
    return BashOperator(
        task_id=command,
        bash_command=f'uv run --locked lakehouse {command} --size "$SIZE"'
        + (' --limit "$TICKETS"' if command == "label" else ""),
        cwd=str(REPOSITORY),
        env={"SIZE": "{{ params.size }}", "TICKETS": "{{ params.tickets }}"},
        append_env=True,
        execution_timeout=timeout,
        retries=retries,
        trigger_rule=trigger_rule,
    )


@dag(
    description="Load the sources, build the tables and, if asked, prepare the chatbot's data",
    schedule=None,
    catchup=False,
    max_active_runs=1,  # two runs would write to the same tables
    max_active_tasks=1,  # Spark and the language model don't fit in memory together
    default_args={"owner": "data-platform", "retry_delay": timedelta(seconds=20)},
    params={
        "size": Param("small", enum=["small", "full"], description="Which dataset to process"),
        "chatbot": Param(False, type="boolean", description="Also prepare the chatbot (needs Ollama)"),
        "tickets": Param(600, type="integer", minimum=0, description="Most new tickets to label in this run"),
    },
    tags=["lakehouse"],
    doc_md=__doc__,
)
def knowledge_lakehouse() -> None:
    @task.short_circuit(ignore_downstream_trigger_rules=False)
    def chatbot_requested() -> bool:
        return bool(get_current_context()["params"]["chatbot"])

    ingest = lakehouse("ingest", timeout=timedelta(minutes=20), retries=2)
    transform = lakehouse("transform", timeout=timedelta(minutes=20))
    label = lakehouse("label", timeout=timedelta(hours=1))
    # Gold includes the ticket labels, so it waits for them, but it still runs when they are skipped.
    gold = lakehouse("gold", timeout=timedelta(minutes=10), trigger_rule="none_failed")
    index = lakehouse("index", timeout=timedelta(minutes=30))

    requested = chatbot_requested()
    ingest >> transform >> requested >> label >> [gold, index]
    transform >> gold


knowledge_lakehouse()
