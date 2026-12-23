"""Change what a page already holds: take words out, so that changed words can be drawn in their place, and move what is below them.

The page's drawing commands are followed to find where each letter lands. Letters inside the given boxes
are replaced by the same amount of empty space, so everything else stays exactly where it was.
Below a paragraph that got longer or shorter, words and pictures move whole. Lines and frames that
reach across that height are stretched, because only their lower ends move.
"""

import math
from collections.abc import Callable
from itertools import islice, takewhile

from pypdf import PdfWriter
from pypdf._codecs.core_font_metrics import CORE_FONT_METRICS
from pypdf.generic import ArrayObject, ByteStringObject, ContentStream, DecodedStreamObject, DictionaryObject, FloatObject, NameObject

from ...shared.pdf_overlay import unique_name

IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
MAX_DEPTH = 8
FAR = 5_000  # Points down the page: what is moved past here is on its way to another page.
EVERYWHERE = ArrayObject(FloatObject(value) for value in (-30_000, -30_000, 30_000, 30_000))
PAINT = (b"f", b"F", b"f*", b"S", b"s", b"B", b"B*", b"b", b"b*")
CLIP = (b"W", b"W*")
MARKED = (b"BMC", b"BDC", b"EMC", b"MP", b"DP")
PATH = (b"m", b"l", b"c", b"v", b"y", b"re", b"h")


def _times(first: tuple, second: tuple) -> tuple:
    """Apply the first matrix, then the second."""
    a, b, c, d, e, f = first
    g, h, i, j, k, l = second
    return a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + l


def _inverse(matrix: tuple) -> tuple:
    a, b, c, d, e, f = matrix
    size = a * d - b * c
    return d / size, -b / size, -c / size, a / size, (c * f - d * e) / size, (b * e - a * f) / size


def _bytes(value) -> bytes:
    return value.original_bytes if hasattr(value, "original_bytes") else bytes(value)


class _Font:
    """How a font splits text into letters, and how wide they are (in parts of the text size)."""

    def __init__(self, font: DictionaryObject):
        self.step, self.widths, self.default, self.known = 1, {}, 0.0, True
        kind = font.get("/Subtype")
        if kind == "/Type0":
            self.step = 2
            self.known = font.get("/Encoding") == "/Identity-H"
            inner = font["/DescendantFonts"].get_object()[0].get_object()
            self.default = float(inner.get("/DW", 1000)) / 1000
            entries = list(inner.get("/W", ArrayObject()).get_object())
            while entries:
                first, second = int(entries.pop(0)), entries.pop(0).get_object()
                if isinstance(second, list):
                    self.widths.update((first + index, float(width) / 1000) for index, width in enumerate(second))
                else:
                    width = float(entries.pop(0)) / 1000
                    self.widths.update((code, width) for code in range(first, min(int(second), 0xFFFF) + 1))
            return
        scale = float(font["/FontMatrix"].get_object()[0]) if kind == "/Type3" else 0.001
        if "/Widths" in font:
            descriptor = font.get("/FontDescriptor", DictionaryObject()).get_object()
            self.default = float(descriptor.get("/MissingWidth", 0)) * scale
            first = int(font.get("/FirstChar", 0))
            self.widths = {first + index: float(width.get_object()) * scale for index, width in enumerate(font["/Widths"].get_object())}
            return
        metrics = CORE_FONT_METRICS.get(str(font.get("/BaseFont", ""))[1:])
        self.known = metrics is not None
        if metrics:
            known = metrics.character_widths
            self.widths = {code: known.get(bytes([code]).decode("cp1252", "replace"), known.get("default", 500)) / 1000 for code in range(256)}

    def letters(self, text: bytes):
        for at in range(0, len(text), self.step):
            letter = text[at:at + self.step]
            yield letter, self.widths.get(int.from_bytes(letter, "big"), self.default)


