"""Recognises questions about totals and groups, so that one product's row is never reported as the answer."""

import re

ONE_FIGURE = re.compile(r"\bhow (?:many|much)\b|\btotal\b|\boverall\b|\brate (?:of|for)\b", re.IGNORECASE)
SEVERAL_ROWS = re.compile(
    r"\b(?:each|every|per|which|top|most|least|highest|lowest|compare|list|versus|vs)\b"
    r"|\bby (?:product|category|brand|country|city|channel|topic|reason|day|week|month|quarter|year)\b",
    re.IGNORECASE,
)


GROUP = re.compile(r"\b(?:categor(?:y|ies)|brands?)\b", re.IGNORECASE)
PRODUCT = re.compile(r"\bproducts?\b(?! (?:categor|brand))", re.IGNORECASE)


def asks_about_groups(question: str) -> bool:
    """True for categories or brands as a whole, but not for products within one."""
    return bool(GROUP.search(question)) and not PRODUCT.search(question)


def asks_for_one_figure(question: str) -> bool:
    return bool(ONE_FIGURE.search(question)) and not SEVERAL_ROWS.search(question)
