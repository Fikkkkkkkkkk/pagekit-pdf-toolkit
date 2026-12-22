"""Draw added text, images, shapes, and ink over PDF pages. What the page already holds is not changed, except words the user replaced."""

import math
from functools import cache
from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError
from pypdf import PdfReader, PdfWriter
from pypdf._codecs.core_font_metrics import CORE_FONT_METRICS
from pypdf.errors import PdfReadError
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, IndirectObject, NameObject, NumberObject, StreamObject, TextStringObject

from ...shared.pdf_overlay import FONT_NAMES, image_stream, pdf_literal, resource_dictionary, unique_name
from ...shared.progress import ProgressReporter
from ..pdf_to_word import ocr
from ..pdf_to_word.validation import WordConversionError
from .existing import _inverse, _times, copy_part, edit_words, give_annotations, find_pictures, in_box, move_annotations, take_rest
from .fonts import FILES, EmbeddedFont, choose, load
from .validation import FAR, LIMIT, EditValidationError, parse_edits, parse_flow

PDF_ERRORS = (PdfReadError, OSError, ValueError, TypeError, KeyError, IndexError)
MAX_PIXELS = 25_000_000
PICTURE_ABOVE, PICTURE_BELOW, PICTURE_PAD = 1.3, 0.6, 0.15  # How far the picture of an emoji or a word reaches around it, in parts of the text's size. As in the page editor's api.ts.
NOTE = "1 1 m 19 1 l 19 14 l 10 14 l 5 19 l 5 14 l 1 14 l h B 5 5.5 m 15 5.5 l 5 9.5 m 12 9.5 l S"  # As in the page editor's PageEditor.tsx.
CURVE = 0.5523  # Control-point distance that makes four curves an ellipse.
# The page editor in the browser draws with these same numbers (frontend/src/features/edit-pdf/geometry.ts).
UNDERLINE, STRIKE, UNDERLINE_WIDTH = 0.12, -0.27, 0.06
MARKER_TOP, MARKER_HEIGHT = -0.9, 1.15


def _image_object(writer: PdfWriter, path: Path):
    try:
        with Image.open(path) as source:
            if source.width * source.height > MAX_PIXELS:
                raise EditValidationError("An image is too large. Choose images below 25 megapixels.")
            photo = source.format == "JPEG"
            image = ImageOps.exif_transpose(source)
            image = image.convert("RGB" if photo else "RGBA")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        if isinstance(exc, EditValidationError):
            raise
        raise EditValidationError("An image cannot be read. Choose a valid PNG or JPG.") from exc
    width, height = image.size
    if photo:
        # Saved anew, so the photo's hidden details (such as where it was taken) stay out of the PDF.
        data = BytesIO()
        image.save(data, "JPEG", quality=93)
        stream = StreamObject()
        stream.set_data(data.getvalue())
        stream.update({
            NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
            NameObject("/Width"): NumberObject(width), NameObject("/Height"): NumberObject(height),
            NameObject("/ColorSpace"): NameObject("/DeviceRGB"), NameObject("/BitsPerComponent"): NumberObject(8),
            NameObject("/Filter"): NameObject("/DCTDecode"),
        })
        return writer._add_object(stream)
    picture = image_stream(writer, image.convert("RGB").tobytes(), width, height, False)
    if image.getchannel("A").getextrema()[0] < 255:
        picture.get_object()[NameObject("/SMask")] = image_stream(writer, image.getchannel("A").tobytes(), width, height, True)
    return picture


def _page_matrix(page) -> tuple[float, ...]:
    """From points measured from the top left of the page as it is shown, to the page's own coordinates."""
    media, crop = page.mediabox, page.cropbox
    left, bottom = max(float(media.left), float(crop.left)), max(float(media.bottom), float(crop.bottom))
    right, top = min(float(media.right), float(crop.right)), min(float(media.top), float(crop.top))
    rotation = page.rotation % 360
    if right <= left or top <= bottom or rotation not in (0, 90, 180, 270):
        raise EditValidationError("A page has unsupported bounds or rotation.")
    unit = 1 / float(page.get("/UserUnit", 1))
    a, b, c, d, e, f = {
        0: (1, 0, 0, -1, left, top),
        90: (0, 1, 1, 0, left, bottom),
        180: (-1, 0, 0, 1, right, bottom),
        270: (0, -1, -1, 0, right, top),
    }[rotation]
    return a * unit, b * unit, c * unit, d * unit, e, f


def _rgb(color, operator: str) -> str:
    return " ".join(f"{value:.4f}" for value in color) + f" {operator}"


def _path(points) -> str:
    return " ".join(f"{x:.2f} {y:.2f} {'l' if index else 'm'}" for index, (x, y) in enumerate(points))


