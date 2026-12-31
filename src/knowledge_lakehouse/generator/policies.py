"""Turns the policy text files into PDFs."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import yaml
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from knowledge_lakehouse.generator.answer_key import AnswerKey, ErrorType, PlantedError
from knowledge_lakehouse.generator.content import load_yaml, policy_sources

ACCENT = colors.HexColor("#1F3A5F")
STYLES = getSampleStyleSheet()
BODY = ParagraphStyle("Body", parent=STYLES["BodyText"], fontSize=11, leading=17, spaceAfter=8)
CELL = ParagraphStyle("Cell", parent=BODY, fontSize=10, leading=13, spaceAfter=0)
HEADING = ParagraphStyle("Heading", parent=STYLES["Heading2"], textColor=ACCENT, spaceBefore=12)
TITLE = ParagraphStyle("PolicyTitle", parent=STYLES["Title"], textColor=ACCENT, alignment=0)


@dataclass(frozen=True)
class Policy:
    name: str
    details: dict[str, Any]
    body: str

    @classmethod
    def parse(cls, name: str, source: str) -> "Policy":
        _, header, body = source.split("---\n", maxsplit=2)
        return cls(name, yaml.safe_load(header), body)


def load_policies() -> list[Policy]:
    return [Policy.parse(name, source) for name, source in policy_sources().items()]


def record_outdated_versions(policies: list[Policy], key: AnswerKey) -> None:
    latest: dict[str, Policy] = {}
    for policy in policies:
        current = latest.get(policy.details["id"])
        if current is None or policy.details["effective_date"] > current.details["effective_date"]:
            latest[policy.details["id"]] = policy
    for policy in policies:
        newest = latest[policy.details["id"]]
        if policy is not newest:
            key.add(
                PlantedError(
                    "pdf.policies",
                    policy.name,
                    ErrorType.OUTDATED_POLICY_VERSION,
                    str(policy.details["version"]),
                    str(newest.details["version"]),
                )
            )


def write_policy_pdf(policy: Policy, folder: Path) -> None:
    company = load_yaml("catalog.yaml")["company"]
    details = policy.details
    footer = f"{company} | {details['title']} | Version {details['version']}"

    def draw_footer(canvas: Canvas, document: SimpleDocTemplate) -> None:
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.grey)
        canvas.drawString(20 * mm, 12 * mm, footer)
        canvas.drawRightString(A4[0] - 20 * mm, 12 * mm, f"Page {document.page}")

    document = SimpleDocTemplate(
        str(folder / f"{policy.name}.pdf"),
        pagesize=A4,
        margins=20 * mm,
        title=details["title"],
        author=company,
        invariant=1,  # leaves out the creation time, so the same text gives the same file
    )
    document.build([*_header(policy), *_body(policy.body)], onFirstPage=draw_footer, onLaterPages=draw_footer)


def _header(policy: Policy) -> list[Flowable]:
    details = policy.details
    facts = (
        f"Policy {details['id']} | Version {details['version']} | "
        f"Effective {details['effective_date']:%d %B %Y} | Owner: {details['owner']}"
    )
    return [Paragraph(escape(details["title"]), TITLE), Paragraph(escape(facts), BODY), Spacer(1, 4 * mm)]


def _body(text: str) -> list[Flowable]:
    """Supports what the policies use: headings (##), table rows (|) and paragraphs."""
    parts: list[Flowable] = []
    rows: list[list[Paragraph]] = []
    for line in [*text.splitlines(), ""]:
        if line.startswith("|"):
            rows.append([Paragraph(escape(cell.strip()), CELL) for cell in line.strip("|").split("|")])
            continue
        if rows:
            parts += [_table(rows), Spacer(1, 3 * mm)]
            rows = []
        if line.startswith("## "):
            parts.append(Paragraph(escape(line[3:]), HEADING))
        elif line.strip():
            parts.append(Paragraph(escape(line), BODY))
    return parts


def _table(rows: list[list[Paragraph]]) -> Table:
    style = TableStyle(
        [
            ("GRID", (0, 0), (-1, -1), 0.5, colors.lightgrey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EEF5")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]
    )
    return Table(rows, colWidths=[(A4[0] - 50 * mm) / len(rows[0])] * len(rows[0]), style=style, repeatRows=1)
