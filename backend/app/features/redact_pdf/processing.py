"""Take what is under the marked areas out of the PDF, and paint the areas black.

Words, pictures, and drawings are changed in the page itself, so the rest stays as it was. The result is then checked with another
PDF program. A page where something could be left behind becomes a picture of itself, with the areas already black.
"""

import json
import logging
import math
import re
from io import BytesIO

import pypdfium2 as pdfium
from pypdfium2.raw import FPDFText_GetCharAngle
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject, StreamObject, TextStringObject
from pypdf.generic._image_xobject import _xobj_to_image

from ...shared.pdf_overlay import image_stream, unique_name
from ...shared.progress import ProgressReporter
from ..edit_pdf.existing import MAX_DEPTH, START, _Editor, _inverse, _times
from ..edit_pdf.processing import _draw_over, _forget_unused, _page_matrix
from ..ocr_pdf.processing import Word, _font, _lay_over
from ..pdf_to_word.validation import WordConversionError
from .validation import MAX_BOXES, parse_boxes

ERRORS = (PyPdfError, pdfium.PdfiumError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, ZeroDivisionError, NotImplementedError)
TOUCH = 0.15  # A letter goes when this part of its width and height is marked. Less is the edge of a mark around its neighbour.
SIMPLE = 8  # A line, frame, or background has no more corners than this. More could be letters that are stored as drawings.
STILL = {"left": 0, "right": 0, "top": 0, "bottom": 0, "by": 0, "cut": 0}  # Moves nothing, but has every place of text written out in full.
PICTURE_DPI, PICTURE_PIXELS = 200, 4000
# What a PDF can carry beside its pages: descriptions, hidden copies of the text, scripts, attached files, and data of the program that made it.
BESIDE = ("/Metadata", "/StructTreeRoot", "/MarkInfo", "/OpenAction", "/AA", "/PieceInfo", "/AF", "/Collection")

logger = logging.getLogger(__name__)


class _Unsure(Exception):
    """Something under a mark cannot be taken out by itself."""


def _part(low: float, high: float, start: float, end: float) -> float:
    """How much of start to end lies between low and high."""
    return (min(high, end) - max(low, start)) / max(end - start, 0.01)