def _ellipse(x: float, y: float) -> str:
    return (f"{x:.3f} 0 m {x:.3f} {y * CURVE:.3f} {x * CURVE:.3f} {y:.3f} 0 {y:.3f} c "
            f"{-x * CURVE:.3f} {y:.3f} {-x:.3f} {y * CURVE:.3f} {-x:.3f} 0 c "
            f"{-x:.3f} {-y * CURVE:.3f} {-x * CURVE:.3f} {-y:.3f} 0 {-y:.3f} c "
            f"{x * CURVE:.3f} {-y:.3f} {x:.3f} {-y * CURVE:.3f} {x:.3f} 0 c h")


def _arrow(points, line: float) -> tuple[list, list]:
    """The shaft's two ends, and the head's three corners."""
    (x0, y0), (x1, y1) = points
    length = math.hypot(x1 - x0, y1 - y0)
    if not length:
        return points, []
    along, across = (x1 - x0) / length, (y1 - y0) / length
    head = min(length, 6 + 3 * line)
    base = (x1 - along * head, y1 - across * head)
    half = head * 0.45
    return [(x0, y0), base], [(x1, y1), (base[0] - across * half, base[1] + along * half), (base[0] + across * half, base[1] - along * half)]


def _western(text: str) -> bool:
    try:
        text.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return True


def _text(item: dict, names: dict) -> bytes:
    width, height = item["width"], item["height"]
    data = b""
    if item["background"]:
        data += f"{_rgb(item['background'], 'rg')} {-width / 2:.4f} {-height / 2:.4f} {width:.4f} {height:.4f} re f ".encode("ascii")
    for piece in item["pieces"]:
        size, text, spacing = piece["size"], piece["text"], piece["spacing"] * 1000
        x, y = piece["x"] - width / 2, piece["y"] - height / 2
        if piece["emoji"] is not None:
            pad = PICTURE_PAD * size
            data += f"q {piece['width'] + 2 * pad:.4f} 0 0 {-(PICTURE_ABOVE + PICTURE_BELOW) * size:.4f} {x - pad:.4f} {y + PICTURE_BELOW * size:.4f} cm {names['emoji'](piece['emoji'])} Do Q ".encode("ascii")
            unseen = names["unseen"](text, piece["width"] / size * 1000)
            if unseen:
                data += f"BT {unseen[0]} {size:.3f} Tf 100 Tz 1 0 0 -1 {x:.4f} {y:.4f} Tm <{unseen[1]:04X}> Tj ET ".encode("ascii")
            continue
        own = piece["own"] and names["own"](piece["own"]["at"], max(code or 0 for code in piece["own"]["codes"]))

        letters = f"{piece['spacing'] * size:.4f} Tc ".encode("ascii")

        def show(space: float) -> tuple[float, NameObject, bytes]:
            """The width of the words, their font, and how to show them. Sizes are in thousandths of the text size."""
            if own:
                font, known = own
                length, shown, codes = 0.0, b"[<", piece["own"]["codes"]
                for char, code in zip(text, codes):
                    wide = known.widths.get(code, known.default) * 1000 if code is not None else 250  # Some PDFs have no space in their fonts.
                    if code is not None:
                        shown += f"{code:0{known.step * 2}X}".encode("ascii")
                    extra = (0 if code is not None else wide) + (space if char == " " else 0)
                    if extra:
                        shown += f"> {-extra:.2f} <".encode("ascii")
                    length += wide + spacing + (space if char == " " else 0)
                return length, font, letters + shown + b">] TJ"
            if _western(text) and not piece["rightToLeft"] and not piece["face"]:  # Only the other way knows where the spaces and brackets of an Arabic line go.
                known = CORE_FONT_METRICS[FONT_NAMES[piece["font"]][piece["bold"] + 2 * piece["italic"]]].character_widths
                length = sum(known.get({"'": "\u2019"}.get(char, char), known.get("default", 556)) + spacing + (space if char == " " else 0) for char in text)
                return length, names["font"](piece), letters + f"{space * size / 1000:.4f} Tw ".encode("ascii") + pdf_literal(text) + b" Tj"
            font, embedded = names["embedded"](piece)
            length, glyphs = embedded.show(text, space, piece["rightToLeft"])
            return length, font, ("[" + "".join(f"{back:.1f} <{glyph:04X}>" if back else f"<{glyph:04X}>" for glyph, back in glyphs) + "] TJ").encode("ascii")

        # The words fill the width they have in the page editor: with wider spaces, or else by stretching a little.
        length, font, shown = show(0)
        target, spaces, stretch = piece["width"] / size * 1000, text.count(" "), 100.0
        if spaces and target - length > -100 * spaces:
            length, font, shown = show((target - length) / spaces)
        elif length and target:
            stretch = max(50.0, min(200.0, target / length * 100))
        bar = lambda place, tall: f"{x:.4f} {y + place:.4f} {piece['width']:.4f} {tall:.4f} re f ".encode("ascii")
        if piece["marker"]:
            data += _rgb(piece["marker"], "rg").encode("ascii") + b" " + bar(MARKER_TOP * size, MARKER_HEIGHT * size)
        data += f"{_rgb(piece['color'], 'rg')} BT {font} {size:.3f} Tf {stretch:.3f} Tz 1 0 0 -1 {x:.4f} {y:.4f} Tm ".encode("ascii") + shown + b" 0 Tw 0 Tc ET "
        for wanted, place in ((piece["underline"], UNDERLINE), (piece["strike"], STRIKE)):
            if wanted:
                data += bar((place - UNDERLINE_WIDTH / 2) * item["size"], UNDERLINE_WIDTH * item["size"])
    return data


