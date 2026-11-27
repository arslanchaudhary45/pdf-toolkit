#!/usr/bin/env python3
"""PDF Toolkit — web UI (Flask).

Thin routes only: each handler parses and validates its HTTP input,
calls one service function from :mod:`pdf_toolkit`, then sends the
returned bytes as a download or renders a page. All PDF rules live in
``pdf_toolkit.py``; nothing about PDFs is decided here. Uploads live
in a fresh per-request folder under ``uploads/`` and are removed
after the response is built.

Run it with:

    pip install -r requirements.txt
    python app.py

Then open http://127.0.0.1:5000 in your browser.
Set the PORT environment variable to use a different port.
The command-line app still works exactly as before:
python3 pdf_toolkit.py --help
"""

from __future__ import annotations

import io
import os
import shutil
import sys
import uuid
import zipfile
from pathlib import Path

from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pdf_toolkit

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-key")

APP_NAME = "PDF Toolkit"
APP_TAGLINE = "Merge, split, rotate, and extract pages from PDF documents"

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"


@app.context_processor
def inject_globals() -> dict:
    """Make the app name and tagline available to every template."""
    return {"app_name": APP_NAME, "app_tagline": APP_TAGLINE}


def new_workdir() -> Path:
    """Create a fresh per-request folder under uploads/ and return it."""
    workdir = UPLOAD_DIR / uuid.uuid4().hex
    workdir.mkdir(parents=True, exist_ok=True)
    return workdir


def cleanup_workdir(workdir: Path) -> None:
    """Delete a per-request work folder, ignoring errors."""
    shutil.rmtree(workdir, ignore_errors=True)


def save_uploads(field: str, workdir: Path,
                 multiple: bool = False) -> list[tuple[Path, str]]:
    """Save uploaded file(s); return a list of (path, original name).

    Raises :class:`pdf_toolkit.PdfError` when nothing usable was uploaded.
    """
    files = request.files.getlist(field) if multiple else [request.files[field]]
    saved: list[tuple[Path, str]] = []
    for upload in files:
        if upload is None or not upload.filename:
            continue
        name = Path(upload.filename).name
        if not name.lower().endswith(".pdf"):
            raise pdf_toolkit.PdfError(f"{name!r} is not a PDF file.")
        dest = workdir / f"{uuid.uuid4().hex}_{name}"
        upload.save(dest)
        saved.append((dest, name))
    if not saved:
        raise pdf_toolkit.PdfError("No PDF file was uploaded.")
    return saved


def send_bytes(data: bytes, workdir: Path, download_name: str,
               mimetype: str):
    """Delete ``workdir`` and send ``data`` as a file download."""
    cleanup_workdir(workdir)
    return send_file(io.BytesIO(data), as_attachment=True,
                     download_name=download_name, mimetype=mimetype)


def parse_angle(value: str | None) -> int:
    """Parse the angle form value; raises PdfError when it is invalid."""
    try:
        angle = int(value or "90")
    except ValueError:
        raise pdf_toolkit.PdfError("Angle must be 90, 180, or 270.")
    if angle not in pdf_toolkit.VALID_ANGLES:
        raise pdf_toolkit.PdfError("Angle must be 90, 180, or 270.")
    return angle


@app.route("/")
def index() -> str:
    """Dashboard: the merge, split, rotate, extract and info forms."""
    return render_template("index.html")


@app.route("/merge", methods=["POST"])
def merge():
    """Merge the uploaded PDFs and send the merged file back."""
    workdir = new_workdir()
    try:
        inputs = save_uploads("files", workdir, multiple=True)
        data = pdf_toolkit.merge_pdfs([path for path, _ in inputs])
    except pdf_toolkit.PdfError as exc:
        cleanup_workdir(workdir)
        flash(str(exc), "error")
        return redirect(url_for("index"))
    flash(f"Merged {len(inputs)} file(s).", "success")
    return send_bytes(data, workdir, "merged.pdf", "application/pdf")


@app.route("/split", methods=["POST"])
def split():
    """Split the uploaded PDF and send the parts back as a zip."""
    workdir = new_workdir()
    try:
        inputs = save_uploads("file", workdir)
        input_path, original_name = inputs[0]
        ranges_spec = (request.form.get("ranges") or "").strip() or None
        parts = pdf_toolkit.split_pdf(input_path, ranges_spec,
                                      stem=Path(original_name).stem)
    except pdf_toolkit.PdfError as exc:
        cleanup_workdir(workdir)
        flash(str(exc), "error")
        return redirect(url_for("index"))
    stem = Path(original_name).stem
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in parts:
            zf.writestr(name, data)
    flash(f"Split into {len(parts)} file(s).", "success")
    return send_bytes(buf.getvalue(), workdir, f"{stem}_split.zip",
                      "application/zip")


@app.route("/rotate", methods=["POST"])
def rotate():
    """Rotate pages of the uploaded PDF and send it back."""
    workdir = new_workdir()
    try:
        inputs = save_uploads("file", workdir)
        input_path, _original_name = inputs[0]
        angle = parse_angle(request.form.get("angle"))
        pages_spec = (request.form.get("pages") or "").strip() or None
        data = pdf_toolkit.rotate_pdf(input_path, angle, pages_spec)
    except pdf_toolkit.PdfError as exc:
        cleanup_workdir(workdir)
        flash(str(exc), "error")
        return redirect(url_for("index"))
    flash(f"Rotated by {angle} degrees.", "success")
    return send_bytes(data, workdir, "rotated.pdf", "application/pdf")


@app.route("/extract", methods=["POST"])
def extract():
    """Extract the requested pages and send the new PDF back."""
    workdir = new_workdir()
    try:
        inputs = save_uploads("file", workdir)
        input_path, _original_name = inputs[0]
        pages_spec = (request.form.get("pages") or "").strip()
        if not pages_spec:
            raise pdf_toolkit.PdfError('Pages are required, e.g. "1,3-4".')
        targets = pdf_toolkit.parse_pages(
            pages_spec, pdf_toolkit.pdf_info(input_path)["page_count"])
        data = pdf_toolkit.extract_pdf(input_path, pages_spec)
    except pdf_toolkit.PdfError as exc:
        cleanup_workdir(workdir)
        flash(str(exc), "error")
        return redirect(url_for("index"))
    flash(f"Extracted page(s) {[p + 1 for p in targets]}.", "success")
    return send_bytes(data, workdir, "extracted.pdf", "application/pdf")


@app.route("/info", methods=["POST"])
def info():
    """Show page count, metadata and per-page info for the uploaded PDF."""
    workdir = new_workdir()
    try:
        inputs = save_uploads("file", workdir)
        input_path, original_name = inputs[0]
        details = pdf_toolkit.pdf_info(input_path)
    except pdf_toolkit.PdfError as exc:
        cleanup_workdir(workdir)
        flash(str(exc), "error")
        return redirect(url_for("index"))
    cleanup_workdir(workdir)
    return render_template("info.html", filename=original_name,
                           page_count=details["page_count"],
                           meta=details["meta"], pages=details["pages"])


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="127.0.0.1", port=port)