class _Redactor(_Editor):
    traceless = True

    def __init__(self, writer: PdfWriter, areas: list[tuple]):
        super().__init__(writer, [], [STILL], [], [])
        self.areas = areas

    def drop(self, kind: str, xs: list, ys: list) -> bool:
        return bool(xs) and any(left - 0.5 <= min(xs) and max(xs) <= right + 0.5 and top - 0.5 <= min(ys) and max(ys) <= bottom + 0.5 for left, top, right, bottom in self.areas)

    def _dropped(self, where, width, size, x, y) -> bool:
        xs, ys = zip(*(_times((1, 0, 0, 1, across, up), where)[4:] for across in (0, width) for up in (-0.2 * size, 0.75 * size)))
        return any(_part(left, right, min(xs), max(xs)) > TOUCH and _part(top, bottom, min(ys), max(ys)) > TOUCH for left, top, right, bottom in self.areas)

    def _pushes_for(self, points, place):  # Asked once for every line and shape.
        shown = [_times((1, 0, 0, 1, x, y), place)[4:] for x, y in points]
        if len(points) > SIMPLE and any(left < x < right and top < y < bottom for x, y in shown for left, top, right, bottom in self.areas) and not self.drop("shape", *zip(*shown)):
            raise _Unsure
        return []

    def _other(self, pictures, name, place):
        xs, ys = self._corners(place)
        areas = [area for area in self.areas if min(xs) < area[2] and max(xs) > area[0] and min(ys) < area[3] and max(ys) > area[1]]
        if not areas:
            return None
        if name is None:
            raise _Unsure
        source = pictures[name].get_object()
        if any(key in source for key in ("/Mask", "/ImageMask", "/Decode", "/Alternates")):
            raise _Unsure
        image = _xobj_to_image(source)[2]
        if image.mode not in ("1", "L", "P", "RGB", "RGBA") or image.size != (source["/Width"], source["/Height"]):
            raise _Unsure
        back = _inverse(place)

        def cover(picture: Image.Image, colour) -> None:
            draw = ImageDraw.Draw(picture)
            for left, top, right, bottom in areas:
                corners = [_times((1, 0, 0, 1, x, y), back)[4:] for x, y in ((left, top), (right, top), (right, bottom), (left, bottom))]
                draw.polygon([(x * picture.width, (1 - y) * picture.height) for x, y in corners], fill=colour, outline=colour)

        grey, image = image.mode in ("1", "L"), image.convert("L" if image.mode in ("1", "L") else "RGB")
        cover(image, 0)
        if "/DCTDecode" in (source.get("/Filter") or ()) or source.get("/Filter") == "/DCTDecode":
            data, stream = BytesIO(), StreamObject()
            image.save(data, "JPEG", quality=92)
            stream.set_data(data.getvalue())
            stream.update({
                NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(image.width), NameObject("/Height"): NumberObject(image.height),
                NameObject("/ColorSpace"): NameObject("/DeviceGray" if grey else "/DeviceRGB"), NameObject("/BitsPerComponent"): NumberObject(8),
                NameObject("/Filter"): NameObject("/DCTDecode"),
            })
            copy = self.writer._add_object(stream)
        else:
            copy = image_stream(self.writer, image.tobytes(), *image.size, grey)
        if "/SMask" in source:
            clear = _xobj_to_image(source["/SMask"].get_object())[2].convert("L")
            cover(clear, 255)
            copy.get_object()[NameObject("/SMask")] = image_stream(self.writer, clear.tobytes(), *clear.size, True)
        other = unique_name(pictures, "/PKRedacted")
        pictures[other] = copy
        return other

    def clean(self, stream, resources, state, page, depth=0):
        patterns = resources.get("/Pattern", DictionaryObject()).get_object()
        if depth >= MAX_DEPTH or any(pattern.get_object().get("/PatternType") == 1 for pattern in patterns.values()):
            raise _Unsure
        return super().clean(stream, resources, state, page, depth)


def _own_lists(page) -> None:
    """Pages can share the lists of what they use; a changed page needs its own, or the change would reach the others."""
    resources = DictionaryObject(page.get("/Resources", DictionaryObject()).get_object())
    if "/XObject" in resources:
        resources[NameObject("/XObject")] = DictionaryObject(resources["/XObject"].get_object())
    page[NameObject("/Resources")] = resources


def _forget_undrawn(writer: PdfWriter, holder, data: bytes, done: set) -> None:
    """Leave out the pictures and drawings that a page lists but does not show: they can be what was taken out."""
    resources = holder.get("/Resources", DictionaryObject()).get_object()
    drawings = resources.get("/XObject", DictionaryObject()).get_object()
    shown = DictionaryObject()
    for name in drawings:
        if re.search(re.escape(name.encode("latin-1", "replace")) + rb"[\s/<>\[\]()%]", data + b" ") or "#" in name:
            shown[NameObject(name)] = drawings.raw_get(name)
            inner = drawings[name].get_object()
            if inner.get("/Subtype") == "/Form" and id(inner) not in done and "/Resources" in inner:
                done.add(id(inner))
                _forget_undrawn(writer, inner, inner.get_data(), done)
    if len(shown) < len(drawings):
        resources = DictionaryObject(resources)
        resources[NameObject("/XObject")] = shown
        holder[NameObject("/Resources")] = resources


