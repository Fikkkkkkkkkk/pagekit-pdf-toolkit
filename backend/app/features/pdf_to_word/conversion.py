"""Local, text-first PDF to editable DOCX conversion."""

import ctypes
from contextlib import contextmanager, nullcontext
import re
from dataclasses import replace
from io import BytesIO
from math import hypot, pi
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.parts.document import DocumentPart
from docx.shared import Inches, Pt
from docx.text.paragraph import Paragraph
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageChops, ImageMath, ImageOps
from pypdf import PdfReader, mult
from pypdf.errors import PdfReadError
from pypdf.generic import ArrayObject, ContentStream, NameObject, StreamObject

from ...shared.progress import ProgressReporter

from .drawings import blended_picture, masked_picture, page_drawings
from .layout import BASELINE, DESCENT, SINGLE_PITCH, TextLine, add_framed_line, add_repeated_header, add_section, bottom_page_number, centered_footer_number, extract_lines, has_columns, render_page, set_columns, table_side_notes, top_right_header_line, write_line
from .lists import make_lists
from .marks import mark_lines, write_marks
from .prepare import is_scan, name_letters, prepare
from .validation import WordConversionError

PDF_ERRORS = (PdfReadError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError)
MIN_PAGE_TEXT_CHARS = 5


def _page_size(page) -> tuple[float, float] | None:
    """The page's size in points, or None when Word cannot use it."""
    width, height = float(page.mediabox.width), float(page.mediabox.height)
    return (width, height) if 288 <= width <= 1440 and 288 <= height <= 1440 else None


def _start_section(document, width_pt: float, height_pt: float, margins: dict):
    """Begin a new Word section (and page) of another size, keeping margins, header and footer."""
    section = add_section(document, WD_SECTION.NEW_PAGE)
    set_columns(section, [])
    section.page_width, section.page_height = Pt(width_pt), Pt(height_pt)
    _set_side_margins(section, margins)
    return section


def _side_margin(width_pt: float) -> float:
    """0.75 inch on Letter and A4; narrower on smaller pages such as A5, so their lines still fit."""
    return min(54.0, round(width_pt * 0.091, 1))


def _text_margins(pages, extractions) -> dict[tuple[int, int], tuple[float, float]]:
    """Left and right margins for each page size, from where its text and tables sit, so Word's text area is the PDF's."""
    bounds: dict[tuple[int, int], tuple[float, float]] = {}
    for page, (lines, _) in zip(pages, extractions):
        size = _page_size(page)
        edges = [(line.table.xs[0], line.table.xs[-1]) if line.table is not None else (line.x, line.x_end) for line in lines if not line.rotation]
        if size is None or not edges:
            continue
        key = (round(size[0]), round(size[1]))
        left, right = bounds.get(key, (size[0], 0.0))
        bounds[key] = min(left, *(start for start, _ in edges)), max(right, *(end for _, end in edges))
    return {key: (max(18.0, int(left)), max(18.0, int(key[0] - right))) for key, (left, right) in bounds.items()}


def _set_side_margins(section, margins: dict) -> None:
    width = section.page_width.pt
    left, right = margins.get((round(width), round(section.page_height.pt)), (_side_margin(width), _side_margin(width)))
    section.left_margin, section.right_margin = Pt(left), Pt(right)


def _add_numbered_footer(section, first_number: int, footer_line, page_height: float) -> None:
    """Use a Word PAGE field for a repeated sequence of source footer numbers."""
    section.footer_distance = Pt(max(12, min(72, page_height - footer_line.y - footer_line.size * DESCENT)))
    paragraph = section.footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.line_spacing = 1
    span = footer_line.spans[0]

    def field_run(kind: str) -> None:
        run = paragraph.add_run()
        element = OxmlElement("w:fldChar")
        element.set(qn("w:fldCharType"), kind)
        if kind == "begin":
            element.set(qn("w:dirty"), "true")
        run._r.append(element)
        run.font.size = Pt(span.size)

    field_run("begin")
    instruction = OxmlElement("w:instrText")
    instruction.text = " PAGE "
    code = paragraph.add_run()
    code._r.append(instruction)
    code.font.size = Pt(span.size)  # Word formats the updated number like its field code.
    field_run("separate")
    paragraph.add_run(str(first_number)).font.size = Pt(span.size)
    field_run("end")
    if first_number != 1:
        numbering = OxmlElement("w:pgNumType")
        numbering.set(qn("w:start"), str(first_number))
        section._sectPr.append(numbering)


Placement = tuple[float, float, float, float, tuple[float, float, float, float] | None, float, bool, bool]


