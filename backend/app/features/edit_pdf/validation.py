"""Validate the PDF, the added images, and the list of edits."""

import json
import math
import re
import unicodedata
from pathlib import Path

from werkzeug.datastructures import FileStorage

MAX_PDF_BYTES = 25 * 1024 * 1024
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_EDITS_BYTES = 8 * 1024 * 1024
MAX_IMAGES = 20
MAX_EMOJI = 400
FACES = ("calibri", "cambria", "georgia", "verdana", "tahoma", "trebuchet", "segoe", "candara", "constantia", "corbel", "garamond", "bookman")  # Common fonts of other PDFs. Their files are named in fonts.py.
MAX_ITEMS = 500
MAX_POINTS = 100_000
MAX_TEXT = 10_000
MAX_LINES = 500
FAR = 10_000  # How far down the page something is put that goes to another page, as in the page editor's geometry.ts.
LIMIT = 20_000  # Points; larger than any page a PDF viewer opens.
CHUNK_SIZE = 1024 * 1024
BOXES = ("text", "image", "rectangle", "ellipse", "highlight", "note")
PATHS = ("line", "arrow", "pen")


class EditValidationError(ValueError):
    pass


def _save_file(upload: FileStorage, target: Path, maximum: int, label: str) -> None:
    size = 0
    with target.open("wb") as output:
        while chunk := upload.stream.read(CHUNK_SIZE):
            size += len(chunk)
            if size > maximum:
                raise EditValidationError(f"{label} is over the {maximum // (1024 * 1024)} MB limit.")
            output.write(chunk)
    if not size:
        raise EditValidationError(f"{label} is empty. Choose a readable file.")


def save_pdf(upload: FileStorage, target: Path) -> None:
    if not upload.filename or not upload.filename.lower().endswith(".pdf"):
        raise EditValidationError("Choose one .pdf file to edit.")
    _save_file(upload, target, MAX_PDF_BYTES, "The PDF")
    with target.open("rb") as saved:
        if saved.read(5) != b"%PDF-":
            raise EditValidationError("This file is not a valid PDF.")


def save_image(upload: FileStorage, target: Path) -> None:
    _save_file(upload, target, MAX_IMAGE_BYTES, "An image")
    with target.open("rb") as saved:
        header = saved.read(8)
    if not (header == b"\x89PNG\r\n\x1a\n" or header.startswith(b"\xff\xd8\xff")):
        raise EditValidationError("Add only PNG or JPG images.")


def _number(item: dict, field: str, low: float, high: float) -> float:
    value = item.get(field)
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise EditValidationError("An added item has an invalid position, size, or style. Remove it and try again.")
    return float(value)


def _color(item: dict, field: str, optional: bool = False) -> tuple[float, ...] | None:
    value = item.get(field)
    if value is None and optional:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise EditValidationError("An added item has an invalid color.")
    return tuple(int(value[index:index + 2], 16) / 255 for index in (1, 3, 5))


def _area(value) -> dict:
    if not isinstance(value, dict):
        raise EditValidationError("The edits are malformed. Try again.")
    return {field: _number(value, field, -LIMIT, LIMIT) for field in ("x", "y", "width", "height")}


def _place(point: list) -> tuple[float, ...]:
    return tuple(_number({"at": at}, "at", -LIMIT, LIMIT) for at in point)


def _replaced(value) -> dict:
    """The lines of the PDF that a text takes the place of, the underlines and markers drawn with them, where their links go, and how what is below them moves."""
    boxes, pushes, marks, links = (value.get(name, []) if isinstance(value, dict) else None for name in ("boxes", "pushes", "marks", "links"))
    if not all(isinstance(each, list) and len(each) <= MAX_LINES and all(isinstance(entry, dict) for entry in each) for each in (boxes, pushes, marks, links)) or not boxes or len(pushes) > 2:
        raise EditValidationError("The edits are malformed. Try again.")
    if not all(isinstance(link.get("at"), list) and len(link["at"]) == 2 and isinstance(link.get("areas"), list) and len(link["areas"]) <= MAX_LINES and all(isinstance(area, dict) for area in link["areas"]) for link in links):
        raise EditValidationError("The edits are malformed. Try again.")
    return {
        "scan": value.get("scan") is True, "paper": _color(value, "paper") if value.get("scan") is True else None,  # Words of a scan are covered in the color of the paper.
        "boxes": [{field: _number(box, field, -LIMIT, LIMIT) for field in ("x", "y", "width", "height", "angle")} for box in boxes],
        "pushes": [_push(push) for push in pushes],
        "marks": [_area(mark) for mark in marks],
        "links": [{"at": _place(link["at"]), "areas": [_area(area) for area in link["areas"]]} for link in links],
    }


