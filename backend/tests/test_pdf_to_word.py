"""PDF to Word conversion, validation, and cleanup tests."""

import io
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml.ns import qn
from docx.shared import Pt
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject, StreamObject, TextStringObject

from app import create_app
from app.features.pdf_to_word import storage
from app.features.pdf_to_word.layout import _font_style


def pdf_bytes(texts: list[str], *, image_pages: set[int] | None = None, encrypted: bool = False) -> bytes:
    writer = PdfWriter()
    for index, text in enumerate(texts):
        page = writer.add_blank_page(width=612, height=792)
        resources = DictionaryObject()
        commands = []
        if text:
            font = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
            resources[NameObject("/Font")] = DictionaryObject({NameObject("/F1"): writer._add_object(font)})
            escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            commands.append(f"BT /F1 12 Tf 72 700 Td ({escaped}) Tj ET".encode("latin-1"))
        if image_pages and index in image_pages:
            picture = Image.new("RGB", (30, 30), "red")
            data = io.BytesIO()
            picture.save(data, format="JPEG")
            image = StreamObject()
            image._data = data.getvalue()
            image.update({
                NameObject("/Type"): NameObject("/XObject"),
                NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(30),
                NameObject("/Height"): NumberObject(30),
                NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
                NameObject("/BitsPerComponent"): NumberObject(8),
                NameObject("/Filter"): NameObject("/DCTDecode"),
            })
            resources[NameObject("/XObject")] = DictionaryObject({NameObject("/Im1"): writer._add_object(image)})
            commands.append(b"q 80 0 0 80 72 500 cm /Im1 Do Q")
        page[NameObject("/Resources")] = resources
        contents = DecodedStreamObject()
        contents.set_data(b"\n".join(commands))
        page[NameObject("/Contents")] = writer._add_object(contents)
    if encrypted:
        writer.encrypt("secret")
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def positioned_pdf() -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    fonts = DictionaryObject()
    for key, name in (("/F1", "/Helvetica"), ("/F2", "/Helvetica-Bold"), ("/F3", "/Helvetica-Oblique")):
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject(name),
        })
        fonts[NameObject(key)] = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
    contents = DecodedStreamObject()
    contents.set_data(b"\n".join((
        b"BT /F2 20 Tf 251 730 Td (Class Notes) Tj ET",
        b"BT /F1 11 Tf 480 700 Td (Nov 25) Tj ET",
        b"BT /F1 12 Tf 72 660 Td (First paragraph) Tj ET",
        b"BT /F1 12 Tf 72 644 Td (continues here) Tj ET",
        b"BT /F3 12 Tf 72 600 Td (Underlined) Tj ET",
        b"72 598 m 132 598 l S",
        b"BT /F1 12 Tf 72 580 Td (Read ) Tj ET",
        b"BT /F3 12 Tf 120 580 Td (this) Tj ET",
        b"BT /F1 12 Tf 145 580 Td (.) Tj ET",
        b"BT /F1 12 Tf 72 560 Td (Filled underline) Tj ET",
        b"72 558 90 1.2 re f*",
        b"BT /F1 12 Tf 72 540 Td (Left one) Tj ET",
        b"BT /F1 12 Tf 330 540 Td (Right one) Tj ET",
        b"BT /F1 12 Tf 72 520 Td (Left two) Tj ET",
        b"BT /F1 12 Tf 330 520 Td (Right two) Tj ET",
    )))
    page[NameObject("/Contents")] = writer._add_object(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def full_page_pdf() -> bytes:
    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    }))
    for page_number in (1, 2):
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        commands = []
        if page_number == 1:
            for line_number in range(44):
                commands.append(f"BT /F1 12 Tf 72 {730 - line_number * 15} Td (Page one line {line_number:02}) Tj ET".encode())
        else:
            commands.append(b"BT /F1 12 Tf 72 730 Td (Page two opening paragraph) Tj ET")
            commands.append(b"BT /F1 12 Tf 72 700 Td (Page two remains editable) Tj ET")
            commands.append(b"BT /F1 12 Tf 72 -100 Td (Hidden beyond crop edge) Tj ET")
        commands.append(f"BT /F1 10 Tf 300 24 Td ({page_number}) Tj ET".encode())
        contents = DecodedStreamObject()
        contents.set_data(b"\n".join(commands))
        page[NameObject("/Contents")] = writer._add_object(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def repeated_header_pdf() -> bytes:
    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    }))
    for number in (1, 2):
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        contents = DecodedStreamObject()
        contents.set_data(b"\n".join((
            b"BT /F1 11 Tf 460 744 Td (COURSE 2026) Tj ET",
            f"BT /F1 12 Tf 72 680 Td (Page {number} body starts here) Tj ET".encode(),
        )))
        page[NameObject("/Contents")] = writer._add_object(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def positioned_numbering_pdf() -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=792)
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    }))
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    contents = DecodedStreamObject()
    contents.set_data(b"\n".join((
        b"BT /F1 12 Tf 72 700 Td (1.) Tj ET",
        b"BT /F1 12 Tf 108 700 Td (First party) Tj ET",
        b"BT /F1 12 Tf 72 660 Td (2.) Tj ET",
        b"BT /F1 12 Tf 108 660 Td (Second party) Tj ET",
        b"BT /F1 12 Tf 108 644 Td (continuation of the second party and role label across the line) Tj ET",
        b"BT /F1 12 Tf 72 580 Td ([1] Inline marker) Tj ET",
        b"BT /F1 12 Tf 72 540 Td ([2]) Tj ET",
        b"BT /F1 12 Tf 108 540 Td (Separate legal text) Tj ET",
        b"BT /F1 12 Tf 72 500 Td ([3]) Tj ET",
        b"BT /F1 12 Tf 108 500 Td (More legal text) Tj ET",
    )))
    page[NameObject("/Contents")] = writer._add_object(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def justified_pdf() -> bytes:
    """Monospaced text: one paragraph justified with Tw, one ragged, a split section number and a bullet."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Courier"),
        NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        NameObject("/FirstChar"): NumberObject(32),
        NameObject("/LastChar"): NumberObject(255),
        NameObject("/Widths"): ArrayObject([NumberObject(600)] * 224),
    }))
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    contents = DecodedStreamObject()
    # Each glyph is 7.2pt wide at 12pt; Tw stretches the first two lines to end at x = 432.
    contents.set_data(b"\n".join((
        b"BT /F1 12 Tf 72 700 Td (1) Tj ET",
        b"BT /F1 12 Tf 79.2 700 Td (.) Tj ET",
        b"BT /F1 12 Tf 86.4 700 Td (2) Tj ET",
        b"BT /F1 12 Tf 108 700 Td (PAPER) Tj ET",
        b"BT /F1 12 Tf 108 Tw 72 670 Td (Justified text fills) Tj ET",
        b"BT /F1 12 Tf 79.2 Tw 72 655 Td (every line to the) Tj ET",
        b"BT /F1 12 Tf 0 Tw 72 640 Td (margin.) Tj ET",
        b"BT /F1 12 Tf 72 600 Td (Ragged text stops) Tj ET",
        b"BT /F1 12 Tf 72 585 Td (short.) Tj ET",
        b"BT /F1 12 Tf 90 550 Td (\x95) Tj ET",
        b"BT /F1 12 Tf 108 550 Td (Bullet item) Tj ET",
    )))
    page[NameObject("/Contents")] = writer._add_object(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def table_contents_pdf() -> bytes:
    """A ruled 2x2 table, a contents row with a far-right page number, a faded CMYK image and an undrawn image."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    }))

    def jpeg(mode: str, color) -> StreamObject:
        data = io.BytesIO()
        Image.new(mode, (20, 20), color).save(data, format="JPEG")
        image = StreamObject()
        image._data = data.getvalue()
        image.update({
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Image"),
            NameObject("/Width"): NumberObject(20),
            NameObject("/Height"): NumberObject(20),
            NameObject("/ColorSpace"): NameObject("/DeviceCMYK" if mode == "CMYK" else "/DeviceRGB"),
            NameObject("/BitsPerComponent"): NumberObject(8),
            NameObject("/Filter"): NameObject("/DCTDecode"),
        })
        return writer._add_object(image)

    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        NameObject("/XObject"): DictionaryObject({NameObject("/Im1"): jpeg("CMYK", (0, 255, 255, 0)), NameObject("/Unused"): jpeg("RGB", "blue")}),
        NameObject("/ExtGState"): DictionaryObject({NameObject("/Faded"): DictionaryObject({NameObject("/ca"): FloatObject(0.5)})}),
    })
    rules = []
    for y in (700, 680, 660):  # Borders drawn as thin filled rectangles, as Word's PDF export does.
        rules.append(f"100 {y} 300 0.5 re f")
    for x in (100, 250, 400):
        rules.append(f"{x} 660 0.5 40 re f")
    contents = DecodedStreamObject()
    contents.set_data("\n".join(rules + [
        "BT /F1 11 Tf 105 686 Td (Size) Tj ET",
        "BT /F1 11 Tf 255 686 Td (A4 paper) Tj ET",
        "BT /F1 11 Tf 105 666 Td (Weight) Tj ET",
        "BT /F1 11 Tf 255 666 Td (80 gsm) Tj ET",
        "BT /F1 12 Tf 72 600 Td (Introduction) Tj ET",
        "BT /F1 12 Tf 480 600 Td (8) Tj ET",
        "q /Faded gs 50 0 0 50 300 400 cm /Im1 Do Q",
    ]).encode())
    page[NameObject("/Contents")] = writer._add_object(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def monospaced_font(writer: PdfWriter, base: str = "/Courier"):
    return writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject(base),
        NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        NameObject("/FirstChar"): NumberObject(32),
        NameObject("/LastChar"): NumberObject(255),
        NameObject("/Widths"): ArrayObject([NumberObject(600)] * 224),
    }))


