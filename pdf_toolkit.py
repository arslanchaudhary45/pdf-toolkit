#!/usr/bin/env python3
"""PDF Toolkit — merge, split, rotate, and extract pages from PDF documents.

Architecture
------------
This module is the **service layer**: pure typed functions that own the
PDF rules and validation (``parse_pages`` / ``parse_ranges`` plus
``merge_pdfs``, ``split_pdf``, ``rotate_pdf``, ``extract_pdf`` and
``pdf_info``). They return ``bytes`` (or plain data) and raise
:class:`PdfError` on bad input or a missing file instead of printing
or exiting, so the command-line app and the Flask web app (``app.py``)
can both use them.

The ``cmd_*`` functions at the bottom are the thin command-line
wrappers: they turn parsed arguments into service calls, write the
resulting files and print the results. ``app.py`` does the same for
HTTP requests, sending the returned bytes as downloads.

Requires: pypdf  (pip install -r requirements.txt)

Usage:
    python pdf_toolkit.py merge a.pdf b.pdf -o merged.pdf
    python pdf_toolkit.py split input.pdf -o pages/
    python pdf_toolkit.py split input.pdf --ranges "1-3,5" -o parts/
    python pdf_toolkit.py rotate input.pdf --angle 90 -o rotated.pdf
    python pdf_toolkit.py rotate input.pdf --angle 180 --pages "2,4-5" -o rotated.pdf
    python pdf_toolkit.py extract input.pdf --pages "1,3-4" -o extracted.pdf
    python pdf_toolkit.py info input.pdf
"""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

from pypdf import PdfReader, PdfWriter

VALID_ANGLES = (90, 180, 270)


class PdfError(ValueError):
    """Raised when a PDF operation is invalid (bad input, missing file)."""


# ---------------------------------------------------------------------------
# Parsing helpers (pure, raise PdfError)
# ---------------------------------------------------------------------------

def parse_pages(spec: str, page_count: int) -> list[int]:
    """Parse a 1-based page spec like "1,3-5" into sorted 0-based indexes.

    Raises :class:`PdfError` on bad syntax or out-of-range pages.
    """
    pages: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_s, end_s = part.split("-", 1)
            try:
                start, end = int(start_s), int(end_s)
            except ValueError:
                raise PdfError(f"Invalid page range {part!r}.")
            if start < 1 or end < start:
                raise PdfError(f"Invalid page range {part!r}.")
            pages.extend(range(start - 1, end))
        else:
            try:
                pages.append(int(part) - 1)
            except ValueError:
                raise PdfError(f"Invalid page number {part!r}.")
    pages = sorted(set(pages))
    for p in pages:
        if p < 0 or p >= page_count:
            raise PdfError(
                f"Page {p + 1} is out of range (document has "
                f"{page_count} page(s))."
            )
    if not pages:
        raise PdfError("No pages selected.")
    return pages


def parse_ranges(spec: str, page_count: int) -> list[tuple[int, int]]:
    """Parse "1-3,5" into [(0, 2), (4, 4)] — inclusive 0-based ranges.

    Raises :class:`PdfError` on bad syntax or out-of-range pages.
    """
    ranges: list[tuple[int, int]] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_s, end_s = part.split("-", 1)
            try:
                start, end = int(start_s), int(end_s)
            except ValueError:
                raise PdfError(f"Invalid page range {part!r}.")
        else:
            try:
                start = end = int(part)
            except ValueError:
                raise PdfError(f"Invalid page number {part!r}.")
        if start < 1 or end < start or end > page_count:
            raise PdfError(
                f"Page range {part!r} is out of range (document has "
                f"{page_count} page(s))."
            )
        ranges.append((start - 1, end - 1))
    if not ranges:
        raise PdfError("No page ranges given.")
    return ranges


def read_pdf(path: Path) -> PdfReader:
    """Open the PDF at ``path`` and return its reader.

    Raises :class:`PdfError` when the file is missing or unreadable.
    """
    if not path.is_file():
        raise PdfError(f"File not found: {path}")
    try:
        return PdfReader(str(path))
    except Exception as exc:
        raise PdfError(f"Could not read PDF {path}: {exc}")


def write_pdf(writer: PdfWriter, path: Path) -> None:
    """Write ``writer``'s PDF to ``path``, creating parent folders."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        writer.write(f)


def writer_to_bytes(writer: PdfWriter) -> bytes:
    """Serialise ``writer``'s PDF and return it as bytes."""
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _validate_angle(angle: int) -> int:
    """Return ``angle`` when it is 90, 180 or 270, else raise PdfError."""
    if angle not in VALID_ANGLES:
        raise PdfError(f"Angle must be 90, 180, or 270 (got {angle}).")
    return angle


