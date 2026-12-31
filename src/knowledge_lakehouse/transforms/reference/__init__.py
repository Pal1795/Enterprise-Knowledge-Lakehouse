"""Small lookup lists used while cleaning."""

import csv
from importlib.resources import files


def nickname_pairs() -> list[tuple[str, str]]:
    """Pairs of (formal name, nickname), in lower case."""
    lines = files(__package__).joinpath("nicknames.csv").read_text("utf-8").splitlines()
    return [(row["formal"], row["nickname"]) for row in csv.DictReader(lines)]