def annotated_sample_pdf() -> bytes:
    """A shrunken sample page placed as a form, with its header cropped away and its footer under a white
    Square annotation, a FreeText title on top, and words split across text operators."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    regular, italic = monospaced_font(writer), monospaced_font(writer, "/Courier-Oblique")
    fonts = DictionaryObject({NameObject("/F1"): regular, NameObject("/F2"): italic})
    sample = DecodedStreamObject()
    sample.set_data(b"\n".join((
        b"BT /F1 20 Tf 50 760 Td (Hidden sample header) Tj ET",
        b"BT /F1 20 Tf 50 400 Td (Sample body text) Tj ET",
        b"BT /F1 20 Tf 50 40 Td (Covered footer) Tj ET",
    )))
    sample.update({
        NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Form"),
        # The form shows only y 0-700 of its own space, so its header is cropped away.
        NameObject("/BBox"): ArrayObject([NumberObject(0), NumberObject(0), NumberObject(612), NumberObject(700)]),
        NameObject("/Matrix"): ArrayObject([FloatObject(0.5), NumberObject(0), NumberObject(0), FloatObject(0.5), NumberObject(150), NumberObject(200)]),
        NameObject("/Resources"): DictionaryObject({NameObject("/Font"): fonts}),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): fonts,
        NameObject("/XObject"): DictionaryObject({NameObject("/Sample"): writer._add_object(sample)}),
    })
    contents = DecodedStreamObject()
    contents.set_data(b"\n".join((
        b"q /Sample Do Q",
        # pypdf reports "Mamat" at the start of the previous operator and adds a space after "G" from its trailing space.
        b"BT /F1 12 Tf 72 150 Td (see ) Tj /F2 12 Tf (Mamat) Tj ET",
        b"q 1 0 0 1 72 120 cm BT /F1 12 Tf (G ) Tj ET Q q 1 0 0 1 79.2 120 cm BT /F1 12 Tf (aris) Tj ET Q",
    )))
    page[NameObject("/Contents")] = writer._add_object(contents)

    def annotation(subtype: str, rect: list[float], **extra) -> DictionaryObject:
        entry = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject(subtype),
            NameObject("/Rect"): ArrayObject([FloatObject(value) for value in rect]),
            NameObject("/F"): NumberObject(4),
        })
        entry.update({NameObject(key): value for key, value in extra.items()})
        return writer._add_object(entry)

    page[NameObject("/Annots")] = ArrayObject([
        annotation("/Square", [150, 200, 460, 230], **{"/IC": ArrayObject([NumberObject(1)] * 3), "/C": ArrayObject([NumberObject(1)] * 3)}),
        annotation("/FreeText", [60, 700, 400, 720], **{"/Contents": TextStringObject("Appendix 9: Sample list"), "/DA": TextStringObject("/Times 14 Tf")}),
    ])
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def colour_and_arabic_pdf() -> bytes:
    """Coloured text, white text on a blank page, and an Arabic line drawn glyph by glyph from left to right."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    latin = monospaced_font(writer)
    cmap = DecodedStreamObject()
    # Codes A-E: final meem, medial seen, initial beh, the Allah ligature, and a kasra vowel mark.
    cmap.set_data(b"""/CIDInit /ProcSet findresource begin 12 dict begin begincmap
1 begincodespacerange <00> <FF> endcodespacerange
5 beginbfchar <41> <FEE2> <42> <FEB4> <43> <FE91> <44> <FDF2> <45> <0650> endbfchar
endcmap CMapName currentdict /CMap defineresource pop end end""")
    arabic = monospaced_font(writer)
    arabic.get_object()[NameObject("/ToUnicode")] = writer._add_object(cmap)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): latin, NameObject("/F2"): arabic})})
    contents = DecodedStreamObject()
    contents.set_data(b"\n".join((
        b"BT /F1 12 Tf 72 700 Td 1 0 0 rg (Red) Tj 0 g ET",  # The colour changes again before pypdf flushes the text.
        b"BT /F1 12 Tf 0.5 0.5 0.5 rg 72 670 Td (Grey) Tj ET",
        b"BT /F1 12 Tf 1 1 1 rg 72 640 Td (White) Tj ET",
        b"0 g",
        # Visual order, left to right: Allah, gap, meem, seen, beh; the kasra sits under the beh.
        b"BT /F2 12 Tf 60 600 Td (D) Tj ET",
        b"BT /F2 12 Tf 80 600 Td (A) Tj ET",
        b"BT /F2 12 Tf 87.2 600 Td (B) Tj ET",
        b"BT /F2 12 Tf 94.4 600 Td (C) Tj ET",
        b"BT /F2 12 Tf 95 597 Td (E) Tj ET",
    )))
    page[NameObject("/Contents")] = writer._add_object(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def mixed_size_pdf() -> bytes:
    """A Letter page with a printed page number, followed by two A5 pages."""
    writer = PdfWriter()
    font = monospaced_font(writer)
    for width, height, text in ((612, 792, b"Letter page"), (421, 595, b"First A5 page"), (421, 595, b"Second A5 page")):
        page = writer.add_blank_page(width=width, height=height)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        contents = DecodedStreamObject()
        number = b" BT /F1 10 Tf 300 30 Td (7) Tj ET" if width == 612 else b""
        contents.set_data(b"BT /F1 12 Tf 72 %d Td (%s) Tj ET" % (height - 100, text) + number)
        page[NameObject("/Contents")] = writer._add_object(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def layout_cases_pdf() -> bytes:
    """Page 1: a side note on a heading's row, a name list, an off-centre signature, a table drawn with horizontal
    rules only (in pieces) with a note beside it, and punctuation drawn right to left after an Arabic letter.
    Page 2: a frame with a note box touching its edge, which is not a table. Page 3: a list of tables."""
    writer = PdfWriter()
    latin, arabic = monospaced_font(writer), monospaced_font(writer)
    cmap = DecodedStreamObject()
    cmap.set_data(b"""/CIDInit /ProcSet findresource begin 12 dict begin begincmap
1 begincodespacerange <00> <FF> endcodespacerange
1 beginbfchar <41> <0648> endbfchar
endcmap CMapName currentdict /CMap defineresource pop end end""")
    arabic.get_object()[NameObject("/ToUnicode")] = writer._add_object(cmap)
    fonts = DictionaryObject({NameObject("/F1"): latin, NameObject("/F2"): arabic})
    pages = (
        (
            b"BT /F1 12 Tf 72 720 Td (Heading) Tj ET BT /F1 12 Tf 400 720 Td (side note) Tj ET",
            b"BT /F1 12 Tf 72 700 Td (Panel members are listed below for reference.) Tj ET",
            b"BT /F1 12 Tf 72 675 Td (Ann Lee,) Tj ET BT /F1 12 Tf 72 660 Td (Bob Tan,) Tj ET BT /F1 12 Tf 72 645 Td (Cy Ong) Tj ET",
            # Each line centred on x 400, far right of the page centre.
            b"BT /F1 12 Tf 338.8 600 Td (\(JUDGE NAME HERE\)) Tj ET BT /F1 12 Tf 356.8 586 Td (Chief Judge,) Tj ET BT /F1 12 Tf 349.6 572 Td (Federal Court.) Tj ET",
            # Three rules, each drawn as two filled pieces meeting at x 250: the joint marks the column border.
            b"150 500 100 0.5 re 250 500 100 0.5 re f 150 480 100 0.5 re 250 480 100 0.5 re f 150 440 100 0.5 re 250 440 100 0.5 re f",
            b"BT /F1 12 Tf 160 487 Td (Item) Tj ET BT /F1 12 Tf 260 487 Td (Qty) Tj ET",
            b"BT /F1 12 Tf 160 465 Td (Pens) Tj ET BT /F1 12 Tf 260 465 Td (4) Tj ET BT /F1 12 Tf 160 450 Td (Ink) Tj ET BT /F1 12 Tf 260 450 Td (2) Tj ET",
            b"BT /F1 10 Tf 380 470 Td (\(note\)) Tj ET",
            # Word draws the neutral run after an Arabic letter right to left: '( \x94' stands for '\x94 ('.
            b"BT /F1 12 Tf 72 300 Td (Huruf \x93) Tj ET BT /F2 12 Tf 122.4 300 Td (A) Tj ET BT /F1 12 Tf 129.6 300 Td (\( \x94) Tj ET BT /F1 12 Tf 151.2 300 Td (waw\) yang) Tj ET",
        ),
        (
            b"1 w 100 500 400 250 re S 420 700 80 30 re S",
            b"BT /F1 12 Tf 250 715 Td (APPENDIX) Tj ET BT /F1 10 Tf 425 712 Td (\\(hint\\)) Tj ET BT /F1 12 Tf 150 600 Td (Body of the frame) Tj ET",
        ),
        (
            # Page 3, a list of tables: rows end together at the page-number column, which is not a justified margin.
            b"BT /F1 12 Tf 72 400 Td (Table 1.1 Alpha beta 29) Tj ET BT /F1 12 Tf 72 386 Td (Table 1.2 Gamma delt 32) Tj ET BT /F1 12 Tf 72 372 Td (Table 1.3 Eps 33) Tj ET",
            # Contents rows: a title column after a wide gap, and a page number on the right.
            b"BT /F1 12 Tf 72 300 Td (Part 1) Tj ET BT /F1 12 Tf 150 300 Td (Cover page) Tj ET BT /F1 12 Tf 500 300 Td (43) Tj ET",
            b"BT /F1 12 Tf 72 280 Td (Part 2) Tj ET BT /F1 12 Tf 150 280 Td (Title page) Tj ET BT /F1 12 Tf 500 280 Td (44) Tj ET",
            # A list padded into columns with runs of spaces.
            b"BT /F1 12 Tf 72 200 Td (b.      bin) Tj ET BT /F1 12 Tf 72 186 Td (cet.    Cetakan) Tj ET",
            # Body text with extra typed spaces once is not a column.
            b"BT /F1 12 Tf 72 120 Td (Banking and    Finance) Tj ET",
        ),
    )
    for commands in pages:
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
        contents = DecodedStreamObject()
        contents.set_data(b"\n".join(commands))
        page[NameObject("/Contents")] = writer._add_object(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def drawings_pdf() -> bytes:
    """A purple band with white text, a chart (a chain of small red squares in a frame) with a label, and body text."""
    writer = PdfWriter()
    font = monospaced_font(writer)
    squares = b" ".join(b"%.1f %.1f 4 4 re f" % (110 + k * 6.5, 310 + k * 3.5) for k in range(24))  # One shape each, like chart markers.
    page = writer.add_blank_page(width=612, height=792)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    contents = DecodedStreamObject()
    contents.set_data(b"\n".join((
        b"0.5 0.2 0.6 rg 0 600 612 192 re f 1 1 1 rg BT /F1 20 Tf 72 700 Td (Cover Title) Tj ET",
        b"0 0 0 RG 1 w 100 300 200 100 re S 1 0 0 rg " + squares,
        b"0 0 0 rg BT /F1 10 Tf 200 302 Td (Axis label) Tj ET",
        b"BT /F1 12 Tf 72 200 Td (Body text stays editable.) Tj ET",
    )))
    page[NameObject("/Contents")] = writer._add_object(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def structure_pdf() -> bytes:
    """A title, numbered bold headings over body text, a symbol row whose description is drawn after a jump,
    a word in private-use codes (as an old Arabic font maps its glyphs), and a spine of two sideways words."""
    writer = PdfWriter()
    regular, bold, symbols = monospaced_font(writer), monospaced_font(writer, "/Courier-Bold"), monospaced_font(writer)
    cmap = DecodedStreamObject()
    cmap.set_data(
        b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /PrivateUse def "
        b"1 begincodespacerange <00> <FF> endcodespacerange 1 beginbfchar <41> <F041> endbfchar "
        b"endcmap CMapName currentdict /CMap defineresource pop end end"
    )
    writer.get_object(symbols)[NameObject("/ToUnicode")] = writer._add_object(cmap)
    page = writer.add_blank_page(width=612, height=792)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({
        NameObject("/F1"): regular, NameObject("/F2"): bold, NameObject("/F3"): symbols,
    })})
    body = b" ".join(b"BT /F1 12 Tf 72 %d Td (Body text that fills the line.) Tj ET" % y for y in (660, 646, 632, 600, 586))
    contents = DecodedStreamObject()
    contents.set_data(b"\n".join((
        b"BT /F2 18 Tf 200 720 Td (GUIDE TITLE) Tj ET",
        b"BT /F2 12 Tf 72 680 Td (1.1 First Section) Tj ET",
        b"BT /F2 12 Tf 72 616 Td (1.1.1 Detail) Tj ET",
        body,
        b"BT /F2 12 Tf 72 540 Td (c) Tj /F1 12 Tf ( ) Tj 60 0 Td (Speed of light) Tj ET",  # The symbol in its own font, as in the sample.
        b"BT /F1 12 Tf 72 500 Td (Arabic word ) Tj /F3 12 Tf (AA) Tj ET",
        b"BT /F1 1 Tf 0 -10 10 0 40 700 Tm (SPINE NAME) Tj 0 -10 10 0 40 400 Tm (TITLE) Tj ET",
    )))
    page[NameObject("/Contents")] = writer._add_object(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


# Monospaced lines of a justified paragraph from x = 120 to 516 (55 glyphs of 7.2pt at 12pt).
WIDE_LINE = " ".join(["alpha"] * 10)[:57]  # 410.4pt natural: the PDF squeezes it with Tc.
LOOSE_LINE = " ".join(["beta"] * 9)  # 316.8pt natural: the PDF stretches it with Tc, though "abcd" would fit after it.
LAST_LINE = "abcd end."
CENTRED_LOOKING = " ".join(["deltas"] * 7) + " de"  # Starts at the body edge and happens to end where it looks centred.


def fidelity_pdf() -> bytes:
    writer = PdfWriter()
    font = monospaced_font(writer)
    page = writer.add_blank_page(width=612, height=792)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    contents = DecodedStreamObject()
    contents.set_data(b"\n".join((
        b"BT /F1 12 Tf %.4f Tc 120 700 Td (%s) Tj ET" % ((396 - 410.4) / 57, WIDE_LINE.encode()),
        b"BT /F1 12 Tf %.4f Tc 120 685 Td (%s) Tj ET" % ((396 - 316.8) / 44, LOOSE_LINE.encode()),
        b"BT /F1 12 Tf 120 670 Td (%s) Tj ET" % LAST_LINE.encode(),
        b"BT /F1 12 Tf %.4f Tc 120 630 Td (%s) Tj ET" % (4.8 / 51, CENTRED_LOOKING.encode()),
        # A label pushed to the right with moves and space runs, as a word processor does for a tab.
        b"BT /F1 12 Tf 120 590 Td (Party name) Tj 72 0 Td ( ) Tj 7.2 0 Td ( ) Tj 120 0 Td (    ) Tj 28.8 0 Td (...Role) Tj ET",
    )))
    page[NameObject("/Contents")] = writer._add_object(contents)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


class PdfToWordTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        patcher = patch.object(storage, "TEMP_ROOT", Path(self.temp.name) / "pdf_to_word")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = create_app().test_client()

    def upload(self, data: bytes, name: str = "notes.pdf"):
        return self.client.post(
            "/api/pdf-to-word",
            data={"file": (io.BytesIO(data), name)},
            content_type="multipart/form-data",
        )

    def test_justifies_full_paragraphs_and_keeps_number_and_bullet_gaps(self):
        response = self.upload(justified_pdf())
        self.assertEqual(response.status_code, 200)
        paragraphs = {paragraph.text: paragraph for paragraph in Document(io.BytesIO(response.data)).paragraphs if paragraph.text}

        justified = paragraphs["Justified text fills every line to the margin."]
        self.assertEqual(justified.alignment, WD_ALIGN_PARAGRAPH.JUSTIFY)
        ragged = next(paragraph for text, paragraph in paragraphs.items() if text.startswith("Ragged"))
        self.assertNotEqual(ragged.alignment, WD_ALIGN_PARAGRAPH.JUSTIFY)
        self.assertEqual(ragged.text, "Ragged text stops\nshort.")

        heading = paragraphs["1.2\tPAPER"]
        self.assertEqual(len(heading.paragraph_format.tab_stops), 1)
        bullet = paragraphs["•\tBullet item"]
        self.assertGreater(bullet.paragraph_format.left_indent, 0)
        self.assertLess(bullet.paragraph_format.first_line_indent, 0)

    def test_rebuilds_ruled_tables_contents_numbers_and_drawn_images_only(self):
        response = self.upload(table_contents_pdf())
        self.assertEqual(response.status_code, 200)
        document = Document(io.BytesIO(response.data))

        self.assertEqual(len(document.tables), 1)
        table = document.tables[0]
        self.assertEqual([[cell.text for cell in row.cells] for row in table.rows], [["Size", "A4 paper"], ["Weight", "80 gsm"]])
        self.assertEqual([round(column.width.pt) for column in table.columns], [150, 150])
        self.assertFalse(any(run.underline for row in table.rows for cell in row.cells for paragraph in cell.paragraphs for run in paragraph.runs))

        contents = next(paragraph for paragraph in document.paragraphs if paragraph.text.startswith("Introduction"))
        self.assertEqual(contents.text, "Introduction\t8")
        self.assertEqual([stop.alignment for stop in contents.paragraph_format.tab_stops], [WD_TAB_ALIGNMENT.RIGHT])

        # Only the drawn image is kept, converted from CMYK, at its drawn size and with its opacity.
        anchors = document.element.body.xpath(".//wp:anchor")
        self.assertEqual(len(anchors), 1)
        self.assertEqual(anchors[0].xpath("./wp:extent")[0].get("cx"), str(50 * 12700))
        image_part = document.part.related_parts[anchors[0].xpath(".//a:blip")[0].get(qn("r:embed"))]
        picture = Image.open(io.BytesIO(image_part.blob))
        self.assertEqual(picture.mode, "RGBA")
        self.assertEqual(picture.getpixel((10, 10))[3], 128)
        self.assertNotIn("could not be converted", " ".join(paragraph.text for paragraph in document.paragraphs))

    def test_gives_each_page_size_its_own_section(self):
        response = self.upload(mixed_size_pdf())
        self.assertEqual(response.status_code, 200)
        document = Document(io.BytesIO(response.data))

        self.assertEqual([(round(section.page_width.pt), round(section.page_height.pt)) for section in document.sections], [(612, 792), (421, 595)])
        paragraphs = [paragraph for paragraph in document.paragraphs if paragraph.text]
        self.assertEqual([paragraph.text for paragraph in paragraphs], ["Letter page", "7", "First A5 page", "Second A5 page"])
        # The page number is pinned in a frame at its PDF position (x 300pt, 762pt from the top less its size).
        frame = paragraphs[1]._p.find(qn("w:pPr") + "/" + qn("w:framePr"))
        self.assertEqual((frame.get(qn("w:x")), frame.get(qn("w:y")), frame.get(qn("w:vAnchor"))), ("6000", "15040", "page"))
        # The section break sits in the Letter page's own last paragraph: no empty paragraph that could add a page.
        self.assertIsNotNone(paragraphs[1]._p.find(qn("w:pPr") + "/" + qn("w:sectPr")))
        paragraphs = paragraphs[1:]
        self.assertFalse(paragraphs[1].paragraph_format.page_break_before)  # The section already starts a new page.
        self.assertTrue(paragraphs[2].paragraph_format.page_break_before)

    def test_keeps_text_colour_and_writes_arabic_right_to_left_in_reading_order(self):
        response = self.upload(colour_and_arabic_pdf())
        self.assertEqual(response.status_code, 200)
        runs = {run.text.strip(): run for paragraph in Document(io.BytesIO(response.data)).paragraphs for run in paragraph.runs if run.text.strip()}

        self.assertEqual(str(runs["Red"].font.color.rgb), "FF0000")
        self.assertEqual(str(runs["Grey"].font.color.rgb), "808080")
        self.assertIsNone(runs["White"].font.color.rgb)  # White text on a blank page would be invisible in Word.
        arabic = runs["\u0628\u0650\u0633\u0645 \u0627\u0644\u0644\u0647"]  # "bismi Allah" with the kasra on the beh.
        self.assertTrue(arabic.font.rtl)
        self.assertEqual(arabic._r.rPr.find(qn("w:szCs")).get(qn("w:val")), "24")

    def test_follows_placed_forms_annotations_and_measured_word_gaps(self):
        response = self.upload(annotated_sample_pdf())
        self.assertEqual(response.status_code, 200)
        document = Document(io.BytesIO(response.data))
        paragraphs = [paragraph for paragraph in document.paragraphs if paragraph.text]
        text = "\n".join(paragraph.text for paragraph in paragraphs)

        self.assertNotIn("Hidden sample header", text)  # Outside the form's BBox.
        self.assertNotIn("Covered footer", text)  # Under the white Square annotation.
        self.assertEqual(paragraphs[0].text, "Appendix 9: Sample list")  # FreeText annotation, at the top.
        body = next(paragraph for paragraph in paragraphs if paragraph.text == "Sample body text")
        # The form is scaled by 0.5: 10pt text, 150 + 50 * 0.5 = 175pt from the page edge.
        self.assertEqual(body.runs[0].font.size.pt, 10)
        self.assertAlmostEqual(body.paragraph_format.left_indent.pt, 175 - document.sections[0].left_margin.pt, delta=1)
        self.assertIn("see Mamat", text)
        self.assertIn("Garis", text)

    def test_lays_out_side_notes_names_signatures_open_tables_and_mirrored_punctuation(self):
        response = self.upload(layout_cases_pdf())
        self.assertEqual(response.status_code, 200)
        document = Document(io.BytesIO(response.data))
        paragraphs = {paragraph.text: paragraph for paragraph in document.paragraphs if paragraph.text}

        # The side note stays on the heading's line, reached with a tab at its PDF position (400pt less the margin).
        heading = paragraphs["Heading\tside note"]
        self.assertEqual([round(stop.position.pt) for stop in heading.paragraph_format.tab_stops], [round(400 - document.sections[0].left_margin.pt)])
        # Short lines that happen to end together are not a justified margin: the names keep their own lines.
        names = paragraphs["Ann Lee,\nBob Tan,\nCy Ong"]
        self.assertNotEqual(names.alignment, WD_ALIGN_PARAGRAPH.JUSTIFY)
        # The signature lines are centred on their own centre (x 400), not each indented to the first line.
        signature = paragraphs["(JUDGE NAME HERE)\nChief Judge,\nFederal Court."]
        self.assertEqual(signature.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        left, right = document.sections[0].left_margin.pt, document.sections[0].right_margin.pt
        self.assertEqual(round(signature.paragraph_format.left_indent.pt), round(2 * (400 - left) - (612 - left - right)))
        self.assertIn("Huruf \u201c\u0648\u201d (waw) yang", paragraphs)

        # Horizontal rules only: a table with row rules and no side or column borders.
        self.assertEqual(len(document.tables), 1)
        table = document.tables[0]
        self.assertEqual([[cell.text for cell in row.cells] for row in table.rows], [["Item", "Qty"], ["Pens\nInk", "4\n2"]])
        borders = {child.tag.split("}")[1]: child.get(qn("w:val")) for child in table._tbl.tblPr.find(qn("w:tblBorders"))}
        self.assertEqual(borders, {"top": "single", "left": "nil", "bottom": "single", "right": "nil", "insideH": "single", "insideV": "nil"})
        # The note beside the table is pinned at its PDF position instead of being stacked under the table.
        self.assertIsNotNone(paragraphs["(note)"]._p.find(qn("w:pPr") + "/" + qn("w:framePr")))
        # A frame with a note box touching its edge stays text, not a table.
        self.assertIn("APPENDIX\t(hint)", paragraphs)
        self.assertIn("Table 1.1 Alpha beta 29\nTable 1.2 Gamma delt 32\nTable 1.3 Eps 33", paragraphs)
        text = "\n".join(paragraphs)
        self.assertIn("Part 1\tCover page\t43", text)
        self.assertIn("b.\tbin", text)
        self.assertIn("cet.\tCetakan", text)
        self.assertIn("Banking and    Finance", text)

    def test_keeps_pdf_line_breaks_positions_and_margins(self):
        response = self.upload(fidelity_pdf())
        self.assertEqual(response.status_code, 200)
        document = Document(io.BytesIO(response.data))
        paragraphs = {paragraph.text: paragraph for paragraph in document.paragraphs if paragraph.text}
        margin = document.sections[0].left_margin.pt
        # The text area: 120 to 516 on a 612pt page, each side as in the PDF (whole points, rounded down).
        self.assertAlmostEqual(margin, 120, delta=1)
        self.assertAlmostEqual(document.sections[0].right_margin.pt, 96, delta=1)

        justified = paragraphs[f"{WIDE_LINE} {LOOSE_LINE} {LAST_LINE}"]
        self.assertEqual(justified.alignment, WD_ALIGN_PARAGRAPH.JUSTIFY)
        self.assertEqual(justified.paragraph_format.line_spacing, Pt(15))  # Exact: the PDF's baseline pitch.
        self.assertAlmostEqual(justified.paragraph_format.left_indent.pt + margin, 120, delta=0.5)
        spacing = [run._r.rPr.find(qn("w:spacing")) for run in justified.runs if run.text.strip()]
        # Character spacing makes Word break where the PDF does: the wide line condensed, the loose one loosened.
        self.assertLess(int(spacing[0].get(qn("w:val"))), 0)
        self.assertGreater(int(spacing[1].get(qn("w:val"))), 0)

        centred_looking = paragraphs[CENTRED_LOOKING]
        self.assertEqual(centred_looking.alignment, WD_ALIGN_PARAGRAPH.LEFT)
        self.assertAlmostEqual(centred_looking.paragraph_format.left_indent.pt, 120 - margin, delta=0.5)

        label = paragraphs["Party name\t...Role"]
        self.assertEqual([round(stop.position.pt) for stop in label.paragraph_format.tab_stops], [round(348 - margin)])

    def test_marks_headings_places_jumped_columns_symbol_words_and_spine_words(self):
        response = self.upload(structure_pdf())
        self.assertEqual(response.status_code, 200)
        document = Document(io.BytesIO(response.data))
        paragraphs = {paragraph.text: paragraph for paragraph in document.paragraphs if paragraph.text}
        # Headings get Word's heading styles, one level deeper per numbering part; body text stays Normal.
        self.assertEqual(paragraphs["GUIDE TITLE"].style.name, "Heading 1")
        self.assertEqual(paragraphs["1.1 First Section"].style.name, "Heading 1")
        self.assertEqual(paragraphs["1.1.1 Detail"].style.name, "Heading 2")
        self.assertTrue(all(paragraph.style.name == "Normal" for text, paragraph in paragraphs.items() if text.startswith("Body")))
        # The styles keep only their outline level, so the PDF's look is unchanged.
        self.assertIsNone(document.styles["Heading 1"]._element.find(qn("w:rPr")))
        # The description drawn after a jump is reached with a tab at its own x (132pt), not right after the symbol.
        row = paragraphs["c\tSpeed of light"]
        self.assertEqual([round(stop.position.pt) for stop in row.paragraph_format.tab_stops], [round(132 - document.sections[0].left_margin.pt)])
        # Private-use codes have no letters a Word font can show: the word is a picture of how the PDF draws it.
        symbol_line = next(paragraph for paragraph in document.paragraphs if paragraph.text.startswith("Arabic word"))
        self.assertEqual(len(symbol_line._p.findall(".//" + qn("wp:inline"))), 1)
        self.assertFalse(any("\uf041" in paragraph.text for paragraph in document.paragraphs))
        # Two sideways words drawn far apart stay apart, each in its own frame at its own place.
        frames = {paragraph.text: paragraph._p.pPr.find(qn("w:framePr")) for paragraph in document.paragraphs if paragraph._p.pPr is not None and paragraph._p.pPr.find(qn("w:framePr")) is not None}
        self.assertIn("SPINE NAME", frames)
        self.assertIn("TITLE", frames)
        self.assertAlmostEqual(int(frames["TITLE"].get(qn("w:y"))) / 20, 792 - 400, delta=10)

    def test_substitutes_similar_installed_fonts(self):
        def family(name: str) -> str | None:
            return _font_style(DictionaryObject({NameObject("/BaseFont"): NameObject(name)}))[3]

        self.assertEqual(family("/ABCDEF+GothamPro-Bold"), "Arial")
        self.assertEqual(family("/BebasNeue"), "Arial Narrow")
        self.assertEqual(family("/TimesNewRomanPSMT"), "Times New Roman")
        self.assertEqual(family("/Calibri-Light"), "Calibri")

    def test_draws_vector_art_as_shapes_and_charts_as_pictures(self):
        response = self.upload(drawings_pdf())
        self.assertEqual(response.status_code, 200)
        document = Document(io.BytesIO(response.data))
        texts = [paragraph.text for paragraph in document.paragraphs]
        # Behind the text: the band as a native Word shape, the chart as a picture.
        self.assertEqual(len(document.element.body.findall(".//" + qn("wp:anchor"))), 2)
        shapes = document.element.body.findall(".//{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}wsp")
        self.assertEqual(len(shapes), 1)
        self.assertEqual(shapes[0].find(".//" + qn("a:srgbClr")).get("val"), "803399")
        self.assertEqual(len(document.element.body.findall(".//" + qn("pic:pic"))), 1)
        # The chart's label is part of its picture; body text stays editable.
        self.assertFalse(any("Axis label" in text for text in texts))
        self.assertIn("Body text stays editable.", texts)
        # White text over the drawn band keeps its colour.
        title = next(paragraph for paragraph in document.paragraphs if paragraph.text == "Cover Title")
        self.assertEqual(str(title.runs[0].font.color.rgb), "FFFFFF")

    def test_drops_only_spaces_pypdf_invents_between_touching_runs(self):
        from app.features.pdf_to_word.layout import _drop_invented_spaces

        touching = [(700, 72, 93.6, 3, False, False, 12), (700, 93.6, 122.4, 4, False, False, 12)]
        self.assertEqual(_drop_invented_spaces("Huk uman", touching), "Hukuman")
        apart = [(700, 72, 93.6, 3, False, False, 12), (700, 97.2, 126, 4, False, False, 12)]
        self.assertEqual(_drop_invented_spaces("Huk uman", apart), "Huk uman")
        # Text that does not line up with the runs' codes (a ligature, say) is left alone.
        self.assertEqual(_drop_invented_spaces("Hu uman", touching), "Hu uman")

    def test_converts_all_pages_to_editable_text_and_images(self):
        response = self.upload(pdf_bytes(["First page notes for class", "Second page assignment text"], image_pages={0}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        self.assertRegex(response.headers["Content-Disposition"], r"PageKit-converted-\d{8}T\d{12}Z\.docx")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        document = Document(io.BytesIO(response.data))
        text = " ".join(paragraph.text for paragraph in document.paragraphs)
        self.assertIn("First page notes for class", text)
        self.assertIn("Second page assignment text", text)
        self.assertLess(text.index("First page"), text.index("Second page"))
        # The image floats behind the first page's text at its PDF position: 72pt from the left, 792 - 580 from the top.
        anchors = document.element.body.xpath(".//wp:anchor")
        self.assertEqual(len(anchors), 1)
        self.assertEqual(len(document.inline_shapes), 0)
        self.assertEqual(len(document.paragraphs[0]._p.xpath(".//wp:anchor")), 1)
        self.assertEqual(anchors[0].xpath("./wp:positionH/wp:posOffset")[0].text, str(72 * 12700))
        self.assertEqual(anchors[0].xpath("./wp:positionV/wp:posOffset")[0].text, str(212 * 12700))
        self.assertEqual(anchors[0].xpath("./wp:extent")[0].get("cx"), str(80 * 12700))
        self.assertIn("w:pageBreakBefore", document._body._body.xml)
        self.assertNotIn('w:type="page"', document._body._body.xml)
        self.assertEqual(list(storage.TEMP_ROOT.iterdir()), [])

    def test_near_full_page_moves_sequential_numbers_to_footer(self):
        response = self.upload(full_page_pdf())
        self.assertEqual(response.status_code, 200)
        document = Document(io.BytesIO(response.data))
        paragraphs = document.paragraphs
        second_opening = next(index for index, paragraph in enumerate(paragraphs) if "Page two opening" in paragraph.text)
        self.assertIn("Page one line 43", " ".join(paragraph.text for paragraph in paragraphs[:second_opening]))
        self.assertFalse(any(paragraph.text in ("1", "2") for paragraph in paragraphs))
        self.assertTrue(paragraphs[second_opening].paragraph_format.page_break_before)
        self.assertNotIn('w:type="page"', document._body._body.xml)
        self.assertNotIn("Hidden beyond crop edge", " ".join(paragraph.text for paragraph in paragraphs))
        self.assertIn("PAGE", document.sections[0].footer._element.xml)
        self.assertEqual(list(storage.TEMP_ROOT.iterdir()), [])

    def test_preserves_an_empty_source_page_between_text_pages(self):
        response = self.upload(pdf_bytes(["First page text", "", "Third page text"]))
        self.assertEqual(response.status_code, 200)
        document = Document(io.BytesIO(response.data))
        self.assertEqual([paragraph.text for paragraph in document.paragraphs], ["First page text", "", "Third page text"])
        self.assertTrue(document.paragraphs[1].paragraph_format.page_break_before)
        self.assertTrue(document.paragraphs[2].paragraph_format.page_break_before)

    def test_repeated_top_reference_is_a_header_above_each_page_body(self):
        response = self.upload(repeated_header_pdf())
        self.assertEqual(response.status_code, 200)
        document = Document(io.BytesIO(response.data))
        self.assertEqual(document.sections[0].header.paragraphs[0].text, "COURSE 2026")
        self.assertEqual(document.sections[0].header.paragraphs[0].alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertEqual([paragraph.text for paragraph in document.paragraphs], [
            "Page 1 body starts here", "Page 2 body starts here",
        ])
        self.assertTrue(document.paragraphs[1].paragraph_format.page_break_before)
        self.assertGreater(document.paragraphs[1].paragraph_format.space_before.pt, 0)

    def test_uses_real_party_list_and_keeps_legal_markers_literal(self):
        response = self.upload(positioned_numbering_pdf())
        self.assertEqual(response.status_code, 200)
        document = Document(io.BytesIO(response.data))
        parties = [paragraph for paragraph in document.paragraphs if paragraph._p.pPr is not None and paragraph._p.pPr.numPr is not None]
        legal = [paragraph for paragraph in document.paragraphs if paragraph.text.startswith(("[1]", "[2]", "[3]"))]
        self.assertEqual([paragraph.text for paragraph in parties], ["First party", "Second party"])
        self.assertEqual(len({paragraph._p.pPr.numPr.numId.val for paragraph in parties}), 1)
        self.assertTrue(all(paragraph._p.pPr.numPr.ilvl.val == 0 for paragraph in parties))
        continuation = next(paragraph for paragraph in document.paragraphs if paragraph.text.startswith("continuation"))
        # The continuation lines up with the party names' text, as in the PDF.
        self.assertEqual(continuation.paragraph_format.left_indent, parties[0].paragraph_format.left_indent)
        self.assertIsNone(continuation.paragraph_format.first_line_indent)
        self.assertEqual(parties[0].paragraph_format.first_line_indent.pt, -36)
        # The list style's own number tab is cleared, so the text after the number reaches its PDF position.
        self.assertIn(WD_TAB_ALIGNMENT.CLEAR, [stop.alignment for stop in parties[0].paragraph_format.tab_stops])
        self.assertEqual([paragraph.text.split("\t", 1)[0] for paragraph in legal], ["[1] Inline marker", "[2]", "[3]"])
        margin = document.sections[0].left_margin.pt  # Word's text area starts where the PDF's text does.
        self.assertEqual(margin, 72)
        self.assertEqual(legal[1].paragraph_format.left_indent.pt, 72 - margin)
        self.assertIsNone(legal[1].paragraph_format.first_line_indent)
        self.assertEqual(legal[1].paragraph_format.tab_stops[0].position.pt, 108 - margin)
        self.assertTrue(all("w:numPr" not in paragraph._p.xml for paragraph in legal))
        self.assertTrue(all(paragraph.style.name == "List Paragraph" for paragraph in legal))

    def test_reconstructs_alignment_styles_lines_and_columns(self):
        response = self.upload(positioned_pdf())
        self.assertEqual(response.status_code, 200)
        document = Document(io.BytesIO(response.data))
        heading = next(paragraph for paragraph in document.paragraphs if "Class Notes" in paragraph.text)
        self.assertEqual(heading.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertTrue(heading.runs[0].bold)
        self.assertEqual(heading.runs[0].font.size.pt, 20)
        date = next(paragraph for paragraph in document.paragraphs if "Nov 25" in paragraph.text)
        self.assertEqual(date.alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        body = next(paragraph for paragraph in document.paragraphs if "First paragraph" in paragraph.text)
        self.assertIn("continues here", body.text)
        self.assertIn("<w:br", body._p.xml)
        underlined = next(paragraph for paragraph in document.paragraphs if "Underlined" in paragraph.text)
        self.assertTrue(underlined.runs[0].underline)
        self.assertGreater(underlined.paragraph_format.space_before.pt, 0)
        filled_underline = next(paragraph for paragraph in document.paragraphs if "Filled underline" in paragraph.text)
        self.assertTrue(filled_underline.runs[0].underline)
        mixed = next(paragraph for paragraph in document.paragraphs if "Read this." in paragraph.text)
        self.assertIn("Read this.", mixed.text)
        self.assertTrue(next(run for run in mixed.runs if "this" in run.text).italic)
        self.assertFalse(next(run for run in mixed.runs if run.text == ".").italic)
        self.assertEqual(len(document.tables), 1)
        self.assertIn("Left one", document.tables[0].cell(0, 0).text)
        self.assertIn("Right one", document.tables[0].cell(0, 1).text)
        self.assertNotIn("Right one", document.tables[0].cell(0, 0).text)
        self.assertEqual(list(storage.TEMP_ROOT.iterdir()), [])

    def test_rejects_image_only_and_empty_documents(self):
        scanned = self.upload(pdf_bytes([""], image_pages={0}))
        self.assertEqual(scanned.status_code, 400)
        self.assertIn("OCR is not available", scanned.json["error"])
        blank = self.upload(pdf_bytes([""]))
        self.assertEqual(blank.status_code, 400)
        self.assertIn("no extractable text", blank.json["error"])
        mixed = self.upload(pdf_bytes(["Selectable text on page one", ""], image_pages={1}))
        self.assertEqual(mixed.status_code, 400)
        self.assertIn("Page 2", mixed.json["error"])

    def test_rejects_unreadable_locked_wrong_type_and_oversized(self):
        unreadable = self.upload(b"%PDF-not readable")
        self.assertEqual(unreadable.status_code, 400)
        self.assertIn("could not be read", unreadable.json["error"])
        locked = self.upload(pdf_bytes(["Private text for a test"], encrypted=True))
        self.assertEqual(locked.status_code, 400)
        self.assertIn("password protected", locked.json["error"])
        wrong_type = self.upload(pdf_bytes(["Readable text for test"]), "notes.txt")
        self.assertEqual(wrong_type.status_code, 400)
        self.assertIn(".pdf", wrong_type.json["error"])
        with patch("app.features.pdf_to_word.validation.MAX_FILE_BYTES", 10):
            oversized = self.upload(pdf_bytes(["Readable text for test"]))
        self.assertEqual(oversized.status_code, 400)
        self.assertIn("25 MB", oversized.json["error"])
        self.assertEqual(list(storage.TEMP_ROOT.iterdir()), [])

    def test_removes_stale_request_directories(self):
        storage.TEMP_ROOT.mkdir(parents=True)
        stale = storage.TEMP_ROOT / "request-old"
        stale.mkdir()
        (stale / "input.pdf").write_bytes(b"private")
        old = time.time() - storage.RETENTION_SECONDS - 10
        os.utime(stale, (old, old))
        create_app()
        self.assertFalse(stale.exists())
        stale.mkdir()
        os.utime(stale, (old, old))
        self.client.get("/api/health")
        self.assertFalse(stale.exists())


if __name__ == "__main__":
    unittest.main()