def _draw(item: dict, names: dict) -> bytes:
    kind = item["type"]
    parts = [f"q {names['state'](item)} gs"]
    if "points" in item:
        points, head = item["points"], []
        if kind == "arrow":
            points, head = _arrow(points, item["line"])
        if len(points) == 1:
            points = points * 2  # A tap of the pen leaves a dot.
        parts.append(f"{_rgb(item['color'], 'RG')} {item['line']:.3f} w 1 J 1 j {_path(points)} S")
        if head:
            parts.append(f"{_rgb(item['color'], 'rg')} {_path(head)} h f")
        return " ".join(parts + ["Q\n"]).encode("ascii")
    width, height = item["width"], item["height"]
    turn = math.radians(item["angle"])
    cosine, sine = math.cos(turn), math.sin(turn)
    parts.append(f"{cosine:.8f} {sine:.8f} {-sine:.8f} {cosine:.8f} {item['x'] + width / 2:.4f} {item['y'] + height / 2:.4f} cm")
    if kind == "image" and "source" in item:
        source = item["source"]
        place = _times((1, 0, 0, 1, -source["x"] - source["width"] / 2, -source["y"] - source["height"] / 2), (width / source["width"], 0, 0, height / source["height"], 0, 0))
        parts.append(" ".join(f"{value:.6f}" for value in _times(names["inverse"], place)) + f" cm {names['copy'](item)} Do")
    elif kind == "image":
        parts.append(f"{width:.4f} 0 0 {-height:.4f} {-width / 2:.4f} {height / 2:.4f} cm {names['image'](item)} Do")
    elif kind == "text":
        return " ".join(parts).encode("ascii") + b" " + _text(item, names) + b"Q\n"
    else:
        color, fill = (None, item["color"]) if kind == "highlight" else (item["color"], item["fill"])
        if fill:
            parts.append(_rgb(fill, "rg"))
        if color:
            parts.append(f"{_rgb(color, 'RG')} {item['line']:.3f} w")
        parts.append(_ellipse(width / 2, height / 2) if kind == "ellipse" else f"{-width / 2:.4f} {-height / 2:.4f} {width:.4f} {height:.4f} re")
        parts.append("B" if fill and color else "f" if fill else "S")
    return " ".join(parts + ["Q\n"]).encode("ascii")


