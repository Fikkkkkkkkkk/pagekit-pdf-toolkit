"""Upload validation for Repair PDF: a damaged file may have lost its first bytes, so only size and extension are checked."""

from pathlib import Path

from werkzeug.datastructures import FileStorage

from ..pdf_to_word.validation import CHUNK_SIZE, MAX_FILE_BYTES, WordConversionError


def save_damaged_pdf(upload: FileStorage, target: Path) -> None:
    if not upload.filename or not upload.filename.lower().endswith(".pdf"):
        raise WordConversionError("Choose one file with a .pdf extension.")
    size = 0
    with target.open("wb") as output:
        while chunk := upload.stream.read(CHUNK_SIZE):
            size += len(chunk)
            if size > MAX_FILE_BYTES:
                raise WordConversionError("This PDF is over the 25 MB file limit.")
            output.write(chunk)
    if not size:
        raise WordConversionError("This PDF is empty, so there is nothing to recover.")