# ---------------------------------------------------------------------------
# Service operations (return bytes / data, raise PdfError)
# ---------------------------------------------------------------------------

def merge_pdfs(paths: list[Path | str]) -> bytes:
    """Merge the PDFs at ``paths`` (in order) into one PDF, as bytes.

    Raises :class:`PdfError` when no paths are given, a file is
    missing, or a file cannot be read.
    """
    if not paths:
        raise PdfError("No PDF files given to merge.")
    writer = PdfWriter()
    for input_path in paths:
        reader = read_pdf(Path(input_path))
        for page in reader.pages:
            writer.add_page(page)
    return writer_to_bytes(writer)


def split_pdf(path: Path | str, ranges: str | None = None,
              stem: str | None = None) -> list[tuple[str, bytes]]:
    """Split the PDF at ``path`` into parts, as ``(name, bytes)`` pairs.

    ``ranges`` is a spec like ``"1-3,5"`` (one file per range); when it
    is ``None`` there is one file per page. Part names use ``stem``
    (default: the input file's stem). Raises :class:`PdfError`
    on a missing file or a bad range spec.
    """
    path = Path(path)
    reader = read_pdf(path)
    page_count = len(reader.pages)
    stem = stem if stem is not None else path.stem
    if ranges:
        parsed = parse_ranges(ranges, page_count)
    else:
        parsed = [(i, i) for i in range(page_count)]
    parts: list[tuple[str, bytes]] = []
    for start, end in parsed:
        writer = PdfWriter()
        for p in range(start, end + 1):
            writer.add_page(reader.pages[p])
        if ranges:
            name = f"{stem}_pages_{start + 1}-{end + 1}.pdf"
        else:
            name = f"{stem}_page_{start + 1}.pdf"
        parts.append((name, writer_to_bytes(writer)))
    return parts


def rotate_pdf(path: Path | str, angle: int,
               pages: str | None = None) -> bytes:
    """Rotate pages of the PDF at ``path`` by ``angle`` degrees, as bytes.

    ``pages`` is a spec like ``"1,3-5"``; when it is ``None`` every
    page is rotated. Raises :class:`PdfError` on a missing file, a bad
    angle (anything but 90, 180 or 270) or a bad page spec.
    """
    _validate_angle(angle)
    path = Path(path)
    reader = read_pdf(path)
    page_count = len(reader.pages)
    if pages:
        targets = parse_pages(pages, page_count)
    else:
        targets = list(range(page_count))
    writer = PdfWriter()
    for i, page in enumerate(reader.pages):
        if i in targets:
            page.rotate(angle)
        writer.add_page(page)
    return writer_to_bytes(writer)


def extract_pdf(path: Path | str, pages: str) -> bytes:
    """Copy the pages in ``pages`` (e.g. ``"1,3-4"``) into a new PDF, as bytes.

    Raises :class:`PdfError` on a missing file or a bad page spec.
    """
    if not (pages or "").strip():
        raise PdfError('Pages are required, e.g. "1,3-4".')
    path = Path(path)
    reader = read_pdf(path)
    targets = parse_pages(pages, len(reader.pages))
    writer = PdfWriter()
    for p in targets:
        writer.add_page(reader.pages[p])
    return writer_to_bytes(writer)


def pdf_info(path: Path | str) -> dict:
    """Return info about the PDF at ``path``.

    The dict has ``filename``, ``page_count``, ``meta`` (a
    ``{key: value}`` dict with the leading ``/`` stripped) and
    ``pages`` (a list of ``{number, width, height, rotation}`` dicts).
    Raises :class:`PdfError` on a missing or unreadable file.
    """
    path = Path(path)
    reader = read_pdf(path)
    meta: dict[str, str] = {}
    if reader.metadata:
        for key, value in reader.metadata.items():
            if value is not None:
                meta[key.lstrip("/")] = str(value)
    pages: list[dict] = []
    for i, page in enumerate(reader.pages, start=1):
        box = page.mediabox
        pages.append({
            "number": i,
            "width": round(float(box.width), 1),
            "height": round(float(box.height), 1),
            "rotation": page.get("/Rotate") or 0,
        })
    return {"filename": path.name, "page_count": len(reader.pages),
            "meta": meta, "pages": pages}


# ---------------------------------------------------------------------------
# Command-line wrappers (thin: arguments -> service -> printed output)
# ---------------------------------------------------------------------------

def cmd_merge(args: argparse.Namespace) -> int:
    """Merge PDFs from parsed CLI arguments."""
    try:
        data = merge_pdfs(args.inputs)
    except PdfError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    total = 0
    for input_path in args.inputs:
        count = pdf_info(Path(input_path))["page_count"]
        total += count
        print(f"Added {count} page(s) from {input_path}")
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(data)
    print(f"Merged {len(args.inputs)} file(s), {total} page(s) -> {output}")
    return 0


