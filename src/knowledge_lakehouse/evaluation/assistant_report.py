"""Writes one report on the assistant: answers, failures, masking and ticket labels."""

import json
from dataclasses import asdict

from knowledge_lakehouse.core.config import ModelSettings
from knowledge_lakehouse.evaluation.assistant_accuracy import Result, summarise
from knowledge_lakehouse.evaluation.ticket_accuracy import (
    LabelScore,
    MaskingScore,
    score_labels,
    score_masking,
)
from knowledge_lakehouse.storage.paths import DataPaths

GROUPS = {
    "test": "Test questions (never used for tuning)",
    "practice": "Practice questions (used for tuning)",
}


def format_report(
    results: list[Result],
    masking: list[MaskingScore],
    labels: list[LabelScore],
    models: ModelSettings,
    size: str,
) -> str:
    lines = [
        f"# Assistant accuracy ({size} data)",
        "",
        f"Local models: `{models.chat_model}` for answers, `{models.embedding_model}` for search.",
    ]
    for group, title in GROUPS.items():
        chosen = [result for result in results if result.group == group]
        if not chosen:
            continue
        lines += [
            "",
            f"## {title}",
            "",
            "| Kind | Right passage found | SQL result right | Final answer right |",
            "|---|---|---|---|",
        ]
        for kind in [*dict.fromkeys(result.kind for result in chosen), "all"]:
            totals = summarise([r for r in chosen if kind in (r.kind, "all")])
            lines.append(f"| {kind} | {totals['search']} | {totals['sql']} | {totals['answers']} |")
        lines += ["", f"Median time per question: {summarise(chosen)['median_seconds']} seconds."]
        wrong = [result for result in chosen if not result.answer_ok]
        if wrong:
            lines += ["", "Wrong answers:", ""]
            lines += [f"- **{r.id}** {r.question}\n  - {_one_line(r.answer)}" for r in wrong]

    lines += [
        "",
        "## Personal data in tickets",
        "",
        "| Kind | In the tickets | Still visible |",
        "|---|---|---|",
    ]
    lines += [f"| {score.kind} | {score.planted:,} | {score.still_visible} |" for score in masking]
    lines += ["", "## Ticket labels", "", "| Wording | Labelled tickets | Right label |", "|---|---|---|"]
    lines += [
        f"| {'kept apart' if score.holdout_wording else 'main'} | {score.tickets:,} | {score.correct:,} |"
        for score in labels
    ]
    return "\n".join(lines) + "\n"


def write_report(results: list[Result], paths: DataPaths, models: ModelSettings) -> str:
    report = format_report(results, score_masking(paths), score_labels(paths), models, paths.size)
    paths.reports.mkdir(parents=True, exist_ok=True)
    (paths.reports / "assistant_accuracy.md").write_text(report, encoding="utf-8")
    answers = json.dumps([asdict(result) for result in results], indent=2)
    (paths.reports / "assistant_answers.json").write_text(answers, encoding="utf-8")
    return report


def _one_line(text: str) -> str:
    return " ".join(text.split())[:400]
