"""Product catalogue, with a price for every product in every month."""

from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from knowledge_lakehouse.generator.content import load_yaml
from knowledge_lakehouse.generator.settings import GeneratorConfig

LAUNCHED_BEFORE_START = 0.6
PRICE_CHANGE_CHANCE = 0.05  # per product and month


@dataclass(frozen=True)
class Catalog:
    products: pd.DataFrame  # one row per product, in the same order as the rows of `prices`
    prices: npt.NDArray[np.float64]  # product by month
    problem_weights: dict[str, dict[str, float]]  # product ID to the likely causes of a fault


def generate_catalog(config: GeneratorConfig) -> Catalog:
    rng = config.rng("products")
    rules = load_yaml("catalog.yaml")
    featured, regular = _featured_products(rules, config), _regular_products(rules, config, rng)
    products = pd.DataFrame(featured + regular)
    products.insert(0, "product_id", [f"P{n:04d}" for n in range(1, len(products) + 1)])
    weights = dict(zip(products["product_id"], products.pop("problem_weights"), strict=True))
    base_prices = products.pop("base_price").to_numpy(dtype=float)
    return Catalog(products, _monthly_prices(base_prices, len(config.months), rng), weights)


def _featured_products(rules: dict[str, Any], config: GeneratorConfig) -> list[dict[str, Any]]:
    return [
        {
            "product_name": item["name"],
            "brand": item["brand"],
            "category": item["category"],
            "launch_date": config.start - pd.Timedelta(days=60),
            "return_rate": item["returns"],
            "popularity": float(item["popularity"]),
            "base_price": item["price"],
            "problem_weights": item["weights"],
        }
        for item in rules["featured"]
    ]


def _regular_products(
    rules: dict[str, Any], config: GeneratorConfig, rng: np.random.Generator
) -> list[dict[str, Any]]:
    count = config.volumes.products - len(rules["featured"])
    categories = list(rules["categories"])
    shares = [rules["categories"][name]["share"] for name in categories]
    model_numbers = rng.permutation(np.arange(300, 1000))[:count]  # unique, so names are unique
    products = []
    for category, number in zip(rng.choice(categories, size=count, p=shares), model_numbers, strict=True):
        rule = rules["categories"][category]
        low, high = rule["price"]
        brand = str(rng.choice(rules["brands"]))
        products.append(
            {
                "product_name": f"{brand} {rng.choice(list('ABCEKMRST'))}{number} {rules['nouns'][category]}",
                "brand": brand,
                "category": str(category),
                "launch_date": _launch_date(config, rng),
                "return_rate": rule["returns"],
                "popularity": float(rng.lognormal(0, 0.6)),
                "base_price": round(float(rng.uniform(low, high))) - 0.01,
                "problem_weights": dict.fromkeys(rule["problems"], 1 / len(rule["problems"])),
            }
        )
    return products


def _launch_date(config: GeneratorConfig, rng: np.random.Generator) -> pd.Timestamp:
    if rng.random() < LAUNCHED_BEFORE_START:
        return config.start - pd.Timedelta(days=int(rng.integers(1, 700)))
    last_day = (config.end.normalize() - config.start).days - 45
    return config.start + pd.Timedelta(days=int(rng.integers(0, last_day)))


def _monthly_prices(
    base: npt.NDArray[np.float64], months: int, rng: np.random.Generator
) -> npt.NDArray[np.float64]:
    changes = rng.random((len(base), months)) < PRICE_CHANGE_CHANCE
    changes[:, 0] = False
    factors = np.where(changes, rng.uniform(0.85, 1.10, size=changes.shape), 1.0).cumprod(axis=1)
    prices: npt.NDArray[np.float64] = np.round(np.maximum(np.round(base[:, None] * factors), 5) - 0.01, 2)
    return prices


def monthly_files(catalog: Catalog, config: GeneratorConfig) -> dict[str, pd.DataFrame]:
    """The catalogue as exported at the end of each month: products launched so far, values as text."""
    exports = {}
    for number, month in enumerate(config.months):
        launched = catalog.products["launch_date"] < month + pd.offsets.MonthBegin(1)
        rows = catalog.products[launched]
        exports[f"{month:%Y-%m}"] = pd.DataFrame(
            {
                "product_id": rows["product_id"],
                "product_name": rows["product_name"],
                "brand": rows["brand"],
                "category": rows["category"],
                "list_price": [f"{price:.2f}" for price in catalog.prices[launched.to_numpy(), number]],
                "launch_date": rows["launch_date"].dt.strftime("%Y-%m-%d"),
            }
        ).reset_index(drop=True)
    return exports