def _naming(writer: PdfWriter, holder, image, emoji, embedded: dict, found: dict = {}, copies: dict = {}, inverse: tuple = ()) -> dict:
    """The names by which the drawing of a page, or of a part with lists of its own, knows its fonts and pictures. Each is added when it is first used."""
    fonts, states, pictures = (resource_dictionary(holder, name) for name in ("/Font", "/ExtGState", "/XObject"))
    used: dict[tuple, NameObject] = {}

    def named(resources, base: str, key, build) -> NameObject:
        if (base, key) not in used:
            used[base, key] = unique_name(resources, base)
            resources[used[base, key]] = build()
        return used[base, key]

    def font(item):
        face = FONT_NAMES[item["font"]][item["bold"] + 2 * item["italic"]]
        return named(fonts, "/PKEditFont", face, lambda: DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/" + face), NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        }))

    def state(item):
        blend = "/Multiply" if item["type"] == "highlight" else "/Normal"  # Text under a highlight stays dark.
        alpha = FloatObject(item["opacity"])
        return named(states, "/PKEditState", (blend, item["opacity"]), lambda: DictionaryObject({
            NameObject("/Type"): NameObject("/ExtGState"), NameObject("/ca"): alpha, NameObject("/CA"): alpha, NameObject("/BM"): NameObject(blend),
        }))

    def embedded_font(item):
        return embed(choose(item["font"], item["bold"], item["italic"], item["text"], item["face"]))

    def embed(face):
        if face not in embedded:
            embedded[face] = EmbeddedFont(writer, face)
        return named(fonts, "/PKEditFont", face, lambda: embedded[face].reference), embedded[face]

    def unseen(text: str, width: float):
        face = load(FILES["helvetica"] + ".ttf")
        if face is None:
            return None
        name, font = embed(face)
        return name, font.unseen(text, round(width))

    def own_font(at, highest):
        known = found.get(at)
        return known and highest < 256 ** known.step and (named(fonts, "/PKEditFont", id(known), lambda: known.reference), known)

    return {"own": own_font, "unseen": unseen, "font": font, "embedded": embedded_font, "state": state, "inverse": inverse, "copy": lambda item: named(pictures, "/PKEditCopy", tuple(item["source"].values()), lambda: copies[tuple(item["source"].values())]), "image": lambda item: named(pictures, "/PKEditImage", item["image"], lambda: image(item["image"])), "emoji": lambda index: named(pictures, "/PKEditEmoji", index, lambda: emoji(index))}


def _color_of(values) -> str:
    """A color in a form field's own terms: gray, RGB, or CMYK, for filling."""
    return " ".join(f"{float(value):.4f}" for value in values) + {1: " g", 3: " rg", 4: " k"}[len(values)]


def _fill_field(writer: PdfWriter, page, item: dict, matrix: tuple, naming) -> None:
    """Give a form field its new value, and redraw it: many readers show only what is drawn."""
    x, y = _times((1, 0, 0, 1, *item["at"]), matrix)[4:]
    for entry in page.get("/Annots", ArrayObject()).get_object():
        widget = entry.get_object()
        if widget.get("/Subtype") == "/Widget" and "/Rect" in widget:
            left, right = sorted(float(widget["/Rect"].get_object()[at]) for at in (0, 2))
            bottom, top = sorted(float(widget["/Rect"].get_object()[at]) for at in (1, 3))
            if max(abs(x - (left + right) / 2), abs(y - (bottom + top) / 2)) < 0.5:
                break
    else:
        raise EditValidationError("A form field could not be found. Choose the PDF again.")
    field = widget  # Several places on the pages can share one field, which has the name.
    while "/T" not in field and "/Parent" in field:
        field = field["/Parent"].get_object()
    value = item["value"]
    if isinstance(value, bool):
        looks = widget.get("/AP", DictionaryObject()).get_object().get("/N", DictionaryObject()).get_object()
        on = next((name for name in looks if name != "/Off"), None)
        if on is None or isinstance(looks, StreamObject):
            raise EditValidationError("A check box or radio button of this form cannot be filled in, because the PDF does not say how it looks when it is on.")
        widget[NameObject("/AS")] = NameObject(on if value else "/Off")
        if value or field.get("/V", on) == on:
            field[NameObject("/V")] = NameObject(on if value else "/Off")
        return
    field[NameObject("/V")] = TextStringObject(value)
    for name in ("/I", "/RV"):  # The place of a chosen entry, and the words with styles, which would now differ.
        field.pop(name, None)
    look, style = widget.get("/MK", DictionaryObject()).get_object(), widget.get("/BS", DictionaryObject()).get_object()
    line = float(style.get("/W", 1)) if look.get("/BC") else 0
    frame = ""
    if look.get("/BG"):
        frame += f"{_color_of(look['/BG'])} {left:.3f} {bottom:.3f} {right - left:.3f} {top - bottom:.3f} re f "
    if line:
        inside = f"{left + line / 2:.3f} {bottom + line / 2:.3f}", f"{right - left - line:.3f} {top - bottom - line:.3f}"
        frame += f"{_color_of(look['/BC']).upper()} {line:.3f} w " + (f"{left:.3f} {bottom + line / 2:.3f} m {right:.3f} {bottom + line / 2:.3f} l S " if style.get("/S") == "/U" else f"{inside[0]} {inside[1]} re S ")
    drawing = DecodedStreamObject()
    drawing.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"), NameObject("/BBox"): ArrayObject(FloatObject(edge) for edge in (left, bottom, right, top))})
    words = _draw(item["words"], naming(drawing)) if item["words"] and item["words"]["pieces"] else b""
    drawing.set_data(b"q " + frame.encode("ascii") + b"Q /Tx BMC q " + " ".join(f"{each:.6f}" for each in matrix).encode("ascii") + b" cm " + words + b"Q EMC")
    widget[NameObject("/AP")] = DictionaryObject({NameObject("/N"): writer._add_object(drawing)})


def _add_note(writer: PdfWriter, page, item: dict, matrix: tuple) -> None:
    corners = [_times((1, 0, 0, 1, item["x"] + across, item["y"] + down), matrix)[4:] for across, down in ((0, 0), (20, 20))]
    edges = [pick(corner[at] for corner in corners) for pick, at in ((min, 0), (min, 1), (max, 0), (max, 1))]
    drawing = DecodedStreamObject()
    drawing.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"), NameObject("/BBox"): ArrayObject(map(FloatObject, edges))})
    drawing.set_data((" ".join(f"{value:.6f}" for value in _times((1, 0, 0, 1, item["x"], item["y"]), matrix)) + f" cm {_rgb(item['color'], 'rg')} 0.2 G 1 w 1 j {NOTE}").encode("ascii"))
    note = DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Text"), NameObject("/Name"): NameObject("/Comment"), NameObject("/F"): NumberObject(4),
        NameObject("/Rect"): ArrayObject(map(FloatObject, edges)), NameObject("/Contents"): TextStringObject(item["text"]), NameObject("/C"): ArrayObject(map(FloatObject, item["color"])),
        NameObject("/AP"): DictionaryObject({NameObject("/N"): writer._add_object(drawing)}),
    })
    page[NameObject("/Annots")] = ArrayObject([*page.get("/Annots", ArrayObject()).get_object(), writer._add_object(note)])