def _bounds(matrix, x0: float, y0: float, x1: float, y1: float) -> tuple[float, float, float, float]:
    corners = [(matrix[0] * a + matrix[2] * b + matrix[4], matrix[1] * a + matrix[3] * b + matrix[5]) for a, b in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
    return min(c[0] for c in corners), min(c[1] for c in corners), max(c[0] for c in corners), max(c[1] for c in corners)


def _intersect(first, second):
    if second is None:
        return first
    return max(first[0], second[0]), max(first[1], second[1]), min(first[2], second[2]), min(first[3], second[3])


def _image_placements(page) -> dict[tuple[str, ...], list[Placement]]:
    """Where and how each image is drawn: (left, top, width, height) in points from the crop box's
    top-left, the visible part of the image as (left, top, right, bottom) fractions, its opacity, whether a soft mask fades it, and whether it is multiplied onto the page.

    Keys follow pypdf's page.images names: ("/Im0",) or a form path such as ("/Fm0", "/Im0").
    shortcut: only rectangular clips, constant opacity and the Multiply blend mode are applied.
    """
    placements: dict[tuple[str, ...], list[Placement]] = {}
    crop_left, crop_top = float(page.cropbox.left), float(page.cropbox.top)

    def walk(content, resources, ctm, clip, group_alpha: float, path: tuple[str, ...], depth: int, faded: bool = False, multiplied: bool = False) -> None:
        if content is None or depth > 8:
            return
        resources = resources.get_object() if resources is not None else {}
        xobjects = resources.get("/XObject")
        xobjects = xobjects.get_object() if xobjects is not None else {}
        states = resources.get("/ExtGState")
        states = states.get_object() if states is not None else {}
        stack, alpha, last_rect, inline_count, masked, multiply = [], 1.0, None, 0, False, False
        for operands, operator in content.operations:
            if operator == b"q":
                stack.append((ctm, clip, alpha, masked, multiply))
            elif operator == b"Q" and stack:
                ctm, clip, alpha, masked, multiply = stack.pop()
            elif operator == b"cm" and len(operands) == 6:
                ctm = mult([float(value) for value in operands], ctm)
            elif operator == b"gs" and operands and operands[0] in states:
                chosen = states[operands[0]].get_object()
                alpha = float(chosen.get("/ca", alpha))
                if "/SMask" in chosen:
                    masked = chosen["/SMask"] != "/None"
                if "/BM" in chosen:
                    multiply = chosen["/BM"] == "/Multiply"
            elif operator == b"re" and len(operands) == 4:
                x, y, width, height = (float(value) for value in operands)
                last_rect = _bounds(ctm, x, y, x + width, y + height)
            elif operator in (b"m", b"c", b"v", b"y"):
                last_rect = None  # Curved or freeform paths are not rectangular clips.
            elif operator in (b"W", b"W*") and last_rect is not None:
                clip = _intersect(last_rect, clip)
            elif operator in (b"Do", b"INLINE IMAGE"):
                if operator == b"INLINE IMAGE":
                    key, kind, xobject = path + (f"~{inline_count}~",), "/Image", None
                    inline_count += 1
                elif operands and operands[0] in xobjects:
                    xobject = xobjects[operands[0]].get_object()
                    key, kind = path + (str(operands[0]),), xobject.get("/Subtype")
                else:
                    continue
                if kind == "/Image":
                    full = _bounds(ctm, 0, 0, 1, 1)
                    shown = _intersect(full, clip)
                    if shown[2] - shown[0] <= 0 or shown[3] - shown[1] <= 0:
                        continue
                    fractions = None
                    if shown != full and ctm[1] == ctm[2] == 0 and ctm[0] > 0 and ctm[3] > 0:
                        width, height = full[2] - full[0], full[3] - full[1]
                        fractions = ((shown[0] - full[0]) / width, (full[3] - shown[3]) / height, (shown[2] - full[0]) / width, (full[3] - shown[1]) / height)
                    elif shown != full:
                        shown = full  # Rotated or flipped: place it uncropped rather than guess the visible part.
                    placements.setdefault(key, []).append((shown[0] - crop_left, crop_top - shown[3], shown[2] - shown[0], shown[3] - shown[1], fractions, group_alpha * alpha, faded or masked, multiplied or multiply))
                elif kind == "/Form":
                    matrix = mult([float(value) for value in xobject.get("/Matrix", [1, 0, 0, 1, 0, 0])], ctm)
                    box = xobject.get("/BBox")
                    form_clip = _intersect(_bounds(matrix, *(float(value) for value in box)), clip) if box is not None else clip
                    walk(ContentStream(xobject, page.pdf), xobject.get("/Resources", resources), matrix, form_clip, group_alpha * alpha, key, depth + 1, faded or masked, multiplied or multiply)

    walk(page.get_contents(), page.get("/Resources"), [1, 0, 0, 1, 0, 0], None, 1.0, (), 0)
    return placements


STACK_STEP = 1024  # Word stacks drawings whose heights differ by less in any order it likes, and one at 0 on top.


def _float_picture(paragraph, image_stream: BytesIO, left: float, top: float, width: float, height: float, order: int) -> None:
    """Add a picture behind the text at its PDF position, so it never pushes text onto new pages."""
    inline = paragraph.add_run().add_picture(image_stream, width=Pt(width), height=Pt(height))._inline
    anchor = parse_xml(
        f'<wp:anchor {nsdecls("wp")} distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{(order + 1) * STACK_STEP}" '
        'behindDoc="1" locked="0" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="page"><wp:posOffset>{round(left * 12700)}</wp:posOffset></wp:positionH>'
        f'<wp:positionV relativeFrom="page"><wp:posOffset>{round(top * 12700)}</wp:posOffset></wp:positionV></wp:anchor>'
    )
    for child in list(inline):
        if child.tag == qn("wp:extent"):
            anchor.append(child)
            anchor.append(parse_xml(f'<wp:effectExtent {nsdecls("wp")} l="0" t="0" r="0" b="0"/>'))
            anchor.append(parse_xml(f'<wp:wrapNone {nsdecls("wp")}/>'))
        elif child.tag != qn("wp:effectExtent"):
            anchor.append(child)
    inline.getparent().replace(inline, anchor)


WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"


def emu(value: float) -> int:
    return round(value * 12700)


def shape_look(width: float, height: float, commands, fill, line) -> str:
    """A shape's outline, fill, and line, as every Office program writes them."""
    def colour(value) -> str:
        alpha = f'<a:alpha val="{round(value[1] * 100000)}"/>' if value[1] < 1 else ""
        return f'<a:solidFill><a:srgbClr val="{value[0]}">{alpha}</a:srgbClr></a:solidFill>'

    cx, cy = max(emu(width), 1), max(emu(height), 1)
    path = "".join(
        "<a:close/>" if command == "Z" else
        f'<a:{ {"M": "moveTo", "L": "lnTo", "C": "cubicBezTo"}[command] }>' + "".join(f'<a:pt x="{emu(x)}" y="{emu(y)}"/>' for x, y in points) + f'</a:{ {"M": "moveTo", "L": "lnTo", "C": "cubicBezTo"}[command] }>'
        for command, points in commands
    )
    outline = f'<a:ln w="{emu(line[2])}">{colour(line)}</a:ln>' if line else "<a:ln><a:noFill/></a:ln>"
    return (
        f'<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
        f'<a:pathLst><a:path w="{cx}" h="{cy}">{path}</a:path></a:pathLst></a:custGeom>'
        f'{colour(fill) if fill else "<a:noFill/>"}{outline}'
    )


def _float_shapes(paragraph, shapes) -> None:
    """Native Word shapes behind the text at their PDF positions, in drawing order, editable like Word's own."""
    if not shapes:
        return
    shape_id = paragraph.part.next_id
    paragraph.part._last_id += len(shapes) - 1

    for order, (left, top, width, height, commands, fill, line) in enumerate(shapes):
        cx, cy = max(emu(width), 1), max(emu(height), 1)
        drawing = parse_xml(
            f'<w:drawing {nsdecls("w", "wp", "a")} xmlns:wps="{WPS}">'
            f'<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{(order + 1) * STACK_STEP}" behindDoc="1" locked="0" layoutInCell="1" allowOverlap="1">'
            '<wp:simplePos x="0" y="0"/>'
            f'<wp:positionH relativeFrom="page"><wp:posOffset>{emu(left)}</wp:posOffset></wp:positionH>'
            f'<wp:positionV relativeFrom="page"><wp:posOffset>{emu(top)}</wp:posOffset></wp:positionV>'
            f'<wp:extent cx="{cx}" cy="{cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>'
            f'<wp:docPr id="{shape_id + order}" name="Shape {shape_id + order}"/><wp:cNvGraphicFramePr/>'
            f'<a:graphic><a:graphicData uri="{WPS}"><wps:wsp><wps:cNvSpPr/><wps:spPr>'
            f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'{shape_look(width, height, commands, fill, line)}</wps:spPr><wps:bodyPr/></wps:wsp></a:graphicData></a:graphic>'
            '</wp:anchor></w:drawing>'
        )
        paragraph.add_run()._r.append(drawing)


def _bring_forward(paragraph, lines) -> None:
    """Put drawings with no text over them in front of the text: Word gives a click on one behind it to the text."""
    # What must stay on top, as (left, top, right, bottom), less 1 pt all round: touching is not covering.
    covered = [
        (span.x + 1, span.y - span.size * 0.75 + 1, span.x + span.width - 1, span.y + span.size * 0.25 - 1)
        for line in all_lines(lines) for span in line.spans if span.text.strip()
    ]
    for drawing in reversed(paragraph._p.xpath(".//wp:anchor[@behindDoc='1']")):
        left, top = (int(value.text) / 12700 for value in drawing.iter(qn("wp:posOffset")))
        extent = drawing.find(qn("wp:extent"))
        box = (left, top, left + int(extent.get("cx")) / 12700, top + int(extent.get("cy")) / 12700)
        # Word can shift a line's words a little: a small mark right beside them could then hide a letter.
        near = 18 if min(box[2] - box[0], box[3] - box[1]) < 20 else 0
        if any(box[0] - near < other[2] and other[0] < box[2] + near and box[1] < other[3] and other[1] < box[3] for other in covered):
            covered.append(box)  # A later drawing left behind the text must not end up under an earlier one.
        else:
            drawing.set("behindDoc", "0")


def _float_note(document, anchor, line) -> None:
    """A side note or sideways text as a text box at its PDF position: unlike a frame, it never moves the page's text."""
    shape_id = anchor.part.next_id
    height = line.size * SINGLE_PITCH
    if line.rotation:
        span = line.spans[0]
        # A sideways line's box: its x is the left of the glyphs, and it reads down (270) or up (90) from one end.
        length = span.width * 1.1 + span.size
        box = (span.x - (height - span.size) / 2, span.y - (length - span.width if line.rotation == 90 else 0), height, length)
    else:
        box = (line.x, line.y - height * BASELINE, (line.x_end - line.x) * 1.1 + line.size, height)
    box = [round(value * 12700) for value in box]
    direction = {90: ' vert="vert270"', 270: ' vert="vert"'}.get(line.rotation, "")
    drawing = parse_xml(
        f'<w:drawing {nsdecls("w", "wp", "a")} xmlns:wps="{WPS}">'
        f'<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{(shape_id + 5000) * STACK_STEP}" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="page"><wp:posOffset>{box[0]}</wp:posOffset></wp:positionH>'
        f'<wp:positionV relativeFrom="page"><wp:posOffset>{box[1]}</wp:posOffset></wp:positionV>'
        f'<wp:extent cx="{box[2]}" cy="{box[3]}"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>'
        f'<wp:docPr id="{shape_id}" name="Note {shape_id}"/><wp:cNvGraphicFramePr/>'
        f'<a:graphic><a:graphicData uri="{WPS}"><wps:wsp><wps:cNvSpPr txBox="1"/><wps:spPr>'
        f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{box[2]}" cy="{box[3]}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></wps:spPr>'
        f'<wps:txbx><w:txbxContent/></wps:txbx><wps:bodyPr{direction} wrap="none" lIns="0" tIns="0" rIns="0" bIns="0" anchor="t"/></wps:wsp></a:graphicData></a:graphic>'
        '</wp:anchor></w:drawing>'
    )
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.space_before = paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.line_spacing = Pt(height)
    write_line(paragraph, line)
    next(drawing.iter(qn("w:txbxContent"))).append(paragraph._p)
    anchor.add_run()._r.append(drawing)


def _as_shade(picture: Image.Image) -> Image.Image:
    """A picture the PDF multiplies onto the page, as a see-through one: white adds nothing, as in the PDF.
    Exact over white; over a colour it is the closest Word can show, having no blend modes."""
    red, green, blue, alpha = picture.split()
    strength = ImageOps.invert(ImageChops.darker(ImageChops.darker(red, green), blue))
    colours = [ImageMath.lambda_eval(lambda args: args["convert"](255 - (255 - args["c"]) * 255 / args["max"](args["s"], 1), "L"), c=channel, s=strength) for channel in (red, green, blue)]
    return Image.merge("RGBA", (*colours, ImageChops.multiply(alpha, strength)))


def _read_page(page) -> tuple[tuple[list[TextLine], bool], str, tuple[list, dict | None]]:
    """Everything the converter needs from a page's drawing instructions: its lines, plain text, and images' names and places."""
    with parsed_once(page):
        lines, had_text, text = extract_lines(page)
        names, placements = list(page.images.keys()), None
        if names:
            try:
                placements = _image_placements(page)
            except Exception:
                pass  # Unreadable drawing instructions: fall back to images after the page text.
    return (lines, had_text), text, (names, placements)


def _add_images(document: Document, page, images: tuple[list, dict | None], first_paragraph, available_width: float, available_height: float, drawn: int = 0, pdf_page=None) -> None:
    """drawn: how many drawings already lie under the images."""
    for picture in page_pictures(page, images, pdf_page):
        if picture is None:
            # Keep the omission visible instead of claiming every image was preserved.
            document.add_paragraph("[An image on this page could not be converted.]")
        elif isinstance(picture, Image.Image):
            image_stream = BytesIO()
            picture.save(image_stream, format="PNG")
            width_px, height_px = picture.size
            image_stream.seek(0)
            document.add_picture(image_stream, width=Inches(max(min(width_px / 96, available_width, available_height * width_px / height_px), 0.1)))
        else:
            drawn += 1  # Later-drawn images stack above earlier ones, as in the PDF.
            _float_picture(first_paragraph, *picture, drawn)


def page_pictures(page, images: tuple[list, dict | None], pdf_page):
    """Each image as (PNG, left, top, width, height), as the image alone when its place is unknown, or as None when it cannot be read."""
    names, placements = images
    blended = False
    for image_name in names:
        key = tuple(image_name) if isinstance(image_name, list) else (image_name,)
        boxes = None if placements is None else [box for box in placements.get(key, []) if box[2] >= 2 and box[3] >= 2]
        if boxes == []:
            continue  # Listed in the page's resources but never drawn.
        try:
            picture = page.images[image_name].image
            if picture is None:
                continue
            if picture.mode not in ("1", "L", "LA", "P", "RGB", "RGBA"):
                picture = picture.convert("RGB")  # PNG cannot store CMYK and similar modes.
            if boxes is None:
                yield picture
                continue
            for left, top, width, height, fractions, alpha, masked, multiply in boxes:
                if (multiply or blended and (masked or alpha < 0.99)) and pdf_page is not None:
                    blended = True  # A see-through picture drawn over a blended one is already in it.
                    yield blended_picture(pdf_page, left, top, width, height)
                    continue
                faded = masked_picture(pdf_page, left, top, width, height) if masked and pdf_page is not None else None
                if faded is not None:
                    yield faded
                    continue
                shown = picture
                if fractions is not None:
                    w, h = picture.size
                    shown = picture.crop((round(fractions[0] * w), round(fractions[1] * h), max(round(fractions[2] * w), round(fractions[0] * w) + 1), max(round(fractions[3] * h), round(fractions[1] * h) + 1)))
                if alpha < 0.99:
                    shown = shown.convert("RGBA")
                    shown.putalpha(shown.getchannel("A").point(lambda value: round(value * alpha)))
                if multiply:
                    shown = _as_shade(shown.convert("RGBA"))
                image_stream = BytesIO()
                shown.save(image_stream, format="PNG")
                image_stream.seek(0)
                yield image_stream, left, top, width, height
        except Exception:
            yield None


def _covering_boxes(page) -> list[tuple[float, float, float, float]]:
    """Filled Square annotations, from the page's top-left: they hide what is drawn beneath them."""
    boxes = []
    for annotation in page.get("/Annots") or []:
        try:
            annotation = annotation.get_object()
            if annotation.get("/Subtype") == "/Square" and annotation.get("/IC") and not int(annotation.get("/F", 0)) & (1 | 2 | 32):
                x0, y0, x1, y1 = (float(value) for value in annotation["/Rect"])
                left, top = float(page.cropbox.left), float(page.cropbox.top)
                boxes.append((min(x0, x1) - left, top - max(y0, y1), max(x0, x1) - left, top - min(y0, y1)))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return boxes


def _restore_light_text(lines, pictures) -> None:
    """White text over drawn art (such as a coloured cover) keeps its colour; over a white page it would vanish."""
    opened = {}
    for span in (span for line in lines for span in line.spans if span.light_color):
        x, y = span.x + span.width / 2, span.y - span.size * 0.3
        for index, (stream, left, top, width, height) in enumerate(pictures):
            if left <= x < left + width and top <= y < top + height:
                if index not in opened:
                    opened[index] = Image.open(stream).convert("RGBA")
                    stream.seek(0)
                image = opened[index]
                red, green, blue, alpha = image.getpixel((min(image.width - 1, int((x - left) * image.width / width)), min(image.height - 1, int((y - top) * image.height / height))))
                if alpha > 128 and min(red, green, blue) < 0xE0:
                    span.color = span.light_color
                    break


def _run_size(run, default: float) -> float:
    return run.font.size.pt if run.font.size is not None else default


def _mark_headings(document) -> None:
    """Give short bold or large lines Word's heading styles, ranked by size across the document, so the navigation
    pane and a table of contents find them. The styles are stripped to their outline level: the look stays the PDF's."""
    body = []
    for paragraph in document.paragraphs:
        pPr = paragraph._p.pPr
        runs = [run for run in paragraph.runs if run.text.strip()]
        if runs and not (pPr is not None and (pPr.find(qn("w:framePr")) is not None or pPr.numPr is not None and not pPr.numPr.ilvl.val)) and (pPr is None or pPr.style in (None, "Normal")):
            body.append((paragraph, runs))
    sizes: dict[float, int] = {}
    smallest = []  # Each paragraph's smallest size.
    for _paragraph, runs in body:
        run_sizes = [_run_size(run, 11) for run in runs]
        smallest.append(min(run_sizes))
        for run, size in zip(runs, run_sizes):
            sizes[size] = sizes.get(size, 0) + len(run.text)
    if not sizes:
        return
    body_size = max(sizes, key=sizes.get)
    candidates = []
    for (paragraph, runs), size in zip(body, smallest):
        if size < body_size - 0.5:
            continue
        text = paragraph.text.strip()
        bold = all(run.bold for run in runs)
        if (
            2 <= len(text) <= 100 and len(paragraph._p.xpath(".//w:br")) <= 1 and not paragraph._p.xpath(".//wp:inline")
            and re.search(r"[A-Za-z]", text) and not re.search(r"[.,;:]$|\t\s*\S+$", text)
            and (size >= body_size + 1.5 or bold and size >= body_size - 0.5)
        ):
            candidates.append((paragraph, size))
    # Sizes used by several headings set the levels; a one-off size (cover text) ranks with the next size down.
    counts = [size for _paragraph, size in candidates]
    ranks = sorted({size for size in counts if counts.count(size) > 1}, reverse=True)
    depths = {}  # 1.2 is two levels deep, 1.2.3 three.
    for paragraph, _size in candidates:
        listed = paragraph._p.pPr.numPr if paragraph._p.pPr is not None else None
        numbering = re.match(r"\d+((?:\.\d+)+)", paragraph.text.strip())
        if listed is not None or numbering:
            depths[id(paragraph)] = listed.ilvl.val + 1 if listed is not None else numbering.group(1).count(".") + 1
    numbered_size = max((size for paragraph, size in candidates if id(paragraph) in depths), default=0)
    used, last_depth = set(), 1
    for paragraph, size in candidates:
        if id(paragraph) in depths:
            level = last_depth = depths[id(paragraph)]
        elif not depths:
            level = sum(rank > size for rank in ranks) + 1
        elif size > numbered_size or paragraph.text.isupper():
            level = last_depth = 1  # A chapter title over the numbered sections.
        else:
            level = last_depth + 1
        level = min(level, 6)
        paragraph.style = document.styles[f"Heading {level}"]
        used.add(level)
    for level in used:
        style = document.styles[f"Heading {level}"]._element
        for child in list(style):
            if child.tag in (qn("w:rPr"), qn("w:semiHidden"), qn("w:unhideWhenUsed")):
                style.remove(child)
            elif child.tag == qn("w:pPr"):
                for setting in list(child):
                    if setting.tag != qn("w:outlineLvl"):
                        child.remove(setting)


def _mark_right_to_left(document) -> None:
    """Make all-Arabic paragraphs right-to-left ones, so Word's cursor, punctuation and alignment follow the text."""
    for element in document.element.body.iter(qn("w:p")):
        if element.find(".//" + qn("w:rtl")) is None:
            continue
        paragraph = Paragraph(element, document._body)
        runs = [run for run in paragraph.runs if run.text.strip()]
        if not runs or not all(run.font.rtl for run in runs) or element.find(".//" + qn("w:tab")) is not None:
            continue
        settings = paragraph.paragraph_format
        # In a right-to-left paragraph Word reads "left" as the side where lines start.
        settings.left_indent, settings.right_indent = settings.right_indent, settings.left_indent
        settings.alignment = {WD_ALIGN_PARAGRAPH.LEFT: WD_ALIGN_PARAGRAPH.RIGHT, WD_ALIGN_PARAGRAPH.RIGHT: WD_ALIGN_PARAGRAPH.LEFT}.get(settings.alignment, settings.alignment)
        element.get_or_add_pPr().insert_element_before(
            OxmlElement("w:bidi"), "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap",
            "w:jc", "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
        )


def _sideways_from_pdfium(pdf_page, old_lines, crop_left: float, crop_top: float) -> list:
    """pypdf can merge sideways words drawn at different places (a book spine's name, title and notes) into one string
    at the first word's place and size; pdfium's character boxes keep each run where and how large the PDF draws it."""
    textpage = pdf_page.get_textpage()
    matrix = pdfium_c.FS_MATRIX()
    origin_x, origin_y = ctypes.c_double(), ctypes.c_double()
    red, green, blue, alpha = (ctypes.c_uint() for _ in range(4))
    chars = []
    for index in range(textpage.count_chars()):
        angle = pdfium_c.FPDFText_GetCharAngle(textpage.raw, index)
        rotation = 270 if abs(angle - pi / 2) < 0.1 else 90 if abs(angle - pi * 1.5) < 0.1 else 0  # pdfium turns clockwise
        if not rotation:
            continue
        left, bottom, right, top = textpage.get_charbox(index)
        pdfium_c.FPDFText_GetMatrix(textpage.raw, index, matrix)
        size = pdfium_c.FPDFText_GetFontSize(textpage.raw, index) * (hypot(matrix.a, matrix.b) or 1)
        pdfium_c.FPDFText_GetCharOrigin(textpage.raw, index, origin_x, origin_y)
        pdfium_c.FPDFText_GetFillColor(textpage.raw, index, red, green, blue, alpha)
        color = "%02X%02X%02X" % (red.value, green.value, blue.value)
        bold = pdfium_c.FPDFText_GetFontWeight(textpage.raw, index) >= 600
        # (rotation, char, left, top, bottom, size, baseline x, colour, bold): positions from the crop box's top left.
        chars.append((rotation, chr(pdfium_c.FPDFText_GetUnicode(textpage.raw, index)), left - crop_left, crop_top - top, crop_top - bottom, size, origin_x.value - crop_left, None if color == "000000" else color, bold))
    lines = []
    spaces = [char for char in chars if not char[1].strip()]
    for rotation in (90, 270):
        columns: list[list] = []
        for char in sorted((char for char in chars if char[0] == rotation and char[1].strip()), key=lambda char: char[6]):
            if columns and abs(columns[-1][0][6] - char[6]) <= char[5] * 0.3:
                columns[-1].append(char)
            else:
                columns.append([char])
        for column in columns:
            column.sort(key=lambda char: char[3] if rotation == 270 else -char[4])
            runs: list[list] = []
            for char in column:
                previous = runs[-1][-1] if runs else None
                gap = (char[3] - previous[4] if rotation == 270 else previous[3] - char[4]) if previous else 0
                if previous is None or gap > char[5] * 1.2 or not 0.75 <= char[5] / previous[5] <= 1.33:
                    runs.append([char])
                else:
                    start, end = sorted((previous[4], char[3]) if rotation == 270 else (char[4], previous[3]))
                    spaced = gap > char[5] * 0.24 or any(space[0] == rotation and abs(space[6] - char[6]) <= char[5] * 0.3 and start - 0.5 <= (space[3] + space[4]) / 2 <= end + 0.5 for space in spaces)
                    runs[-1].append(char + (spaced,))  # A word gap (letters sit at most 0.2 em apart) or pdfium's own space.
            for run in runs:
                text = "".join((" " if len(char) > 9 and char[9] else "") + char[1] for char in run)
                top, bottom, size = min(char[3] for char in run), max(char[4] for char in run), max(char[5] for char in run)
                x = min(char[2] for char in run)
                # Style comes from pypdf's nearest sideways text: pdfium gives positions, not bold, italic or colour.
                style = min((line.spans[0] for line in old_lines), key=lambda span: abs(span.x - x) + max(0, top - span.y - span.width, span.y - bottom))
                lines.append(TextLine([replace(style, text=text, x=x, y=top, width=bottom - top, size=size, rotation=rotation, color=run[0][7], bold=run[0][8] or style.bold and run[0][7] == style.color)], rotation=rotation))
    return lines


PRIVATE_USE = re.compile(r"[\ue000-\uf8ff]")
SYMBOL_SCALE = 4  # Render scale (288 dpi) for text shown as pictures.


def all_lines(lines):
    for line in lines:
        yield line
        for row in line.table.cells if line.table is not None else []:
            for cell in row:
                yield from cell


def picture_symbol_text(lines, pdf_page) -> None:
    """Text in private-use codes (an old Arabic font's own glyph numbers) has no real letters, so no Word font shows it:
    show each such word as the PDF draws it, cropped from a render of the page."""
    groups = []
    for line in all_lines(lines):
        group: list = []
        for span in sorted(line.spans, key=lambda item: item.x) + [None]:
            symbolic = span is not None and not span.rotation and span.text.strip() and all(PRIVATE_USE.match(char) or char.isspace() for char in span.text)
            if symbolic and group and span.x - (group[-1].x + group[-1].width) < span.size:
                group.append(span)
                continue
            if group:
                groups.append((line, group))
            group = [span] if symbolic else []
    if not groups:
        return
    page_image = pdf_page.render(scale=SYMBOL_SCALE, draw_annots=False).to_pil()
    for line, group in groups:
        size = max(span.size for span in group)
        left, right = min(span.x for span in group) - 0.5, max(span.x + span.width for span in group) + 0.5
        top, bottom = group[0].y - size * 0.95, group[0].y + size * 0.35
        crop = page_image.crop(tuple(round(value * SYMBOL_SCALE) for value in (left, top, right, bottom)))
        stream = BytesIO()
        # Only the ink, so the picture's paper cannot hide a table border it touches.
        ink = Image.new("RGBA", crop.size, f"#{group[0].color or '000000'}")
        ink.putalpha(ImageOps.invert(crop.convert("L")))
        ink.save(stream, "PNG")
        stream.seek(0)
        first = group[0]
        first.text, first.width = "".join(span.text for span in group), right - left
        first.measure = lambda _value, width=right - left: width  # noqa: E731
        first.image = (stream, right - left, bottom - top, size * 0.35)
        line.spans = [span for span in line.spans if span is first or all(span is not other for other in group)]


def _pieces(lines) -> list[TextLine]:
    """Lines cut where their texts stand apart, as the labels of a chart do."""
    pieces: list[TextLine] = []
    for line in lines:
        last = None
        for span in sorted(line.spans, key=lambda span: span.x):
            if last is None or span.x - (last.x + last.width) > span.size * 0.8:
                pieces.append(TextLine([], note=True))
            pieces[-1].spans.append(replace(span, column_start=""))
            last = span
    return pieces


def _in_any(line, boxes) -> bool:
    if line.rotation:
        return any(left - 2 <= line.x <= right + 2 and top - 2 <= line.y <= bottom + 2 for left, top, right, bottom in boxes)
    return any(left - 2 <= line.x and line.x_end <= right + 2 and top - 2 <= line.y - line.size * 0.7 and line.y <= bottom + 2 for left, top, right, bottom in boxes)


def page_art(page, lines: list[TextLine], sideways: list[TextLine], drawn_pdf, index: int) -> tuple[list[TextLine], list[TextLine], list, list]:
    """What a page has besides flowing text: (its remaining lines, lines at fixed places, drawings as pictures, drawings as shapes).

    Each step opens the page anew, because reading its drawings changes it."""
    drawings, drawing_boxes, shapes = [], [], []
    if drawn_pdf is not None:
        try:
            skip = [(line.table.xs[0] - 2, line.table.tops[0] - 2, line.table.xs[-1] + 2, line.table.tops[-1] + 2) for line in lines if line.table]
            underlined = [(span.x, span.y, span.x + span.width) for line in lines for span in line.spans if span.underline]
            drawings, drawing_boxes, shapes, samples = page_drawings(drawn_pdf[index], float(page.cropbox.left), float(page.cropbox.top), skip + _covering_boxes(page), underlined)
            _restore_light_text(lines, samples)
        except Exception:
            drawings, drawing_boxes, shapes = [], [], []
        try:
            rotated = [line for line in sideways if line.rotation]
            rebuilt = _sideways_from_pdfium(drawn_pdf[index], rotated, float(page.cropbox.left), float(page.cropbox.top)) if rotated else []
            if rebuilt:
                sideways = [line for line in sideways if not line.rotation] + rebuilt
        except Exception:
            pass  # pypdf's sideways lines stay.
        try:
            picture_symbol_text(lines, drawn_pdf[index])
        except Exception:
            pass  # The codes stay as text: Word shows boxes, as before.
    if drawing_boxes:
        # Text inside a chart or drawn cover sits over its picture, each piece in a text box at its place.
        sideways = sideways + _pieces(line for line in lines if line.table is None and _in_any(line, drawing_boxes))
        lines = [line for line in lines if line.table is not None or not _in_any(line, drawing_boxes)]
    return lines, sideways, drawings, shapes


@contextmanager
def parsed_once(page):
    """Within this block the page's drawing instructions, which pypdf parses anew for every use, are parsed one time."""
    contents = page.get("/Contents")
    if not isinstance(contents, (ArrayObject, StreamObject)):
        yield
        return
    original = page.raw_get("/Contents")
    parsed = ContentStream(contents, page.pdf, "bytes")
    page[NameObject("/Contents")] = parsed
    page.get_contents = lambda: parsed
    try:
        yield
    finally:
        page[NameObject("/Contents")] = original
        del page.get_contents


class _CountingPart(DocumentPart):
    """python-docx searches the whole document for the next free drawing number, slower with every drawing; count instead."""

    _last_id = 0

    @property
    def next_id(self) -> int:
        self._last_id += 1
        return self._last_id


def open_pdf(source: Path, progress: ProgressReporter | None = None) -> tuple:
    """A PDF as (pypdf reader, PDFium document or None, what `_read_page` found on each page); scanned pages are read first."""
    reader = PdfReader(source, strict=False)
    if reader.is_encrypted:
        raise WordConversionError("This PDF is password protected. Choose an unlocked PDF.")
    if not reader.pages:
        raise WordConversionError("This PDF has no pages to convert.")
    try:
        name_letters(reader)
    except Exception:
        pass  # The unnamed shapes stay out, as in the PDF's own text.

    if progress:
        progress.start(2 * len(reader.pages) + 1, "Reading source pages")

    data = source.read_bytes()
    try:
        # Opened from memory, so no file handle keeps the private temp folder from being deleted.
        drawn_pdf = pdfium.PdfDocument(data)
    except Exception:
        drawn_pdf = None  # Scans and vector drawings are left out; text and images still convert.
    pages = []
    scans: list[int] = []
    for number, page in enumerate(reader.pages):
        if progress:
            progress.check()
        pages.append(_read_page(page))
        _extraction, text, (image_names, _placements) = pages[-1]
        if len(re.findall(r"\w", text)) < MIN_PAGE_TEXT_CHARS and image_names or drawn_pdf is not None and is_scan(page, drawn_pdf[number]):
            scans.append(number)
        if progress:
            progress.advance("Reading source pages")
    if progress and scans:
        progress.update("Reading scanned pages", len(pages), 2 * len(pages) + 1 + len(scans))
    prepared = prepare(data, reader, scans, progress)
    if prepared is not data:
        data = prepared
        reader = PdfReader(BytesIO(data), strict=False)
        pages = [_read_page(page) for page in reader.pages]
        if drawn_pdf is not None:
            drawn_pdf.close()
            drawn_pdf = pdfium.PdfDocument(data)
    if not any(re.search(r"\w", text) for _, text, _ in pages):
        raise WordConversionError("No readable text was found in this PDF. If it is a scan, try a clearer one.")
    return reader, drawn_pdf, pages


def convert_pdf(source: Path, progress: ProgressReporter | None = None, word_lists: bool = True) -> BytesIO:
    """`word_lists=False` leaves numbers and bullets as typed text."""
    try:
        reader, drawn_pdf, pages = open_pdf(source, progress)
        extractions, page_text, page_images = zip(*pages)

        document = Document()
        document.part.__class__ = _CountingPart
        first_page = reader.pages[0]
        section = document.sections[0]
        first_size = _page_size(first_page)
        if first_size:
            section.page_width, section.page_height = Pt(first_size[0]), Pt(first_size[1])
        # PDF body text and printed page numbers can sit close to the edge.
        # Leave enough usable Word height for the source page to fit.
        section.top_margin = section.bottom_margin = Inches(0.15)

        if progress:
            progress.set_phase("Inspecting page layout")
        page_numbers = {page.indirect_reference.idnum: number for number, page in enumerate(reader.pages)}
        for page, (lines, _) in zip(reader.pages, extractions):
            mark_lines(page, lines, page_numbers)
        # Sideways text (such as a book spine) is placed in text boxes, outside the page's text flow.
        # So are notes beside a table, which would otherwise be stacked under it.
        sideways = [[line for line in lines if line.rotation or line.note] + table_side_notes([line for line in lines if not line.note]) for lines, _ in extractions]
        extractions = [([line for line in lines if not any(line is pinned for pinned in pinned_lines)], had_text) for (lines, had_text), pinned_lines in zip(extractions, sideways)]
        margins = _text_margins(reader.pages, extractions)
        _set_side_margins(section, margins)
        header_candidates = [
            top_right_header_line(lines, float(page.cropbox.width), float(page.cropbox.height))
            for page, (lines, _) in zip(reader.pages, extractions)
        ]
        repeated_header = (
            len(header_candidates) > 1
            and all(line is not None for line in header_candidates)
            and all(
                " ".join(" ".join(span.text for span in line.spans).split())
                == " ".join(" ".join(span.text for span in header_candidates[0].spans).split())
                for line in header_candidates
            )
            and max(line.y / float(page.cropbox.height) for page, line in zip(reader.pages, header_candidates))
            - min(line.y / float(page.cropbox.height) for page, line in zip(reader.pages, header_candidates)) < 0.02
            and max(line.x / float(page.cropbox.width) for page, line in zip(reader.pages, header_candidates))
            - min(line.x / float(page.cropbox.width) for page, line in zip(reader.pages, header_candidates)) < 0.02
        )
        if repeated_header:
            add_repeated_header(section, header_candidates[0], float(first_page.cropbox.width))
        body_top_pt = section.top_margin.pt
        if repeated_header:
            # Word moves the body below a header even when the section's top
            # margin is smaller. Measure the first paragraph from that body
            # origin so the PDF's top offset is not applied twice.
            body_top_pt = max(body_top_pt, section.header_distance.pt + header_candidates[0].size * SINGLE_PITCH)
        footer_candidates = [
            centered_footer_number(lines, float(page.cropbox.width), float(page.cropbox.height))
            for page, (lines, _) in zip(reader.pages, extractions)
        ]
        numbered_footers = (
            len(footer_candidates) > 1
            and all(candidate is not None for candidate in footer_candidates)
            and all(candidate[0] == footer_candidates[0][0] + index for index, candidate in enumerate(footer_candidates))
            and max(candidate[1].y / float(page.cropbox.height) for page, candidate in zip(reader.pages, footer_candidates))
            - min(candidate[1].y / float(page.cropbox.height) for page, candidate in zip(reader.pages, footer_candidates)) < 0.03
        )
        if numbered_footers:
            _add_numbered_footer(section, footer_candidates[0][0], footer_candidates[0][1], float(first_page.cropbox.height))
            update_fields = OxmlElement("w:updateFields")
            update_fields.set(qn("w:val"), "true")
            document.settings._element.append(update_fields)

        body = document.element.body
        page_starts = {}
        for index, (page, text, extraction) in enumerate(zip(reader.pages, page_text, extractions)):
            if progress:
                progress.check()
            size = _page_size(page)
            section = document.sections[-1]  # Two-column text adds sections of its own.
            size = size or (section.page_width.pt, section.page_height.pt)
            new_section = index > 0 and ((round(size[0]), round(size[1])) != (round(section.page_width.pt), round(section.page_height.pt)) or has_columns(section))
            if new_section:
                section = _start_section(document, *size, margins)
            available_width = section.page_width.inches - section.left_margin.inches - section.right_margin.inches
            available_height = section.page_height.inches - section.top_margin.inches - section.bottom_margin.inches
            page_start = len(body) - 1  # New content goes before the final section properties.
            lines, sideways[index], drawings, shapes = page_art(page, extraction[0], sideways[index], drawn_pdf, index)
            extraction = (lines, extraction[1])
            framed_number = None if numbered_footers else bottom_page_number(extraction[0], float(page.cropbox.height))
            render_page(
                document,
                page,
                text,
                section.page_width.pt - section.left_margin.pt - section.right_margin.pt,
                start_new_page=index > 0 and not new_section,  # A new section already starts a new page.
                page_top_pt=body_top_pt,
                page_bottom_pt=section.bottom_margin.pt,
                extraction=extraction,
                footer_line=footer_candidates[index][1] if numbered_footers else framed_number,
                header_line=header_candidates[index] if repeated_header else None,
                left_edge_pt=section.left_margin.pt,
                right_margin_pt=section.right_margin.pt,
            )
            first_paragraph = next((Paragraph(element, document._body) for element in body[page_start:] if element.tag == qn("w:p")), None)
            if framed_number is not None:
                add_framed_line(document, framed_number)
                if first_paragraph is not None:
                    # Anchor the frame on the page's first paragraph, so it stays on that page even if the text overflows.
                    first_paragraph._p.addnext(body[-2])
            anchor = first_paragraph or document.add_paragraph()
            page_starts[index] = anchor
            _float_shapes(anchor, shapes)
            for line in sideways[index]:
                _float_note(document, anchor, line)
            for order, picture in enumerate(drawings):
                _float_picture(anchor, *picture, order)  # Under the page's images, as drawn art is in the PDF.
            with parsed_once(page) if page_images[index][0] else nullcontext():
                _add_images(document, page, page_images[index], anchor, available_width, available_height, len(drawings), drawn_pdf[index] if drawn_pdf is not None else None)
            _bring_forward(anchor, extraction[0])
            if progress:
                progress.advance("Building pages")

        if drawn_pdf is not None:
            drawn_pdf.close()
        _mark_right_to_left(document)
        if word_lists:
            make_lists(document)
        _mark_headings(document)
        write_marks(document, page_starts)
        output = BytesIO()
        if progress:
            progress.set_phase("Writing the document")
        document.save(output)
        if progress:
            progress.advance("Writing the document")
        output.seek(0)
        return output
    except WordConversionError:
        raise
    except PDF_ERRORS as exc:
        raise WordConversionError("This PDF could not be read. Choose a readable PDF and try again.") from exc
