"""Links, highlights and comments: read from the PDF's annotations, carried on the text, written as Word's own."""

import json
from dataclasses import replace

from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.run import Run

from .layout import TextLine, TextSpan, _clean_text, _estimated_width, _hex_color

SAFE_LINKS = ("http://", "https://", "mailto:", "tel:")
TEXT_MARKS = {"/Highlight": "shade", "/Underline": "underline", "/Squiggly": "underline", "/StrikeOut": "strike"}


def every_line(lines: list[TextLine]):
    for line in lines:
        yield line
        if line.table is not None:
            for row in line.table.cells:
                for cell in row:
                    yield from every_line(cell)


def _cut(span: TextSpan, left: float, right: float) -> tuple[int, int]:
    """The letters of a span that lie between two positions, as (first, last + 1)."""
    measure = span.measure or (lambda text: _estimated_width(text, span.size, None))
    scale = span.width / (measure(span.text) or 1)
    inside = [index for index in range(len(span.text)) if left <= span.x + measure(span.text[:index] + span.text[index:index + 1]) * scale - measure(span.text[index]) * scale / 2 <= right]
    return (inside[0], inside[-1] + 1) if inside else (0, 0)


def _mark(line: TextLine, box: tuple[float, float, float, float], changes: dict) -> bool:
    """Mark the part of a line inside a box (left, top, right, bottom), splitting its spans where the box starts and ends."""
    marked, spans = False, []
    for span in line.spans:
        middle = span.y - span.size * 0.3
        first, last = (0, 0) if span.rotation or not box[1] <= middle <= box[3] or span.x > box[2] or span.x + span.width < box[0] else _cut(span, box[0] - 1, box[2] + 1)
        if first == last:
            spans.append(span)
            continue
        marked = True
        if span.rtl or span.image is not None or span is line.page_ref or line.page_ref is span:
            first, last = 0, len(span.text)  # Never split in the middle of reordered or special text.
        if not first and last == len(span.text):
            for name, value in changes.items():
                setattr(span, name, value)
            spans.append(span)
            continue
        measure = span.measure or (lambda text: _estimated_width(text, span.size, None))
        scale = span.width / (measure(span.text) or 1)
        for start, end, change in ((0, first, {}), (first, last, changes), (last, len(span.text), {})):
            text = span.text[start:end]
            if not text.strip():
                continue
            start += len(text) - len(text.lstrip())
            text = text.strip()
            end = start + len(text)
            spans.append(replace(
                span, text=text, x=span.x + measure(span.text[:start]) * scale, width=measure(text) * scale,
                leading_space=span.text[start - 1:start].isspace() if start else span.leading_space,
                trailing_space=span.text[end:end + 1].isspace() if end < len(span.text) else span.trailing_space,
                ends_spaced=span.text[end:end + 1].isspace() if end < len(span.text) else span.ends_spaced,
                column_start=span.column_start if not start else "", **change,
            ))
    line.spans = spans
    return marked


def _target(annotation, page_numbers: dict[int, int], reader) -> str | None:
    """Where a link goes: a web address, or "#" and a page index."""
    action = annotation.get("/A")
    action = action.get_object() if action is not None else {}
    if action.get("/S") == "/URI":
        address = str(action.get("/URI") or "").strip()
        return address if address.lower().startswith(SAFE_LINKS) else None
    place = annotation.get("/Dest", action.get("/D") if action.get("/S") == "/GoTo" else None)
    place = place.get_object() if place is not None else None
    if isinstance(place, str):
        named = reader.named_destinations.get(place)
        place = named.dest_array if named is not None else None
    if not place:
        return None
    number = page_numbers.get(getattr(place[0], "idnum", None)) if not isinstance(place[0], int) else int(place[0])
    return None if number is None else f"#{number}"