class _Editor:
    # Set to leave out part of the page: tells for the corners (xs, ys) of a letter, shape, picture, or shading whether it goes.
    drop: Callable[[str, list, list], bool] | None = None
    # Set in a copy that shows part of a page elsewhere: tells whether an outline moves along. One around the whole page would cut the copy off.
    follows: Callable[[list], bool] | None = None
    # Set to leave no sign of what is taken out: neither its width in the text, nor its words in the notes for screen readers.
    traceless = False

    def __init__(self, writer: PdfWriter, boxes: list[dict], pushes: list[dict], marks: list[dict], samples: list[tuple]):
        self.writer, self.fonts, self.pushes, self.marks = writer, {}, pushes, marks
        self.boxes = [(box, math.cos(math.radians(box["angle"])), math.sin(math.radians(box["angle"]))) for box in boxes]
        self.found = [False] * len(boxes)
        self.seen: list[tuple] = []  # The pictures passed: their list, name, and place.
        self.samples = {sample: (1.0, None) for sample in samples}  # How near the nearest letter is, and its font.

    def _hit(self, x: float, y: float, along: tuple[float, float] | None = None) -> int | None:
        for index, (box, cosine, sine) in enumerate(self.boxes):
            across, down = x - box["x"] - box["width"] / 2, y - box["y"] - box["height"] / 2
            if along and abs(along[0] * sine - along[1] * cosine) > 0.2 * math.hypot(*along):
                continue  # Words that cross these lines, such as a watermark.
            if abs(across * cosine + down * sine) <= box["width"] / 2 + 0.05 and abs(down * cosine - across * sine) <= box["height"] / 2:
                return index
        return None

    def _shift(self, x: float, y: float) -> float:
        """How far down something at this place moves."""
        return sum(push["by"] for push in self.pushes if push["left"] <= x <= push["right"] and push["top"] < y < push["bottom"])

    @staticmethod
    def _moved(matrix: tuple, place: tuple, shift: float) -> tuple:
        """The same matrix, but landing further down the page as it is shown."""
        return _times(_times(_times(matrix, place), (1, 0, 0, 1, 0, shift)), _inverse(place)) if shift and place[0] * place[3] != place[1] * place[2] else matrix

    def _dropped(self, where: tuple, width: float, size: float, x: float, y: float) -> bool:
        return self.drop is not None and self.drop("text", [x], [y])

    def _other(self, pictures: DictionaryObject, name: str | None, place: tuple) -> NameObject | None:
        """The name of a changed copy of a picture, to be shown instead of it."""
        return None

    def _show(self, state: dict, parts: list, page: tuple) -> tuple[list, bool]:
        """Move past a piece of text. Returns it in parts that each move as one (shift, text matrix, letters), and whether anything changed."""
        font, size, stretch = state["font"], state["size"], state["stretch"]
        # Written back as bytes, because these are glyph codes rather than words.
        if font is None:
            return [[state["shift"], state["text"], ArrayObject(FloatObject(part) if isinstance(part, (int, float)) else ByteStringObject(_bytes(part)) for part in parts)]], False
        shown, changed = [[state["shift"], state["text"], ArrayObject()]], False
        run, lettered = b"", False
        place = _times(state["page"], page)
        for part in parts:
            if isinstance(part, (int, float)):
                shown[-1][2].append(FloatObject(part))
                state["text"] = _times((1, 0, 0, 1, -float(part) / 1000 * size * stretch, 0), state["text"])
                continue
            for letter, width in font.letters(_bytes(part)):
                step = width * size + state["letter"] + (state["word"] if letter == b" " else 0)
                where = _times(state["text"], place)
                middle, height = width * size * stretch / 2, size * 0.25 + state["rise"]
                x, y = middle * where[0] + height * where[2] + where[4], middle * where[1] + height * where[3] + where[5]
                index = self._hit(x, y, where[:2]) if font.known and size else None
                for sample, (nearest, _) in self.samples.items():
                    away = math.hypot(x - sample[0], y - sample[1])
                    if away < nearest:
                        self.samples[sample] = away, font
                if index is None and not self._dropped(where, width * size * stretch, size, x, y):
                    # Slanted words are a watermark behind the whole page.
                    shift = 0 if 0.1 < abs(where[1]) / (math.hypot(where[0], where[1]) or 1) < 0.99 else self._shift(x, y)
                    if shift != shown[-1][0]:
                        if run:
                            shown[-1][2].append(ByteStringObject(run))
                            run = b""
                        shown = shown + [[shift, state["text"], ArrayObject()]] if lettered else [[shift, state["text"], ArrayObject()]]
                    changed = changed or shift != 0
                    run += letter
                    lettered = True
                else:
                    changed = True
                    if index is not None:
                        self.found[index] = self.found[index] or state["mode"] != 3  # Unseen words over a scanned picture do not count.
                    if run:
                        shown[-1][2].append(ByteStringObject(run))
                        run = b""
                    if not self.traceless:
                        shown[-1][2].append(FloatObject(f"{-step / size * 1000:.3f}"))
                state["text"] = _times((1, 0, 0, 1, step * stretch, 0), state["text"])
                if self.traceless and not run:
                    shown.append([shown[-1][0], state["text"], ArrayObject()])
            if run:
                shown[-1][2].append(ByteStringObject(run))
                run = b""
        return shown, changed

    @staticmethod
    def _points(operands: list, operator: bytes) -> list[tuple[float, float]]:
        values = [float(value) for value in operands]
        if operator == b"re":
            x, y, width, height = values
            values = [x, y, x + width, y, x + width, y + height, x, y + height]
        return list(zip(values[::2], values[1::2]))

    def _pushes_for(self, points: list, place: tuple) -> list[dict]:
        """The pushes a whole line or frame can follow. One that is wider than the column that moves would be bent."""
        across, down = ([x * place[at] + y * place[at + 2] + place[at + 4] for x, y in points] or [0] for at in (0, 1))
        pushes = [push for push in self.pushes if push["left"] - 1 <= min(across) and max(across) <= push["right"] + 1]
        # One that ends past the part that moves belongs to what stays, such as the frame that a page number is cut to.
        ends = any(push["top"] < max(down) < push["bottom"] for push in pushes)
        near = [push for push in pushes if (ends or min(down) <= push["top"]) and push["by"] < FAR]
        far = [push for push in self.pushes if push["by"] >= FAR and push["left"] <= max(across) and push["right"] >= min(across)]
        if far and all(push["top"] < min(down) and max(down) < push["bottom"] for push in far):
            near.append(far[0])  # All of it goes to another page.
        return near

    def _split(self, whole: list, points: list, place: tuple, paint: bytes) -> list | None:
        """A frame or line that reaches across the cut to another page, as one for each page."""
        across, down = ([x * place[at] + y * place[at + 2] + place[at + 4] for x, y in points] or [0] for at in (0, 1))
        far = [push for push in self.pushes if push["by"] >= FAR and push["left"] <= max(across) and push["right"] >= min(across)]
        if not far or not all(min(down) <= push["top"] and max(down) < push["bottom"] for push in far) or any(operator in (b"c", b"v", b"y") for _, operator in whole):
            return None
        pushes, back, result = [push for push in self._pushes_for(points, place) if push["by"] < FAR], _inverse(place), []
        cut = far[0]["cut"]
        ends = [y + sum(push["by"] for push in pushes if push["top"] < y < push["bottom"]) for y in down]
        if min(ends) > cut - 0.5 or max(ends) < cut + 0.5:
            return None
        for lower in (False, True):
            for operands, operator in whole:
                moved = []
                for x, y in self._points(operands, operator):
                    x, y = _times((1, 0, 0, 1, x, y), place)[4:]
                    y += sum(push["by"] for push in pushes if push["top"] < y < push["bottom"])
                    moved.append([FloatObject(f"{value:.4f}") for value in _times((1, 0, 0, 1, x, max(y, cut) + far[0]["by"] if lower else min(y, cut)), back)[4:]])
                if operator == b"re":
                    result += [(moved[0], b"m"), *((point, b"l") for point in moved[1:]), ([], b"h")]
                else:
                    result.append((sum(moved, []), operator))
            result.append(([], paint))
        return result

    def _path(self, operands: list, operator: bytes, place: tuple, pushes: list[dict]) -> list | None:
        """A part of a line or frame with the points below moved, or None when it stays."""
        points = self._points(operands, operator)
        heights = [x * place[1] + y * place[3] + place[5] for x, y in points]
        shifts = [sum(push["by"] for push in pushes if push["top"] < height < push["bottom"]) for height in heights]
        if not any(shifts):
            return None
        moved = [self._moved((1, 0, 0, 1, x, y), place, shift)[4:] for (x, y), shift in zip(points, shifts)]
        flat = [[FloatObject(f"{value:.4f}") for value in point] for point in moved]
        if operator == b"re":
            return [(flat[0], b"m"), *((point, b"l") for point in flat[1:]), ([], b"h")]
        return [(sum(flat, []), operator)]

    def _marks(self, points: list, place: tuple) -> bool:
        """Whether a shape is an underline or a marker of words that are taken out."""
        if not points:
            return False
        xs, ys = zip(*(_times((1, 0, 0, 1, x, y), place)[4:] for x, y in points))
        return any(max(abs(min(xs) - mark["x"]), abs(min(ys) - mark["y"]), abs(max(xs) - mark["x"] - mark["width"]), abs(max(ys) - mark["y"] - mark["height"])) < 0.5 for mark in self.marks)

    @staticmethod
    def _corners(place: tuple) -> tuple[list, list]:
        """Where the corners of a picture are."""
        return tuple([x * place[at] + y * place[at + 2] + place[at + 4] for x in (0, 1) for y in (0, 1)] for at in (0, 1))

    def _picture_shift(self, place: tuple) -> float:
        """A picture moves when all of it is below; one behind the whole page stays."""
        xs, ys = self._corners(place)
        return self._shift(sum(xs) / 4, min(ys) + 1)

    def clean(self, stream, resources: DictionaryObject, state: dict, page: tuple, depth: int = 0) -> bytes | None:
        """The changed drawing commands, or None when there was nothing to change."""
        content = ContentStream(stream, self.writer)
        fonts, forms = (resources.get(name, DictionaryObject()).get_object() for name in ("/Font", "/XObject"))
        saved, line, result, changed = [], IDENTITY, [], False
        placed = False  # Whether the text has a new place since the last words. When things move, every place is written out in full.

        def next_line(x: float, y: float) -> None:
            nonlocal line, placed
            line, placed = _times((1, 0, 0, 1, x, y), line), True
            state["text"] = line

        operations, pushes, skipped, unpainted = content.operations, None, 0, -1  # The pushes that the line or frame being drawn follows, and up to where it is taken out.
        for at, (operands, operator) in enumerate(operations):
            if at < skipped:
                pushes = None  # The next shape finds its own.
                continue
            if operator not in PATH:
                pushes = None
            if at == unpainted:
                operands, operator = [], b"n"
            if self.follows and operator in MARKED:
                continue
            if self.traceless and operator in (b"BDC", b"DP") and operands[0] != "/OC":
                operands, operator, changed = operands[:1], b"BMC" if operator == b"BDC" else b"MP", True
            if operator == b"q":
                saved.append(dict(state))
            elif operator == b"Q":
                if saved:
                    state = {**saved.pop(), "text": state["text"], "shift": state["shift"]}
            elif operator == b"cm":
                state["page"] = _times(tuple(map(float, operands)), state["page"])
            elif operator == b"BT":
                line = state["text"] = IDENTITY
                placed = True
            elif operator == b"Tf":
                font = fonts.get(operands[0])
                key = id(font.get_object()) if font is not None else None
                if key is not None and key not in self.fonts:
                    self.fonts[key] = _Font(font.get_object())
                    self.fonts[key].reference = fonts.raw_get(operands[0])
                state["font"], state["size"] = self.fonts.get(key), float(operands[1])
            elif operator in (b"Tc", b"Tw", b"Ts", b"TL", b"Tr"):
                state[{b"Tc": "letter", b"Tw": "word", b"Ts": "rise", b"TL": "leading", b"Tr": "mode"}[operator]] = float(operands[0])
            elif operator == b"Tz":
                state["stretch"] = float(operands[0]) / 100
            elif operator in (b"Tm", b"Td", b"TD", b"T*"):
                if operator == b"Tm":
                    line, placed = tuple(map(float, operands)), True
                    state["text"] = line
                elif operator == b"T*":
                    next_line(0, -state["leading"])
                else:
                    if operator == b"TD":
                        state["leading"] = -float(operands[1])
                    next_line(float(operands[0]), float(operands[1]))
                if self.pushes:
                    continue
            elif operator in (b"Tj", b"TJ", b"'", b'"'):
                if operator == b'"':
                    state["word"], state["letter"] = float(operands[0]), float(operands[1])
                    result += [([operands[0]], b"Tw"), ([operands[1]], b"Tc")]
                if operator in (b"'", b'"'):
                    next_line(0, -state["leading"])
                    if not self.pushes:
                        result.append(([], b"T*"))
                before = state["shift"]
                shown, differs = self._show(state, operands[0] if operator == b"TJ" else [operands[-1]], page)
                changed = changed or differs
                for shift, matrix, letters in shown:
                    if self.traceless and all(isinstance(part, FloatObject) for part in letters):
                        continue
                    if self.pushes and (placed or shift != before or self.traceless):
                        result.append(([FloatObject(f"{value:.6f}") for value in self._moved(matrix, _times(state["page"], page), shift)], b"Tm"))
                    placed, before = False, shift
                    result.append(([letters], b"TJ"))
                state["shift"] = before
                continue
            elif (self.pushes or self.marks or self.drop) and operator in PATH:
                place = _times(state["page"], page)
                if pushes is None:
                    whole = list(takewhile(lambda each: each[1] in PATH, islice(operations, at, None)))
                    points, end = [point for each in whole for point in self._points(*each)], at + len(whole)
                    pushes, clips = self._pushes_for(points, place), end < len(operations) and operations[end][1] in CLIP
                    end += clips
                    xs, ys = ([x * place[side] + y * place[side + 2] + place[side + 4] for x, y in points] or [0] for side in (0, 1))
                    gone = end < len(operations) and operations[end][1] in PAINT and (self._marks(points, place) or self.drop is not None and self.drop("shape", xs, ys))
                    if gone and not clips or clips and self.follows and not self.follows(ys):
                        skipped, changed = end + 1, True
                        continue
                    if gone:
                        unpainted, changed = end, True
                    split = None if clips or gone or end >= len(operations) or operations[end][1] not in PAINT else self._split(whole, points, place, operations[end][1])
                    if split:
                        result += split
                        skipped, changed = end + 1, True
                        continue
                path = self._path(operands, operator, place, pushes)
                if path:
                    result += path
                    changed = True
                    continue
            elif operator == b"sh" and self.drop and self.drop("shading", [], []):
                changed = True
                continue
            elif operator == b"INLINE IMAGE" or operator == b"Do" and operands[0] in forms:
                form = forms[operands[0]].get_object() if operator == b"Do" else {"/Subtype": "/Image"}
                if operator == b"Do" and form.get("/Subtype") == "/Image":
                    place = _times(state["page"], page)
                    self.seen.append((forms, operands[0], place))
                    # An emoji of ours belongs to the words around it.
                    if operands[0].startswith("/PKEditEmoji") and self._hit(*(sum(side) / 4 for side in self._corners(place))) is not None:
                        changed = True
                        continue
                if form.get("/Subtype") == "/Image" and self.drop and self.drop("picture", *self._corners(_times(state["page"], page))):
                    changed = True
                    continue
                if form.get("/Subtype") == "/Image":
                    other = self._other(forms, operands[0] if operator == b"Do" else None, _times(state["page"], page))
                    if other:
                        operands, changed = [other], True
                if form.get("/Subtype") == "/Image" and self.pushes:
                    place = _times(state["page"], page)
                    shift = self._picture_shift(place)
                    if shift:
                        result += [([], b"q"), ([FloatObject(f"{value:.6f}") for value in self._moved(IDENTITY, place, shift)], b"cm"), (operands, operator), ([], b"Q")]
                        changed = True
                        continue
                if form.get("/Subtype") == "/Form" and depth < MAX_DEPTH:
                    inner = {**state, "page": _times(tuple(map(float, form.get("/Matrix", IDENTITY))), state["page"])}
                    data = self.clean(form, form.get("/Resources", resources).get_object(), inner, page, depth + 1)
                    if data is not None:  # The form may be used elsewhere too, so this place gets its own copy.
                        copy = DecodedStreamObject()
                        copy.update({key: value for key, value in form.items() if key not in ("/Filter", "/DecodeParms", "/Length")})
                        left, bottom, right, top = map(float, form["/BBox"].get_object())
                        edge, within = [left, bottom, right - left, top - bottom], _times(inner["page"], page)
                        edges = self._path(edge, b"re", within, self._pushes_for(self._points(edge, b"re"), within))
                        if edges:  # Its edge moves with what is inside.
                            xs, ys = ([float(point[index]) for point, _ in edges[:4]] for index in (0, 1))
                            copy[NameObject("/BBox")] = ArrayObject(FloatObject(value) for value in (min(xs), min(ys), max(xs), max(ys)))
                        if self.follows and not self.follows([x * within[1] + y * within[3] + within[5] for x, y in self._points(edge, b"re")]):
                            copy[NameObject("/BBox")] = EVERYWHERE
                        copy.set_data(data)
                        name = unique_name(forms, "/PKEditForm")
                        forms[name] = self.writer._add_object(copy.flate_encode())
                        operands, changed = [name], True
            result.append((operands, operator))
        if not changed:
            return None
        content.operations = result
        return content.get_data()

    def place_links(self, page, links: list[dict], matrix: tuple) -> set[int]:
        """Put links where their words are now: one area for each line. Returns the links that need no other move."""
        done, annotations = set(), page.get("/Annots", ArrayObject()).get_object()
        for entry in list(annotations):
            annotation = entry.get_object()
            if annotation.get("/Subtype") != "/Link" or "/Rect" not in annotation:
                continue
            left, bottom, right, top = map(float, annotation["/Rect"].get_object())
            for link in links:
                x, y = _times((1, 0, 0, 1, *link["at"]), matrix)[4:]
                if max(abs(x - (left + right) / 2), abs(y - (bottom + top) / 2)) > 0.5:
                    continue
                annotation.pop("/QuadPoints", None)
                for index, area in enumerate(link["areas"]):
                    target = DictionaryObject(annotation) if index else annotation
                    (x0, y0), (x1, y1) = (_times((1, 0, 0, 1, area["x"] + across, area["y"] + down), matrix)[4:] for across, down in ((0, 0), (area["width"], area["height"])))
                    target[NameObject("/Rect")] = ArrayObject(FloatObject(f"{value:.3f}") for value in (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
                    done.add(id(target))
                    if index:
                        annotations.append(self.writer._add_object(target))
                if not link["areas"]:
                    annotations.remove(entry)
                break
        return done

    def move_links(self, page, matrix: tuple, placed: set[int]) -> None:
        """Links and form fields are kept apart from the page's drawing, and move along with it."""
        for annotation in page.get("/Annots", ArrayObject()).get_object():
            annotation = annotation.get_object()
            if "/Rect" not in annotation or id(annotation) in placed:
                continue
            left, bottom, right, top = map(float, annotation["/Rect"].get_object())
            place = _times((right - left, 0, 0, top - bottom, left, bottom), _inverse(matrix))
            shift = self._picture_shift(place)
            if shift:
                x, y = (after - before for after, before in zip(_times((1, 0, 0, 1, 0, shift), matrix)[4:], matrix[4:]))
                for name in ("/Rect", "/QuadPoints"):
                    if name in annotation:
                        annotation[NameObject(name)] = ArrayObject(FloatObject(float(value) + (y if index % 2 else x)) for index, value in enumerate(annotation[name].get_object()))


START = {"page": IDENTITY, "text": IDENTITY, "font": None, "size": 0.0, "letter": 0.0, "word": 0.0, "rise": 0.0, "leading": 0.0, "stretch": 1.0, "mode": 0, "shift": 0}


def in_box(box: dict) -> Callable[[str, list, list], bool]:
    """Whether something with these corners is the picture in this place, or part of what is there when that is an area the user drew."""
    if box["all"]:
        right, bottom = box["x"] + box["width"], box["y"] + box["height"]
        return lambda kind, xs, ys: bool(xs) and box["x"] <= min(xs) and max(xs) <= right and box["y"] <= min(ys) and max(ys) <= bottom
    return lambda kind, xs, ys: kind == "picture" and max(abs(min(xs) - box["x"]), abs(min(ys) - box["y"]), abs(max(xs) - box["x"] - box["width"]), abs(max(ys) - box["y"] - box["height"])) < 0.5


def copy_part(writer: PdfWriter, page, matrix: tuple, drop: Callable, follows: Callable):
    """What the page shows, without what is dropped, to be drawn in another place. Outlines that cut things to shape come along."""
    editor = _Editor(writer, [], [], [], [])
    editor.drop, editor.follows = drop, follows
    resources = page.get("/Resources", DictionaryObject()).get_object()
    data = editor.clean(page["/Contents"].get_object(), resources, dict(START), _inverse(matrix))
    copy = DecodedStreamObject()
    copy.set_data(data if data is not None else ContentStream(page["/Contents"].get_object(), writer).get_data())
    copy.update({
        NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"), NameObject("/BBox"): EVERYWHERE,
        # Its own lists, or the page's list of pictures would come to hold a picture that uses that same list.
        NameObject("/Resources"): DictionaryObject({name: DictionaryObject(each.get_object()) if isinstance(each.get_object(), DictionaryObject) else each for name, each in resources.items()}),
    })
    return writer._add_object(copy.flate_encode())


def find_pictures(writer: PdfWriter, drawing, matrix: tuple) -> list[tuple]:
    """The pictures of a drawing: the list each is in, its name there, and the matrix that puts it on the page as shown."""
    editor = _Editor(writer, [], [], [], [])
    editor.clean(drawing, drawing["/Resources"].get_object(), dict(START), _inverse(matrix))
    return editor.seen


def take_rest(writer: PdfWriter, page, matrix: tuple):
    """Take what was moved far down off the page, and return it as a drawing for another page, with the links and fields that go with it."""
    if "/Contents" not in page:
        return None, []
    far = lambda ys: min(ys, default=0) > FAR
    rest = copy_part(writer, page, matrix, lambda kind, xs, ys: not far(ys), far)
    editor = _Editor(writer, [], [], [], [])
    editor.drop = lambda kind, xs, ys: far(ys)
    data = editor.clean(page["/Contents"].get_object(), page.get("/Resources", DictionaryObject()).get_object(), dict(START), _inverse(matrix))
    if data is not None:
        stream = DecodedStreamObject()
        stream.set_data(data)
        page[NameObject("/Contents")] = writer._add_object(stream.flate_encode())
    entries = list(page.get("/Annots", ArrayObject()).get_object())
    moved = [entry for entry in entries if "/Rect" in entry.get_object() and _times((1, 0, 0, 1, *map(float, entry.get_object()["/Rect"].get_object()[:2])), _inverse(matrix))[5] > FAR]
    if moved:
        page[NameObject("/Annots")] = ArrayObject(entry for entry in entries if entry not in moved)
    return rest, moved


def give_annotations(page, entries: list, change: tuple) -> None:
    """Add links and fields of another page, each moved by a matrix."""
    for entry in entries:
        annotation = entry.get_object()
        for name in ("/Rect", "/QuadPoints"):
            if name in annotation:
                values = [float(value) for value in annotation[name].get_object()]
                annotation[NameObject(name)] = ArrayObject(FloatObject(f"{value:.3f}") for x, y in zip(values[::2], values[1::2]) for value in _times((1, 0, 0, 1, x, y), change)[4:])
        annotation[NameObject("/P")] = page.indirect_reference
    if entries:
        page[NameObject("/Annots")] = ArrayObject([*page.get("/Annots", ArrayObject()).get_object(), *entries])


def move_annotations(writer: PdfWriter, page, pushes: list[dict], matrix: tuple) -> None:
    _Editor(writer, [], pushes, [], []).move_links(page, matrix, set())


def edit_words(writer: PdfWriter, page, boxes: list[dict], pushes: list[dict], marks: list[dict], links: list[dict], samples: list[tuple], pictures: list[dict], matrix: tuple, unseen: list[dict] = [], apart: Callable | None = None) -> tuple[bool, dict]:
    """Take out the pictures and the words in the boxes with the marks drawn for them, put their links in place, and move what the pushes say (measured on the page as shown).
    What `apart` tells is left out too, to be drawn again on top. Unseen words are taken out where there are any: scans can have a hidden layer of words for searching.

    Returns False when some box had no words that could be found, and the font of the letter at each sample.
    """
    contents = page.get("/Contents")
    if contents is None:
        return not boxes, {}
    editor = _Editor(writer, boxes + unseen, pushes, marks, samples)
    if pictures or apart:
        taken = [*(in_box(box) for box in pictures), *([apart] if apart else [])]
        editor.drop = lambda kind, xs, ys: any(there(kind, xs, ys) for there in taken)
    data = editor.clean(contents.get_object(), page.get("/Resources", DictionaryObject()).get_object(), dict(START), _inverse(matrix))
    if not all(editor.found[:len(boxes)]):
        return False, {}
    if data is not None:
        stream = DecodedStreamObject()
        stream.set_data(data)
        page[NameObject("/Contents")] = writer._add_object(stream.flate_encode())
    placed = editor.place_links(page, links, matrix) if links else set()
    if pushes:
        editor.move_links(page, matrix, placed)
    return True, {sample: font for sample, (_, font) in editor.samples.items() if font is not None and font.known}
