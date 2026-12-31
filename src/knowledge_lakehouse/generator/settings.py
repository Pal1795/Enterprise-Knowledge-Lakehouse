"""How much data to create, how many errors to plant, and the dates covered."""

import zlib
from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np
import pandas as pd


class Size(StrEnum):
    SMALL = "small"
    FULL = "full"


@dataclass(frozen=True)
class Volumes:
    customers: int
    orders: int
    products: int
    tickets: int


VOLUMES = {
    Size.SMALL: Volumes(customers=400, orders=2_000, products=60, tickets=200),
    Size.FULL: Volumes(customers=40_000, orders=200_000, products=300, tickets=5_000),
}


@dataclass(frozen=True)
class ErrorRates:
    """Share of records affected, by error."""

    exact_duplicate: float = 0.005
    duplicate_customer: float = 0.05
    missing_customer: float = 0.005
    unknown_id: float = 0.003
    date_format: float = 0.03
    amount_format: float = 0.01
    deleted_order: float = 0.002


@dataclass(frozen=True)
class GeneratorConfig:
    size: Size
    seed: int = 20_240_101
    start: pd.Timestamp = pd.Timestamp("2024-01-01")
    end: pd.Timestamp = pd.Timestamp("2025-12-31 23:59:59")
    # Postgres first holds the data as of this moment; the rest arrives as a later set of changes.
    snapshot: pd.Timestamp = pd.Timestamp("2025-12-22")
    price_column_renamed_from: str = "2025-01"
    rates: ErrorRates = field(default_factory=ErrorRates)

    @property
    def volumes(self) -> Volumes:
        return VOLUMES[self.size]

    @property
    def months(self) -> pd.DatetimeIndex:
        return pd.date_range(self.start, self.end, freq="MS")

    def rng(self, name: str) -> np.random.Generator:
        """A separate random stream per component, so changing one leaves the others' data alone."""
        return np.random.default_rng([self.seed, zlib.crc32(name.encode())])
