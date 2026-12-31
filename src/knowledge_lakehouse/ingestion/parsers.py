"""Reads one source file into records of plain text."""

import csv
import re
from pathlib import Path

import pdfplumber
from bs4 import BeautifulSoup, Tag

from knowledge_lakehouse.ingestion.files import FileSource, Record

PRODUCT_COLUMNS = ("product_id", "product_name", "brand", "category", "list_price", "launch_date")
PRODUCT_RENAMES = {"unit_price": "list_price"}  # the export's new name to our standard name


class UnexpectedFormatError(ValueError):
    """The file does not have the layout we know how to read."""


def parse_products(path: Path) -> list[Record]:
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.reader(file)
        header = next(reader, [])
        columns = [PRODUCT_RENAMES.get(name, name) for name in header]
        if sorted(columns) != sorted(PRODUCT_COLUMNS):
            unknown = sorted(set(columns) - set(PRODUCT_COLUMNS))
            missing = sorted(set(PRODUCT_COLUMNS) - set(columns))
            raise UnexpectedFormatError(f"{path.name}: unknown columns {unknown}, missing columns {missing}")
        records: list[Record] = []
        for line, values in enumerate(reader, start=2):
            if len(values) != len(columns):
                raise UnexpectedFormatError(f"{path.name}, line {line}: expected {len(columns)} values")
            records.append(dict(zip(columns, values, strict=True)))
        return records


def parse_tickets(path: Path) -> list[Record]:
    """Keep each line exactly as received, so an unreadable ticket can be quarantined later."""
    return [{"payload": line} for line in path.read_text("utf-8").splitlines() if line.strip()]


def parse_policy(path: Path) -> list[Record]:
    with pdfplumber.open(path) as pdf:
        return [{"page": str(page.page_number), "text": _page_text(page)} for page in pdf.pages]


def _page_text(page: pdfplumber.page.Page) -> str:
    """Page text in reading order, with each table row on one line and its cells separated by `|`."""
    parts, top = [], 0.0
    for table in sorted(page.find_tables(), key=lambda found: found.bbox[1]):
        parts.append(page.crop((0, top, page.width, table.bbox[1])).extract_text())
        parts += [" | ".join(_collapse(cell or "") for cell in row) for row in table.extract()]
        top = table.bbox[3]
    parts.append(page.crop((0, top, page.width, page.height)).extract_text())
    return "\n".join(part for part in parts if part)


def parse_guidance(path: Path) -> list[Record]:
    """Split a GOV.UK page into its sections. The first section is the text before any heading."""
    page = BeautifulSoup(path.read_text("utf-8"), "html.parser")
    title, content = page.find("h1"), page.select_one("main .gem-c-govspeak")
    canonical = page.find("link", rel="canonical")
    if not (isinstance(title, Tag) and isinstance(content, Tag) and isinstance(canonical, Tag)):
        raise UnexpectedFormatError(f"{path.name}: this does not look like a GOV.UK guidance page")

    sections: list[tuple[str, list[str]]] = [("Overview", [])]
    for element in content.find_all(recursive=False):
        if element.name == "h2":
            sections.append((_clean(element), []))
        else:
            sections[-1][1].append(_clean(element))
    return [
        {
            "url": str(canonical["href"]),
            "title": _clean(title),
            "section": heading,
            "text": "\n".join(text for text in paragraphs if text),
        }
        for heading, paragraphs in sections
        if any(paragraphs)
    ]


def _clean(element: Tag) -> str:
    items = element.find_all("li")
    if items:
        return "\n".join(f"- {_collapse(item.get_text(' '))}" for item in items)
    return _collapse(element.get_text(" "))


def _collapse(text: str) -> str:
    return re.sub(r"\s+([.,;:])", r"\1", " ".join(text.split()))


PRODUCTS = FileSource("product_files", "products_*.csv", PRODUCT_COLUMNS, parse_products)
TICKETS = FileSource("tickets", "tickets_*.jsonl", ("payload",), parse_tickets)
POLICIES = FileSource(
    "policy_pages", "*.pdf", ("page", "text"), parse_policy, mirrors_folder=True, parser_version=2
)
GUIDANCE = FileSource("guidance_sections", "*.html", ("url", "title", "section", "text"), parse_guidance)
