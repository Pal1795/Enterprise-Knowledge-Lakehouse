"""Support tickets, plus the true topic of each one and the personal data in its text."""

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from knowledge_lakehouse.generator.content import load_yaml
from knowledge_lakehouse.generator.products import Catalog
from knowledge_lakehouse.generator.settings import GeneratorConfig

RETURN_TICKET_SHARE = 0.6
HOLDOUT_SHARE = 0.2
CONTACT_SHARE = 0.35
SIGNOFF_SHARE = 0.5
LATE_AFTER_DAYS = 7
PRODUCT_PROBLEM = "product_problem"


@dataclass(frozen=True)
class Tickets:
    records: list[dict[str, Any]]
    labels: pd.DataFrame
    personal_data: pd.DataFrame


@dataclass(frozen=True)
class _Case:
    """What a customer is writing about."""

    order_id: int
    customer_id: int
    product_id: str
    created_at: pd.Timestamp
    topic: str
    problem: str = ""


def generate_tickets(
    orders: pd.DataFrame,
    lines: pd.DataFrame,
    returns: pd.DataFrame,
    customers: pd.DataFrame,
    catalog: Catalog,
    config: GeneratorConfig,
) -> Tickets:
    """`orders` and `returns` need `customer_id`."""
    rng = config.rng("tickets")
    from_returns = min(round(config.volumes.tickets * RETURN_TICKET_SHARE), len(returns))
    cases = _return_cases(returns, from_returns, catalog, rng)
    cases += _order_cases(orders, lines, config.volumes.tickets - from_returns, rng)
    cases.sort(key=lambda case: (case.created_at, case.order_id, case.topic))

    contacts = customers.set_index("customer_id")[["first_name", "last_name", "email", "phone"]].to_dict(
        "index"
    )
    product_names = catalog.products.set_index("product_id")["product_name"].to_dict()
    wording = load_yaml("tickets.yaml")
    records, labels, personal_data = [], [], []
    for number, case in enumerate(cases, start=1):
        ticket_id = f"T{number:06d}"
        contact = contacts[case.customer_id]
        details = {
            "name": f"{contact['first_name']} {contact['last_name']}",
            "email": contact["email"],
            "phone": contact["phone"],
        }
        body, holdout, used = _write_body(case, product_names[case.product_id], details, wording, rng)
        records.append(
            {
                "ticket_id": ticket_id,
                "created_at": f"{min(case.created_at, config.end):%Y-%m-%dT%H:%M:%SZ}",
                "channel": str(rng.choice(["email", "web_form", "chat"], p=[0.5, 0.3, 0.2])),
                "customer": {"id": case.customer_id, **details},
                "order_id": case.order_id,
                "product_id": case.product_id,
                "subject": str(
                    rng.choice([f"Order {case.order_id}", product_names[case.product_id], "Need help"])
                ),
                "body": body,
            }
        )
        labels.append(
            {"ticket_id": ticket_id, "topic": case.topic, "problem": case.problem, "holdout_wording": holdout}
        )
        personal_data += [{"ticket_id": ticket_id, "kind": kind, "value": details[kind]} for kind in used]
    return Tickets(
        records, pd.DataFrame(labels), pd.DataFrame(personal_data, columns=["ticket_id", "kind", "value"])
    )


def _return_cases(
    returns: pd.DataFrame, count: int, catalog: Catalog, rng: np.random.Generator
) -> list[_Case]:
    chosen = np.sort(rng.choice(len(returns), size=count, replace=False))
    cases = []
    for row in returns.iloc[chosen].to_dict("records"):
        topic, problem, created_at = PRODUCT_PROBLEM, str(row["reason"]), row["requested_at"]
        if problem == "faulty":
            weights = catalog.problem_weights[row["product_id"]]
            problem = str(rng.choice(list(weights), p=list(weights.values())))
        elif problem == "changed_mind":
            topic, problem = "changed_mind", ""
            if row["status"] == "refunded" and rng.random() < 0.5:
                topic = "refund_status"
                created_at += pd.Timedelta(days=int(rng.integers(5, 21)))
        cases.append(
            _Case(row["order_id"], row["customer_id"], row["product_id"], created_at, topic, problem)
        )
    return cases


def _order_cases(
    orders: pd.DataFrame, lines: pd.DataFrame, count: int, rng: np.random.Generator
) -> list[_Case]:
    delivered = orders[orders["status"] == "delivered"]
    was_late = (delivered["delivered_at"] - delivered["ordered_at"]).dt.days > LATE_AFTER_DAYS
    first_product = lines.drop_duplicates("order_id").set_index("order_id")["product_id"]
    topics = rng.choice(["late_delivery", "billing_question", "how_to_use"], size=count, p=[0.4, 0.25, 0.35])
    cases = []
    for topic in ("late_delivery", "billing_question", "how_to_use"):
        pool = delivered[was_late] if topic == "late_delivery" else delivered
        wanted = min(int((topics == topic).sum()), len(pool))
        for row in pool.iloc[np.sort(rng.choice(len(pool), size=wanted, replace=False))].to_dict("records"):
            if topic == "late_delivery":
                created_at = row["ordered_at"] + pd.Timedelta(
                    days=LATE_AFTER_DAYS, hours=int(rng.integers(1, 20))
                )
            else:
                created_at = row["delivered_at"] + pd.Timedelta(hours=int(rng.integers(2, 120)))
            product_id = str(first_product[row["order_id"]])
            cases.append(_Case(row["order_id"], row["customer_id"], product_id, created_at, topic))
    return cases


def _write_body(
    case: _Case, product: str, details: dict[str, str], wording: dict[str, Any], rng: np.random.Generator
) -> tuple[str, bool, list[str]]:
    """The message, whether it uses holdout wording, and which personal details it contains."""
    group = wording["problems"][case.problem] if case.problem else wording["topics"][case.topic]
    holdout = bool(rng.random() < HOLDOUT_SHARE)
    parts = [
        str(rng.choice(wording["openings"])),
        str(rng.choice(wording["context"])),
        str(rng.choice(group["holdout" if holdout else "main"])),
        str(rng.choice(wording["closings"])),
    ]
    used = []
    if rng.random() < CONTACT_SHARE:
        kind = str(rng.choice(["phone", "email"]))
        parts.append(str(rng.choice(wording["contact"][kind])))
        used.append(kind)
    text = " ".join(part for part in parts if part)
    if rng.random() < SIGNOFF_SHARE:
        text += "\n" + str(rng.choice(wording["signoffs"]))
        used.append("name")
    return text.format(product=product, order_id=case.order_id, **details), holdout, used
