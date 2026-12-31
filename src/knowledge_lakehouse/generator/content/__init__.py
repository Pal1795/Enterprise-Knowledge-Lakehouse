"""Wording, names and catalogue rules used by the generator, kept apart from the code."""

from importlib.resources import files
from typing import Any

import yaml


def load_yaml(name: str) -> dict[str, Any]:
    content: dict[str, Any] = yaml.safe_load(files(__package__).joinpath(name).read_text("utf-8"))
    return content


def policy_sources() -> dict[str, str]:
    """Policy text by file name without the extension, in name order."""
    folder = files(__package__).joinpath("policies")
    sources = {
        f.name.removesuffix(".md"): f.read_text("utf-8") for f in folder.iterdir() if f.name.endswith(".md")
    }
    return dict(sorted(sources.items()))
