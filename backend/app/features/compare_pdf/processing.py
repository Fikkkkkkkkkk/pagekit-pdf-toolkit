"""Find the words that differ between two PDFs, and show both side by side with those words marked."""

import unicodedata
from bisect import bisect_left
from collections import Counter
from difflib import SequenceMatcher
from io import BytesIO
from typing import NamedTuple

import pypdfium2 as pdfium
from PIL import Image, ImageChops
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject
from pypdfium2.raw import FLAT_NORMALDISPLAY, FPDFPage_Flatten

from ...shared.progress import ProgressReporter
from ..edit_pdf.existing import _inverse, _times
from ..edit_pdf.processing import _forget_unused, _page_matrix
from ..pdf_to_word.validation import WordConversionError
from ..redact_pdf.processing import _letters, _shown_size

ERRORS = (PyPdfError, pdfium.PdfiumError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, NotImplementedError)
RUN = 3  # This many words in a row that both PDFs have exactly once are surely the same place.
LARGE = 4_000_000  # Pairs of words: more would take too long to compare exactly.
MAX_CHANGES = 1000  # In the list. The pages show them all.
MARGIN, HEAD = 16, 26  # Points around the pages of the report, and above them.
UPRIGHT = (1, 0, 0, -1, 0, 0)
LOOKS_DPI, LOOKS_PIXELS = 110, 2600


class Word(NamedTuple):
    text: str
    page: int
    left: float
    top: float
    right: float
    bottom: float


