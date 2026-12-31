"""Record of every planted error. Only tests and evaluation may read it, never the pipeline."""

from dataclasses import dataclass
from enum import StrEnum

import pandas as pd


class ErrorType(StrEnum):
    EXACT_DUPLICATE = "exact_duplicate"
    DUPLICATE_CUSTOMER = "duplicate_customer"
    MISSING_CUSTOMER_ID = "missing_customer_id"
    UNKNOWN_CUSTOMER_ID = "unknown_customer_id"
    UNKNOWN_PRODUCT_ID = "unknown_product_id"
    MIXED_DATE_FORMAT = "mixed_date_format"
    AMBIGUOUS_DATE = "ambiguous_date"
    AMOUNT_FORMAT = "amount_format"
    COLUMN_RENAMED = "column_renamed"
    ORDER_UPDATED_AFTER_LOAD = "order_updated_after_load"
    ORDER_DELETED_AFTER_LOAD = "order_deleted_after_load"
    OUTDATED_POLICY_VERSION = "outdated_policy_version"


@dataclass(frozen=True)
class PlantedError:
    source: str
    record_id: str
    error_type: ErrorType
    original_value: str = ""
    changed_value: str = ""


class AnswerKey:
    def __init__(self) -> None:
        self._errors: list[PlantedError] = []

    def add(self, error: PlantedError) -> None:
        self._errors.append(error)

    def record_ids(self, source: str) -> set[str]:
        return {e.record_id for e in self._errors if e.source == source}

    def to_frame(self) -> pd.DataFrame:
        frame = pd.DataFrame(self._errors, columns=list(PlantedError.__dataclass_fields__))
        return frame.sort_values(["source", "error_type", "record_id"], ignore_index=True)
