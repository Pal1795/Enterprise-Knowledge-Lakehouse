"""Splits documents into passages that keep their source, section and page."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

SECTION_HEADING = re.compile(r"^(\d+\. [A-Z].{2,80})$", re.MULTILINE)
MAX_CHARACTERS = 1200


@dataclass(frozen=True)
class PolicyPage:
    policy_id: str
    title: str
    version: str
    effective_from: date
    is_current: bool
    page: int
    text: str


@dataclass(frozen=True)
class GuidanceSection:
    url: str
    title: str
    section: str
    text: str


@dataclass(frozen=True)
class Passage:
    passage_id: str
    text: str
    title: str
    section: str
    kind: str  # "policy" or "guidance"
    location: str  # page number, or web address
    version: str = ""
    is_current: bool = True

    @property
    def text_to_embed(self) -> str:
        """The title and section carry meaning that the passage itself often leaves out."""
        return f"{self.title}. {self.section}\n{self.text}"


def split_policies(pages: Iterable[PolicyPage]) -> list[Passage]:
    """One passage per numbered section. A section that runs over a page keeps its first page number."""
    documents: dict[tuple[str, str], list[PolicyPage]] = {}
    for page in sorted(pages, key=lambda p: (p.policy_id, p.version, p.page)):
        documents.setdefault((page.policy_id, page.version), []).append(page)

    passages = []
    for (policy_id, version), document in documents.items():
        sections: list[tuple[str, int, list[str]]] = []
        for page in document:
            before, *rest = SECTION_HEADING.split(page.text)
            if sections and before.strip():
                sections[-1][2].append(before.strip())
            for heading, body in zip(rest[::2], rest[1::2], strict=True):
                sections.append((heading, page.page, [body.strip()]))
        first = document[0]
        passages += [
            Passage(
                passage_id=f"{policy_id}|{version}|{heading.split('.')[0]}",
                text="\n".join(part for part in parts if part),
                title=first.title,
                section=heading,
                kind="policy",
                location=f"page {number}",
                version=version,
                is_current=first.is_current,
            )
            for heading, number, parts in sections
        ]
    return passages


def split_guidance(sections: Iterable[GuidanceSection]) -> list[Passage]:
    return [
        Passage(
            passage_id=f"{section.url}|{section.section}|{number}",
            text=text,
            title=f"GOV.UK: {section.title}",
            section=section.section,
            kind="guidance",
            location=section.url,
        )
        for section in sections
        for number, text in enumerate(_split_long_text(section.text), start=1)
    ]


def _split_long_text(text: str) -> list[str]:
    """Group whole lines into parts of limited length."""
    parts: list[str] = []
    for line in text.splitlines():
        if parts and len(parts[-1]) + len(line) < MAX_CHARACTERS:
            parts[-1] += f"\n{line}"
        else:
            parts.append(line)
    return parts
