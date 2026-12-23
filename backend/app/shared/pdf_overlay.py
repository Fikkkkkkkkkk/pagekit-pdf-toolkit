"""Small pieces shared by the tools that draw over PDF pages (Watermark, Sign, Edit)."""

import re
import zlib

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

FONT_NAMES = {
    "helvetica": ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique"),
    "times": ("Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic"),
    "courier": ("Courier", "Courier-Bold", "Courier-Oblique", "Courier-BoldOblique"),
}


def page_range(first: str, last: str, count: int) -> range:
    """The chosen pages, counted from 0. Nothing means from the start, or to the end, and a last page past the end is the end."""
    if any(raw and not re.fullmatch(r"[1-9][0-9]{0,5}", raw) for raw in (first, last)):
        raise ValueError("Choose page numbers from 1.")
    start, end = int(first or 1), int(last or count)
    if start > count:
        raise ValueError(f"This PDF has only {count} {'page' if count == 1 else 'pages'}. Choose an earlier first page.")
    if start > end:
        raise ValueError("The first page to use comes after the last one. Turn them around.")
    return range(start - 1, min(end, count))


def pdf_literal(text: str) -> bytes:
    """Use octal escapes so PDF syntax and WinAnsi bytes remain unambiguous."""
    return b"(" + b"".join(f"\\{value:03o}".encode("ascii") for value in text.encode("cp1252")) + b")"


def resource_dictionary(page, name: str) -> DictionaryObject:
    resources = page.get("/Resources")
    if resources is None:
        resources = DictionaryObject()
        page[NameObject("/Resources")] = resources
    else:
        resources = resources.get_object()
    child = resources.get(name)
    if child is None:
        child = DictionaryObject()
        resources[NameObject(name)] = child
    return child.get_object()


def unique_name(resources: DictionaryObject, base: str) -> NameObject:
    name = NameObject(base)
    suffix = 1
    while name in resources:
        name = NameObject(f"{base}{suffix}")
        suffix += 1
    return name


def image_stream(writer: PdfWriter, data: bytes, width: int, height: int, grayscale: bool):
    stream = DecodedStreamObject()
    stream.set_data(zlib.compress(data))
    stream.update({
        NameObject('/Type'): NameObject('/XObject'),
        NameObject('/Subtype'): NameObject('/Image'),
        NameObject('/Width'): NumberObject(width),
        NameObject('/Height'): NumberObject(height),
        NameObject('/ColorSpace'): NameObject('/DeviceGray' if grayscale else '/DeviceRGB'),
        NameObject('/BitsPerComponent'): NumberObject(8),
        NameObject('/Filter'): NameObject('/FlateDecode'),
    })
    return writer._add_object(stream)