def _change_note(page, item: dict, matrix: tuple) -> None:
    """New words for a comment that the PDF already has, or none of it any more."""
    # Known by its top left corner in the PDF, because PDF.js gives those without a drawing a size of its own.
    corners = [_times((1, 0, 0, 1, item["at"]["x"] + across, item["at"]["y"] + down), matrix)[4:] for across, down in ((0, 0), (item["at"]["width"], item["at"]["height"]))]
    x, y = min(corner[0] for corner in corners), max(corner[1] for corner in corners)
    entries = list(page.get("/Annots", ArrayObject()).get_object())
    for entry in entries:
        note = entry.get_object()
        if note.get("/Subtype") != "/Text" or "/Rect" not in note:
            continue
        left, bottom, right, top = map(float, note["/Rect"].get_object())
        if max(abs(x - min(left, right)), abs(y - max(bottom, top))) < 0.5:
            break
    else:
        raise EditValidationError("A comment could not be found. Choose the PDF again.")
    if not item["gone"]:
        note[NameObject("/Contents")] = TextStringObject(item["text"])
        note.pop("/RC", None)  # The same words with styles.
        return
    gone = [note]
    for _ in entries:  # Its window and the answers to it, and the answers to those.
        gone += [each for each in (entry.get_object() for entry in entries) if not any(each is other for other in gone) and any(name in each and any(each[name].get_object() is other for other in gone) for name in ("/IRT", "/Parent"))]
    page[NameObject("/Annots")] = ArrayObject(entry for entry in entries if not any(entry.get_object() is other for other in gone))


def _erase(writer: PdfWriter, page, copy, matrix: tuple, scanned: list[dict]) -> bool:
    """Paint over the old words in the picture of a scan itself, so that they are gone from the file. False when a picture is of a kind that cannot be changed."""
    names = resource_dictionary(page, "/XObject")
    pictures = copy.get_object()["/Resources"]["/XObject"]
    spots = [(box, each["paper"]) for each in scanned for box in each["boxes"] + [{**mark, "angle": 0} for mark in each["marks"]]]
    changed, own = {}, True
    for forms, name, place in find_pictures(writer, copy.get_object(), matrix):
        back, shapes = _inverse(place), []
        for box, paper in spots:
            x, y, turn = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, math.radians(box["angle"])
            corners = [_times((1, 0, 0, 1, *(_times((1, 0, 0, 1, across, down), (math.cos(turn), math.sin(turn), -math.sin(turn), math.cos(turn), x, y))[4:])), back)[4:]
                       for across, down in ((-box["width"] / 2 - .5, -box["height"] / 2 - .5), (box["width"] / 2 + .5, -box["height"] / 2 - .5), (box["width"] / 2 + .5, box["height"] / 2 + .5), (-box["width"] / 2 - .5, box["height"] / 2 + .5))]
            if max(x for x, _ in corners) > 0 and min(x for x, _ in corners) < 1 and max(y for _, y in corners) > 0 and min(y for _, y in corners) < 1:
                shapes.append((corners, paper))
        if not shapes:
            continue
        original = forms[name].get_object()
        try:
            image = None if forms is not pictures or original.get("/ImageMask") or name in changed else original.decode_as_image()
        except Exception:  # pypdf and Pillow raise many kinds of errors for pictures they cannot read.
            image = None
        if image is None:
            own = False
            continue
        photo = original.get("/Filter") in ("/DCTDecode", ["/DCTDecode"])
        gray = image.mode in ("1", "L")
        image = image.convert("L" if gray else "RGB")
        pen = ImageDraw.Draw(image)
        for corners, paper in shapes:
            color = tuple(round(value * 255) for value in paper)
            pen.polygon([(x * image.width, (1 - y) * image.height) for x, y in corners], fill=round(sum(color) / 3) if gray else color)
        if photo:
            data = BytesIO()
            image.save(data, "JPEG", quality=93)
            stream = StreamObject()
            stream.set_data(data.getvalue())
            stream.update({
                NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"), NameObject("/Width"): NumberObject(image.width), NameObject("/Height"): NumberObject(image.height),
                NameObject("/ColorSpace"): NameObject("/DeviceGray" if gray else "/DeviceRGB"), NameObject("/BitsPerComponent"): NumberObject(8), NameObject("/Filter"): NameObject("/DCTDecode"),
            })
            changed[name] = writer._add_object(stream)
        else:
            changed[name] = image_stream(writer, image.tobytes(), image.width, image.height, gray)
        if "/SMask" in original:
            changed[name].get_object()[NameObject("/SMask")] = original.raw_get("/SMask")
    pictures.update(changed)
    for name in changed:
        names.pop(name, None)
    return own