def _forget_fields(writer: PdfWriter, page, areas: list[tuple], matrix: tuple) -> None:
    """Links, notes, and form fields under a mark go, with what was filled in."""
    kept, gone = ArrayObject(), []
    back = _inverse(matrix)
    for entry in page.get("/Annots", ArrayObject()).get_object():
        annotation = entry.get_object()
        edges = list(map(float, annotation["/Rect"].get_object())) if "/Rect" in annotation else [0, 0, 0, 0]
        (x0, y0), (x1, y1) = (_times((1, 0, 0, 1, *edges[at:at + 2]), back)[4:] for at in (0, 2))
        under = any(min(x0, x1) < right and max(x0, x1) > left and min(y0, y1) < bottom and max(y0, y1) > top for left, top, right, bottom in areas)
        if under or annotation.get("/Subtype") == "/Popup" and annotation.get("/Parent") and annotation["/Parent"].get_object() in gone:
            gone.append(annotation)
        else:
            kept.append(entry)
    page[NameObject("/Annots")] = kept
    for annotation in gone:
        while annotation is not None:  # A value can be stored with the field, its parts, or both.
            for name in [name for name in annotation if name not in ("/Parent", "/Kids", "/FT", "/T", "/Type", "/Subtype")]:
                del annotation[name]
            annotation = annotation["/Parent"].get_object() if annotation.get("/Parent") else None
    form = writer.root_object.get("/AcroForm", DictionaryObject()).get_object()
    if gone and "/Fields" in form:
        form.pop("/XFA", None)
        form[NameObject("/Fields")] = ArrayObject(field for field in form["/Fields"].get_object() if field.get_object() not in gone)


def _forget_beside(writer: PdfWriter, removed: list[str]) -> None:
    root = writer.root_object
    for name in BESIDE:
        root.pop(name, None)
    writer._info = None
    names = root.get("/Names", DictionaryObject()).get_object()
    for name in ("/EmbeddedFiles", "/JavaScript"):
        names.pop(name, None)
    words = [each for each in (" ".join(text.split()).casefold() for text in removed) if len(each) > 2]
    waiting, seen = [root.get("/Outlines")], set()
    while waiting:  # A bookmark often repeats a heading.
        entry = waiting.pop()
        entry = entry.get_object() if entry is not None else None
        if entry is None or id(entry) in seen:
            continue
        seen.add(id(entry))
        title = " ".join(str(entry.get("/Title", "")).split()).casefold()
        if title and any(each in title or title in each for each in words):
            entry[NameObject("/Title")] = TextStringObject("Removed")
        waiting += [entry.get("/First"), entry.get("/Next")]


def _letters(page: pdfium.PdfPage, matrix: tuple):
    """Each letter another PDF program finds, with its place on the page as shown."""
    text, back = page.get_textpage(), _inverse(matrix)
    for index in range(text.count_chars()):
        letter = text.get_text_range(index, 1)
        left, bottom, right, top = text.get_charbox(index)
        (x0, y0), (x1, y1) = (_times((1, 0, 0, 1, *point), back)[4:] for point in ((left, bottom), (right, top)))
        yield letter, min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def _covered(letter: tuple, areas: list[tuple], part: float) -> bool:
    text, x0, y0, x1, y1 = letter
    return bool(text.strip()) and any(_part(left, right, x0, x1) > part and _part(top, bottom, y0, y1) > part for left, top, right, bottom in areas)


