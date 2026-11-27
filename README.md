# PDF Toolkit

Merge, split, rotate, and extract pages from PDF documents.

## Setup

```bash
cd pdf-toolkit
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Requirements

- Python 3.12+
- pypdf

## Web app

```bash
cd pdf-toolkit
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000 in your browser. The web app has the same
features as the command line: upload forms for merge, split, rotate and
extract (results download as files), plus an info page showing page count
and metadata. Set the `PORT` environment variable to run on a different
port.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests in `tests/` cover the service layer in `pdf_toolkit.py`:
merging, splitting, rotating and extracting pages, `pdf_info`, page
spec parsing, validation errors, missing files and corrupted PDFs.

## Architecture

- `pdf_toolkit.py` — the service layer: PDF rules, validation and
  page-spec parsing (typed functions, `PdfError` on bad input).
  The `cmd_*` functions at the bottom are thin command-line wrappers
  around it. Service functions return `bytes` (or plain data), so the
  web app can send them as downloads.
- `app.py` — the Flask web UI: thin routes that validate HTTP input
  and call the service. No PDF rules live in the routes.
- `templates/` + `static/` — the web pages and the shared design
  system (same layout, colors and components as the other projects).

## What it does

`pdf_toolkit.py` is a command-line tool built on [pypdf](https://pypdf.readthedocs.io/)
with five commands:

- `merge` — combine multiple PDFs into one, in the order given.
- `split` — split one PDF into single-page PDFs, or into files by page range.
- `rotate` — rotate all pages, or selected pages, by 90, 180, or 270 degrees.
- `extract` — copy given pages into a new PDF.
- `info` — show page count, metadata, and per-page size/rotation.

Page numbers in `--pages` / `--ranges` are 1-based, e.g. `"1,3-5"`.

## Usage

```bash
python pdf_toolkit.py <command> [OPTIONS]
```

## Examples

```bash
# Merge three PDFs into one
python pdf_toolkit.py merge a.pdf b.pdf c.pdf -o merged.pdf

# Split into one file per page (into input_pages/)
python pdf_toolkit.py split input.pdf

# Split into page-range files (pages 1-3 and page 5)
python pdf_toolkit.py split input.pdf --ranges "1-3,5" -o parts/

# Rotate every page 90 degrees clockwise
python pdf_toolkit.py rotate input.pdf --angle 90 -o rotated.pdf

# Rotate only pages 2 and 4-5 by 180 degrees
python pdf_toolkit.py rotate input.pdf --angle 180 --pages "2,4-5" -o rotated.pdf

# Extract pages 1, 3 and 4 into a new PDF
python pdf_toolkit.py extract input.pdf --pages "1,3-4" -o extracted.pdf

# Show page count and metadata
python pdf_toolkit.py info input.pdf
```
