"""Upload and numbering-option validation."""

import re
from dataclasses import dataclass
from pathlib import Path

from werkzeug.datastructures import FileStorage

from ...shared.pdf_overlay import FONT_NAMES, page_range

MAX_FILE_BYTES = 25 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024
POSITIONS = frozenset({"top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right"})
MAX_NUMBER = 999999
MARGINS = {"small": 14, "medium": 24, "large": 42}  # Points.


class PageNumberValidationError(ValueError):
    pass


def save_validated_pdf(upload: FileStorage, target: Path) -> None:
    if not upload.filename or not upload.filename.lower().endswith(".pdf"):
        raise PageNumberValidationError("Choose one .pdf file to number.")
    size = 0
    with target.open("wb") as output:
        while chunk := upload.stream.read(CHUNK_SIZE):
            size += len(chunk)
            if size > MAX_FILE_BYTES:
                raise PageNumberValidationError("The PDF is over the 25 MB limit.")
            output.write(chunk)
    if not size:
        raise PageNumberValidationError("The PDF is empty. Choose a readable PDF.")
    with target.open("rb") as saved:
        if saved.read(5) != b"%PDF-":
            raise PageNumberValidationError("This file is not a valid PDF.")


@dataclass(frozen=True)
class NumberOptions:
    start: int
    position: str
    pages: range  # Counted from 0.
    text: str
    facing: bool
    margin: int
    font: str
    size: int
    color: tuple[float, float, float]


def validate_options(form, page_count: int) -> NumberOptions:
    position, raw_start, text, size, color = form.get("position", ""), form.get("start", ""), form.get("text", "{n}"), form.get("font_size", "10"), form.get("color", "#000000")
    if position not in POSITIONS:
        raise PageNumberValidationError("Choose a valid page-number position.")
    if not re.fullmatch(r"[0-9]+", raw_start or "") or len(raw_start) > 6:
        raise PageNumberValidationError("Starting number must be a positive whole number.")
    try:
        pages = page_range(form.get("first_page", ""), form.get("last_page", ""), page_count)
    except ValueError as exc:
        raise PageNumberValidationError(str(exc)) from exc
    start = int(raw_start)
    if start < 1 or start + len(pages) - 1 > MAX_NUMBER:
        raise PageNumberValidationError(f"Choose a starting number from 1 to {MAX_NUMBER - len(pages) + 1} for this PDF.")
    if "{n}" not in text or len(text) > 60 or not text.isprintable():
        raise PageNumberValidationError("Use one line of text, up to 60 characters, with {n} where the number goes.")
    try:
        text.encode("cp1252")
    except UnicodeEncodeError as exc:
        raise PageNumberValidationError("Use Western letters in the text of the page number.") from exc
    if form.get("margin", "medium") not in MARGINS or form.get("font", "helvetica") not in FONT_NAMES or form.get("facing", "false") not in ("true", "false"):
        raise PageNumberValidationError("Choose a margin, a font, and a page layout from the lists.")
    if not re.fullmatch(r"[0-9]{1,2}", size) or not 6 <= int(size) <= 36:
        raise PageNumberValidationError("Choose a font size from 6 to 36 points.")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise PageNumberValidationError("Choose a valid six-digit color.")
    return NumberOptions(start, position, pages, text, form.get("facing") == "true", MARGINS[form.get("margin", "medium")], form.get("font", "helvetica"), int(size),
                         tuple(int(color[at:at + 2], 16) / 255 for at in (1, 3, 5)))
