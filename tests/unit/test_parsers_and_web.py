"""File parsers and web downloads, with small samples and a local server. No live sites."""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

import pytest
import requests
from urllib3.util import Retry

from knowledge_lakehouse.ingestion.parsers import UnexpectedFormatError, parse_guidance, parse_products
from knowledge_lakehouse.ingestion.web import RETRIES, create_session, download_pages

HEADER = "product_id,product_name,brand,category,{price},launch_date\n"
ROW = "P0001,X200 Speaker,Quillmark,Speakers,129.99,2023-11-02\n"
GUIDANCE_PAGE = """
<html><head><link rel="canonical" href="https://example.org/refunds"></head><body><main>
<h1> Sample guidance </h1><p>Menu text to ignore</p>
<div class="gem-c-govspeak"><p>Opening <a href="#">text</a>.</p>
<h2>Online orders</h2><p>First rule.</p><ul><li>one</li><li>two</li></ul></div>
</main></body></html>
"""


def write(folder: Path, name: str, text: str) -> Path:
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("price_column", ["list_price", "unit_price"])
def test_both_price_columns_become_list_price(tmp_path: Path, price_column: str) -> None:
    records = parse_products(write(tmp_path, "products.csv", HEADER.format(price=price_column) + ROW))
    assert records[0]["list_price"] == "129.99"


def test_unknown_column_gives_a_clear_error(tmp_path: Path) -> None:
    path = write(tmp_path, "products_2026-01.csv", HEADER.format(price="cost") + ROW)
    with pytest.raises(UnexpectedFormatError, match=r"products_2026-01.csv: unknown columns \['cost'\]"):
        parse_products(path)


def test_short_row_is_reported_with_its_line_number(tmp_path: Path) -> None:
    path = write(tmp_path, "products.csv", HEADER.format(price="list_price") + ROW + "P0002,Broken\n")
    with pytest.raises(UnexpectedFormatError, match="line 3"):
        parse_products(path)


def test_guidance_is_split_into_sections(tmp_path: Path) -> None:
    sections = parse_guidance(write(tmp_path, "page.html", GUIDANCE_PAGE))
    assert [(s["section"], s["text"]) for s in sections] == [
        ("Overview", "Opening text."),
        ("Online orders", "First rule.\n- one\n- two"),
    ]
    assert {(s["title"], s["url"]) for s in sections} == {("Sample guidance", "https://example.org/refunds")}


def test_changed_page_layout_is_an_error_not_an_empty_result(tmp_path: Path) -> None:
    with pytest.raises(UnexpectedFormatError):
        parse_guidance(write(tmp_path, "page.html", "<html><body><h1>New layout</h1></body></html>"))


class FlakyHandler(BaseHTTPRequestHandler):
    """Fails twice with 503, then answers. `/gone` always gives 404."""

    requests_seen: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        self.requests_seen.append(self.path)
        status = 404 if self.path == "/gone" else 503 if self.requests_seen.count(self.path) <= 2 else 200
        self.send_response(status)
        self.send_header("Content-Length", "4")
        self.end_headers()
        self.wfile.write(b"page")

    def log_message(self, format: str, *args: object) -> None:
        """Keep test output quiet."""


@pytest.fixture
def server() -> Iterator[str]:
    FlakyHandler.requests_seen.clear()
    with HTTPServer(("127.0.0.1", 0), FlakyHandler) as http:
        threading.Thread(target=http.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{http.server_port}"
        http.shutdown()


def fast_session() -> requests.Session:
    retries: Retry = RETRIES.new(backoff_factor=0)
    return create_session(retries)


def test_temporary_failures_are_retried_and_pages_reused(tmp_path: Path, server: str) -> None:
    urls = {"guide": f"{server}/guide"}
    assert download_pages(tmp_path, urls, pause=0, session=fast_session()) == 1
    assert (tmp_path / "guide.html").read_text() == "page"
    assert len(FlakyHandler.requests_seen) == 3

    assert download_pages(tmp_path, urls, pause=0, session=fast_session()) == 0
    assert len(FlakyHandler.requests_seen) == 3, "a saved page must not be requested again"


def test_missing_page_fails_at_once_and_saves_nothing(tmp_path: Path, server: str) -> None:
    with pytest.raises(requests.HTTPError):
        download_pages(tmp_path, {"gone": f"{server}/gone"}, pause=0, session=fast_session())
    assert len(FlakyHandler.requests_seen) == 1
    assert not list(tmp_path.iterdir())