def _piece(value: dict, emoji_count: int) -> dict:
    """Words of one style on one line, placed from the top left of their text."""
    text, own, emoji = value["text"], value.get("own"), value.get("emoji")
    if emoji is not None and (type(emoji) is not int or not 0 <= emoji < emoji_count):
        raise EditValidationError("The edits are malformed. Try again.")
    if emoji is None and any(unicodedata.category(char) in ("Cc", "Cs", "Co", "Cn") for char in text) and own is None:
        raise EditValidationError("A text has a character that cannot be added.")
    if value.get("font") not in ("helvetica", "times", "courier"):
        raise EditValidationError("Choose Helvetica, Times, or Courier.")
    if value.get("face") is not None and value["face"] not in FACES:
        raise EditValidationError("The edits are malformed. Try again.")
    piece = {"text": text.replace("\xa0", " "), "font": value["font"], "face": value.get("face"), "bold": value.get("bold") is True, "italic": value.get("italic") is True, "color": _color(value, "color"), "own": None, "emoji": emoji,
             "underline": value.get("underline") is True, "strike": value.get("strike") is True, "marker": _color(value, "marker", optional=True), "rightToLeft": value["rightToLeft"] is True if "rightToLeft" in value else None,
             "x": _number(value, "x", -LIMIT, LIMIT), "y": _number(value, "y", -LIMIT, LIMIT), "width": _number(value, "width", 0, LIMIT), "size": _number(value, "size", 0.1, 600), "spacing": _number({"spacing": 0, **value}, "spacing", -1, 10)}
    if own is not None:  # Codes of letters in a font of the PDF itself, which is the font of the letter at this place.
        at, codes = (own.get("at"), own.get("codes")) if isinstance(own, dict) else (None, None)
        if not isinstance(at, list) or len(at) != 2 or not isinstance(codes, list) or len(codes) != len(text) or not all(code is None or type(code) is int and 0 <= code <= 0xFFFF for code in codes):
            raise EditValidationError("The edits are malformed. Try again.")
        piece["own"] = {"at": _place(at), "codes": codes}
    return piece


def _field(value: dict, page: int, page_count: int, emoji_count: int) -> dict:
    """The new value of the form field at a place, and its words as they are drawn in it."""
    at, content, words = value.get("at"), value.get("value"), value.get("words")
    if not isinstance(at, list) or len(at) != 2 or not isinstance(content, (str, bool)) or not (words is None or isinstance(words, dict)):
        raise EditValidationError("The edits are malformed. Try again.")
    if isinstance(content, str) and len(content) > MAX_TEXT:
        raise EditValidationError(f"Type at most {MAX_TEXT:,} characters in each form field.")
    if words is not None:
        [words] = parse_edits(json.dumps([{**words, "type": "text", "page": page, "replaces": None}]), page_count, 0, emoji_count)[page]
    return {"type": "field", "at": _place(at), "value": content, "words": words}


def _push(value) -> dict:
    """How far a part of the page moves down. `filled` is where its content ends, when known."""
    if not isinstance(value, dict):
        raise EditValidationError("The edits are malformed. Try again.")
    return {field: _number(value, field, -LIMIT, LIMIT) for field in ("left", "right", "top", "bottom", "by", *(["filled"] if "filled" in value else []))}


def _source(value) -> dict:
    area = _area(value)
    if min(area["width"], area["height"]) < 0.1:
        raise EditValidationError("The edits are malformed. Try again.")
    return {**area, "all": value.get("all") is True}


def parse_flow(raw: str, page_count: int) -> dict | None:
    """What does not fit on a page and goes to the next one: how it is taken off, its top once it is, and where it goes on the next page, which may be a new one."""
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise EditValidationError("The edits are malformed. Try again.") from exc
    if not isinstance(value, dict) or type(value.get("page")) is not int or not 1 <= value["page"] <= page_count or type(value.get("insert")) is not bool:
        raise EditValidationError("The edits are malformed. Try again.")
    if not value["insert"] and value["page"] == page_count:
        raise EditValidationError("There is no next page. Use a new page.")
    take = value.get("take")
    if not isinstance(take, list) or not 1 <= len(take) <= 50:
        raise EditValidationError("The edits are malformed. Try again.")
    cut = _number(value, "from", FAR, LIMIT) - FAR
    keep = value.get("keep")
    if keep is not None:
        if not isinstance(keep, dict):
            raise EditValidationError("The edits are malformed. Try again.")
        keep = _number(keep, "top", 0, LIMIT), _number(keep, "bottom", 0, LIMIT)
    return {"keep": keep, "page": value["page"], "insert": value["insert"], "take": [{**_push(each), "by": FAR, "cut": cut} for each in take], "paper": _color(value, "paper", optional=True), "from": _number(value, "from", 0, LIMIT), "at": _number(value, "at", 0, LIMIT), "room": None if value["insert"] else _push(value.get("room"))}


