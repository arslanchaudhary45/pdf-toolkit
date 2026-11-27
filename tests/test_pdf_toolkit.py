"""Unit tests for the PDF Toolkit service layer (pdf_toolkit.py).

Run from the project folder with:

    pip install -r requirements-dev.txt
    pytest

Tests build their PDFs with pypdf in ``tmp_path``, so they never
touch real files.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

import pdf_toolkit


def make_pdf(path: Path, pages: int = 1, title: str | None = None) -> Path:
    """Write a blank PDF with ``pages`` pages to ``path`` and return it."""
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=300)
    if title is not None:
        writer.add_metadata({"/Title": title})
    with open(path, "wb") as f:
        writer.write(f)
    return path


def page_count(data: bytes) -> int:
    """Return the number of pages in PDF ``data``."""
    import io

    return len(PdfReader(io.BytesIO(data)).pages)


@pytest.fixture
def three_page(tmp_path) -> Path:
    """A 3-page test PDF."""
    return make_pdf(tmp_path / "input.pdf", pages=3, title="Test Doc")


@pytest.fixture
def two_page(tmp_path) -> Path:
    """A 2-page test PDF."""
    return make_pdf(tmp_path / "second.pdf", pages=2)


def test_parse_pages_happy_path():
    """Page specs parse to sorted, deduplicated 0-based indexes."""
    assert pdf_toolkit.parse_pages("1,3-5", 6) == [0, 2, 3, 4]
    assert pdf_toolkit.parse_pages("3,1,3", 6) == [0, 2]
    assert pdf_toolkit.parse_pages(" 2 ", 6) == [1]


def test_parse_pages_rejects_bad_specs():
    """Bad syntax, empty specs and out-of-range pages raise PdfError."""
    with pytest.raises(pdf_toolkit.PdfError, match="Invalid page number"):
        pdf_toolkit.parse_pages("abc", 3)
    with pytest.raises(pdf_toolkit.PdfError, match="Invalid page range"):
        pdf_toolkit.parse_pages("3-1", 3)
    with pytest.raises(pdf_toolkit.PdfError, match="Invalid page range"):
        pdf_toolkit.parse_pages("0-2", 3)
    with pytest.raises(pdf_toolkit.PdfError, match="out of range"):
        pdf_toolkit.parse_pages("4", 3)
    with pytest.raises(pdf_toolkit.PdfError, match="out of range"):
        pdf_toolkit.parse_pages("0", 3)
    with pytest.raises(pdf_toolkit.PdfError, match="No pages selected"):
        pdf_toolkit.parse_pages("", 3)
    with pytest.raises(pdf_toolkit.PdfError, match="No pages selected"):
        pdf_toolkit.parse_pages(" , ", 3)


def test_parse_ranges_happy_path():
    """Range specs parse to inclusive 0-based (start, end) pairs."""
    assert pdf_toolkit.parse_ranges("1-3,5", 6) == [(0, 2), (4, 4)]
    assert pdf_toolkit.parse_ranges("2", 6) == [(1, 1)]


def test_parse_ranges_rejects_bad_specs():
    """Bad ranges and out-of-range ranges raise PdfError."""
    with pytest.raises(pdf_toolkit.PdfError, match="Invalid page number"):
        pdf_toolkit.parse_ranges("x", 3)
    with pytest.raises(pdf_toolkit.PdfError, match="out of range"):
        pdf_toolkit.parse_ranges("2-1", 3)
    with pytest.raises(pdf_toolkit.PdfError, match="out of range"):
        pdf_toolkit.parse_ranges("1-4", 3)
    with pytest.raises(pdf_toolkit.PdfError, match="No page ranges given"):
        pdf_toolkit.parse_ranges("", 3)


def test_merge_pdfs_combines_in_order(three_page, two_page):
    """Merging keeps input order and the total page count."""
    data = pdf_toolkit.merge_pdfs([three_page, two_page])
    assert page_count(data) == 5


def test_merge_pdfs_empty_and_missing_raise(tmp_path):
    """Merging nothing, or a missing file, raises PdfError."""
    with pytest.raises(pdf_toolkit.PdfError, match="No PDF files"):
        pdf_toolkit.merge_pdfs([])
    with pytest.raises(pdf_toolkit.PdfError, match="File not found"):
        pdf_toolkit.merge_pdfs([tmp_path / "missing.pdf"])


def test_split_pdf_one_per_page(three_page):
    """Without ranges, splitting gives one file per page."""
    parts = pdf_toolkit.split_pdf(three_page)
    assert [name for name, _ in parts] == [
        "input_page_1.pdf", "input_page_2.pdf", "input_page_3.pdf"]
    assert all(page_count(data) == 1 for _, data in parts)


def test_split_pdf_ranges(three_page):
    """With ranges, splitting gives one file per range."""
    parts = pdf_toolkit.split_pdf(three_page, "1-2,3")
    assert [name for name, _ in parts] == [
        "input_pages_1-2.pdf", "input_pages_3-3.pdf"]
    assert [page_count(data) for _, data in parts] == [2, 1]


def test_split_pdf_bad_ranges_raise(three_page):
    """A bad range spec or a missing file raises PdfError."""
    with pytest.raises(pdf_toolkit.PdfError, match="out of range"):
        pdf_toolkit.split_pdf(three_page, "1-9")
    with pytest.raises(pdf_toolkit.PdfError, match="File not found"):
        pdf_toolkit.split_pdf("/nope/missing.pdf")


def test_rotate_pdf_all_pages(three_page):
    """Rotating all pages sets every page's rotation."""
    data = pdf_toolkit.rotate_pdf(three_page, 90)
    reader = PdfReader(__import__("io").BytesIO(data))
    assert all((p.get("/Rotate") or 0) == 90 for p in reader.pages)


