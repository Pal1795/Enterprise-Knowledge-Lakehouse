"""Turns messy text into dates and amounts. Each function gives null when the text can't be trusted."""

from pyspark.sql import Column
from pyspark.sql import functions as F  # noqa: N812

ISO_DATE = r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}Z)?$"
WORDED_DATE = r"^\d{1,2} [A-Za-z]{3} \d{4}$"
SLASH_DATE = r"^(\d{1,2})/(\d{1,2})/(\d{4})$"
DECIMAL_COMMA = r"^-?\d+,\d{2}$"
CURRENCY_MARKS = r"(?i)usd|\$|\s"


def parse_timestamp(text: Column) -> Column:
    """Read ISO dates, `5 Mar 2025`, and slash dates that can only be read one way."""
    first, second = _slash_part(text, 1), _slash_part(text, 2)
    day_first = first > 12
    day, month = F.when(day_first, first).otherwise(second), F.when(day_first, second).otherwise(first)
    slash_as_iso = F.format_string("%s-%02d-%02d", F.regexp_extract(text, SLASH_DATE, 3), month, day)
    return (
        F.when(text.rlike(ISO_DATE), F.try_to_timestamp(text))
        .when(text.rlike(WORDED_DATE), F.try_to_timestamp(text, F.lit("d MMM yyyy")))
        .when(text.rlike(SLASH_DATE) & ~is_ambiguous_date(text), F.try_to_timestamp(slash_as_iso))
    )


def is_ambiguous_date(text: Column) -> Column:
    """03/04/2025 is 4 March to a US reader and 3 April to a UK reader."""
    first, second = _slash_part(text, 1), _slash_part(text, 2)
    ambiguous = text.rlike(SLASH_DATE) & (first <= 12) & (second <= 12) & (first != second)
    return F.coalesce(ambiguous, F.lit(False))


def parse_amount(text: Column) -> Column:
    """Read amounts such as `$1,299.00`, `USD 49.99` and `49,99`."""
    number = F.regexp_replace(text, CURRENCY_MARKS, "")
    plain = F.when(number.rlike(DECIMAL_COMMA), F.regexp_replace(number, ",", ".")).otherwise(
        F.regexp_replace(number, ",", "")
    )
    return plain.try_cast("decimal(12,2)")


def _slash_part(text: Column, group: int) -> Column:
    return F.regexp_extract(text, SLASH_DATE, group).try_cast("int")