def parse_edits(raw: str, page_count: int, image_count: int, emoji_count: int) -> dict[int, list[dict]]:
    """The items by page number, in drawing order. Positions are in points from the top left of the page as it is shown."""
    try:
        values = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise EditValidationError("The edits are malformed. Try again.") from exc
    if not isinstance(values, list) or not values:
        raise EditValidationError("Add at least one item to the PDF first.")
    if len(values) > MAX_ITEMS:
        raise EditValidationError(f"Add no more than {MAX_ITEMS} items.")
    pages: dict[int, list[dict]] = {}
    points_left = MAX_POINTS
    for value in values:
        if not isinstance(value, dict) or value.get("type") not in (*BOXES, *PATHS, "field"):
            raise EditValidationError("The edits are malformed. Try again.")
        page, kind = value.get("page"), value["type"]
        if type(page) is not int or not 1 <= page <= page_count:
            raise EditValidationError(f"Choose a page from 1 to {page_count}.")
        if kind == "field":
            pages.setdefault(page, []).append(_field(value, page, page_count, emoji_count))
            continue
        item = {"type": kind, "opacity": _number(value, "opacity", 0.05, 1)}
        if kind in BOXES:
            for field in ("x", "y"):
                item[field] = _number(value, field, -LIMIT, LIMIT)
            for field in ("width", "height"):
                item[field] = _number(value, field, 0.1, LIMIT)
            item["angle"] = _number(value, "angle", -360, 360)
        else:
            points = value.get("points")
            if not isinstance(points, list) or len(points) < 1 or kind != "pen" and len(points) != 2:
                raise EditValidationError("A line is malformed. Remove it and try again.")
            points_left -= len(points)
            if points_left < 0:
                raise EditValidationError("The pen drawings are too detailed. Remove some and try again.")
            item["points"] = []
            for point in points:
                if not isinstance(point, list) or len(point) != 2:
                    raise EditValidationError("A line is malformed. Remove it and try again.")
                item["points"].append(_place(point))
        if kind == "text":
            replaces, pieces = value.get("replaces"), value.get("pieces")
            if replaces is not None:
                item["replaces"] = _replaced(replaces)
            if not isinstance(pieces, list) or not all(isinstance(piece, dict) and isinstance(piece.get("text"), str) for piece in pieces):
                raise EditValidationError("The edits are malformed. Try again.")
            if sum(len(piece["text"]) for piece in pieces) > MAX_TEXT or replaces is None and not any(piece["text"].strip() for piece in pieces):
                raise EditValidationError(f"Type between 1 and {MAX_TEXT:,} characters in each text.")
            item.update(pieces=[_piece(piece, emoji_count) for piece in pieces if piece["text"].strip()], size=_number(value, "size", 1, 300),
                        background=_color(value, "background", optional=True))
        elif kind == "image" and value.get("source") is not None:  # A picture of the PDF itself, moved or deleted. A copy leaves the first one where it is.
            item.update(source=_source(value["source"]), gone=value.get("gone") is True, copy=value.get("copy") is True)
        elif kind == "image":
            index = value.get("image")
            if type(index) is not int or not 0 <= index < image_count:
                raise EditValidationError("An added image is missing. Add it again.")
            item["image"] = index
        elif kind == "note":
            words = value.get("text")
            if not isinstance(words, str) or not words.strip() and value.get("gone") is not True or len(words) > MAX_TEXT:
                raise EditValidationError(f"Type between 1 and {MAX_TEXT:,} characters in each comment.")
            item.update(text=words, color=_color(value, "color"), gone=value.get("gone") is True)
            if value.get("source") is not None:  # A comment that the PDF already has.
                item["at"] = _source(value["source"])
        elif kind == "highlight":
            item["color"] = _color(value, "color")
        else:
            item["color"] = _color(value, "color", optional=kind in ("rectangle", "ellipse"))
            item["fill"] = _color(value, "fill", optional=True) if kind in ("rectangle", "ellipse") else None
            item["line"] = _number(value, "line", 0.25, 60)
            if item["color"] is None and item["fill"] is None:
                raise EditValidationError("Give each shape a line or fill color.")
        item["behind"] = kind == "image" and value.get("behind") is True
        pages.setdefault(page, []).append(item)
    return pages
