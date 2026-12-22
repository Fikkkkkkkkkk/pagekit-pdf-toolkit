"""Turns a Word file into a PDF with LibreOffice, on the server."""

import time
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from ...shared.progress import ProgressReporter
from .office import find_office, prepare, take
from .validation import WordToPdfError, clean_document

TIMEOUT_SECONDS = 180
MAX_AT_ONCE = 2  # LibreOffice needs a few hundred MB of memory for each document.
_running = BoundedSemaphore(MAX_AT_ONCE)


def _make_pdf(program: str, source: Path, directory: Path, progress: ProgressReporter | None) -> None:
    end = time.monotonic() + TIMEOUT_SECONDS

    def check() -> None:
        if progress:
            progress.check()
        if time.monotonic() > end:
            raise WordToPdfError("This Word file took too long to convert. Split it into smaller files and try again.")

    office = take(program)
    try:
        office.convert(source, directory, check)
    finally:
        office.close()
        prepare()  # For the next document: people often convert more than one.


def convert_document(upload: Path, directory: Path, progress: ProgressReporter | None = None) -> BytesIO:
    program = find_office()
    if program is None:
        raise WordToPdfError("Word to PDF is not set up on this server: LibreOffice is missing.")
    if progress:
        progress.start(3, "Checking the Word file")
    source, target = directory / "document.docx", directory / "document.pdf"
    clean_document(upload, source)
    if progress:
        progress.advance("Waiting for another document to finish")
    while not _running.acquire(timeout=0.2):
        if progress:
            progress.check()
    try:
        if progress:
            progress.set_phase("Making the PDF (the longest step)")
        _make_pdf(program, source, directory, progress)
    finally:
        _running.release()
    if progress:
        progress.advance("Checking the PDF")
    try:
        data = target.read_bytes()
        if not len(PdfReader(BytesIO(data)).pages):
            raise ValueError("no pages")
    except (OSError, ValueError, PyPdfError) as exc:
        raise WordToPdfError("This Word file could not be converted. Open it in Word, save it again, and try once more.") from exc
    if progress:
        progress.advance("Checking the PDF")
    return BytesIO(data)
