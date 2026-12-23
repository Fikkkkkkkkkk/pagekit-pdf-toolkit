"""Get a PDF ready for the converter: scanned pages are read, turned pages set upright, and filled form fields drawn."""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import re

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject

from . import ocr
from .validation import WordConversionError

READERS = 4  # Scanned pages read at the same time, each by its own Tesseract process.
MAX_UNNAMED = 20  # Shapes without a letter code read per font.
MAX_SCAN_PIXELS = 4000  # The longest side a page is drawn at for reading.


def is_scan(page, pdf_page) -> bool:
    """A page of pictures with no text to see: a scan, also one whose earlier OCR text lies invisible over the picture."""
    return not any(
        obj.type == pdfium_c.FPDF_PAGEOBJ_TEXT and pdfium_c.FPDFTextObj_GetTextRenderMode(obj.raw) != pdfium_c.FPDF_TEXTRENDERMODE_INVISIBLE
        for obj in pdf_page.get_objects(max_depth=8)
    ) and bool(page.images.keys())


def _draw_fields(page, writer) -> None:
    """Draw filled form fields into the page itself, as they look in the PDF."""
    drawn, kept = [], ArrayObject()
    resources = page.get("/Resources")
    resources = resources.get_object() if resources is not None else DictionaryObject()
    page[NameObject("/Resources")] = resources
    xobjects = resources.setdefault(NameObject("/XObject"), DictionaryObject()).get_object()
    for reference in page["/Annots"].get_object():
        widget = reference.get_object()
        if widget.get("/Subtype") != "/Widget":
            kept.append(reference)
            continue
        look = widget.get("/AP")
        look = look.get_object().get("/N") if look is not None else None
        if look is None or int(widget.get("/F", 0)) & 2:
            continue
        if "/BBox" not in look.get_object():  # A tick box: one look per state.
            look = look.get_object().get(widget.get("/AS", "/Off"))
        if look is None or "/BBox" not in look.get_object():
            continue
        x0, y0, x1, y1 = (float(value) for value in widget["/Rect"])
        left, bottom, right, top = (float(value) for value in look.get_object()["/BBox"])
        if right == left or top == bottom:
            continue
        across, up = abs(x1 - x0) / (right - left), abs(y1 - y0) / (top - bottom)
        name = f"/Field{len(drawn)}"
        xobjects[NameObject(name)] = look if hasattr(look, "idnum") else writer._add_object(look)
        look.get_object()[NameObject("/Subtype")] = NameObject("/Form")
        drawn.append(f"q {across:.5f} 0 0 {up:.5f} {min(x0, x1) - left * across:.3f} {min(y0, y1) - bottom * up:.3f} cm {name} Do Q")
    page[NameObject("/Annots")] = kept
    if drawn:
        contents = page.get_contents()
        stream = DecodedStreamObject()
        stream.set_data(b"q\n" + (contents.get_data() if contents is not None else b"") + b"\nQ\n" + "\n".join(drawn).encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)


def _turn_annotations(page) -> None:
    """Move links and notes to where they show on the page once it stands upright."""
    box = page.mediabox
    left, bottom, width, height = float(box.left), float(box.bottom), float(box.width), float(box.height)
    turn = {
        90: lambda x, y: (y - bottom, width - (x - left)),
        180: lambda x, y: (width - (x - left), height - (y - bottom)),
        270: lambda x, y: (height - (y - bottom), x - left),
    }[page.rotation % 360]
    for item in page.get("/Annots") or []:
        annotation = item.get_object()
        for key in ("/Rect", "/QuadPoints"):
            values = [float(value) for value in annotation.get(key) or []]
            if len(values) >= 4:
                annotation[NameObject(key)] = ArrayObject([FloatObject(value) for x, y in zip(values[::2], values[1::2]) for value in turn(x, y)])


