"""Overlay sequential page numbers without moving or removing source content."""

import re
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf._codecs.core_font_metrics import CORE_FONT_METRICS
from pypdf.errors import PdfReadError
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject

from ...shared.pdf_overlay import FONT_NAMES, pdf_literal
from ...shared.progress import ProgressReporter

from .validation import NumberOptions, PageNumberValidationError, validate_options

PDF_ERRORS = (PdfReadError, OSError, ValueError, TypeError, KeyError, IndexError)


def _add_number(writer: PdfWriter, page, index: int, options: NumberOptions) -> None:
    """Append a text stream, mapping visible placement through /Rotate."""
    crop = page.cropbox
    left, bottom = float(crop.left), float(crop.bottom)
    width, height = float(crop.width), float(crop.height)
    rotation = page.rotation % 360
    if rotation not in (0, 90, 180, 270):
        raise PageNumberValidationError("A page has an unsupported rotation. Rotate it to a 90-degree step first.")
    display_width, display_height = (height, width) if rotation in (90, 270) else (width, height)
    last = options.start + len(options.pages) - 1
    label = re.sub(r"\{[np]\}", lambda part: str(options.start + index if part[0] == "{n}" else last), options.text)
    font, size = FONT_NAMES[options.font][0], options.size
    widths = CORE_FONT_METRICS[font].character_widths
    units = sum(widths.get(char, widths.get("default", 556)) for char in label) / 1000
    edge = min(options.margin, display_width / 10, display_height / 10)
    size = min(size, (display_width - 2 * edge) / units)  # Long text gets smaller, so that it stays on the page.
    text_width = units * size
    vertical, horizontal = options.position.split("-")
    if options.facing and index % 2:
        horizontal = {"left": "right", "right": "left"}.get(horizontal, horizontal)
    x = edge if horizontal == "left" else (display_width - text_width) / 2 if horizontal == "center" else display_width - edge - text_width
    y = display_height - edge - size if vertical == "top" else edge

    if rotation == 0:
        a, b, c, d, tx, ty = 1, 0, 0, 1, left + x, bottom + y
    elif rotation == 90:
        a, b, c, d, tx, ty = 0, 1, -1, 0, left + width - y, bottom + x
    elif rotation == 180:
        a, b, c, d, tx, ty = -1, 0, 0, -1, left + width - x, bottom + height - y
    else:
        a, b, c, d, tx, ty = 0, -1, 1, 0, left + y, bottom + height - x

    resources = page.get("/Resources")
    if resources is None:
        resources = DictionaryObject()
        page[NameObject("/Resources")] = resources
    else:
        resources = resources.get_object()
    fonts = resources.get("/Font")
    if fonts is None:
        fonts = DictionaryObject()
        resources[NameObject("/Font")] = fonts
    else:
        fonts = fonts.get_object()
    font_name = "/PKPageNumber"
    suffix = 1
    while NameObject(font_name) in fonts:
        font_name = f"/PKPageNumber{suffix}"
        suffix += 1
    fonts[NameObject(font_name)] = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/" + font),
        NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
    })
    stream = DecodedStreamObject()
    color = " ".join(f"{part:.4f}" for part in options.color)
    stream.set_data(f"q\nBT\n{font_name} {size:.2f} Tf\n{color} rg\n{a} {b} {c} {d} {tx:.3f} {ty:.3f} Tm\n".encode("ascii") + pdf_literal(label) + b" Tj\nET\nQ\n")
    overlay = writer._add_object(stream)
    original = page.get("/Contents")
    if original is None:
        page[NameObject("/Contents")] = overlay
    else:
        resolved = original.get_object()
        existing = list(resolved) if isinstance(resolved, ArrayObject) else [original]
        page[NameObject("/Contents")] = ArrayObject([*existing, overlay])


def number_document(path: Path, form, progress: ProgressReporter | None = None) -> BytesIO:
    try:
        reader = PdfReader(path, strict=False)
        if reader.is_encrypted:
            raise PageNumberValidationError("This PDF is password protected. Choose an unlocked PDF.")
        page_count = len(reader.pages)
        if not page_count:
            raise PageNumberValidationError("This PDF has no pages to number.")
    except PageNumberValidationError:
        raise
    except PDF_ERRORS as exc:
        raise PageNumberValidationError("This PDF cannot be read. Replace it and try again.") from exc

    options = validate_options(form, page_count)
    writer = PdfWriter()
    output = BytesIO()
    if progress:
        progress.start(page_count + 1, "Numbering pages")
    try:
        for index, source in enumerate(reader.pages):
            if progress:
                progress.check()
            page = writer.add_page(source)
            if index in options.pages:
                _add_number(writer, page, index - options.pages.start, options)
            if progress:
                progress.advance("Numbering pages")
        if progress:
            progress.set_phase("Writing numbered PDF")
        writer.write(output)
        if progress:
            progress.advance("Writing numbered PDF")
    except PageNumberValidationError:
        raise
    except PDF_ERRORS as exc:
        raise PageNumberValidationError("A page could not be numbered. Choose another PDF and try again.") from exc
    finally:
        writer.close()
    output.seek(0)
    return output
