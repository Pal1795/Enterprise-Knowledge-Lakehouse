"""Checks that numbers in an answer really come from the evidence."""

import re
from decimal import Decimal

NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def unsupported_numbers(answer: str, evidence: str) -> list[str]:
    """Numbers in the answer that are not in the evidence, allowing for rounding and percentages."""
    known = {_value(text) for text in NUMBER.findall(evidence)}
    known |= {value * 100 for value in known if value <= 1}
    return [text for text in NUMBER.findall(answer) if not _is_known(text, known)]


def _is_known(text: str, known: set[Decimal]) -> bool:
    value = _value(text)
    decimals = len(text.partition(".")[2])
    return any(value in (number, round(number, decimals)) for number in known)


def _value(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))
