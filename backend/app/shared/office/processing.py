"""Turns an Office file into a PDF with LibreOffice, on the server."""

import time
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from ..progress import ProgressReporter
from .office import find_office, prepare, take
from .validation import Kind, OfficeFileError, clean_document

TIMEOUT_SECONDS = 180
MAX_AT_ONCE = 2  # LibreOffice needs a few hundred MB of memory for each document.
_running = BoundedSemaphore(MAX_AT_ONCE)


def _make_pdf(program: str, source: Path, directory: Path, kind: Kind, progress: ProgressReporter | None) -> None:
    end = time.monotonic() + TIMEOUT_SECONDS

    def check() -> None:
        if progress:
            progress.check()
        if time.monotonic() > end:
            raise OfficeFileError(f"This {kind.name} file took too long to convert. Split it into smaller files and try again.")

    office = take(program)
    try:
        office.convert(source, directory, kind.pdf_filter, check)
    finally:
        office.close()
        prepare()  # For the next document: people often convert more than one.


def convert_document(upload: Path, directory: Path, kind: Kind, progress: ProgressReporter | None = None, edit=None) -> BytesIO:
    program = find_office()
    if program is None:
        raise OfficeFileError(f"{kind.name} to PDF is not set up on this server: LibreOffice is missing.")
    if progress:
        progress.start(3, f"Checking the {kind.name} file")
    source, target = directory / f"document{kind.extension}", directory / "document.pdf"
    clean_document(upload, source, kind, edit)
    if progress:
        progress.advance("Waiting for another document to finish")
    while not _running.acquire(timeout=0.2):
        if progress:
            progress.check()
    try:
        if progress:
            progress.set_phase("Making the PDF (the longest step)")
        _make_pdf(program, source, directory, kind, progress)
    finally:
        _running.release()
    if progress:
        progress.advance("Checking the PDF")
    try:
        data = target.read_bytes()
        if not len(PdfReader(BytesIO(data)).pages):
            raise ValueError("no pages")
    except (OSError, ValueError, PyPdfError) as exc:
        raise OfficeFileError(f"This {kind.name} file could not be converted. Open it in {kind.name}, save it again, and try once more.") from exc
    if progress:
        progress.advance("Checking the PDF")
    return BytesIO(data)
