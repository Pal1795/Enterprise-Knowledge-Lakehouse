"""People, and the customer records they end up with. Some people have two records."""

from typing import Any

import numpy as np
import pandas as pd

from knowledge_lakehouse.generator.answer_key import AnswerKey, ErrorType, PlantedError
from knowledge_lakehouse.generator.content import load_yaml
from knowledge_lakehouse.generator.settings import GeneratorConfig

SOURCE = "postgres.customers"
UK_SHARE = 0.35
HOUSEHOLD_SHARE = 0.05  # people who live with, and share a surname with, an earlier customer
SHARED_PHONE_SHARE = 0.5  # of those, how many also share a phone
RECORD_COLUMNS = ["first_name", "last_name", "email", "phone", "street", "city", "postcode", "country"]


def generate_people(config: GeneratorConfig) -> pd.DataFrame:
    """One row per real person; the row number identifies them."""
    rng = config.rng("people")
    names = load_yaml("people.yaml")
    count = config.volumes.customers
    email_numbers = rng.permutation(np.arange(10, count + 10))  # unique, so emails are unique
    people = []
    for number in email_numbers:
        country = "UK" if rng.random() < UK_SHARE else "US"
        place = names["cities"][country][int(rng.integers(len(names["cities"][country])))]
        first, last = str(rng.choice(names["first_names"])), str(rng.choice(names["last_names"]))
        people.append(
            {
                "first_name": first,
                "last_name": last,
                "email": _email(first, last, int(number), names, rng),
                "phone": _fill_digits(place["phone"], rng),
                "street": f"{rng.integers(1, 250)} {rng.choice(names['streets'])}",
                "city": place["city"],
                "postcode": _fill_digits(place["postcode"], rng),
                "country": country,
            }
        )
    _group_into_households(people, names, rng)
    return pd.DataFrame(people)


def _group_into_households(
    people: list[dict[str, Any]], names: dict[str, Any], rng: np.random.Generator
) -> None:
    """Move some people in with an earlier one. They are different people and must not be merged."""
    movers = np.sort(
        rng.choice(np.arange(1, len(people)), size=round(HOUSEHOLD_SHARE * len(people)), replace=False)
    )
    for mover in movers:
        person, host = people[mover], people[int(rng.integers(0, mover))]
        shared = ["last_name", "street", "city", "postcode", "country"]
        if rng.random() < SHARED_PHONE_SHARE:
            shared.append("phone")
        person.update({column: host[column] for column in shared})
        while person["first_name"] == host["first_name"]:
            person["first_name"] = str(rng.choice(names["first_names"]))
        number = int("".join(c for c in person["email"].split("@")[0] if c.isdigit()))
        person["email"] = _email(person["first_name"], person["last_name"], number, names, rng)


def assign_customer_records(
    people: pd.DataFrame, orders: pd.DataFrame, config: GeneratorConfig, key: AnswerKey
) -> tuple[pd.DataFrame, pd.Series]:
    """Create customer records and return them with the customer ID for each order.

    `orders` needs `person` and `ordered_at`, sorted by time. A person with two records placed their
    later orders under the second one.
    """
    rng = config.rng("customer_records")
    first_order = orders.groupby("person")["ordered_at"].min()
    records = people.assign(person=people.index, is_second=False, variant="")
    lead_time = pd.to_timedelta(rng.integers(5, 60 * 24 * 90, size=len(people)), unit="min")
    signup = pd.Series(config.start + pd.to_timedelta(rng.integers(0, 700, size=len(people)), unit="D"))
    records["created_at"] = first_order.reindex(people.index).fillna(signup) - lead_time

    repeat_buyers = orders["person"].value_counts().loc[lambda n: n >= 2].index.sort_values()
    wanted = max(1, round(config.rates.duplicate_customer * len(people)))
    chosen = np.sort(rng.choice(repeat_buyers, size=min(wanted, len(repeat_buyers)), replace=False))
    rank = orders.groupby("person").cumcount()
    second_half = orders["person"].isin(chosen) & (
        rank >= orders["person"].map(orders["person"].value_counts()) // 2
    )
    second_start = orders[second_half].groupby("person")["ordered_at"].min()
    seconds = _second_records(records.loc[chosen], second_start, rng)

    records = pd.concat([records, seconds]).sort_values(["created_at", "person"], ignore_index=True)
    records.insert(0, "customer_id", np.arange(1001, 1001 + len(records)))
    records["updated_at"] = records["created_at"]
    ids = records.set_index(["person", "is_second"])["customer_id"]
    originals = records[~records["is_second"]].set_index("person")["customer_id"]
    pairs = records[records["is_second"]].assign(original=lambda second: second["person"].map(originals))
    for duplicate, original, variant in zip(
        pairs["customer_id"], pairs["original"], pairs["variant"], strict=True
    ):
        key.add(
            PlantedError(SOURCE, str(duplicate), ErrorType.DUPLICATE_CUSTOMER, str(original), str(variant))
        )

    order_index = pd.MultiIndex.from_arrays([orders["person"], second_half])
    customer_ids = pd.Series(ids.reindex(order_index).to_numpy(), index=orders.index)
    return records[["customer_id", *RECORD_COLUMNS, "created_at", "updated_at"]], customer_ids


def _second_records(originals: pd.DataFrame, start: pd.Series, rng: np.random.Generator) -> pd.DataFrame:
    names = load_yaml("people.yaml")
    seconds = []
    for row in originals.to_dict("records"):
        name_change = str(rng.choice(["same", "short", "typo", "case"], p=[0.3, 0.3, 0.2, 0.2]))
        contact_change = str(rng.choice(["email", "phone", "none", "both"], p=[0.4, 0.3, 0.2, 0.1]))
        changed = _change_name(row, name_change, names, rng)
        if contact_change in ("email", "both"):
            number = int(rng.integers(100_000, 999_999))
            changed["email"] = _email(row["last_name"], row["first_name"], number, names, rng)
        if contact_change in ("phone", "both"):
            place = next(p for p in names["cities"][row["country"]] if p["city"] == row["city"])
            changed["phone"] = _fill_digits(place["phone"], rng)
        changed["is_second"] = True
        changed["variant"] = f"name:{name_change}|contact:{contact_change}"
        changed["created_at"] = start[row["person"]] - pd.Timedelta(minutes=int(rng.integers(2, 15)))
        seconds.append(changed)
    return pd.DataFrame(seconds)


def _change_name(
    row: dict[Any, Any], change: str, names: dict[str, Any], rng: np.random.Generator
) -> dict[Any, Any]:
    first, last = row["first_name"], row["last_name"]
    if change == "short":
        first = names["nicknames"].get(first, f"{first[0]}.")
    elif change == "typo":
        at = int(rng.integers(1, len(last)))
        last = last[:at] + last[at - 1] + last[at:]  # a doubled letter
    elif change == "case":
        first, last = first.upper(), last.upper()
    return {**row, "first_name": first, "last_name": last}


def _email(first: str, last: str, number: int, names: dict[str, Any], rng: np.random.Generator) -> str:
    return f"{first}.{last}{number}@{rng.choice(names['email_domains'])}".lower()


def _fill_digits(pattern: str, rng: np.random.Generator) -> str:
    digits = {"#": (0, 10), "@": (2, 10)}
    return "".join(str(rng.integers(*digits[c])) if c in digits else c for c in pattern)
