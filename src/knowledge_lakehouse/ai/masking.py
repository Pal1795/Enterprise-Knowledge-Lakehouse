"""Removes customers' personal data from ticket text before it is searched or read by a model."""

import re

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"\+?\d[\d ()-]{8,}\d")


def mask(text: str, customer_name: str) -> str:
    """Replace emails, phone numbers and the customer's own name.

    Emails and phones are found by pattern, so ones that differ from our records are caught too. Names
    of other people are not detected.
    """
    text = EMAIL.sub("[email]", text)
    text = PHONE.sub("[phone]", text)
    full_name = customer_name.strip()
    if full_name:
        text = re.sub(rf"(?<!\w){re.escape(full_name)}(?!\w)", "[name]", text, flags=re.IGNORECASE)
    return text