def _open(data: bytes, which: str) -> tuple[PdfReader, pdfium.PdfDocument]:
    """The PDF for both programs, with notes and filled-in fields as part of the pages."""
    try:
        reader = PdfReader(BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise WordConversionError(f"The {which} PDF is password protected. Unlock it first, then try again.")
        document = pdfium.PdfDocument(data)
        if any("/Annots" in page for page in reader.pages):
            document.init_forms()
            for page in document:
                FPDFPage_Flatten(page, FLAT_NORMALDISPLAY)
            flat = BytesIO()
            document.save(flat)
            document.close()
            reader, document = PdfReader(flat, strict=False), pdfium.PdfDocument(flat.getvalue())
        return reader, document
    except WordConversionError:
        raise
    except ERRORS as exc:
        raise WordConversionError(f"The {which} PDF could not be read. Choose a readable PDF and try again.") from exc


def _words(reader: PdfReader, document: pdfium.PdfDocument, progress: ProgressReporter | None) -> list[Word]:
    words: list[Word] = []
    for number in range(len(document)):
        first, last, page = len(words), None, document[number]
        page.set_rotation(0)  # As the page is stored, so turning it changes no word.
        for text, left, top, right, bottom in _letters(page, UPRIGHT):
            text = unicodedata.normalize("NFKC", text).replace("\u00ad", "").replace("\ufffe", "-")
            if not text.strip():
                last = None
                continue
            size = max(bottom - top, right - left)
            if last and abs(left - last.right) < size and min(bottom, last.bottom) > max(top, last.top) - size:
                last = words[-1] = Word(last.text + text, number, min(last.left, left), min(last.top, top), max(last.right, right), max(last.bottom, bottom))
            else:
                last = Word(text, number, left, top, right, bottom)
                words.append(last)
        shown = _times(UPRIGHT, _inverse(_page_matrix(reader.pages[number])))
        for at, word in enumerate(words[first:], first):
            (x0, y0), (x1, y1) = (_times((1, 0, 0, 1, *point), shown)[4:] for point in (word[2:4], word[4:]))
            words[at] = Word(word.text, number, min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        if progress:
            progress.advance("Reading both PDFs")
    return words


def _blocks(old: list[str], new: list[str]) -> list[tuple[int, int, int]]:
    """The stretches that are the same, as (start in old, start in new, length)."""
    def single(words: list[str]) -> dict[tuple, int]:
        runs = [tuple(words[at:at + RUN]) for at in range(len(words) - RUN + 1)]
        counts = Counter(runs)
        return {run: at for at, run in enumerate(runs) if counts[run] == 1}

    there = single(new)
    pairs = [(at, there[run]) for run, at in single(old).items() if run in there]
    # The longest list of these places that are in the same order in both.
    ends, last, before = [], [], {}
    for at, (_, place) in enumerate(pairs):
        where = bisect_left(ends, place)
        before[at] = last[where - 1] if where else None
        ends[where:where + 1], last[where:where + 1] = [place], [at]
    sure, at = [], last[-1] if last else None
    while at is not None:
        sure.append(pairs[at])
        at = before[at]
    result, x, y = [], 0, 0
    for a, b in [*reversed(sure), (len(old), len(new))]:
        if a > x or b > y:  # Compare word by word only between the sure places.
            size = (a - x) * (b - y)
            if size > 0:
                matcher = SequenceMatcher(None, old[x:a], new[y:b], autojunk=size > LARGE)
                result += [(x + block.a, y + block.b, block.size) for block in matcher.get_matching_blocks() if block.size]
        if a < len(old):
            start = max(x - a, y - b, 0)
            if start < RUN:
                result.append((a + start, b + start, RUN - start))
            x, y = max(x, a + RUN), max(y, b + RUN)
    return result


def _changes(old: list[Word], new: list[Word]) -> tuple[list[tuple[int, int, int, int]], list[tuple[int, int, int]]]:
    blocks = _blocks([word.text for word in old], [word.text for word in new])
    changes, x, y = [], 0, 0
    for a, b, size in [*blocks, (len(old), len(new), 0)]:
        if a > x or b > y:
            changes.append((x, a, y, b))
        x, y = a + size, b + size
    return changes, blocks


def _pairs(old: list[Word], new: list[Word], blocks: list[tuple[int, int, int]], counts: tuple[int, int]) -> list[tuple[int | None, int | None]]:
    """Which pages belong side by side. A page that was added or taken out stands alone."""
    shared: dict[int, Counter] = {}
    for a, b, size in blocks:
        for step in range(size):
            shared.setdefault(old[a + step].page, Counter())[new[b + step].page] += 1
    rows, right = [], 0
    for page in range(counts[0]):
        match = shared[page].most_common(1)[0][0] if page in shared else None
        if match is not None and match >= right:
            rows += [(None, between) for between in range(right, match)] + [(page, match)]
            right = match + 1
        else:
            rows.append((page, None))
    rows += [(None, page) for page in range(right, counts[1])]
    joined: list[tuple[int | None, int | None]] = []
    for row in rows:  # A page alone on the left, then one alone on the right: one was rewritten into the other.
        if joined and joined[-1][1] is None and row[0] is None:
            joined[-1] = joined[-1][0], row[1]
        else:
            joined.append(row)
    return joined


def _marked(words: list[Word]) -> dict[int, list[list[float]]]:
    """The places of these words, joined where they follow each other on a line."""
    places: dict[int, list[list[float]]] = {}
    for word in words:
        page = places.setdefault(word.page, [])
        last = page[-1] if page else None
        if last and abs(word.bottom - last[3]) < (last[3] - last[1]) * 0.7 and 0 <= word.left - last[2] < (last[3] - last[1]) * 1.5:
            last[1:] = min(last[1], word.top), max(last[2], word.right), max(last[3], word.bottom)
        else:
            page.append([word.left, word.top, word.right, word.bottom])
    return places


def _report(readers: list[PdfReader], rows: list, marks: list[dict], progress: ProgressReporter | None) -> bytes:
    writer = PdfWriter()
    for reader in readers:
        writer.append(reader, import_outline=False)
    pages, first = list(writer.pages), len(readers[0].pages)
    font = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica-Bold"), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")}))
    blend = writer._add_object(DictionaryObject({NameObject("/BM"): NameObject("/Multiply")}))
    for row in rows:
        sides = []
        for side, number in enumerate(row):
            page = None if number is None else pages[number + first * side]
            matrix = page and _page_matrix(page)
            sides.append((page, matrix, _shown_size(page, matrix) if page else None))
        sizes = [size or sides[1 - side][2] for side, (_, _, size) in enumerate(sides)]
        tall = max(size[1] for size in sizes) + HEAD + MARGIN
        wide = sum(size[0] for size in sizes) + MARGIN * 3
        sheet = writer.add_blank_page(wide, tall)
        drawings, parts, left = DictionaryObject(), [f"0.93 0.94 0.96 rg 0 0 {wide:.2f} {tall:.2f} re f"], MARGIN
        for side, (page, matrix, size) in enumerate(sides):
            top = tall - HEAD
            title = f"{('Old', 'New')[side]} PDF, page {row[side] + 1}" if page else f"No such page in the {('old', 'new')[side]} PDF"
            parts.append(f"BT /F1 10 Tf {('0.7 0.15 0.2', '0.1 0.5 0.3')[side]} rg {left:.2f} {top + 9:.2f} Td ({title}) Tj ET")
            if page:
                parts.append(f"1 g {left:.2f} {top - size[1]:.2f} {size[0]:.2f} {size[1]:.2f} re f")
                place = _times(_inverse(matrix), (1, 0, 0, -1, left, top))
                form = DecodedStreamObject()
                content = page["/Contents"].get_object() if "/Contents" in page else None
                streams = content if isinstance(content, ArrayObject) else [content] if content is not None else []
                form.set_data(b"\n".join(stream.get_object().get_data() for stream in streams))
                form.update({
                    NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                    NameObject("/BBox"): ArrayObject(FloatObject(edge) for edge in (*page.cropbox.lower_left, *page.cropbox.upper_right)),
                    NameObject("/Matrix"): ArrayObject(FloatObject(f"{value:.6f}") for value in place),
                    NameObject("/Resources"): page.get("/Resources", DictionaryObject()).get_object(),
                })
                drawings[NameObject(f"/P{side}")] = writer._add_object(form.flate_encode())
                parts.append(f"q 0 g /P{side} Do Q q /G1 gs {('1 0.72 0.72', '0.66 0.93 0.72')[side]} rg")
                parts += [f"{left + x0 - 1:.2f} {top - y1 - 1.5:.2f} {x1 - x0 + 2:.2f} {y1 - y0 + 3:.2f} re f" for x0, y0, x1, y1 in marks[side].get(row[side], ())]
                parts.append("Q")
            left += sizes[side][0] + MARGIN
        sheet[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}), NameObject("/ExtGState"): DictionaryObject({NameObject("/G1"): blend}), NameObject("/XObject"): drawings,
        })
        drawing = DecodedStreamObject()
        drawing.set_data("\n".join(parts).encode("ascii"))
        sheet[NameObject("/Contents")] = writer._add_object(drawing.flate_encode())
        for _ in range(2 - row.count(None) if progress else 0):
            progress.advance("Marking the changes")
    for _ in pages:
        writer.remove_page(0)
    for name in ("/AcroForm", "/Names", "/OpenAction", "/StructTreeRoot", "/MarkInfo"):
        writer.root_object.pop(name, None)
    _forget_unused(writer)
    output = BytesIO()
    writer.write(output)
    if progress:
        progress.advance("Writing the PDF")
    return output.getvalue()


