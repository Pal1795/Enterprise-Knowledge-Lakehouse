"""Scores masking and ticket labels against the answer key. Personal data is never printed or saved."""

from dataclasses import dataclass

import duckdb

from knowledge_lakehouse.ai.sources import read_masked_tickets, silver_connection
from knowledge_lakehouse.ai.ticket_labels import read_labels
from knowledge_lakehouse.storage.paths import DataPaths


@dataclass(frozen=True)
class MaskingScore:
    kind: str  # name, email or phone
    planted: int
    still_visible: int
    example_tickets: tuple[str, ...]


@dataclass(frozen=True)
class LabelScore:
    holdout_wording: bool  # wordings kept apart from the ones used while developing
    tickets: int
    correct: int


def score_masking(paths: DataPaths) -> list[MaskingScore]:
    """Count personal details from the answer key that can still be read in the masked text."""
    with silver_connection(paths) as conn:
        texts = {ticket.ticket_id: ticket.text.lower() for ticket in read_masked_tickets(conn)}
    rows = duckdb.execute(
        "SELECT ticket_id, kind, value FROM read_csv(?, all_varchar = true) ORDER BY ticket_id",
        [str(paths.truth / "ticket_personal_data.csv")],
    ).fetchall()
    scores = []
    for kind in sorted({row[1] for row in rows}):
        planted = [(ticket_id, value) for ticket_id, k, value in rows if k == kind and ticket_id in texts]
        visible = [ticket_id for ticket_id, value in planted if value.lower() in texts[ticket_id]]
        scores.append(MaskingScore(kind, len(planted), len(visible), tuple(visible[:5])))
    return scores


def score_labels(paths: DataPaths) -> list[LabelScore]:
    """Compare labels with the true problem or, where there is no product problem, the true topic."""
    labels = {ticket_id: label.label for ticket_id, label in read_labels(paths.ticket_labels).items()}
    rows = duckdb.execute(
        "SELECT ticket_id, coalesce(nullif(problem, ''), topic), lower(holdout_wording) = 'true' "
        "FROM read_csv(?, all_varchar = true)",
        [str(paths.truth / "ticket_labels.csv")],
    ).fetchall()
    scores = []
    for holdout in (False, True):
        checked = [
            labels[i] == expected for i, expected, is_holdout in rows if i in labels and is_holdout == holdout
        ]
        scores.append(LabelScore(holdout, len(checked), sum(checked)))
    return scores