def cmd_split(args: argparse.Namespace) -> int:
    """Split a PDF from parsed CLI arguments."""
    try:
        if args.ranges:
            ranges = parse_ranges(args.ranges, pdf_info(Path(args.input))["page_count"])
        else:
            page_count = pdf_info(Path(args.input))["page_count"]
            ranges = [(i, i) for i in range(page_count)]
        parts = split_pdf(Path(args.input), args.ranges)
    except PdfError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    page_count = pdf_info(Path(args.input))["page_count"]
    for (name, data), (start, end) in zip(parts, ranges):
        output = out_dir / name
        output.write_bytes(data)
        print(f"Pages {start + 1}-{end + 1} -> {output}")
    print(f"Split {page_count} page(s) into {len(parts)} file(s) in {out_dir}")
    return 0


def cmd_rotate(args: argparse.Namespace) -> int:
    """Rotate pages of a PDF from parsed CLI arguments."""
    try:
        data = rotate_pdf(Path(args.input), args.angle, args.pages)
    except PdfError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    page_count = pdf_info(Path(args.input))["page_count"]
    if args.pages:
        targets = parse_pages(args.pages, page_count)
    else:
        targets = list(range(page_count))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(data)
    print(f"Rotated {len(targets)} page(s) by {args.angle} degrees -> {output}")
    return 0


def cmd_extract(args: argparse.Namespace) -> int:
    """Extract pages from a PDF from parsed CLI arguments."""
    try:
        data = extract_pdf(Path(args.input), args.pages)
    except PdfError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    page_count = pdf_info(Path(args.input))["page_count"]
    targets = parse_pages(args.pages, page_count)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(data)
    print(f"Extracted page(s) {[p + 1 for p in targets]} -> {output}")
    return 0


def cmd_info(args: argparse.Namespace) -> int:
    """Show PDF info from parsed CLI arguments."""
    try:
        info = pdf_info(Path(args.input))
    except PdfError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"File: {args.input}")
    print(f"Pages: {info['page_count']}")
    if info["meta"]:
        for key, value in info["meta"].items():
            print(f"{key}: {value}")
    else:
        print("Metadata: none")
    for page in info["pages"]:
        print(f"Page {page['number']}: {page['width']:.1f} x "
              f"{page['height']:.1f} pt (rotation {page['rotation']})")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for the command-line app."""
    parser = argparse.ArgumentParser(
        prog="pdf-toolkit",
        description="Merge, split, rotate, and extract pages from PDF documents.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    merge = subparsers.add_parser("merge", help="Merge multiple PDFs into one.")
    merge.add_argument("inputs", nargs="+", help="Input PDF files, in order.")
    merge.add_argument("-o", "--output", required=True, help="Output PDF file.")
    merge.set_defaults(func=cmd_merge)

    split = subparsers.add_parser(
        "split", help="Split a PDF into single-page PDFs or page ranges.")
    split.add_argument("input", help="Input PDF file.")
    split.add_argument("-o", "--output-dir", default=None,
                       help="Output directory (default: <stem>_pages next to "
                            "the input file).")
    split.add_argument("--ranges", default=None, metavar="RANGES",
                       help='Page ranges, e.g. "1-3,5". Without this, one '
                            "file per page is created.")
    split.set_defaults(func=cmd_split)

    rotate = subparsers.add_parser(
        "rotate", help="Rotate pages by 90, 180, or 270 degrees.")
    rotate.add_argument("input", help="Input PDF file.")
    rotate.add_argument("-o", "--output", required=True, help="Output PDF file.")
    rotate.add_argument("--angle", type=int, required=True,
                        choices=[90, 180, 270], help="Rotation angle.")
    rotate.add_argument("--pages", default=None, metavar="PAGES",
                        help='Pages to rotate, e.g. "1,3-5". Default: all pages.')
    rotate.set_defaults(func=cmd_rotate)

    extract = subparsers.add_parser(
        "extract", help="Extract given pages into a new PDF.")
    extract.add_argument("input", help="Input PDF file.")
    extract.add_argument("-o", "--output", required=True, help="Output PDF file.")
    extract.add_argument("--pages", required=True, metavar="PAGES",
                         help='Pages to extract, e.g. "1,3-4".')
    extract.set_defaults(func=cmd_extract)

    info = subparsers.add_parser(
        "info", help="Show page count and metadata for a PDF.")
    info.add_argument("input", help="Input PDF file.")
    info.set_defaults(func=cmd_info)

    args = parser.parse_args(argv)
    if args.command == "split" and args.output_dir is None:
        args.output_dir = str(Path(args.input).with_suffix("").parent
                              / (Path(args.input).stem + "_pages"))
    try:
        return args.func(args)
    except PdfError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