def _start(old: bytes, new: bytes):
    first = _open(old, "old")
    try:
        return first, _open(new, "new")
    except WordConversionError:
        first[1].close()
        raise


def compare_words(old: bytes, new: bytes, progress: ProgressReporter | None = None) -> tuple[bytes, dict]:
    (old_reader, old_drawn), (new_reader, new_drawn) = _start(old, new)
    try:
        counts = len(old_drawn), len(new_drawn)
        if progress:
            progress.start(sum(counts) * 2 + 1, "Reading both PDFs")
        words = [_words(reader, drawn, progress) for reader, drawn in ((old_reader, old_drawn), (new_reader, new_drawn))]
        for which, each in zip(("old", "new"), words):
            if not each:
                raise WordConversionError(f"The {which} PDF has no text to compare, so it is probably a scan. Use OCR for scanned PDFs first, or compare the looks.")
        silent = [sorted(set(range(count)) - {word.page for word in each}) for count, each in zip(counts, words)]
        changes, blocks = _changes(*words)
        rows = _pairs(*words, blocks, counts)
        gone, added = ([word for change in changes for word in each[change[at]:change[at + 1]]] for each, at in zip(words, (0, 2)))
        report = _report([old_reader, new_reader], rows, [_marked(gone), _marked(added)], progress)

        def words_of(side: int, start: int, end: int) -> str:
            text = " ".join(word.text for word in words[side][start:end])
            return text if len(text) <= 300 else text[:300] + "…"

        def page_of(side: int, at: int) -> int:
            return words[side][min(at, len(words[side]) - 1)].page + 1

        sheet = {(side, page): number for number, row in enumerate(rows, 1) for side, page in enumerate(row) if page is not None}
        entries = [{"old": words_of(0, a, b), "new": words_of(1, c, d), "oldPage": page_of(0, a), "newPage": page_of(1, c), "sheet": sheet[(0, page_of(0, a) - 1) if b > a else (1, page_of(1, c) - 1)]} for a, b, c, d in changes[:MAX_CHANGES]]
        return report, {"count": len(changes), "changes": entries, "silent": [[page + 1 for page in each] for each in silent]}
    except WordConversionError:
        raise
    except ERRORS as exc:
        raise WordConversionError("These PDFs could not be compared. Try Repair PDF first, then try again.") from exc
    finally:
        old_drawn.close()
        new_drawn.close()