def _change_scan(writer: PdfWriter, page, matrix: tuple, pushes: list[dict], scanned: list[dict]) -> None:
    """Cover words of a scan and move what is below them. The page is one picture, so it is shown in parts that each move as one, the way the page editor does."""
    copy = copy_part(writer, page, matrix, lambda kind, xs, ys: False, lambda ys: True)
    name = unique_name(resource_dictionary(page, "/XObject"), "/PKEditScan")
    # A list of its own, because other pages may use the same one.
    page[NameObject("/Resources")] = DictionaryObject({key: DictionaryObject(each.get_object()) if isinstance(each.get_object(), DictionaryObject) else each for key, each in page["/Resources"].get_object().items()})
    resource_dictionary(page, "/XObject")[name] = copy
    erased = _erase(writer, page, copy, matrix, scanned)
    media, crop = page.mediabox, page.cropbox
    back = _inverse(matrix)
    corners = [_times((1, 0, 0, 1, x, y), back)[4:] for x, y in ((max(media.left, crop.left), max(media.bottom, crop.bottom)), (min(media.right, crop.right), min(media.top, crop.top)))]
    wide, tall = (max(float(corner[at]) for corner in corners) for at in (0, 1))
    shift = lambda x, y, among: sum(push["by"] for push in among if push["left"] <= x <= push["right"] and push["top"] < y < push["bottom"])
    numbers = lambda *values: " ".join(f"{value:.4f}" for value in values)
    cuts = lambda sides, end: sorted({0.0, end, *(min(max(push[side], 0.0), end) for push in pushes for side in sides)})

    def part(x: float, y: float, width: float, height: float, top: float, stretch: float = 1) -> str:
        """A piece of the page, shown from another height."""
        return f"q {numbers(x, top, width, height * stretch)} re W n {numbers(*_times(back, (1, 0, 0, stretch, 0, top - y * stretch)))} cm {name} Do Q"

    drawn = []
    for push in pushes:  # Where the page is pulled apart, the paper carries on.
        others = [other for other in pushes if other is not push]
        y = push["top"] if push["by"] > 0 else push["bottom"] - 0.5
        left, right = max(push["left"], 0), min(push["right"], wide)
        if right <= left:
            continue
        if push["by"] >= FAR:  # Below what goes to another page, there is only paper.
            drawn.append(f"{_rgb(scanned[0]['paper'], 'rg')} {numbers(left, y + shift(left + 1, y, others), right - left, tall)} re f")
            continue
        drawn.append(part(left, y, right - left, 0.5, y + shift(left + 1, y, others) + min(push["by"], 0), abs(push["by"]) / 0.5))
    xs, ys = cuts(("left", "right"), wide), cuts(("top", "bottom"), tall)
    pieces = [(shift((x + right) / 2, (y + bottom) / 2, pushes), x, y, right - x, bottom - y) for x, right in zip(xs, xs[1:]) for y, bottom in zip(ys, ys[1:])]
    drawn += [part(*piece, piece[1] + by) for by, *piece in sorted(pieces, reverse=True)]
    for each in () if erased else scanned:
        for box in each["boxes"] + [{**mark, "angle": 0} for mark in each["marks"]]:
            x, y, turn = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, math.radians(box["angle"])
            y += shift(x, y, pushes)
            drawn.append(f"q {numbers(math.cos(turn), math.sin(turn), -math.sin(turn), math.cos(turn), x, y)} cm {_rgb(each['paper'], 'rg')} {numbers(-box['width'] / 2 - .5, -box['height'] / 2 - .5, box['width'] + 1, box['height'] + 1)} re f Q")
    contents = DecodedStreamObject()
    contents.set_data(f"q {numbers(*matrix)} cm {' '.join(drawn)} Q".encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(contents.flate_encode())
    move_annotations(writer, page, pushes, matrix)


def read_scan(data: bytes, page: str) -> dict:
    """The words of a scanned page and where they are, in parts of the picture they were read from."""
    if not ocr.available():
        raise EditValidationError("Reading scans needs the Tesseract program, which is not installed on this computer.")
    try:
        document = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise EditValidationError("This PDF cannot be read. Choose another PDF.") from exc
    try:
        if not page.isdecimal() or not 1 <= int(page) <= len(document):
            raise EditValidationError(f"Choose a page from 1 to {len(document)}.")
        sheet = document[int(page) - 1]
        scale = min(ocr.DPI / 72, 4000 / max(sheet.get_size()))
        image = sheet.render(scale=scale).to_pil().convert("RGB")
        return ocr.read_in_place(image, image.width / sheet.get_width())
    except WordConversionError as exc:
        raise EditValidationError(str(exc)) from exc
    finally:
        document.close()


def _edit_page(writer: PdfWriter, page, number: int, items: list[dict], image, emoji, embedded: dict, more: list[dict] = []) -> None:
    matrix = _page_matrix(page)
    for item in items:  # Before anything moves, because fields are known by their places.
        if item["type"] == "field":
            _fill_field(writer, page, item, matrix, lambda drawing: _naming(writer, drawing, image, emoji, embedded))
        elif item["type"] == "note" and "at" in item:
            _change_note(page, item, matrix)
    replaced = [item["replaces"] for item in items if "replaces" in item]
    boxes, pushes, marks, links = ([entry for each in replaced for entry in each[name] if name != "boxes" or not each["scan"]] for name in ("boxes", "pushes", "marks", "links"))
    pushes += more
    scanned = [each for each in replaced if each["scan"]]
    samples = {piece["own"]["at"] for item in items for piece in item.get("pieces", ()) if piece["own"]}
    found = {}
    taken = [item["source"] for item in items if item.get("source") and not item["copy"]]
    copies = {}
    for item in items:
        if item.get("source") and not item["gone"] and "/Contents" in page:
            there = in_box(item["source"])
            copies[tuple(item["source"].values())] = copy_part(writer, page, matrix, lambda kind, xs, ys: not there(kind, xs, ys), lambda ys: True)
    # When the page is too full, what moves down must not cover its page number.
    over = [] if scanned else [push for push in pushes if "filled" in push and push["filled"] + push["by"] > push["bottom"]]
    footer = None
    apart = (lambda kind, xs, ys: kind == "text" and any(push["left"] <= xs[0] <= push["right"] and ys[0] >= push["bottom"] for push in over)) if over else None
    if over:
        footer = copy_part(writer, page, matrix, lambda kind, xs, ys: not apart(kind, xs, ys), lambda ys: True)
    if boxes or samples or taken or scanned or more:
        done, found = edit_words(writer, page, boxes, [] if scanned else pushes, marks, links, list(samples), taken, matrix, [box for each in scanned for box in each["boxes"]], apart)
        if not done:
            raise EditValidationError(f"Some words on page {number} cannot be changed, because of how this PDF stores them. Undo that change, or cover the words with a shape.")
    if scanned:
        _change_scan(writer, page, matrix, pushes, scanned)
    notes = [item for item in items if item["type"] == "note"]
    items = [item for item in items if item.get("pieces", True) and not item.get("gone") and item["type"] not in ("note", "field")]
    for item in notes:
        if "at" not in item:
            _add_note(writer, page, item, matrix)
    if not items and footer is None:
        return
    names = _naming(writer, page, image, emoji, embedded, found, copies, _inverse(matrix))
    behind, front = (b"".join(_draw(item, names) for item in items if item["behind"] is where) for where in (True, False))
    if footer is not None:
        pictures = resource_dictionary(page, "/XObject")
        name = unique_name(pictures, "/PKEditFooter")
        pictures[name] = footer
        front = ("q " + " ".join(f"{value:.6f}" for value in _inverse(matrix)) + f" cm {name} Do Q\n").encode("ascii") + front
    _draw_over(writer, page, front, matrix, behind)


def _draw_over(writer: PdfWriter, page, drawn: bytes, matrix: tuple, behind: bytes = b"") -> None:
    # The page's own drawing is wrapped in q ... Q, so a scale or color it leaves behind does not move the additions.
    before, after = DecodedStreamObject(), DecodedStreamObject()
    place = b"q " + " ".join(f"{value:.6f}" for value in matrix).encode("ascii") + b" cm\n"
    before.set_data((place + behind + b"Q\n" if behind else b"") + b"q\n")
    after.set_data(b"\nQ\n" + place + drawn + b"Q\n")
    original = page.get("/Contents")
    resolved = original.get_object() if original is not None else None
    existing = list(resolved) if isinstance(resolved, ArrayObject) else [page.raw_get("/Contents")] if resolved is not None else []
    page[NameObject("/Contents")] = ArrayObject([writer._add_object(before), *existing, writer._add_object(after.flate_encode())])


def _continue(writer: PdfWriter, flow: dict) -> None:
    """Move what was taken off a page to the top of the next one, or of a new one."""
    page = writer.pages[flow["page"] - 1]
    matrix = _page_matrix(page)
    rest, entries = take_rest(writer, page, matrix)
    if flow["insert"]:
        corners = [_times((1, 0, 0, 1, *corner), _inverse(matrix))[4:] for corner in (page.cropbox.lower_left, page.cropbox.upper_right)]
        unit = float(page.get("/UserUnit", 1))
        writer.insert_blank_page(*(abs(corners[0][at] - corners[1][at]) / unit for at in (0, 1)), flow["page"])
        target = writer.pages[flow["page"]]
        if unit != 1:
            target[NameObject("/UserUnit")] = FloatObject(unit)
        if flow["keep"] and "/Contents" in page:
            top, bottom = flow["keep"]
            edge = lambda kind, xs, ys: bool(ys) and (max(ys) <= top + 1 or bottom <= min(ys) < FAR - 1)
            pictures = resource_dictionary(target, "/XObject")
            pictures[NameObject("/PKEditEdges")] = copy_part(writer, page, matrix, lambda *there: not edge(*there), lambda ys: True)
            _draw_over(writer, target, ("q " + " ".join(f"{value:.6f}" for value in _inverse(matrix)) + " cm /PKEditEdges Do Q\n").encode("ascii"), _page_matrix(target))
        if flow["paper"]:  # The next page of a scan looks like the same paper.
            _draw_over(writer, target, f"{_rgb(flow['paper'], 'rg')} 0 0 {LIMIT} {LIMIT} re f ".encode("ascii"), _page_matrix(target))
    else:
        target = writer.pages[flow["page"]]
        edit_words(writer, target, [], [flow["room"]], [], [], [], [], _page_matrix(target))
    place = _page_matrix(target)
    if rest is not None:
        pictures = resource_dictionary(target, "/XObject")
        name = unique_name(pictures, "/PKEditRest")
        pictures[name] = rest
        within = _times(_inverse(matrix), (1, 0, 0, 1, 0, flow["at"] - flow["from"]))
        _draw_over(writer, target, ("q " + " ".join(f"{value:.6f}" for value in within) + f" cm {name} Do Q\n").encode("ascii"), place)
        give_annotations(target, entries, _times(within, place))


def _forget_unused(writer: PdfWriter) -> None:
    """Leave out what nothing in the PDF uses any more, such as the drawing of a page from before its words were changed."""
    waiting, used = [writer._root_object, writer._info, writer._ID], set()
    while waiting:
        value = waiting.pop()
        if isinstance(value, IndirectObject):
            if value.idnum in used:
                continue
            used.add(value.idnum)
            waiting.append(value.get_object())
        elif isinstance(value, dict):
            waiting += [value.raw_get(name) for name in value]
        elif isinstance(value, list):
            waiting += list.__iter__(value)
    for reference in (writer._root_object.indirect_reference, getattr(writer._info, "indirect_reference", None)):
        if reference:
            used.add(reference.idnum)
    writer._objects = [each if number in used else None for number, each in enumerate(writer._objects, 1)]


def edit_document(pdf_path: Path, image_paths: list[Path], emoji_paths: list[Path], raw_edits: str, progress: ProgressReporter | None = None, raw_flow: str = "") -> BytesIO:
    try:
        reader = PdfReader(pdf_path, strict=False)
        if reader.is_encrypted:
            raise EditValidationError("This PDF is password protected. Choose an unlocked PDF.")
        page_count = len(reader.pages)
        if not page_count:
            raise EditValidationError("This PDF has no pages.")
    except EditValidationError:
        raise
    except PDF_ERRORS as exc:
        raise EditValidationError("This PDF cannot be read. Choose another PDF.") from exc
    pages = parse_edits(raw_edits, page_count, len(image_paths), len(emoji_paths))
    flow = parse_flow(raw_flow, page_count)
    if progress:
        progress.start(len(pages) + 2, "Copying document")
    output = BytesIO()
    writer = None
    try:
        writer = PdfWriter(clone_from=reader)
        if progress:
            progress.advance("Copying document")
        embedded: dict = {}
        image, emoji = (cache(lambda index, paths=paths: _image_object(writer, paths[index])) for paths in (image_paths, emoji_paths))

        for number, items in pages.items():
            if progress:
                progress.check()
            _edit_page(writer, writer.pages[number - 1], number, items, image, emoji, embedded, flow["take"] if flow and flow["page"] == number else [])
            if progress:
                progress.advance("Adding your edits")
        if flow:
            _continue(writer, flow)
        for font in embedded.values():
            font.finish()
        if any(item["type"] == "field" for items in pages.values() for item in items):
            writer.root_object["/AcroForm"].get_object().pop("/XFA", None)  # A second copy of the form, which would still have the old values.
        if progress:
            progress.set_phase("Writing edited PDF")
        _forget_unused(writer)
        writer.write(output)
        if progress:
            progress.advance("Writing edited PDF")
    except EditValidationError:
        raise
    except PDF_ERRORS as exc:
        raise EditValidationError("The edits could not be added. Choose another PDF and try again.") from exc
    finally:
        if writer is not None:
            writer.close()
    output.seek(0)
    return output