def test_rotate_pdf_selected_pages_only(three_page):
    """Rotating selected pages leaves the others untouched."""
    data = pdf_toolkit.rotate_pdf(three_page, 180, "2")
    reader = PdfReader(__import__("io").BytesIO(data))
    rotations = [(p.get("/Rotate") or 0) for p in reader.pages]
    assert rotations == [0, 180, 0]


def test_rotate_pdf_bad_angle_and_pages_raise(three_page):
    """Bad angles, bad page specs and missing files raise PdfError."""
    with pytest.raises(pdf_toolkit.PdfError, match="Angle must be"):
        pdf_toolkit.rotate_pdf(three_page, 45)
    with pytest.raises(pdf_toolkit.PdfError, match="Angle must be"):
        pdf_toolkit.rotate_pdf(three_page, 0)
    with pytest.raises(pdf_toolkit.PdfError, match="out of range"):
        pdf_toolkit.rotate_pdf(three_page, 90, "9")
    with pytest.raises(pdf_toolkit.PdfError, match="File not found"):
        pdf_toolkit.rotate_pdf("/nope/missing.pdf", 90)


def test_extract_pdf_selected_pages(three_page):
    """Extracting copies only the requested pages, in order."""
    data = pdf_toolkit.extract_pdf(three_page, "3,1")
    assert page_count(data) == 2


def test_extract_pdf_bad_input_raises(three_page):
    """Empty, bad or out-of-range page specs raise PdfError."""
    with pytest.raises(pdf_toolkit.PdfError, match="Pages are required"):
        pdf_toolkit.extract_pdf(three_page, "")
    with pytest.raises(pdf_toolkit.PdfError, match="Invalid page number"):
        pdf_toolkit.extract_pdf(three_page, "x")
    with pytest.raises(pdf_toolkit.PdfError, match="out of range"):
        pdf_toolkit.extract_pdf(three_page, "1,5")


def test_pdf_info_reports_pages_and_metadata(three_page):
    """pdf_info returns the count, metadata and per-page sizes."""
    info = pdf_toolkit.pdf_info(three_page)
    assert info["page_count"] == 3
    assert info["filename"] == "input.pdf"
    assert info["meta"].get("Title") == "Test Doc"
    assert len(info["pages"]) == 3
    assert info["pages"][0] == {
        "number": 1, "width": 200.0, "height": 300.0, "rotation": 0}


def test_pdf_info_missing_file_raises(tmp_path):
    """pdf_info on a missing file raises PdfError."""
    with pytest.raises(pdf_toolkit.PdfError, match="File not found"):
        pdf_toolkit.pdf_info(tmp_path / "missing.pdf")


def test_pdf_error_is_value_error():
    """PdfError is a ValueError, so old except ValueError code still works."""
    assert issubclass(pdf_toolkit.PdfError, ValueError)


def test_read_pdf_missing_raises_pdf_error(tmp_path):
    """read_pdf on a missing file raises PdfError, not FileNotFoundError."""
    with pytest.raises(pdf_toolkit.PdfError, match="File not found"):
        pdf_toolkit.read_pdf(tmp_path / "missing.pdf")


def test_read_pdf_corrupt_raises_pdf_error(tmp_path):
    """read_pdf on a non-PDF file raises PdfError."""
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"this is not a pdf at all")
    with pytest.raises(pdf_toolkit.PdfError):
        pdf_toolkit.read_pdf(bad)