def compare_looks(old: bytes, new: bytes, progress: ProgressReporter | None = None) -> tuple[bytes, dict]:
    """The pages laid over each other: what only the old one has in red, what only the new one has in green."""
    (_, old_drawn), (_, new_drawn) = _start(old, new)
    try:
        count, sheets, different = max(len(old_drawn), len(new_drawn)), pdfium.PdfDocument.new(), []
        if progress:
            progress.start(count + 1, "Laying the pages over each other")
        for number in range(count):
            grey = []
            sizes = [drawn[number].get_size() for drawn in (old_drawn, new_drawn) if number < len(drawn)]
            wide, tall = (max(size[at] for size in sizes) for at in (0, 1))
            scale = min(LOOKS_DPI / 72, LOOKS_PIXELS / max(wide, tall))
            for drawn in (old_drawn, new_drawn):
                sheet = Image.new("L", (round(wide * scale), round(tall * scale)), 255)
                if number < len(drawn):
                    sheet.paste(drawn[number].render(scale=scale).to_pil().convert("L"))
                grey.append(sheet)
            if ImageChops.difference(*grey).point(lambda value: 255 if value > 60 else 0).getbbox():
                different.append(number + 1)
            data = BytesIO()
            Image.merge("RGB", (grey[1], grey[0], ImageChops.darker(*grey))).save(data, "JPEG", quality=85, subsampling=0)
            image = pdfium.PdfImage.new(sheets)
            image.load_jpeg(data, inline=True)
            image.set_matrix(pdfium.PdfMatrix().scale(wide, tall))
            page = sheets.new_page(wide, tall)
            page.insert_obj(image)
            page.gen_content()
            if progress:
                progress.advance("Laying the pages over each other")
        output = BytesIO()
        sheets.save(output)
        sheets.close()
        if progress:
            progress.advance("Writing the PDF")
        return output.getvalue(), {"pages": different, "total": count}
    except ERRORS as exc:
        raise WordConversionError("These PDFs could not be compared. Try Repair PDF first, then try again.") from exc
    finally:
        old_drawn.close()
        new_drawn.close()