def mark_lines(page, lines: list[TextLine], page_numbers: dict[int, int]) -> None:
    """Carry the page's links, highlights, underlines, strike-outs and comments onto its text."""
    left, top = float(page.cropbox.left), float(page.cropbox.top)
    flat = [line for line in every_line(lines) if line.table is None]
    for annotation in page.get("/Annots") or []:
        try:
            annotation = annotation.get_object()
            kind = annotation.get("/Subtype")
            if int(annotation.get("/F", 0)) & (2 | 32) or kind not in ("/Link", "/Text", *TEXT_MARKS):
                continue
            x0, y0, x1, y1 = (float(value) for value in annotation["/Rect"])
            boxes = [(min(x0, x1) - left, top - max(y0, y1), max(x0, x1) - left, top - min(y0, y1))]
            note = str(annotation.get("/Contents") or "").strip()
            comment = (note, str(annotation.get("/T") or "").strip()) if note and kind != "/Link" else None
            if kind == "/Text":
                near = min((line for line in flat if line.spans), key=lambda line: (max(boxes[0][1] - line.y, line.y - line.size - boxes[0][3], 0), abs(line.x - boxes[0][0])), default=None)
                if comment and near is not None:
                    near.spans[0].comments = (*near.spans[0].comments, comment)
                continue
            if kind == "/Link":
                target = _target(annotation, page_numbers, page.pdf)
                if target is None:
                    continue
                changes = {"link": target}
            else:
                colour = [float(value) for value in annotation.get("/C") or []]
                name = TEXT_MARKS[kind]
                changes = {name: (_hex_color(tuple(colour)) if len(colour) == 3 else None) or "FFFF00"} if name == "shade" else {name: True}
                quads = [float(value) for value in annotation.get("/QuadPoints") or []]
                boxes = [(min(quad[::2]) - left, top - max(quad[1::2]), max(quad[::2]) - left, top - min(quad[1::2])) for quad in (quads[index:index + 8] for index in range(0, len(quads) - 7, 8))] or boxes
            for box in boxes:
                for line in flat:
                    if _mark(line, box, {**changes, **({"comments": (comment,)} if comment else {})}):
                        comment = None  # A comment is written once, on the first text it covers.
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            continue  # A malformed annotation is skipped rather than failing the conversion.


def tag_run(run, span: TextSpan) -> None:
    """Remember a run's link and comments until the document is finished; write_marks turns them into Word's own."""
    if span.link:
        run._r.set("link", span.link)
    if span.comments:
        run._r.set("comments", json.dumps(span.comments))


def write_marks(document, page_starts: dict[int, object]) -> None:
    """Turn tagged runs into Word hyperlinks, bookmarks for links between pages, and comments."""
    body = document.element.body
    for element in list(body.iter(qn("w:r"))):
        comments = element.attrib.pop("comments", None)
        for text, author in json.loads(comments) if comments else ():
            text = _clean_text(text.replace("\r\n", "\n").replace("\r", "\n"))
            document.add_comment(Run(element, document._body), text=text, author=author or "PDF comment", initials=(author or "P")[:1].upper())
    used = set()
    for element in list(body.iter(qn("w:r"))):
        target = element.attrib.pop("link", None)
        if target is None:
            continue
        if target.startswith("#") and int(target[1:]) not in page_starts:
            continue
        previous = element.getprevious()
        if previous is not None and previous.tag == qn("w:hyperlink") and previous.get("target") == target:
            previous.append(element)
            continue
        link = OxmlElement("w:hyperlink")
        link.set("target", target)
        if target.startswith("#"):
            link.set(qn("w:anchor"), f"page_{int(target[1:]) + 1}")
            used.add(int(target[1:]))
        else:
            link.set(qn("r:id"), document.part.relate_to(target, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
        element.addprevious(link)
        link.append(element)
    for link in body.iter(qn("w:hyperlink")):
        link.attrib.pop("target", None)
    for number in sorted(used):
        start, end = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
        for element in (start, end):
            element.set(qn("w:id"), str(number + 1))
        start.set(qn("w:name"), f"page_{number + 1}")
        paragraph = page_starts[number]._p
        paragraph.insert(1 if paragraph.pPr is not None else 0, start)
        start.addnext(end)