def _as_picture(writer: PdfWriter, page, drawn: pdfium.PdfPage, areas: list[tuple], matrix: tuple, font) -> None:
    """The page as a picture with the areas black. Its other words stay, unseen, so they can still be searched."""
    wide, tall = _shown_size(page, matrix)
    scale = min(PICTURE_DPI / 72, PICTURE_PIXELS / max(drawn.get_size()))
    image = drawn.render(scale=scale, may_draw_forms=False, draw_annots=False).to_pil().convert("RGB")
    draw = ImageDraw.Draw(image)
    across, down = image.width / wide, image.height / tall
    for left, top, right, bottom in areas:
        draw.rectangle((left * across, top * down, right * across, bottom * down), fill=0)
    words, last = [], None
    for letter in _letters(drawn, matrix):
        text, x0, y0, x1, y1 = letter
        if not text.strip() or _covered(letter, areas, 0):
            last = None
            continue
        if last and x0 - last[1] < (y1 - y0) and abs(y1 - last[2]) < (y1 - y0 + 4) and x0 > last[0]:
            words[-1] = words[-1]._replace(text=words[-1].text + text, wide=x1 * across - words[-1].left, size=max(words[-1].size, (y1 - y0) * down))
        else:
            words.append(Word(text, x0 * across, y1 * down, (x1 - x0) * across, (y1 - y0) * down, 0))
        last = x0, x1, y1
    name, data = NameObject("/PKPage"), BytesIO()
    image.save(data, "JPEG", quality=88)
    picture = StreamObject()
    picture.set_data(data.getvalue())
    picture.update({
        NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"), NameObject("/Width"): NumberObject(image.width), NameObject("/Height"): NumberObject(image.height),
        NameObject("/ColorSpace"): NameObject("/DeviceRGB"), NameObject("/BitsPerComponent"): NumberObject(8), NameObject("/Filter"): NameObject("/DCTDecode"),
    })
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject({name: writer._add_object(picture)})})
    content = DecodedStreamObject()
    content.set_data(f"q {' '.join(f'{value:.6f}' for value in matrix)} cm {wide:.3f} 0 0 {-tall:.3f} 0 {tall:.3f} cm {name} Do Q".encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(content)
    _lay_over(writer, page, font, words, 0, image.size)


def _shown_size(page, matrix: tuple) -> tuple[float, float]:
    box = page.mediabox, page.cropbox
    left, bottom = (max(float(each[at]) for each in box) for at in (0, 1))
    right, top = (min(float(each[at]) for each in box) for at in (2, 3))
    (x0, y0), (x1, y1) = (_times((1, 0, 0, 1, *point), _inverse(matrix))[4:] for point in ((left, bottom), (right, top)))
    return abs(x1 - x0), abs(y1 - y0)


def _open(data: bytes) -> PdfReader:
    reader = PdfReader(BytesIO(data), strict=False)
    if reader.is_encrypted:
        raise WordConversionError("This PDF is password protected. Unlock it first, then try again.")
    return reader


def redact_document(data: bytes, raw_boxes: str, progress: ProgressReporter | None = None) -> BytesIO:
    try:
        reader = _open(data)
        boxes = parse_boxes(raw_boxes, len(reader.pages))
        if progress:
            progress.start(len(boxes) * 2 + 1, "Taking out what you marked")
        writer = PdfWriter(clone_from=reader)
        font = PdfReader(BytesIO(_font())).pages[0]["/Resources"]["/Font"]
        font = next(iter(font.values())).get_object().clone(writer).indirect_reference
        before, places, removed, unsure = pdfium.PdfDocument(data), {}, [], set()
        try:
            for number, parts in boxes.items():
                page = writer.pages[number]
                matrix = _page_matrix(page)
                wide, tall = _shown_size(page, matrix)
                areas = [(left * wide, top * tall, right * wide, bottom * tall) for left, top, right, bottom in parts]
                places[number] = areas, matrix
                letters = list(_letters(before[number], matrix))
                removed += ["".join(letter[0] for letter in letters if not letter[0].strip() or _covered(letter, [area], TOUCH)) for area in areas]
                _own_lists(page)
                _forget_fields(writer, page, areas, matrix)
                for name in ("/Thumb", "/PieceInfo", "/Metadata", "/AA", "/B"):
                    page.pop(name, None)
                try:
                    if "/Contents" in page:
                        cleaned = _Redactor(writer, areas).clean(page["/Contents"].get_object(), page["/Resources"].get_object(), dict(START), _inverse(matrix))
                        if cleaned is not None:
                            content = DecodedStreamObject()
                            content.set_data(cleaned)
                            page[NameObject("/Contents")] = writer._add_object(content.flate_encode())
                    black = "".join(f"{left:.3f} {top:.3f} {right - left:.3f} {bottom - top:.3f} re " for left, top, right, bottom in areas)
                    _draw_over(writer, page, f"0 g {black}f\n".encode("ascii"), matrix)
                except (_Unsure, *ERRORS):
                    unsure.add(number)
                if progress:
                    progress.advance("Taking out what you marked")

            draft = BytesIO()
            writer.write(draft)
            after = pdfium.PdfDocument(draft.getvalue())
            try:
                for number, (areas, matrix) in places.items():
                    if number in unsure or any(_covered(letter, areas, 0.3) for letter in _letters(after[number], matrix)):
                        _as_picture(writer, writer.pages[number], before[number], areas, matrix, font)
                    if progress:
                        progress.advance("Checking that nothing is left")
            finally:
                after.close()
        finally:
            before.close()
        for page in writer.pages:
            content = page["/Contents"].get_object() if "/Contents" in page else None
            streams = content if isinstance(content, ArrayObject) else [content] if content is not None else []
            _forget_undrawn(writer, page, b"\n".join(stream.get_object().get_data() for stream in streams), set())
        _forget_beside(writer, removed)
        _forget_unused(writer)
        if progress:
            progress.set_phase("Writing the PDF")
        output = BytesIO()
        writer.write(output)
        if progress:
            progress.advance("Writing the PDF")
        output.seek(0)
        return output
    except WordConversionError:
        raise
    except ERRORS as exc:
        logger.warning("Redaction failed: %s", type(exc).__name__)
        raise WordConversionError("This PDF could not be redacted. Try Repair PDF first, then try again.") from exc


def find_words(data: bytes, words: str) -> BytesIO:
    """Where these words are, as areas in parts of the page."""
    words = " ".join(words.split())
    if not words or len(words) > 200:
        raise WordConversionError("Enter the words to look for, up to 200 characters.")
    try:
        reader, found, some_text = _open(data), [], False
        document = pdfium.PdfDocument(data)
        try:
            for number in range(len(document)):
                page, matrix = document[number], _page_matrix(reader.pages[number])
                wide, tall = _shown_size(reader.pages[number], matrix)
                text, back = page.get_textpage(), _inverse(matrix)
                some_text = some_text or text.count_chars() > 0
                search, places = text.search(words), []
                while (match := search.get_next()) and len(found) + len(places) <= MAX_BOXES:
                    letters = [text.get_charbox(index, loose=True) for index in range(match[0], match[0] + match[1]) if text.get_text_range(index, 1).strip()]
                    turn = round((math.degrees(FPDFText_GetCharAngle(text, match[0])) + reader.pages[number].rotation) / 90) % 2  # Whether the line runs up or down the page.
                    lines: list[list] = []
                    for left, bottom, right, top in letters:
                        (x0, y0), (x1, y1) = (_times((1, 0, 0, 1, *point), back)[4:] for point in ((left, bottom), (right, top)))
                        x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
                        if lines and (min(lines[-1][2], x1) - max(lines[-1][0], x0) > (x1 - x0) / 2 if turn else min(lines[-1][3], y1) - max(lines[-1][1], y0) > (y1 - y0) / 2):  # On the same line as the letter before.
                            lines[-1] = [min(lines[-1][0], x0), min(lines[-1][1], y0), max(lines[-1][2], x1), max(lines[-1][3], y1)]
                        else:
                            lines.append([x0, y0, x1, y1])
                    places += lines
                for entry in reader.pages[number].get("/Annots", ArrayObject()).get_object():  # Text boxes and fields lie on the page, and go as a whole.
                    annotation = entry.get_object()
                    if "/Rect" in annotation and any(words.casefold() in " ".join(str(annotation.get(name, "")).split()).casefold() for name in ("/Contents", "/V")):
                        edges, some_text = list(map(float, annotation["/Rect"].get_object())), True
                        (x0, y0), (x1, y1) = (_times((1, 0, 0, 1, *edges[at:at + 2]), back)[4:] for at in (0, 2))
                        places.append([min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)])
                for x0, y0, x1, y1 in places:
                    box = {"page": number + 1, "left": max(x0 / wide, 0), "top": max(y0 / tall, 0), "right": min(x1 / wide, 1), "bottom": min(y1 / tall, 1)}
                    if box["left"] < box["right"] and box["top"] < box["bottom"]:
                        found.append(box)
        finally:
            document.close()
        if len(found) > MAX_BOXES:
            raise WordConversionError(f"These words are in more than {MAX_BOXES} places. Look for something more exact.")
        return BytesIO(json.dumps({"boxes": found, "text": some_text}).encode())
    except WordConversionError:
        raise
    except ERRORS as exc:
        raise WordConversionError("This PDF could not be searched. Choose a readable PDF and try again.") from exc
