"""Checks the workflow's shape without running the pipeline."""

import shlex
from pathlib import Path

import pytest
from airflow.dag_processing.dagbag import DagBag
from airflow.providers.standard.operators.bash import BashOperator

ORCHESTRATION = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def dag():
    bag = DagBag(dag_folder=str(ORCHESTRATION / "dags"))
    assert not bag.import_errors
    return bag.dags["knowledge_lakehouse"]


def test_it_only_runs_when_started_by_hand(dag) -> None:
    assert dag.schedule is None
    assert not dag.catchup


def test_the_steps_run_in_order(dag) -> None:
    downstream = {task.task_id: set(task.downstream_task_ids) for task in dag.tasks}
    assert downstream == {
        "ingest": {"transform"},
        "transform": {"chatbot_requested", "gold"},
        "chatbot_requested": {"label"},
        "label": {"gold", "index"},
        "gold": set(),
        "index": set(),
    }


def test_gold_is_built_even_when_the_chatbot_steps_are_skipped(dag) -> None:
    assert dag.get_task("gold").trigger_rule == "none_failed"
    assert dag.get_task("chatbot_requested").ignore_downstream_trigger_rules is False


def test_runs_and_tasks_never_overlap(dag) -> None:
    assert dag.max_active_runs == 1
    assert dag.max_active_tasks == 1


def test_run_settings_never_reach_the_shell_as_code(dag) -> None:
    commands = [task for task in dag.tasks if isinstance(task, BashOperator)]
    assert len(commands) == 5
    for task in commands:
        assert "{{" not in task.bash_command
        assert shlex.split(task.bash_command)[:5] == ["uv", "run", "--locked", "lakehouse", task.task_id]
        assert task.retries >= 1
        assert task.execution_timeout is not None