def name_letters(reader: PdfReader) -> None:
    """Some joined Arabic shapes, such as لله, have no letter code, so the PDF gives none and the word would vanish.

    Each is drawn by itself, without the vowel marks around it, and read. Only a certain answer is written into the font's letter table."""
    if not ocr.available():
        return
    seen = set()
    for page in reader.pages:
        # shortcut: fonts used only inside a form are not looked at, add them when such a file turns up.
        for reference in (page.get("/Resources", {}).get("/Font") or {}).values():
            font = reference.get_object()
            if id(font) in seen or font.get("/Encoding") != "/Identity-H" or "/ToUnicode" not in font:
                continue
            seen.add(id(font))
            table = font["/ToUnicode"].get_data()
            codes = [code for code in re.findall(rb"<([0-9A-Fa-f]{4})>\s*<0000>", table) if int(code, 16)][:MAX_UNNAMED]
            if not codes or not re.search(rb">\s*<(?:06|F[BCE])[0-9A-Fa-f]{2}>", table):
                continue
            sheet = PdfWriter()
            for code in codes:
                blank, look = sheet.add_blank_page(40, 30), DecodedStreamObject()
                look.set_data(b"BT /F 12 Tf 12 12 Td <" + code + b"> Tj ET")
                blank[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F"): font.clone(sheet)})})
                blank[NameObject("/Contents")] = sheet._add_object(look)
            output = BytesIO()
            sheet.write(output)
            drawn = pdfium.PdfDocument(output.getvalue())
            try:
                words = [ocr.read_arabic_shape([page.render(scale=dpi / 72).to_pil().convert("L") for dpi in (ocr.DPI, 200)]) for page in drawn]
            finally:
                drawn.close()
            for code, word in zip(codes, words):
                if word:
                    table = re.sub(rb"<" + code + rb">(\s*)<0000>", lambda match: b"<" + code + b">" + match[1] + b"<" + word.encode("utf-16-be").hex().encode() + b">", table)
            named = DecodedStreamObject()
            named.set_data(table)
            font[NameObject("/ToUnicode")] = named


def _has_fields(page) -> bool:
    try:
        return any(item.get_object().get("/Subtype") == "/Widget" for item in page.get("/Annots") or [])
    except (AttributeError, KeyError, TypeError):
        return False


def prepare(data: bytes, reader: PdfReader, scans: list[int], progress=None) -> bytes:
    """The same document with every page as upright, visible text; the data itself if nothing needs doing."""
    turned = [number for number, page in enumerate(reader.pages) if page.rotation % 360 and number not in scans]
    fields = [number for number, page in enumerate(reader.pages) if number not in scans and _has_fields(page)]
    if not (scans or turned or fields):
        return data
    if scans and not ocr.available():
        raise WordConversionError(f"Page {scans[0] + 1} appears scanned or image-only. Reading scans needs the Tesseract program, which is not installed; choose a PDF with selectable text.")
    writer = PdfWriter(clone_from=reader)
    for number in fields:  # Some programs save only the values and leave drawing them to the reader.
        bare = {str(item.get_object()["/T"]): str(item.get_object()["/V"]) for item in writer.pages[number]["/Annots"] if item.get_object().get("/Subtype") == "/Widget" and "/AP" not in item.get_object() and item.get_object().get("/FT") == "/Tx" and item.get_object().get("/V") and "/T" in item.get_object()}
        if bare:
            writer.update_page_form_field_values(writer.pages[number], bare, auto_regenerate=False)
    for number in fields:
        _draw_fields(writer.pages[number], writer)
    for number in turned:
        _turn_annotations(writer.pages[number])
        writer.pages[number].transfer_rotation_to_content()
    if scans:
        drawn = pdfium.PdfDocument(data)
        try:
            with ThreadPoolExecutor(READERS) as pool:
                for start in range(0, len(scans), READERS):  # A few pages in memory at a time.
                    batch = scans[start:start + READERS]
                    if progress:
                        progress.check()
                    images, widths = [], []
                    for number in batch:
                        page = drawn[number]
                        scale = min(ocr.DPI / 72, MAX_SCAN_PIXELS / max(page.get_size()))
                        images.append(page.render(scale=scale).to_pil().convert("RGB"))
                        widths.append(page.get_width() / images[-1].width)
                    for number, point, scan in zip(batch, widths, pool.map(ocr.read_scan, images)):
                        if scan[1]:  # A photo without text stays as it is.
                            ocr.write_scanned_page(writer, writer.pages[number], scan, scan[0].width * point)
                        if progress:
                            progress.advance("Reading scanned pages")
        finally:
            drawn.close()
    output = BytesIO()
    writer.write(output)
    return output.getvalue()
