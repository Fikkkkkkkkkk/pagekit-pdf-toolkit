"""Recover a damaged PDF: try two readers and a rebuild from the pieces, and keep the one that saves the most."""

import re
import zlib
from io import BytesIO

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from pypdf import PdfReader, PdfWriter

from ...shared.progress import ProgressCancelled, ProgressReporter
from ..pdf_to_word.validation import WordConversionError

OBJECT = re.compile(rb"(?<!\d)(\d{1,10})\s+(\d{1,5})\s+obj\b")
STREAM = re.compile(rb"\bstream\r?\n?")
PAGE = re.compile(rb"/Type\s*/Page(?![A-Za-z])")
MAX_UNPACKED = 200 * 1024 * 1024


def _by_pdfium(data: bytes) -> bytes:
    document, output = pdfium.PdfDocument(data), BytesIO()
    try:
        document.save(output)
    finally:
        document.close()
    return output.getvalue()


def _by_pypdf(data: bytes) -> bytes:
    writer, output = PdfWriter(clone_from=PdfReader(BytesIO(data), strict=False)), BytesIO()
    writer.write(output)
    return output.getvalue()


def _pieces(data: bytes) -> dict[int, bytes]:
    """Every object in the file by number, found without the file's own index. A later one replaces an earlier one, as in an edited PDF."""
    found: dict[int, bytes] = {}
    packed: dict[int, bytes] = {}
    at = 0
    while match := OBJECT.search(data, at):
        start = match.end()
        end = data.find(b"endobj", start)
        following = OBJECT.search(data, start, end if end >= 0 else len(data))
        body_end = min(point for point in (end, following.start() if following else -1, len(data)) if point >= 0)
        stream = STREAM.search(data, start, body_end)
        if stream:  # Pictures can hold any bytes, "endobj" too, so the stream's own end decides.
            stop = data.find(b"endstream", stream.end())
            stop = len(data) if stop < 0 else stop
            content = data[stream.end():stop]
            head = data[start:stream.start()]
            at = stop
            if re.search(rb"/Type\s*/ObjStm", head):
                packed.update(_unpack(head, content))
                continue
            if re.search(rb"/Type\s*/XRef", head):
                continue
            head = re.sub(rb"/Length\s+\d+(\s+\d+\s+R)?", b"/Length %d" % len(content), head, count=1)
            found[int(match[1])] = head + b"stream\n" + content + b"\nendstream"
        else:
            at = body_end
            if end >= 0 and end == body_end:  # Cut off in the middle: not usable.
                found[int(match[1])] = data[start:body_end]
    return packed | found


def _unpack(head: bytes, content: bytes) -> dict[int, bytes]:
    count, first = re.search(rb"/N\s+(\d+)", head), re.search(rb"/First\s+(\d+)", head)
    if not count or not first or b"/FlateDecode" not in head:
        return {}
    try:
        text = zlib.decompressobj().decompress(content, MAX_UNPACKED)  # Gives what it can of a cut stream.
    except zlib.error:
        return {}
    numbers = [int(value) for value in text[:int(first[1])].split()[:int(count[1]) * 2] if value.isdigit()]
    starts = [int(first[1]) + offset for offset in numbers[1::2]]
    return {number: text[start:end] for number, start, end in zip(numbers[::2], starts, [*starts[1:], len(text)]) if end <= len(text) and text[start:end].strip()}


def _by_pieces(data: bytes) -> bytes:
    pieces = _pieces(data)
    pages = [number for number, body in pieces.items() if PAGE.search(body.split(b"stream\n")[0])]
    if not pages:
        raise ValueError("no pages")
    listed = [int(number) for body in pieces.values() for kids in re.findall(rb"/Kids\s*\[([^\]]*)\]", body) for number in re.findall(rb"(\d+)\s+\d+\s+R", kids)]
    order = list(dict.fromkeys([number for number in listed if number in pages] + pages))
    root = max(pieces) + 1
    pieces[root] = b"<< /Type /Catalog /Pages %d 0 R >>" % (root + 1)
    pieces[root + 1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(order), b" ".join(b"%d 0 R" % number for number in order))
    output, places = BytesIO(), {}
    output.write(b"%PDF-1.7\n")
    for number, body in pieces.items():
        places[number] = output.tell()
        output.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    index = output.tell()
    output.write(b"xref\n")
    for number, place in sorted(places.items()):
        output.write(b"%d 1\n%010d 00000 n \n" % (number, place))
    output.write(b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (root + 2, root, index))
    return _by_pypdf(output.getvalue())  # Leaves out what no page uses and fills in what pages inherit.


def _saved(data: bytes) -> tuple[int, int, int]:
    """How much of a PDF can be shown: pages with something on them, things on all pages, and pages that open."""
    document = pdfium.PdfDocument(data)
    filled = things = opened = 0
    try:
        for index in range(len(document)):
            try:
                page = document[index]
                count = pdfium_c.FPDFPage_CountObjects(page.raw)
                filled, things, opened = filled + (count > 0), things + count, opened + 1
                page.close()
            except pdfium.PdfiumError:
                continue
        return filled or min(opened, 1), things, opened - len(document)
    finally:
        document.close()


def repair(data: bytes, progress: ProgressReporter | None = None) -> BytesIO:
    if progress:
        progress.start(4, "Reading what is left")
    if b"/Encrypt" in data[-4096:] or re.search(rb"trailer[^%]{0,2000}/Encrypt", data):
        raise WordConversionError("This PDF is password protected. Unlock it first.")
    start = data.find(b"%PDF-")
    data = data[start:] if start >= 0 else b"%PDF-1.7\n" + data
    best, result = (0, 0, 0), None
    for way in (_by_pdfium, _by_pypdf, _by_pieces):
        try:
            candidate = way(data)
            score = _saved(candidate)
            if score > best:
                best, result = score, candidate
        except ProgressCancelled:
            raise
        except Exception:
            pass  # This way does not work for this damage; the next may.
        if progress:
            progress.advance("Rebuilding the document")
    if result is None:
        raise WordConversionError("Nothing could be recovered from this file. It may be cut off too early, or not be a PDF at all.")
    if progress:
        progress.advance("Writing the repaired PDF")
    return BytesIO(result)
