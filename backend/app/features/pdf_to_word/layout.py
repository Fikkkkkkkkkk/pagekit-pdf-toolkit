"""Reconstruct editable Word layout from positioned PDF text fragments."""

from copy import deepcopy
from dataclasses import dataclass, field, replace
from math import ceil, floor, hypot
import re
import struct
import unicodedata

from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Length, Pt, RGBColor
from pypdf import mult
from pypdf._cmap import _parse_to_unicode  # private, but the same ToUnicode parser pypdf extracts text with

# Symbol and Wingdings bullets arrive as private-use characters that Word cannot display.
SYMBOL_BULLETS = str.maketrans({"\uf0b7": "•", "\uf0a7": "▪", "\uf06e": "■", "\uf0d8": "➢", "\uf076": "❖", "\uf0fc": "✓"})
BULLETS = "•▪■➢❖✓◦"
# [12], 1., multi-level section numbers such as 1.2 or 4.2.1.11, and bullets.
MARKER = r"\[\d+\]|\d+\.|\d+(?:\.\d+)+\.?|[•▪■➢❖✓◦]"
# A contents-page reference: a page number or a small roman numeral.
PAGE_REF = re.compile(r"\d{1,4}|(?i:x{0,3}(?:ix|iv|v?i{0,3}))")


@dataclass
class TextSpan:
    text: str
    x: float
    y: float  # Distance from the top of the PDF page, in points.
    baseline: float  # PDF y coordinate, measured from the bottom.
    size: float
    bold: bool
    italic: bool
    underline: bool
    font_name: str | None
    width: float
    leading_space: bool = False
    trailing_space: bool = False
    measured: bool = False  # width comes from the font's glyph widths, not an estimate
    color: str | None = None  # RRGGBB fill colour; None is black.
    rtl: bool = False  # Right-to-left text already in reading order.
    rotation: int = 0  # 90: reads bottom to top; 270: reads top to bottom (as on a book spine).
    column_start: str = ""  # The run of spaces that lined this text up in a column: a tab if the column repeats, else kept.
    light_color: str | None = None  # A near-white colour dropped because no picture lies behind; restored over drawn art.
    # Natural width of text in this span's font at Word's size (half points), from the font's glyph widths; None if unknown.
    measure: object = field(default=None, compare=False, repr=False)
    # (PNG stream, width, height, depth below the baseline) in points: shown instead of text with no real letters.
    image: object = field(default=None, compare=False, repr=False)


@dataclass
class TextLine:
    spans: list[TextSpan]
    marker_text: str | None = None
    marker_body_x: float | None = None
    right: float | None = None  # Exact end of the line's text, when the font metrics allow it.
    page_ref: TextSpan | None = None  # A far-right page number, as in a table of contents.
    table: "TableGrid | None" = None  # Set when this "line" stands for a ruled table.
    rotation: int = 0  # Sideways text; its one span's x and y are then the top-left of its box.
    tab_stops: list[float] | None = None  # Starts of further text on the same row, reached with a tab.

    @property
    def x(self) -> float:
        return min(span.x for span in self.spans)

    @property
    def x_end(self) -> float:
        return max(span.x + span.width for span in self.spans)

    @property
    def y(self) -> float:
        return min(span.y for span in self.spans)

    @property
    def size(self) -> float:
        return max(span.size for span in self.spans)

    @property
    def bold(self) -> bool:
        return all(span.bold for span in self.spans)


@dataclass
class TableGrid:
    xs: list[float]  # Column borders, from the page's left edge.
    tops: list[float]  # Row borders, from the page's top edge.
    cells: list[list[list[TextLine]]]
    open: bool = False  # Only horizontal rules, as in academic tables: no side or column borders.


def _clean_text(value: str) -> str:
    return "".join(
        char for char in value
        if char in "\t\n\r" or 32 <= ord(char) <= 0xD7FF or 0xE000 <= ord(char) <= 0xFFFD or 0x10000 <= ord(char) <= 0x10FFFF
    )


def _font_style(font) -> tuple[bool, bool, bool, str | None]:
    base = str(font.get("/BaseFont", "")) if font else ""
    base = base.split("+")[-1].lstrip("/")
    lower = base.lower()
    descriptor = font.get("/FontDescriptor") if font else None
    if descriptor is not None and hasattr(descriptor, "get_object"):
        descriptor = descriptor.get_object()
    weight = int(descriptor.get("/FontWeight", 0)) if descriptor else 0
    bold = any(word in lower for word in ("bold", "black", "semibold", "demi")) or weight >= 600
    italic = "italic" in lower or "oblique" in lower
    underline = "underline" in lower
    key = re.split(r"[,-]", base)[0].lower().replace(" ", "")
    key = OFFICE_FONTS.get(key) or OFFICE_FONTS.get(re.sub(r"(psmt|mt|ps)$", "", key))
    flags = int(descriptor.get("/Flags", 0)) if descriptor else 0
    if key:
        family = key
    elif "helvetica" in lower or "arial" in lower:
        family = "Arial Narrow" if "narrow" in lower else "Arial"
    elif "times" in lower:
        family = "Times New Roman"
    elif "courier" in lower or flags & 1:  # FixedPitch
        family = "Courier New"
    elif not base:
        family = None
    # A font Word users rarely have (Gotham, Bebas Neue): the closest common font of the same kind, not Word's default serif.
    elif any(word in lower for word in ("narrow", "cond", "compressed", "bebas")):
        family = "Arial Narrow"
    elif flags & 2 or any(word in lower for word in ("roman", "serif", "garamond", "minion", "antiqua", "bodoni", "caslon")) and "sans" not in lower:
        family = "Times New Roman"
    else:
        family = "Arial"
    return bold, italic, underline, family


# Fonts installed with Windows or Office, by their PDF name without spaces or style.
OFFICE_FONTS = {name.replace(" ", "").lower(): name for name in (
    "Arial Narrow", "Arial Black", "Calibri", "Calibri Light", "Cambria", "Candara", "Consolas", "Constantia", "Corbel",
    "Georgia", "Verdana", "Tahoma", "Trebuchet MS", "Segoe UI", "Century Gothic", "Garamond", "Book Antiqua",
    "Bookman Old Style", "Palatino Linotype", "Gill Sans MT", "Franklin Gothic Medium", "Lucida Sans", "Comic Sans MS",
    "Impact", "Century", "Times New Roman", "Courier New", "Traditional Arabic", "Simplified Arabic", "Arabic Typesetting",
    "Sakkal Majalla", "Aldhabi", "Andalus", "Microsoft Sans Serif",
)}


def _estimated_width(text: str, size: float, font) -> float:
    widths = font.get("/Widths") if font else None
    first_char = int(font.get("/FirstChar", 0)) if font else 0
    if widths:
        try:
            return sum(float(widths[ord(char) - first_char]) if first_char <= ord(char) < first_char + len(widths) else 500 for char in text) * size / 1000
        except (IndexError, TypeError, ValueError):
            pass
    units = sum(0.25 if char in " ilI.,:;!'" else 0.8 if char in "MW@%" else 0.55 for char in text)
    return max(1.0, units * size)


def _column_pieces(span: TextSpan, font, gap_starts: list[float] | None = None) -> list[TextSpan]:
    """Runs of spaces that line text up in columns (as in a list of abbreviations) split it into pieces, later reached with tabs.
    gap_starts: where text resumes after each wide gap, from the drawing operations; used when there is one per piece."""
    gaps = list(re.finditer(r"(?<=\S)\s{3,}(?=\S)", span.text))
    if not gaps or span.rotation:
        return [span]
    starts = [0] + [match.end() for match in gaps]
    pieces = []
    for index, start in enumerate(starts):
        text = span.text[start:gaps[index].start()] if index < len(gaps) else span.text[start:]
        pieces.append(replace(
            span, text=text, x=span.x if not start else gap_starts[index - 1] if gap_starts and len(gap_starts) == len(gaps) else span.x + _estimated_width(span.text[:start], span.size, font), width=_estimated_width(text, span.size, font),
            leading_space=span.leading_space and index == 0, trailing_space=span.trailing_space and index == len(gaps),
            column_start=gaps[index - 1].group() if index else "",
        ))
    return pieces


def _number(value) -> float:
    return float(value.get_object() if hasattr(value, "get_object") else value)


def _space_codes(font) -> set[int]:
    """Two-byte codes that the font's ToUnicode map turns into a space."""
    stream = font.get("/ToUnicode")
    try:
        data = stream.get_object().get_data().decode("latin-1") if stream is not None else ""
    except Exception:
        return set()
    codes: set[int] = set()
    # Read entries in order, one line at a time, so a code is never paired with the next entry's code.
    for block in re.findall(r"beginbfchar(.*?)endbfchar", data, re.S):
        for line in block.splitlines():
            codes.update(int(code, 16) for code, target in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", line) if int(target, 16) == 0x20)
    for block in re.findall(r"beginbfrange(.*?)endbfrange", data, re.S):
        for line in block.splitlines():
            entry = re.fullmatch(r"\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*", line)
            if entry:
                low, high, target = (int(value, 16) for value in entry.groups())
                if target <= 0x20 <= target + high - low:
                    codes.add(low + 0x20 - target)
    return codes


def _glyph_widths(font) -> tuple[dict[int, float], float, bool, set[int]] | None:
    """Glyph widths by character code, the default width, whether codes are two bytes, and the space codes."""
    if font is None:
        return None
    if font.get("/Subtype") != "/Type0":
        if "/Widths" not in font:
            return None
        first = int(_number(font.get("/FirstChar", 0)))
        return {first + index: _number(width) for index, width in enumerate(font["/Widths"])}, 0.0, False, {32, 160}
    if font.get("/Encoding") not in ("/Identity-H", "/Identity-V"):
        return None
    descendant = font["/DescendantFonts"][0].get_object()
    widths: dict[int, float] = {}
    entries = list(descendant.get("/W", []))
    index = 0
    while index + 1 < len(entries):
        start, following = int(_number(entries[index])), entries[index + 1].get_object() if hasattr(entries[index + 1], "get_object") else entries[index + 1]
        if isinstance(following, list):
            widths.update({start + offset: _number(width) for offset, width in enumerate(following)})
            index += 2
        elif index + 2 < len(entries):
            widths.update({code: _number(entries[index + 2]) for code in range(start, int(_number(following)) + 1)})
            index += 3
        else:
            break
    return widths, _number(descendant.get("/DW", 1000)), True, _space_codes(font)


def _character_widths(font) -> tuple[dict[str, float], float] | None:
    """Glyph widths (per 1000 em) by Unicode character, through the font's ToUnicode map; None when unknown."""
    metrics = _glyph_widths(font)
    if metrics is None:
        return None
    widths, default, two_byte, _ = metrics
    if not two_byte:
        first = int(_number(font.get("/FirstChar", 0)))
        return {chr(code): width for code, width in widths.items() if code >= first}, 500.0
    if "/ToUnicode" not in font:
        return None
    mapping, _ = _parse_to_unicode(font)
    found = {value: widths.get(ord(key), default) for key, value in mapping.items() if isinstance(key, str) and len(key) == 1 and isinstance(value, str) and len(value) == 1}
    return (found, default) if found else None


X_HEIGHT_LETTERS = "mnrvwxz"  # Plain x-height letters: the reference a glyph's accents are measured against.


def _drawn_accents(font) -> dict[int, str]:
    """Accented letters a font draws but maps to plain letters (a transliteration font whose "a" is drawn as "ā").
    Found from the embedded TrueType outlines: a vowel reaching well above the x-height has a macron;
    a letter without a descender reaching below the baseline has a dot below. Returns {plain char code: accented}."""
    if font is None or font.get("/Subtype") != "/Type0" or "/ToUnicode" not in font or font.get("/Encoding") != "/Identity-H":
        return {}
    descendant = font["/DescendantFonts"][0].get_object()
    if descendant.get("/CIDToGIDMap", "/Identity") != "/Identity":
        return {}
    file = descendant["/FontDescriptor"].get_object().get("/FontFile2")
    if file is None:
        return {}
    data = file.get_object().get_data()
    tables = {data[12 + 16 * i:16 + 16 * i]: struct.unpack(">II", data[20 + 16 * i:28 + 16 * i]) for i in range(struct.unpack(">H", data[4:6])[0])}
    head, loca, glyf, maxp = (tables[name][0] for name in (b"head", b"loca", b"glyf", b"maxp"))
    units, short = struct.unpack(">H", data[head + 18:head + 20])[0], struct.unpack(">h", data[head + 50:head + 52])[0] == 0
    count = struct.unpack(">H", data[maxp + 4:maxp + 6])[0]
    offsets = [struct.unpack(">H", data[loca + 2 * i:loca + 2 * i + 2])[0] * 2 if short else struct.unpack(">I", data[loca + 4 * i:loca + 4 * i + 4])[0] for i in range(count + 1)]
    mapping, _ = _parse_to_unicode(font)
    boxes: dict[str, tuple[int, int, int]] = {}  # letter: (glyph, yMin, yMax)
    shared = {value for value in mapping.values() if isinstance(value, str) and list(mapping.values()).count(value) > 1}
    for key, value in mapping.items():
        if isinstance(key, str) and len(key) == 1 and isinstance(value, str) and len(value) == 1 and value.isascii() and value.islower() and value not in shared:
            glyph = ord(key)
            if glyph < count and offsets[glyph + 1] > offsets[glyph]:
                _, _, y_min, _, y_max = struct.unpack(">hhhhh", data[glyf + offsets[glyph]:glyf + offsets[glyph] + 10])
                boxes[value] = (glyph, y_min, y_max)
    references = sorted(y_max for letter, (_, _, y_max) in boxes.items() if letter in X_HEIGHT_LETTERS)
    if not references:
        return {}  # Nothing plain to compare with: leave the text as the PDF maps it.
    x_height = references[len(references) // 2]
    accents = {}
    for letter, (glyph, y_min, y_max) in boxes.items():
        mark = ""
        if letter in "aeou" and y_max > x_height * 1.2 or letter == "i" and y_max > x_height * 1.65:
            mark = "\u0304"  # macron
        elif letter not in "gjpqy" and y_min < -0.1 * units:
            mark = "\u0323"  # dot below
        if mark and len(composed := unicodedata.normalize("NFC", letter + mark)) == 1:
            accents[ord(letter)] = composed
    return accents


def _text_advance(pieces, state: dict) -> tuple[float, float] | None:
    """Pen advance of one Tj/TJ operation in text space, and where its last non-space glyph ends."""
    metrics = state["metrics"]
    if metrics is None:
        return None
    widths, default, two_byte, spaces = metrics
    size, total, visible = state["size"], 0.0, 0.0
    for piece in pieces:
        if isinstance(piece, (int, float)):
            total -= float(piece) / 1000 * size
            continue
        data = piece.get_original_bytes() if hasattr(piece, "get_original_bytes") else piece if isinstance(piece, bytes) else None
        if data is None:
            return None
        codes = [data[i] << 8 | data[i + 1] for i in range(0, len(data) - 1, 2)] if two_byte else list(data)
        for code in codes:
            total += widths.get(code, default) / 1000 * size + state["Tc"] + (state["Tw"] if code == 32 and not two_byte else 0)
            if code not in spaces:
                visible = total
    return total * state["Tz"], visible * state["Tz"]


def _run_codes(pieces, state: dict) -> tuple[int, bool, bool] | None:
    """Number of character codes one Tj/TJ shows, and whether it starts and ends with a space code."""
    metrics = state["metrics"]
    if metrics is None:
        return None
    _, _, two_byte, spaces = metrics
    codes: list[int] = []
    for piece in pieces:
        if isinstance(piece, (int, float)):
            continue
        data = piece.get_original_bytes() if hasattr(piece, "get_original_bytes") else piece if isinstance(piece, bytes) else None
        if data is None:
            return None
        codes += [data[i] << 8 | data[i + 1] for i in range(0, len(data) - 1, 2)] if two_byte else list(data)
    return (len(codes), codes[0] in spaces, codes[-1] in spaces) if codes else None


def _drop_invented_spaces(text: str, runs: list[tuple]) -> str:
    """Remove the spaces pypdf inserts between text-show runs whose glyphs touch, as in 'Huk uman'.

    Each run is (baseline, start, pen end, code count, starts with space, ends with space, size). The text is left
    unchanged unless its characters line up exactly with the runs' codes.
    """
    body = text.rstrip("\n")
    if len(runs) < 2 or any(run[3] is None for run in runs):
        return text
    out, position = [], 0
    for index, run in enumerate(runs):
        if position + run[3] > len(body):
            return text
        out.append(body[position:position + run[3]])
        position += run[3]
        following = runs[index + 1] if index + 1 < len(runs) else None
        if following is not None and position < len(body) and body[position] == " " and not following[4] and not run[5]:
            position += 1
            touching = abs(following[0] - run[0]) <= 0.5 and -0.5 * run[6] <= following[1] - run[2] <= 0.1 * run[6]
            if not touching:
                out.append(" ")
    return "".join(out) + text[len(body):] if position == len(body) else text


def _resources(value) -> dict:
    value = value.get_object() if value is not None else None
    return value if value is not None else {}


def _fill_color(operator: bytes, operands) -> tuple[float, float, float] | bool:
    """RGB fill colour (0-1) set by a colour operator; False when the operator sets no plain colour."""
    try:
        values = [float(value) for value in operands]
    except (TypeError, ValueError):
        return False  # A pattern or named colour.
    if operator in (b"sc", b"scn"):
        operator = {1: b"g", 3: b"rg", 4: b"k"}.get(len(values), b"")
    if operator == b"g" and len(values) == 1:
        return values[0], values[0], values[0]
    if operator == b"rg" and len(values) == 3:
        return values[0], values[1], values[2]
    if operator == b"k" and len(values) == 4:
        c, m, y, k = values
        return (1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k)
    return False


def _rotation(matrix) -> int:
    """90 or 270 for text drawn sideways, else 0."""
    a, b = float(matrix[0]), float(matrix[1])
    return 0 if abs(b) <= abs(a) else 90 if b > 0 else 270


def _hex_color(rgb: tuple[float, float, float] | None) -> str | None:
    if rgb is None:
        return None
    value = "".join(f"{round(min(max(part, 0), 1) * 255):02X}" for part in rgb)
    return None if value == "000000" else value


def _box_bounds(matrix, x0: float, y0: float, x1: float, y1: float) -> tuple[float, float, float, float]:
    corners = [_transform_point(x, y, matrix) for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
    return min(c[0] for c in corners), min(c[1] for c in corners), max(c[0] for c in corners), max(c[1] for c in corners)


def _intersect_box(first, second):
    if second is None:
        return first
    return max(first[0], second[0]), max(first[1], second[1]), min(first[2], second[2]), min(first[3], second[3])


def _transform_point(x: float, y: float, matrix) -> tuple[float, float]:
    return (matrix[0] * x + matrix[2] * y + matrix[4], matrix[1] * x + matrix[3] * y + matrix[5])


def extract_lines(page) -> tuple[list[TextLine], bool]:
    """Collect positioned fragments and nearby drawn horizontal underlines."""
    spans: list[TextSpan] = []
    text_positions: list[tuple[float, float]] = []
    strokes: list[tuple[float, float, float]] = []
    pending: list[tuple[float, float, float]] = []
    vertical: list[tuple[float, float, float]] = []  # (x, bottom, top) of drawn vertical rules
    vpending: list[tuple[float, float, float]] = []
    boxes: list[tuple[float, float, float, float]] = []  # Rectangles whose edges count only if stroked.
    last_point: tuple[float, float] | None = None
    path_box: list[float] = []  # Bounds of the path drawn since the last moveto (m).
    last_text_position: tuple[float, float] | None = None
    had_text_fragments = False
    run_ends: list[tuple[float, float, float]] = []  # (distance from top, start x, end x)
    runs: list[tuple] = []  # Text-show runs not yet flushed by pypdf, for _drop_invented_spaces.
    character_widths: dict[int, tuple] = {}
    state = {"metrics": None, "size": 0.0, "Tc": 0.0, "Tw": 0.0, "Tz": 1.0, "tm": None, "advance": 0.0}
    # pypdf restarts each form XObject at an identity matrix, so track the form's real
    # placement (base), its resources, and the visible area (clip) ourselves.
    ctx = {"base": [1, 0, 0, 1, 0, 0], "resources": _resources(page.get("/Resources")), "clip": None, "text_clip": None, "path": [], "saved": [], "pending": None, "first": None, "fill": None, "text_fill": False}
    images: list[tuple[float, float, float, float]] = []
    forms: list[dict | None] = []
    crop = page.cropbox
    crop_left, crop_bottom = float(crop.left), float(crop.bottom)
    crop_right, crop_top = float(crop.right), float(crop.top)
    page_height = crop_top - crop_bottom

    def visit_text(text, cm, tm, font, font_size):
        nonlocal had_text_fragments
        # Where this flushed text really starts: pypdf keeps the position of the last Td/Tm,
        # so text drawn after an earlier Tj on the same line would otherwise land too far left.
        first, ctx["first"] = ctx["first"], None
        # pypdf flushes text later, possibly after the next colour change: use the colour of the first show.
        fill, ctx["text_fill"] = ctx["text_fill"], False
        fill = ctx["fill"] if fill is False else fill
        local = mult(tm, cm)
        matrix = mult(local, ctx["base"])
        x, baseline = float(matrix[4]), float(matrix[5])
        mine = [run for run in runs if abs(run[0] - baseline) <= 0.5]
        runs[:] = [run for run in runs if abs(run[0] - baseline) > 0.5][-50:]
        if font is not None and id(font) not in character_widths:
            try:
                accents = _drawn_accents(font)
            except (AttributeError, IndexError, KeyError, TypeError, ValueError, struct.error):
                accents = {}
            try:
                glyphs = _character_widths(font)
            except (AttributeError, IndexError, KeyError, TypeError, ValueError):
                glyphs = None
            if glyphs is not None and accents:
                glyphs = ({**glyphs[0], **{accented: glyphs[0].get(chr(plain), glyphs[1]) for plain, accented in accents.items()}}, glyphs[1])
            character_widths[id(font)] = (font, glyphs, accents)  # The font is kept so its id stays unique.
        if font is not None and character_widths[id(font)][2]:
            text = text.translate(character_widths[id(font)][2])  # One character for one: run lengths stay valid.
        raw = _clean_text(_drop_invented_spaces(text, mine)).translate(SYMBOL_BULLETS)
        cleaned = raw.strip()
        if not cleaned:
            return
        had_text_fragments = True
        # pypdf can emit a same-baseline fragment at (0, 0) even though its
        # preceding text-show operator has a valid text matrix.
        if local[4] == 0 and local[5] == 0 and last_text_position is not None:
            x, baseline = last_text_position
        if first is not None and abs(first[1] - baseline) <= 0.5:
            x = first[0]
        last_end, ctx["last_end"] = ctx.get("last_end"), None
        if first is None and not mine and last_end is not None and abs(last_end[0] - baseline) <= 0.5 and last_end[1] == tuple(matrix):
            x = last_end[2]  # pypdf split one text show into pieces: this one continues where the previous piece ended.
        scale = hypot(float(matrix[0]), float(matrix[1])) or 1.0
        size = max(1.0, float(font_size) * scale)
        visible = next((run for run in mine if run[3] is not None and not run[4]), None) if raw[:1].isspace() else None
        if visible is not None and [float(value) for value in ctx["base"]] == [1, 0, 0, 1, 0, 0] and visible[1] - x > size:
            x = visible[1]  # A space drawn where the last text ended, then a jump: the text starts at its first letter.
        bold, italic, underline, family = _font_style(font)
        if font is not None and character_widths[id(font)][2] and state.get("family"):
            family = state["family"]  # A companion font of accented letters takes the surrounding text's font.
        elif family:
            state["family"] = family
        glyphs = character_widths[id(font)][1] if font is not None else None
        if glyphs is not None:
            # The font's own glyph widths (with text-state spacing), far closer than an estimate where runs cannot be matched.
            width = (sum(glyphs[0].get(char, glyphs[1]) for char in cleaned) * size / 1000 + (state["Tc"] * len(cleaned) + state["Tw"] * cleaned.count(" ")) * scale) * state["Tz"]
        else:
            width = _estimated_width(cleaned, size, font)
        space = (glyphs[0].get(" ", glyphs[1]) * size / 1000 + (state["Tc"] + state["Tw"]) * scale) * state["Tz"] if glyphs is not None else size * 0.25
        ctx["last_end"] = (baseline, tuple(matrix), x + width + (space if raw[-1:].isspace() else 0))
        clip = ctx["text_clip"]
        if clip is not None and not (clip[0] - 1 <= x + width / 2 <= clip[2] + 1 and clip[1] - 1 <= baseline + size * 0.3 <= clip[3] + 1):
            return  # Cropped away in the PDF, as on a scaled sample page whose own header is hidden.
        # Some PDFs retain selectable text beyond the displayed page. Word must
        # only receive fragments that intersect the PDF's visible crop area.
        if x + width <= crop_left or x >= crop_right or baseline + size <= crop_bottom or baseline - size * 0.25 >= crop_top:
            return
        measure = None
        if glyphs is not None:
            word_size = min(max(round(size * 2) / 2, 6), 72)  # Word stores sizes in half points.
            measure = lambda value, word_size=word_size, glyphs=glyphs: sum(glyphs[0].get(char, glyphs[1]) for char in value) * word_size / 1000  # noqa: E731
        gap_starts, visible_end = [], None
        if [float(value) for value in ctx["base"]] == [1, 0, 0, 1, 0, 0]:  # Run positions ignore a form's placement.
            for run in mine:
                if run[3] is None or run[4]:
                    continue  # Unmeasured, or starts with a space.
                if visible_end is not None and run[1] - visible_end > size * 2:
                    gap_starts.append(run[1] - crop_left)
                visible_end = run[2]
        spans.extend(_column_pieces(TextSpan(cleaned, x - crop_left, crop_top - baseline, baseline - crop_bottom, size, bold, italic, underline, family, width, raw[0].isspace(), raw[-1].isspace(), measured=glyphs is not None, color=_hex_color(fill), rotation=_rotation(matrix), measure=measure), font, gap_starts))

    def visit_operator(operator, operands, cm, _tm):
        nonlocal last_point, last_text_position
        if ctx["pending"] is not None:
            # First operator inside a form: the outer text has been flushed, so switch to the form's space.
            ctx.update(ctx["pending"])
            ctx["pending"] = None
        cm = mult(cm, ctx["base"])
        if operator == b"Do" and operands:
            xobjects = ctx["resources"].get("/XObject")
            xobject = xobjects.get_object().get(operands[0]) if xobjects is not None else None
            xobject = xobject.get_object() if xobject is not None else None
            if xobject is not None and xobject.get("/Subtype") == "/Form":
                base = mult([float(value) for value in xobject.get("/Matrix", [1, 0, 0, 1, 0, 0])], cm)
                box = xobject.get("/BBox")
                clip = _intersect_box(_box_bounds(base, *(float(value) for value in box)), ctx["clip"]) if box is not None else ctx["clip"]
                forms.append({key: ctx[key] for key in ("base", "resources", "clip", "saved", "fill")})
                ctx["pending"] = {"base": base, "resources": _resources(xobject.get("/Resources")) or ctx["resources"], "clip": clip, "saved": []}
            else:
                forms.append(None)
                if xobject is not None and xobject.get("/Subtype") == "/Image":
                    images.append(_box_bounds(cm, 0, 0, 1, 1))
        elif operator == b"q":
            ctx["saved"].append((ctx["clip"], ctx["fill"]))
        elif operator == b"Q" and ctx["saved"]:
            ctx["clip"], ctx["fill"] = ctx["saved"].pop()
        elif operator in (b"g", b"rg", b"k", b"sc", b"scn"):
            color = _fill_color(operator, operands)
            if color is not False:
                ctx["fill"] = color
        elif operator in (b"m", b"l", b"c", b"v", b"y") and len(operands) >= 2:
            ctx["path"].append(_transform_point(float(operands[-2]), float(operands[-1]), cm))
        elif operator == b"re" and len(operands) >= 4:
            x, y, width, height = map(float, operands[:4])
            ctx["path"] += [_transform_point(x, y, cm), _transform_point(x + width, y + height, cm), _transform_point(x, y + height, cm), _transform_point(x + width, y, cm)]
        elif operator in (b"W", b"W*") and ctx["path"]:
            xs, ys = [point[0] for point in ctx["path"]], [point[1] for point in ctx["path"]]
            ctx["clip"] = _intersect_box((min(xs), min(ys), max(xs), max(ys)), ctx["clip"])
        if operator in (b"S", b"s", b"f", b"F", b"f*", b"B", b"b", b"B*", b"b*", b"n"):
            ctx["path"] = []
        if operator in (b"Tj", b"TJ", b"'", b'"'):
            ctx["text_clip"] = ctx["clip"]
            if ctx["text_fill"] is False:
                ctx["text_fill"] = ctx["fill"]
        if operator == b"Tf" and len(operands) >= 2:
            fonts = ctx["resources"].get("/Font")
            font = fonts.get_object().get(operands[0]) if fonts is not None else None
            try:
                state["metrics"] = _glyph_widths(font.get_object() if font is not None else None)
            except (AttributeError, IndexError, KeyError, TypeError, ValueError):
                state["metrics"] = None
            state["size"] = float(operands[1])
        elif operator in (b"Tc", b"Tw") and operands:
            state[operator.decode()] = float(operands[0])
        elif operator == b"Tz" and operands:
            state["Tz"] = float(operands[0]) / 100
        elif operator == b"BT":
            state["tm"] = None  # A new text object starts at its own matrix, not after the last one's text.
        if operator in (b"Tj", b"TJ"):
            matrix = mult(_tm, cm)
            pieces = operands[0] if operands else []
            measured = _text_advance(pieces if isinstance(pieces, (list, tuple)) else [pieces], state)
            # pypdf reports the matrix set by the last Td/Tm; text shown since then has moved the pen further.
            offset = state["advance"] if state["tm"] == tuple(_tm) else 0.0
            state["tm"], state["advance"] = tuple(_tm), offset + (measured[0] if measured else 0.0)
            if ctx["first"] is None and float(matrix[1]) == 0 and float(matrix[2]) == 0:
                ctx["first"] = (float(matrix[4]) + offset * float(matrix[0]), float(matrix[5]))
            if measured is not None and measured[1] > 0 and float(matrix[1]) == 0 and float(matrix[2]) == 0:
                start = float(matrix[4]) + offset * float(matrix[0]) - crop_left
                run_ends.append((crop_top - float(matrix[5]), start, start + measured[1] * float(matrix[0])))
            codes = _run_codes(pieces if isinstance(pieces, (list, tuple)) else [pieces], state)
            pen_start = float(matrix[4]) + offset * float(matrix[0])
            runs.append((float(matrix[5]), pen_start, pen_start + (measured[0] * float(matrix[0]) if measured else 0.0), codes[0] if codes and measured else None, bool(codes and codes[1]), bool(codes and codes[2]), state["size"] * hypot(float(matrix[0]), float(matrix[1]))))
        if operator in (b"Tj", b"TJ", b"'", b'"'):
            matrix = mult(_tm, cm)
            last_text_position = float(matrix[4]), float(matrix[5])
            pieces = operands[0] if operands else []
            if not isinstance(pieces, (list, tuple)):
                pieces = [pieces]
            if any(isinstance(piece, bytes) and piece.strip(b"\x00 \t\r\n") for piece in pieces):
                text_positions.append((last_text_position[0] - crop_left, crop_top - last_text_position[1]))
        if operator == b"m" and len(operands) >= 2:
            last_point = _transform_point(float(operands[0]), float(operands[1]), cm)
            pending.clear()
            path_box[:] = [last_point[0], last_point[0], last_point[1], last_point[1]]
        elif operator == b"l" and len(operands) >= 2 and last_point is not None:
            current = _transform_point(float(operands[0]), float(operands[1]), cm)
            if path_box:
                path_box[:] = [min(path_box[0], current[0]), max(path_box[1], current[0]), min(path_box[2], current[1]), max(path_box[3], current[1])]
            if abs(last_point[1] - current[1]) <= 1.5 and abs(last_point[0] - current[0]) >= 3:
                pending.append((min(last_point[0], current[0]) - crop_left, max(last_point[0], current[0]) - crop_left, current[1] - crop_bottom))
            elif abs(last_point[0] - current[0]) <= 1.5 and abs(last_point[1] - current[1]) >= 3:
                vpending.append((current[0] - crop_left, min(last_point[1], current[1]) - crop_bottom, max(last_point[1], current[1]) - crop_bottom))
            last_point = current
        elif operator == b"re" and len(operands) >= 4:
            x, y, width, height = map(float, operands[:4])
            start = _transform_point(x, y, cm)
            end = _transform_point(x + width, y + height, cm)
            x0, x1 = sorted((start[0] - crop_left, end[0] - crop_left))
            y0, y1 = sorted((start[1] - crop_bottom, end[1] - crop_bottom))
            if y1 - y0 <= 2.5 and x1 - x0 >= 3:
                pending.append((x0, x1, y0))
            elif x1 - x0 <= 2.5 and y1 - y0 >= 3:
                vpending.append((x0, y0, y1))
            elif x1 - x0 >= 3 and y1 - y0 >= 3:
                boxes.append((x0, x1, y0, y1))
        elif operator in (b"S", b"s", b"f", b"F", b"f*", b"B", b"b", b"B*", b"b*", b"n"):
            filled_only = operator in (b"f", b"F", b"f*")
            fill = ctx["fill"] if isinstance(ctx["fill"], tuple) else None
            if filled_only and fill is not None and min(fill) >= 0.88:
                pass  # A white fill (a cell background) draws no visible rule.
            elif filled_only and path_box and path_box[3] - path_box[2] > 2.5 and path_box[1] - path_box[0] > 2.5:
                pass  # The edges of a filled box are not rules; only a thin filled bar is.
            elif operator != b"n":
                strokes.extend(pending)
                vertical.extend(vpending)
            path_box.clear()
            if operator in (b"S", b"s", b"B", b"b", b"B*", b"b*"):
                for x0, x1, y0, y1 in boxes:
                    strokes.extend(((x0, x1, y0), (x0, x1, y1)))
                    vertical.extend(((x0, y0, y1), (x1, y0, y1)))
            pending.clear()
            vpending.clear()
            boxes.clear()
            last_point = None

    def after_operator(operator, operands, cm, _tm):
        if operator == b"Do" and operands and forms:
            outer = forms.pop()
            if outer is not None:
                ctx["pending"] = None  # A form with no operators never switched.
                ctx.update(outer)

    page.extract_text(visitor_text=visit_text, visitor_operand_before=visit_operator, visitor_operand_after=after_operator)
    spans = _apply_annotations(page, spans, crop_left, crop_top)
    for span in spans:
        # Near-white text stays white only over a picture; the converter restores it over drawn art (see light_color).
        if span.color and min(int(span.color[index:index + 2], 16) for index in (0, 2, 4)) >= 0xE0 and not any(
            box[0] - 1 <= span.x + crop_left and span.x + crop_left + span.width <= box[2] + 1
            and box[1] - 1 <= span.baseline + float(crop.bottom) - span.size * 0.2 and span.baseline + float(crop.bottom) + span.size * 0.8 <= box[3] + 1
            for box in images
        ):
            span.light_color, span.color = span.color, None
    rotated_lines = _rotated_lines([span for span in spans if span.rotation])
    spans = _join_arabic_marks([span for span in spans if not span.rotation])
    page_width = float(crop.width)
    table_lines: list[TextLine] = []
    for grid, grid_spans, grid_strokes in _find_tables(strokes, vertical, spans, page_height, page_width):
        table_lines.append(TextLine(sorted(grid_spans, key=lambda span: (span.y, span.x)), table=grid))
        spans = [span for span in spans if not any(span is taken for taken in grid_spans)]
        strokes = [stroke for stroke in strokes if not any(stroke is used for used in grid_strokes)]
    for grid, grid_spans, grid_strokes in _find_open_tables(strokes, spans, page_height, page_width):
        table_lines.append(TextLine(sorted(grid_spans, key=lambda span: (span.y, span.x)), table=grid))
        spans = [span for span in spans if not any(span is taken for taken in grid_spans)]
        strokes = [stroke for stroke in strokes if not any(stroke is used for used in grid_strokes)]
    for span in spans:
        if any(
            0.5 <= span.baseline - stroke_y <= 5
            and max(0, min(span.x + span.width, end) - max(span.x, start)) >= min(span.width, end - start) * 0.5
            for start, end, stroke_y in strokes
        ):
            span.underline = True

    lines = _group_lines(spans, page_width)
    for line in lines:
        ordered = sorted(line.spans, key=lambda span: span.x)
        for index, span in enumerate(ordered):
            # The last fragment only owns runs that start within its own (estimated) extent, not a far-right neighbour line's.
            limit = ordered[index + 1].x - 0.5 if index + 1 < len(ordered) else span.x + span.width * 1.3 + span.size
            ends = [end for y, start, end in run_ends if abs(y - span.y) <= max(1.5, span.size * 0.15) and span.x - 0.5 <= start < limit]
            if ends and max(ends) > span.x:
                span.width, span.measured = max(ends) - span.x, True
        _unreverse_neutrals(line)
        _arabic_reading_order(line)
        ends = [end for y, start, end in run_ends if abs(y - line.y) <= max(2.5, line.size * 0.3) and line.x - 1 <= start <= line.x_end + 1]
        # A page reference is not part of the line's prose, so it never marks a justified margin.
        line.right = max(ends) if ends and line.page_ref is None else None
        if len(line.spans) > 1:
            ordered = sorted((span for span in line.spans if span is not line.page_ref), key=lambda span: span.x)
            # Section numbers such as 1.1.1 can arrive one character per fragment.
            count, marker = 1, ordered[0].text
            if len(ordered) < 2:
                continue
            while count < len(ordered) - 1 and re.fullmatch(r"[\d.]+", ordered[count].text) and ordered[count].x - (ordered[count - 1].x + ordered[count - 1].width) < ordered[count].size * 0.3:
                marker += ordered[count].text
                count += 1
            if re.fullmatch(MARKER, marker) and line.size * 1.2 <= ordered[count].x - ordered[0].x <= max(72, page_width * 0.12):
                line.marker_text = marker
                line.marker_body_x = ordered[count].x
            continue
        if not line.spans:
            continue
        match = re.match(r"^(\[\d+\]|\d+\.|[•▪■➢❖✓◦])\s+\S", line.spans[0].text)
        if not match:
            continue
        positions = sorted(
            x for x, y in text_positions
            if abs(y - line.y) <= max(2.5, line.size * 0.3) and x > line.x + line.size * 0.8
        )
        if positions and line.size * 1.2 <= positions[0] - line.x <= max(72, page_width * 0.12):
            line.marker_text = match.group(1)
            line.marker_body_x = positions[0]
    return sorted(lines + table_lines, key=lambda line: (line.y, line.x)) + rotated_lines, had_text_fragments


def _rotated_lines(spans: list[TextSpan]) -> list[TextLine]:
    """Join sideways fragments that share a column into runs, each one line in reading order."""

    def box(span: TextSpan) -> tuple[float, float]:  # Top and bottom of the fragment, measured from the page top.
        return (span.y, span.y + span.width) if span.rotation == 270 else (span.y - span.width, span.y)

    def finish(run: list[TextSpan]) -> TextLine:
        text = run[0].text
        for previous, span in zip(run, run[1:]):
            gap = box(span)[0] - box(previous)[1] if span.rotation == 270 else box(previous)[0] - box(span)[1]
            text += (" " if gap > span.size * 0.15 or previous.trailing_space or span.leading_space else "") + span.text
        top, bottom = min(box(span)[0] for span in run), max(box(span)[1] for span in run)
        first = run[0]
        left = first.x if first.rotation == 270 else first.x - first.size  # Glyphs stand to the right of a downward baseline.
        merged = TextSpan(" ".join(text.split()), left, top, first.baseline, first.size, first.bold, first.italic, False, first.font_name, bottom - top, measured=True, color=first.color, rotation=first.rotation)
        return TextLine([merged], rotation=first.rotation)

    lines: list[TextLine] = []
    for rotation in (90, 270):
        columns: list[list[TextSpan]] = []
        for span in sorted((span for span in spans if span.rotation == rotation), key=lambda span: span.x):
            if columns and abs(columns[-1][-1].x - span.x) <= span.size * 0.5:
                columns[-1].append(span)
            else:
                columns.append([span])
        for column in columns:
            column.sort(key=lambda span: box(span)[0] if rotation == 270 else -box(span)[1])
            run: list[TextSpan] = []
            for span in column:
                if run and (box(span)[0] - box(run[-1])[1] if rotation == 270 else box(run[-1])[0] - box(span)[1]) > span.size * 1.5:
                    lines.append(finish(run))
                    run = []
                run.append(span)
            if run:
                lines.append(finish(run))
    return lines


ARABIC = re.compile(r"[\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufefc]")


def _arabic_mark(text: str) -> bool:
    """True for a fragment that holds only Arabic vowel or other combining marks."""
    letters = unicodedata.normalize("NFKC", text).replace(" ", "").replace("\u0640", "")
    return bool(letters) and bool(ARABIC.search(text)) and all(unicodedata.combining(char) for char in letters)


def _join_arabic_marks(spans: list[TextSpan]) -> list[TextSpan]:
    """Move Arabic vowel marks, drawn slightly above or below their letters, onto the letters' baseline."""
    letters = [span for span in spans if ARABIC.search(span.text) and not _arabic_mark(span.text)]
    kept = []
    for span in spans:
        if span in letters or not _arabic_mark(span.text):
            kept.append(span)
            continue
        near = [letter for letter in letters if abs(letter.y - span.y) <= letter.size and letter.x - 1 <= span.x <= letter.x + letter.width + 1]
        if near:
            letter = min(near, key=lambda item: abs(item.y - span.y))
            span.y, span.baseline = letter.y, letter.baseline
            kept.append(span)
        elif any(other is not span and abs(other.baseline - span.baseline) <= 0.5 and other.text.strip() and abs(other.x + other.width - span.x) <= span.size for other in spans):
            kept.append(span)  # A mark quoted inline in prose, as in 'Huruf "ّ"'; any other mark with no letter under it is dropped.
    return kept


def _arabic_text(text: str) -> str:
    # Presentation forms become plain letters so Word shapes them; some mark forms decompose with a space.
    return re.sub(r" (?=[\u064b-\u065f\u0670])", "", unicodedata.normalize("NFKC", text))


def _unreverse_neutrals(line: TextLine) -> None:
    """Punctuation drawn right to left after an Arabic letter, such as '( ”' for '” (', back in reading order."""
    ordered = sorted(line.spans, key=lambda span: span.x)
    for previous, span in zip(ordered, ordered[1:]):
        text = span.text.strip()
        # An Arabic letter, or an opening quote whose Arabic mark has no extractable glyph.
        after_arabic = bool(ARABIC.search(previous.text)) or previous.text.rstrip().endswith("“")
        if not after_arabic or not text or any(char.isalnum() for char in text):
            continue
        reversed_run = len(text) >= 2 and text[0] in "([{" and text[-1] in "”’\"'"
        if reversed_run or text in ("”", "’"):
            # Drawn right to left: the glyph order and the spaces around the run are mirrored.
            span.text = span.text[::-1]
            span.leading_space, span.trailing_space = span.trailing_space, span.leading_space


def _arabic_reading_order(line: TextLine) -> None:
    """Arabic fragments are positioned left to right as drawn; rebuild the line right to left as one run in reading order."""
    text = "".join(span.text for span in line.spans)
    letters = [char for char in text if char.isalpha()]
    if not letters or sum(bool(ARABIC.match(char)) for char in letters) * 2 < len(letters):
        return
    bases = sorted((span for span in line.spans if not _arabic_mark(span.text)), key=lambda span: -(span.x + span.width / 2))
    if not bases:
        return
    clusters: dict[int, list[list[str]]] = {}
    for span in bases:
        groups: list[list[str]] = []
        for char in span.text:
            if groups and unicodedata.combining(char):
                groups[-1].append(char)
            else:
                groups.append([char])
        clusters[id(span)] = groups
    for mark in (span for span in line.spans if _arabic_mark(span.text)):
        owner = min(bases, key=lambda span: 0 if span.x - 1 <= mark.x <= span.x + span.width + 1 else min(abs(mark.x - span.x), abs(mark.x - span.x - span.width)))
        groups = clusters[id(owner)]
        # Letters within a fragment are already in reading order, so the first one is the rightmost.
        index = min(len(groups) - 1, max(0, int((owner.x + owner.width - mark.x) / max(owner.width, 0.1) * len(groups))))
        groups[index].append(mark.text)
    parts, previous = [], None
    for span in bases:
        if previous is not None and (span.leading_space or previous.x - (span.x + span.width) > span.size * 0.25):
            parts.append(" ")
        parts.append("".join("".join(group) for group in clusters[id(span)]))
        previous = span
    first, left = bases[0], min(span.x for span in line.spans)
    right = max(span.x + span.width for span in bases)
    merged = TextSpan(re.sub(r"\s+", " ", _arabic_text("".join(parts))).strip(), left, line.y, first.baseline, first.size, first.bold, first.italic, first.underline, first.font_name, right - left, measured=True, color=first.color, rtl=True)
    line.spans[:] = [merged]


def _apply_annotations(page, spans: list[TextSpan], crop_left: float, crop_top: float) -> list[TextSpan]:
    """Annotations draw over the page: filled boxes hide the text beneath, typewriter notes add text."""
    # shortcut: only filled Square boxes and FreeText notes are handled; other annotation types are ignored.
    for annotation in page.get("/Annots") or []:
        try:
            annotation = annotation.get_object()
            flags = int(annotation.get("/F", 0))
            if flags & (1 | 2 | 32):  # Invisible, hidden, or not for viewing.
                continue
            x0, y0, x1, y1 = (float(value) for value in annotation["/Rect"])
            x0, x1 = sorted((x0, x1))
            y0, y1 = sorted((y0, y1))
            kind = annotation.get("/Subtype")
            if kind == "/Square" and annotation.get("/IC") and float(annotation.get("/CA", 1)) >= 0.99:
                spans = [
                    span for span in spans
                    if not (x0 <= span.x + crop_left + span.width / 2 <= x1 and y0 <= crop_top - span.y + span.size * 0.3 <= y1)
                ]
            elif kind == "/FreeText" and str(annotation.get("/Contents") or "").strip():
                appearance = str(annotation.get("/DA") or "")
                size_match = re.search(r"([\d.]+)\s+Tf", appearance)
                size = float(size_match.group(1)) if size_match and float(size_match.group(1)) > 0 else 12.0
                rich = str(annotation.get("/RC") or "").lower()
                # The rich text holds what the note is drawn with; the default style can disagree.
                rich_size = re.search(r"font-size:\s*([\d.]+)pt", rich)
                size = float(rich_size.group(1)) if rich_size and float(rich_size.group(1)) > 0 else size
                rich_leading = re.search(r"line-height:\s*([\d.]+)pt", rich)
                leading = float(rich_leading.group(1)) if rich_leading else size * 1.2
                bold = "bold" in rich or "<b>" in rich
                family = "Times New Roman" if "times" in appearance.lower() else "Arial" if "helv" in appearance.lower() or "arial" in appearance.lower() else None
                baseline = y1 - 2 - size * 0.9
                for text in re.split(r"[\r\n]+", _clean_text(str(annotation["/Contents"]))):
                    if text.strip():
                        spans.extend(_column_pieces(TextSpan(text.strip(), x0 + 2 - crop_left, crop_top - baseline, baseline - float(page.cropbox.bottom), size, bold, False, False, family, _estimated_width(text.strip(), size, None)), None))
                    baseline -= leading
        except (KeyError, TypeError, ValueError, AttributeError):
            continue  # A malformed annotation is skipped rather than failing the conversion.
    return spans


def _group_lines(spans: list[TextSpan], page_width: float) -> list[TextLine]:
    """Join fragments on one baseline into lines, splitting far-apart left and right groups."""
    rows: list[list[TextSpan]] = []
    for span in sorted(spans, key=lambda item: (item.y, item.x)):
        row = next((candidate for candidate in rows if abs(candidate[0].y - span.y) <= max(2.5, min(candidate[0].size, span.size) * 0.3)), None)
        if row is None:
            rows.append([span])
        else:
            row.append(span)

    lines: list[TextLine] = []
    for row in rows:
        ordered = sorted(row, key=lambda item: item.x)
        group = [ordered[0]]
        for span in ordered[1:]:
            previous = group[-1]
            gap = span.x - (previous.x + previous.width)
            page_number = span is ordered[-1] and PAGE_REF.fullmatch(span.text)
            if gap > page_width * 0.12 and previous.x + previous.width < page_width * 0.53 and span.x > page_width * 0.47 and not page_number and not span.column_start and not re.fullmatch(r"[.,;:!?]+", span.text):
                lines.append(TextLine(group))
                group = [span]
            else:
                group.append(span)
        line = TextLine(group)
        number_gap = group[-1].x - (group[-2].x + group[-2].width) if len(group) > 1 else 0
        # A page number far from its title, or in the page's right half a little closer (a list of figures).
        if len(group) > 1 and PAGE_REF.fullmatch(group[-1].text) and (number_gap > max(36, group[-1].size * 3) or number_gap > group[-1].size * 2 and group[-1].x > page_width * 0.5):
            line.page_ref = group[-1]
        lines.append(line)
    return lines


def _cluster(values: list[float]) -> list[float]:
    groups: list[list[float]] = []
    for value in sorted(values):
        if groups and value - groups[-1][-1] <= 2:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [sum(group) / len(group) for group in groups]


def _find_tables(horizontal, vertical, spans: list[TextSpan], page_height: float, page_width: float):
    """Ruled grids whose cells hold text, as (grid, spans inside, horizontal rules used)."""
    # shortcut: merged cells become separate empty cells; detect missing inner rules if real PDFs need them.
    if not horizontal or not vertical or len(horizontal) * len(vertical) > 250_000:
        return []
    parent = list(range(len(horizontal) + len(vertical)))

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for h_index, (x0, x1, y) in enumerate(horizontal):
        for v_index, (x, y0, y1) in enumerate(vertical):
            if x0 - 2 <= x <= x1 + 2 and y0 - 2 <= y <= y1 + 2:
                parent[root(h_index)] = root(len(horizontal) + v_index)
    # A grid line drawn in pieces, one per row, is still one line: join pieces that meet end to end.
    ordered = sorted(range(len(vertical)), key=lambda index: (round(vertical[index][0]), vertical[index][1]))
    for first, second in zip(ordered, ordered[1:]):
        upper, lower = vertical[first], vertical[second]
        if abs(upper[0] - lower[0]) <= 2 and lower[1] <= upper[2] + 2 and lower[2] >= upper[1] - 2:
            parent[root(len(horizontal) + first)] = root(len(horizontal) + second)
    groups: dict[int, list[int]] = {}
    for index in range(len(parent)):
        groups.setdefault(root(index), []).append(index)

    found = []
    for members in groups.values():
        rules = [horizontal[index] for index in members if index < len(horizontal)]
        xs = _cluster([vertical[index - len(horizontal)][0] for index in members if index >= len(horizontal)])
        ys = _cluster([rule[2] for rule in rules])[::-1]  # PDF y grows upwards: top row first.
        rows, cols = len(ys) - 1, len(xs) - 1
        if rows < 1 or cols < 1 or rows * cols < 2:
            continue
        # Every inner grid line of a table runs through most of it; a note box touching a frame's edge does not.
        uprights = [vertical[index - len(horizontal)] for index in members if index >= len(horizontal)]
        if any(sum(max(0, min(top, ys[0]) - max(bottom, ys[-1])) for x, bottom, top in uprights if abs(x - inner) <= 2) < (ys[0] - ys[-1]) * 0.4 for inner in xs[1:-1]) or any(
            sum(max(0, min(right, xs[-1]) - max(left, xs[0])) for left, right, y in rules if abs(y - inner) <= 2) < (xs[-1] - xs[0]) * 0.4 for inner in ys[1:-1]
        ):
            continue
        cells: list[list[list[TextSpan]]] = [[[] for _ in range(cols)] for _ in range(rows)]
        inside: list[TextSpan] = []
        for span in spans:
            center_x, center_y = span.x + span.width / 2, span.baseline + span.size * 0.3
            col = next((j for j in range(cols) if xs[j] <= center_x <= xs[j + 1]), None)
            row = next((i for i in range(rows) if ys[i] >= center_y >= ys[i + 1]), None)
            if col is not None and row is not None:
                cells[row][col].append(span)
                inside.append(span)
        if sum(1 for row in cells for cell in row if cell) * 2 < rows * cols:
            continue  # Mostly empty: a drawing or frame, not a table.
        grid = TableGrid(xs, [page_height - y for y in ys], [[_group_lines(cell, page_width) for cell in row] for row in cells])
        for line in (line for row in grid.cells for cell in row for line in cell):
            _unreverse_neutrals(line)
            _arabic_reading_order(line)
        found.append((grid, inside, rules))
    return found


def _find_open_tables(horizontal, spans: list[TextSpan], page_height: float, page_width: float):
    """Tables drawn with horizontal rules only, as (grid, spans inside, rules used).

    shortcut: columns come from the joints where each rule is drawn cell by cell (as Word and LaTeX export them);
    a table whose rules are single unbroken lines stays plain text. Upgrade with text-gap column detection if needed.
    """
    rows: dict[float, list[tuple[float, float, float]]] = {}
    for stroke in horizontal:
        key = next((y for y in rows if abs(y - stroke[2]) <= 1), stroke[2])
        rows.setdefault(key, []).append(stroke)
    rules = []  # (left, right, y, joints, strokes)
    for y, row in rows.items():
        row.sort()
        start, end, joints, members = row[0][0], row[0][1], [], [row[0]]
        for stroke in row[1:] + [None]:
            if stroke is not None and stroke[0] <= end + 2:
                joints.append((end + stroke[0]) / 2)
                end = max(end, stroke[1])
                members.append(stroke)
                continue
            if end - start >= 60:
                rules.append((start, end, y, joints, members))
            if stroke is not None:
                start, end, joints, members = stroke[0], stroke[1], [], [stroke]
    found, used = [], set()
    for first in sorted(rules, key=lambda rule: -rule[2]):  # Top of the page first.
        if id(first) in used or not first[3]:
            continue
        group = [rule for rule in rules if id(rule) not in used and abs(rule[0] - first[0]) <= 3 and abs(rule[1] - first[1]) <= 3 and rule[3]]
        group.sort(key=lambda rule: -rule[2])
        # Consecutive rules close together; a header rule and a footer rule far apart are not one table.
        chain = [group[0]]
        for rule in group[1:]:
            if chain[-1][2] - rule[2] <= 160:
                chain.append(rule)
            else:
                break
        joints = [x for x in chain[0][3] if all(any(abs(x - other) <= 2 for other in rule[3]) for rule in chain[1:])]
        if len(chain) < 3 or not joints:
            continue
        xs = [chain[0][0]] + _cluster(joints) + [chain[0][1]]
        ys = [rule[2] for rule in chain]
        cells: list[list[list[TextSpan]]] = [[[] for _ in range(len(xs) - 1)] for _ in range(len(ys) - 1)]
        inside: list[TextSpan] = []
        for span in spans:
            center_x, center_y = span.x + span.width / 2, span.baseline + span.size * 0.3
            col = next((j for j in range(len(xs) - 1) if xs[j] <= center_x <= xs[j + 1]), None)
            row = next((i for i in range(len(ys) - 1) if ys[i] >= center_y >= ys[i + 1]), None)
            if col is not None and row is not None:
                cells[row][col].append(span)
                inside.append(span)
        if sum(1 for row in cells for cell in row if cell) * 2 < len(cells) * len(cells[0]):
            continue
        used.update(id(rule) for rule in chain)
        grid = TableGrid(xs, [page_height - y for y in ys], [[_group_lines(cell, page_width) for cell in row] for row in cells], open=True)
        found.append((grid, inside, [stroke for rule in chain for stroke in rule[4]]))
    return found


def _alignment(line: TextLine, page_width: float) -> WD_ALIGN_PARAGRAPH:
    center = (line.x + line.x_end) / 2
    if line.x > page_width * 0.18 and abs(center - page_width / 2) <= max(18, page_width * 0.04):
        return WD_ALIGN_PARAGRAPH.CENTER
    if line.x > page_width * 0.4 and (line.x_end >= page_width - 82 or line.x >= page_width * 0.67):
        return WD_ALIGN_PARAGRAPH.RIGHT
    return WD_ALIGN_PARAGRAPH.LEFT


def centered_footer_number(lines: list[TextLine], page_width: float, page_height: float) -> tuple[int, TextLine] | None:
    """Find a lone page number near the bottom, pending document-wide validation."""
    candidates = [
        line for line in lines
        if line.table is None
        and len(line.spans) == 1
        and line.spans[0].text.isdecimal()
        and line.y >= page_height * 0.88
        and abs((line.x + line.x_end) / 2 - page_width / 2) <= page_width * 0.08
    ]
    if len(candidates) != 1:
        return None
    return int(candidates[0].spans[0].text), candidates[0]


def bottom_page_number(lines: list[TextLine], page_height: float) -> TextLine | None:
    """The page's lowest line when it is only a printed page number (digits or a roman numeral)."""
    if len(lines) < 2:
        return None
    last = max(lines, key=lambda line: line.y)
    text = "".join(span.text for span in last.spans).strip()
    if last.table is None and last.y >= page_height * 0.88 and re.fullmatch(r"\d{1,4}|(?i:[ivxlc]{1,7})", text):
        return last
    return None


def table_side_notes(lines: list[TextLine]) -> list[TextLine]:
    """Lines level with a table's rows but outside its columns: notes beside it, which Word would stack below it."""
    tables = [line.table for line in lines if line.table is not None]
    return [
        line for line in lines
        if line.table is None and not line.rotation and any(
            table.tops[0] - line.size * 0.5 <= line.y <= table.tops[-1]
            and (line.x >= table.xs[-1] - 1 or line.x_end <= table.xs[0] + 1)
            for table in tables
        )
    ]


def add_framed_line(document, line: TextLine) -> None:
    """Pin a line at its PDF position in a Word frame, outside the text flow, so it cannot push onto a new page."""
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.space_before = paragraph.paragraph_format.space_after = Pt(0)
    frame = OxmlElement("w:framePr")
    if line.rotation:
        span = line.spans[0]
        # Generous length: Word's glyphs can run longer than the PDF's, and an overfull frame pushes the page's text down.
        values = (("w", round(span.size * 1.5 * 20)), ("h", round((span.width * 1.3 + span.size * 2) * 20)), ("hRule", "exact"), ("x", round(max(0, span.x - span.size * 0.25) * 20)), ("y", round(max(0, span.y - span.size * 0.5) * 20)))
    else:
        # Word's glyphs can run wider than the PDF's: leave room so the note does not wrap into the next frame.
        values = (("w", round(((line.x_end - line.x) * 1.2 + line.size) * 20)), ("x", round(line.x * 20)), ("y", round(max(0, line.y - line.size) * 20)))
    for name, value in values:
        frame.set(qn(f"w:{name}"), str(value))
    frame.set(qn("w:hAnchor"), "page")
    frame.set(qn("w:vAnchor"), "page")
    frame.set(qn("w:wrap"), "through")  # Text may pass the frame, as in the PDF; it never pushes text down.
    paragraph._p.get_or_add_pPr().insert_element_before(
        frame, "w:widowControl", "w:numPr", "w:pBdr", "w:shd", "w:tabs", "w:bidi", "w:spacing", "w:ind", "w:contextualSpacing", "w:jc", "w:rPr", "w:sectPr"
    )
    if line.rotation:
        direction = OxmlElement("w:textDirection")
        direction.set(qn("w:val"), "btLr" if line.rotation == 90 else "tbRl")
        paragraph._p.get_or_add_pPr().insert_element_before(direction, "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange")
    _write_line(paragraph, line)


def top_right_header_line(lines: list[TextLine], page_width: float, page_height: float) -> TextLine | None:
    """Find a distinct top-right line for document-wide repeated-header checks."""
    candidates = [
        line for line in lines
        if line.table is None
        and line.y <= page_height * 0.15
        and line.x >= page_width * 0.55
        and len("".join(span.text for span in line.spans).strip()) >= 3
        and not "".join(span.text for span in line.spans).isdecimal()
    ]
    return min(candidates, key=lambda line: line.y) if len(candidates) == 1 else None


def add_repeated_header(section, line: TextLine, page_width: float) -> None:
    """Place a repeated source line in Word's editable header at its PDF y."""
    section.header_distance = Pt(max(0, line.y - line.size * 0.9))
    paragraph = section.header.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.right_indent = Pt(max(0, page_width - section.right_margin.pt - line.x_end))
    _write_line(paragraph, line)


def decimal_list_lines(extractions: list[tuple[list[TextLine], bool]]) -> set[int]:
    """Recognize one consistently positioned 1., 2., ... PDF list."""
    candidates = [
        line for lines, _ in extractions for line in lines
        if line.marker_text and re.fullmatch(r"\d+\.", line.marker_text) and line.marker_body_x is not None
    ]
    if len(candidates) < 2:
        return set()
    first = candidates[0]
    if any(
        int(line.marker_text[:-1]) != index + 1
        or abs(line.x - first.x) > 3
        or abs(line.marker_body_x - first.marker_body_x) > 3
        for index, line in enumerate(candidates)
    ):
        return set()
    return {id(line) for line in candidates}


def _write_line(paragraph, line: TextLine, *, automatic_number: bool = False) -> None:
    if line.marker_text is not None and line.marker_body_x is not None:
        marker_span = line.spans[0]
        if not automatic_number:
            _add_styled_run(paragraph, line.marker_text, marker_span)
            paragraph.add_run("\t")
        if len(line.spans) == 1:
            _add_styled_run(paragraph, marker_span.text[len(line.marker_text):].lstrip(), marker_span)
            return
        body = [span for span in sorted(line.spans, key=lambda item: item.x) if span.x >= line.marker_body_x - 0.5]
    else:
        body = sorted(line.spans, key=lambda item: item.x)
    previous_end: float | None = None
    previous_span: TextSpan | None = None
    for span in body:
        gap = span.x - previous_end if previous_end is not None else 0
        if previous_span is not None and previous_span.measured:
            # Exact glyph widths: trust the drawn gap, not spaces pypdf infers from kerning.
            needs_space = gap > span.size * 0.12
        else:
            needs_space = previous_span is not None and (previous_span.trailing_space or span.leading_space or gap > span.size * 0.2)
        prefix = (span.column_start if previous_span is not None else "") or (" " if needs_space and not re.match(r"^[.,;:!?)}\]]", span.text) else "")
        if span is line.page_ref or line.tab_stops and span.x in line.tab_stops:
            prefix = "\t"
        _add_styled_run(paragraph, prefix + span.text, span)
        previous_end = span.x + span.width
        previous_span = span


def _add_styled_run(paragraph, value: str, span: TextSpan) -> None:
    if span.image is not None:
        stream, width, height, depth = span.image
        prefix = value[:len(value) - len(span.text)] if value.endswith(span.text) else ""
        if prefix:
            _add_styled_run(paragraph, prefix, replace(span, image=None))
        run = paragraph.add_run()
        run.add_picture(stream, width=Pt(width), height=Pt(height))
        stream.seek(0)
        position = OxmlElement("w:position")  # Lowered so the drawn baseline sits on the text baseline.
        position.set(qn("w:val"), str(-round(depth * 2)))
        run._r.get_or_add_rPr().append(position)
        return
    run = paragraph.add_run(value)
    run.bold = span.bold
    run.italic = span.italic
    run.underline = span.underline
    run.font.size = Pt(min(max(round(span.size * 2) / 2, 6), 72))  # Word keeps half points; rounding (not truncating) keeps lines as wide as in the PDF.
    if span.font_name:
        run.font.name = span.font_name
    if span.color:
        run.font.color.rgb = RGBColor.from_string(span.color)
    if span.rtl:
        run.font.rtl = True
        properties = run._r.get_or_add_rPr()
        # Word sizes, bolds and picks fonts for right-to-left text from the complex-script properties.
        size = OxmlElement("w:szCs")
        size.set(qn("w:val"), str(round(min(max(span.size, 6), 72) * 2)))
        properties.insert_element_before(size, *CT_RPR_AFTER_SZCS)
        if span.bold:
            properties.insert_element_before(OxmlElement("w:bCs"), *CT_RPR_AFTER_BCS)
        if span.font_name:
            properties.get_or_add_rFonts().set(qn("w:cs"), span.font_name)


CT_RPR_AFTER_SZCS = ("w:highlight", "w:u", "w:effect", "w:bdr", "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang", "w:eastAsianLayout", "w:specVanish", "w:oMath")
CT_RPR_AFTER_SPACING = ("w:w", "w:kern", "w:position", "w:sz", "w:szCs") + CT_RPR_AFTER_SZCS
CT_RPR_AFTER_BCS = ("w:i", "w:iCs", "w:caps", "w:smallCaps", "w:strike", "w:dstrike", "w:outline", "w:shadow", "w:emboss", "w:imprint", "w:noProof", "w:snapToGrid", "w:vanish", "w:webHidden", "w:color", "w:spacing", "w:w", "w:kern", "w:position", "w:sz") + CT_RPR_AFTER_SZCS


def _hanging_marker(line: TextLine | None) -> bool:
    return bool(line and line.marker_text and (line.marker_text.endswith(".") or line.marker_text in BULLETS))


def justified_right_edge(lines: list[TextLine]) -> float | None:
    """The most common exact line end on a page: its right margin if the text is justified."""
    counts: dict[int, int] = {}
    for line in lines:
        if line.right is not None:
            counts[round(line.right)] = counts.get(round(line.right), 0) + 1
    if not counts:
        return None
    # Short lines that happen to end together (a list of names, an indented quote) are not a margin: the margin is near the widest text.
    edge, count = max(((edge, count) for edge, count in counts.items() if edge >= max(counts) * 0.85), key=lambda item: (item[1], item[0]))
    return float(edge) if count >= 2 else None


def _ends_with_page_number(line: TextLine) -> bool:
    ordered = sorted(line.spans, key=lambda span: span.x)
    if len(ordered) >= 2 and PAGE_REF.fullmatch(ordered[-1].text.strip()):
        return ordered[-1].x - (ordered[-2].x + ordered[-2].width) > ordered[-1].size * 2
    return bool(re.search(r"\s\d{1,4}$", ordered[-1].text.strip()))  # The number drawn in the same fragment as its title.


def _number_tabs(part, num_id: int) -> list[int]:
    """Positions (twips) of the "num" tab stops the list's first level sets."""
    numbering = part.numbering_part.element
    abstract = numbering.xpath(f'./w:num[@w:numId="{num_id}"]/w:abstractNumId/@w:val')
    if not abstract:
        return []
    return [int(value) for value in numbering.xpath(f'./w:abstractNum[@w:abstractNumId="{abstract[0]}"]/w:lvl[@w:ilvl="0"]/w:pPr/w:tabs/w:tab[@w:val="num"]/@w:pos')]


def _line_width(line: TextLine) -> tuple[float, str] | None:
    """Natural width of a line's text after any list marker, and its first word; None when a font's widths are unknown."""
    # The same text _write_line writes after the marker and its tab.
    ordered = sorted(line.spans, key=lambda span: span.x)
    if line.marker_text is not None and line.marker_body_x is not None:
        items = [(ordered[0], ordered[0].text[len(line.marker_text):].lstrip())] if len(ordered) == 1 else [(span, span.text) for span in ordered if span.x >= line.marker_body_x - 0.5]
    else:
        items = [(span, span.text) for span in ordered]
    if not items or any(span.measure is None for span, _ in items):
        return None
    width, previous = 0.0, None
    for span, text in items:
        if previous is not None and span.x - (previous.x + previous.width) > span.size * 0.12:
            width += span.measure(" ")
        width += span.measure(text)
        previous = span
    words = items[0][1].split()
    return width, words[0] if words else ""


def _fit_lines(paragraph, lines: list[TextLine], right_edge: float) -> None:
    """Make Word break each line where the PDF does: condense a line that is naturally a little too wide
    (PDF writers squeeze spaces; Word does not), or loosen one where Word would pull up the next word.
    Character spacing is spread over the line's characters in whole twips, as iLovePDF does on spaces."""
    groups: list[list] = [[]]
    for run in paragraph.runs:
        if run._r.findall(qn("w:br")):
            groups.append([])
        elif run.text:
            groups[-1].append(run)
    if len(groups) != len(lines):
        return
    for index, (line, runs) in enumerate(zip(lines, groups)):
        measured = _line_width(line)
        following = _line_width(lines[index + 1]) if index + 1 < len(lines) else (0.0, "")
        start = line.marker_body_x if line.marker_body_x is not None else line.x
        chars = sum(len(run.text.replace("\t", "")) for run in runs)
        if measured is None or following is None or not chars:
            continue
        available = right_edge + 0.3 - start
        next_word = lines[index + 1].spans[0].measure(following[1]) + lines[index + 1].spans[0].measure(" ") if following[1] else 0  # The last line has none.
        if measured[0] > available:
            change = available - measured[0] - 0.2
        elif next_word and measured[0] + next_word <= available:
            change = available - (measured[0] + next_word) + 0.2
        else:
            continue
        twips = floor(change * 20 / chars) if change < 0 else ceil(change * 20 / chars)
        for run in runs:
            spacing = OxmlElement("w:spacing")
            spacing.set(qn("w:val"), str(twips))
            run._r.get_or_add_rPr().insert_element_before(spacing, *CT_RPR_AFTER_SPACING)


def _justify_if_full(paragraph, lines: list[TextLine], right_edge: float | None, text_right: float | None = None) -> None:
    """Justify a paragraph whose lines, except the last, all end at the right margin, or at their own edge (an indented quote)."""
    if paragraph is None or len(lines) < 2 or paragraph.alignment != WD_ALIGN_PARAGRAPH.LEFT:
        return
    if right_edge is None or any(line.right is None or abs(line.right - right_edge) > 2 for line in lines[:-1]):
        right_edge = lines[0].right
        if text_right is None or right_edge is None or len(lines) < 3 or right_edge - lines[0].x < text_right * 0.4 or any(line.right is None or abs(line.right - right_edge) > 2 for line in lines[:-1]):
            return
        paragraph.paragraph_format.right_indent = Pt(max(0, text_right - right_edge - 0.3))
    if sum(_ends_with_page_number(line) for line in lines[:-1]) * 2 >= len(lines) - 1:
        return  # Rows of a list of tables or figures end at the page-number column, not at a justified margin.
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    _fit_lines(paragraph, lines, right_edge)
    # PDF line ends become spaces so Word rewraps the text; a manual break would be stretched if Word wraps early.
    previous_text, previous_run = "", None
    for run in paragraph.runs:
        breaks = run._r.findall(qn("w:br"))
        if not breaks:
            previous_text = run.text or previous_text
            previous_run = run if run.text else previous_run
        elif previous_run is not None and previous_run._r.rPr is not None and run._r.rPr is None:
            # The joining space takes the text's font and size, so its width matches the PDF's.
            style = deepcopy(previous_run._r.rPr)
            for spacing in style.findall(qn("w:spacing")):
                style.remove(spacing)
            run._r.insert(0, style)
        for line_break in breaks:
            if not previous_text.endswith("-"):
                space = OxmlElement("w:t")
                space.text = " "
                space.set(qn("xml:space"), "preserve")
                line_break.addprevious(space)
            run._r.remove(line_break)


def _render_lines(container, lines: list[TextLine], page_width: float, left_edge: float, *, in_column: bool = False, start_new_page: bool = False, page_top_pt: float | None = None, vertical_scale: float = 1, numbered_lines: set[int] | None = None, list_num_id: int | None = None, right_edge: float | None = None, text_right: float | None = None) -> None:
    text_right = text_right or page_width - left_edge  # Right side of Word's text area, in PDF points from the left.
    if not in_column:
        # Text side by side on one row (a side note beside a heading) stays on one Word line, joined by a tab.
        merged: list[TextLine] = []
        for line in lines:
            row = merged[-1] if merged else None
            if (
                row is not None and row.table is None and line.table is None and not line.marker_text and not row.rotation
                and abs(line.y - row.y) <= max(2.5, min(line.size, row.size) * 0.3)
                and line.x - row.x_end >= min(line.size, row.size)
            ):
                row.spans = row.spans + line.spans
                row.tab_stops = (row.tab_stops or []) + [line.x]
                row.right = line.right
                row.page_ref = row.page_ref or line.page_ref
            else:
                merged.append(line)
        lines = merged
        # Columns within a line (a number, then its title further along) are reached with tabs at their PDF position.
        # A column repeats on other lines at the same x; a single wide gap in body text (extra typed spaces) does not, unless it is very wide.
        candidates = []
        for line in lines:
            if line.table is not None or line.marker_text or line.rotation:
                continue
            ordered = sorted(line.spans, key=lambda span: span.x)
            for before, span in zip(ordered, ordered[1:]):
                gap = span.x - (before.x + before.width)
                if span is not line.page_ref and (span.column_start or gap >= span.size * 1.5) and span.x not in (line.tab_stops or []):
                    candidates.append((line, span.x, gap >= span.size * 3))
        for line, x, wide in candidates:
            if wide or any(other is not line and abs(other_x - x) <= 8 and abs(other.y - line.y) <= line.size * 4 for other, other_x, _ in candidates):
                line.tab_stops = sorted((line.tab_stops or []) + [x])
    previous: TextLine | None = None
    paragraph = None
    paragraph_lines: list[TextLine] = []
    # How far Word's baselines already sit below the PDF's (gaps tighter than a Word line box); later gaps absorb it.
    error = incoming = 0.0
    # Indented lines centred on each other but not on the page, such as a signature block.
    off_centre: set[int] = set()
    for upper, lower in zip(lines, lines[1:]):
        if in_column or upper.table is not None or lower.table is not None or upper.marker_text or lower.marker_text:
            continue
        size = max(upper.size, lower.size)
        if (
            0 < lower.y - upper.y <= size * 2.2
            and min(upper.x, lower.x) > left_edge + size * 2
            and abs((upper.x + upper.x_end) / 2 - (lower.x + lower.x_end) / 2) <= max(6, size)
            and (abs(upper.x - lower.x) > size * 0.8 or id(upper) in off_centre)  # Starts differ, or the block continues.
            and _alignment(upper, page_width) != WD_ALIGN_PARAGRAPH.CENTER
        ):
            off_centre.update((id(upper), id(lower)))
    # Where full-width body lines start: a short line starting there is body text, even if it happens to look centred.
    body_starts = {round(line.x) for line in lines if right_edge is not None and line.right is not None and abs(line.right - right_edge) <= 2}
    # Lines sharing both ends with others form a justified block (an indented quote), even if centred on the page.
    block_ends: dict[tuple[int, int], int] = {}
    for line in lines:
        if line.right is not None and line.table is None:
            block_ends[round(line.x), round(line.right)] = block_ends.get((round(line.x), round(line.right)), 0) + 1
    for line in lines:
        if line.table is not None:
            _justify_if_full(paragraph, paragraph_lines, None if in_column else right_edge, None if in_column else text_right)
            paragraph_lines = []
            _render_table(container, line.table, page_width, left_edge, previous, paragraph, in_column=in_column, start_new_page=start_new_page, page_top_pt=page_top_pt, vertical_scale=vertical_scale)
            paragraph, previous, error = None, line, 0.0
            continue
        automatic_number = list_num_id is not None and numbered_lines is not None and id(line) in numbered_lines
        legal_marker = line.x <= page_width * 0.2 and bool(
            line.marker_text and re.fullmatch(r"\[\d+\]", line.marker_text)
            or line.spans and re.match(r"^\[\d+\](?:\s|$)", line.spans[0].text)
        )
        alignment = WD_ALIGN_PARAGRAPH.LEFT if in_column else _alignment(line, page_width)
        if (
            line.marker_text is not None
            or right_edge is not None and line.right is not None and abs(line.right - right_edge) <= 2
            or alignment == WD_ALIGN_PARAGRAPH.CENTER and any(abs(line.x - start) <= 1 for start in body_starts)
            or alignment == WD_ALIGN_PARAGRAPH.CENTER and line.right is not None and block_ends.get((round(line.x), round(line.right)), 0) >= 3
        ):
            alignment = WD_ALIGN_PARAGRAPH.LEFT  # Numbered, bulleted and full-width lines are body text, not centred.
        previous_y = previous.table.tops[-1] if previous and previous.table else previous.y if previous else 0
        gap = (line.y - previous_y) * vertical_scale if previous else 0
        party_continuation = bool(
            previous
            and previous.marker_text
            and previous.marker_text.endswith(".")
            and previous.marker_body_x is not None
            and abs(line.x - previous.marker_body_x) <= max(3, line.size * 0.2)
            and gap <= max(previous.size, line.size) * 1.55
        )
        if party_continuation:
            alignment = WD_ALIGN_PARAGRAPH.LEFT
        if id(line) in off_centre:
            alignment = WD_ALIGN_PARAGRAPH.CENTER
        # With unequal margins Word's centre is not the page's: centred lines are shifted like off-centre ones.
        shifted = id(line) in off_centre or alignment == WD_ALIGN_PARAGRAPH.CENTER and not in_column and abs(text_right - (page_width - left_edge)) > 1
        if line.tab_stops:
            alignment = WD_ALIGN_PARAGRAPH.LEFT  # Tab stops place each part where the PDF has it.
        # A line that reaches the justified margin wraps into the next one, even with wide line spacing.
        wraps = bool(
            right_edge is not None and not in_column
            and previous and previous.right is not None
            and abs(previous.right - right_edge) <= 2
            and gap <= max(previous.size, line.size) * 2.2
            and abs(line.x - (previous.marker_body_x if previous.marker_text and previous.marker_text in BULLETS else previous.x)) <= 2
        )
        def reaches_edge(item: TextLine) -> bool:
            return item.right is not None and (right_edge is not None and abs(item.right - right_edge) <= 2 or block_ends.get((round(item.x), round(item.right)), 0) >= 3)
        # Justified text wraps only at full lines: after a line that stops short, a full line or a new start is a new paragraph.
        ended_short = bool(previous and previous.table is None and previous.right is not None and not in_column and not reaches_edge(previous))
        new_paragraph = (
            ended_short and (reaches_edge(line) or alignment == WD_ALIGN_PARAGRAPH.LEFT == paragraph.alignment and abs(line.x - previous.x) > line.size)
            or party_continuation
            or previous is None
            or previous.table is not None
            or line.marker_text is not None
            or (gap > max(previous.size, line.size) * 1.55 and not wraps)
            or alignment != paragraph.alignment
            or abs(line.size - previous.size) > max(previous.size, line.size) * 0.25
            or (line.bold and not previous.bold)
        )
        if new_paragraph:
            _justify_if_full(paragraph, paragraph_lines, None if in_column else right_edge, None if in_column else text_right)
            paragraph_lines = []
            if in_column and previous is None:
                paragraph = container.paragraphs[0]
            else:
                paragraph = container.add_paragraph()
            paragraph.alignment = alignment
            if automatic_number or legal_marker:
                paragraph.style = "List Paragraph"
                # The style's contextual spacing would drop the PDF gap between consecutive list paragraphs.
                spacing = OxmlElement("w:contextualSpacing")
                spacing.set(qn("w:val"), "0")
                paragraph._p.get_or_add_pPr().insert_element_before(
                    spacing, "w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment",
                    "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
                )
            if automatic_number:
                num_pr = paragraph._p.get_or_add_pPr().get_or_add_numPr()
                num_pr.get_or_add_ilvl().val = 0
                num_pr.get_or_add_numId().val = list_num_id
                # The list style's own number tab would stop the text short of where the PDF puts it.
                for position in _number_tabs(paragraph.part, list_num_id):
                    paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(position / 20), WD_TAB_ALIGNMENT.CLEAR)
            if previous is None and start_new_page:
                paragraph.paragraph_format.page_break_before = True
            paragraph.paragraph_format.space_after = Pt(0)
            # Exact line heights put every baseline where the PDF has it: with "exactly" spacing Word sets the
            # baseline one descent above the bottom of the line box, so a gap maps straight to space before.
            if previous:
                # Below a table the gap runs from its bottom rule; below text, from the previous line box's bottom.
                first_offset = gap - (0 if previous.table else previous.size * DESCENT)
            elif page_top_pt is not None:
                first_offset = line.y - page_top_pt
            else:
                first_offset = None
            first_size, incoming = line.size, error
            error = _set_pitch(paragraph, line.size * SINGLE_PITCH, first_offset, first_size, incoming)
            if shifted and alignment == WD_ALIGN_PARAGRAPH.CENTER:
                # Word centres between the indents: shift the centre to where the PDF puts it.
                shift = 2 * ((line.x + line.x_end) / 2 - left_edge) - (text_right - left_edge)
                if shift >= 0:
                    paragraph.paragraph_format.left_indent = Pt(shift)
                else:
                    paragraph.paragraph_format.right_indent = Pt(-shift)
            if alignment == WD_ALIGN_PARAGRAPH.LEFT and right_edge is not None and not in_column and not line.tab_stops and id(line) not in off_centre:
                # Wrap at the PDF's own right edge, not Word's margin, so lines break where the PDF's do.
                paragraph.paragraph_format.right_indent = Pt(max(0, text_right - right_edge - 0.3))
            if alignment == WD_ALIGN_PARAGRAPH.LEFT:
                indent = max(0, line.x - left_edge)
                paragraph.paragraph_format.left_indent = Pt(min(indent, page_width * (0.18 if in_column else 0.35)))
                if line.marker_body_x is not None:
                    body_indent = max(0, line.marker_body_x - left_edge)
                    paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(body_indent))
                    if _hanging_marker(line):
                        paragraph.paragraph_format.left_indent = Pt(body_indent)
                        paragraph.paragraph_format.first_line_indent = Pt(line.x - line.marker_body_x)
        else:
            error = _set_pitch(paragraph, max(line.size * 1.05, gap), first_offset, first_size, incoming)
            paragraph.add_run().add_break()
        if line.page_ref is not None:
            paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(max(0, line.page_ref.x + line.page_ref.width - left_edge)), WD_TAB_ALIGNMENT.RIGHT)
        for stop in line.tab_stops or []:
            paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(max(0, stop - left_edge)))
        _write_line(paragraph, line, automatic_number=automatic_number)
        if automatic_number and new_paragraph and paragraph.runs and paragraph.runs[0]._r.rPr is not None:
            # Word draws the list number with the paragraph mark's formatting: give it the text's font, size and weight.
            paragraph._p.get_or_add_pPr().append(deepcopy(paragraph.runs[0]._r.rPr))
        paragraph_lines.append(line)
        previous = line
    _justify_if_full(paragraph, paragraph_lines, None if in_column else right_edge, None if in_column else text_right)
    if in_column and previous is not None and previous.table is not None:
        container.add_paragraph()  # Word requires a paragraph after a table inside a cell.


CELL_PADDING = 2.0  # points, each side
DESCENT = 0.22  # Times New Roman and Arial descend about 0.22 em below the baseline.
SINGLE_PITCH = 1.2  # line height for a one-line paragraph, in em: room for accents without clipping


def _set_pitch(paragraph, pitch: float, first_offset: float | None, size: float, error: float = 0.0) -> float:
    """Exact line height, and the space before that puts the first baseline first_offset below the reference
    (less the error Word already carries). Returns the error left after this paragraph's first line."""
    if first_offset is None:
        paragraph.paragraph_format.line_spacing = Pt(pitch)
        return error
    wanted = first_offset - error
    # A gap tighter than the line box: shrink the box (not below the font size) before pushing the text down.
    pitch = max(size, min(pitch, wanted + size * DESCENT))
    space = wanted - (pitch - size * DESCENT)
    # Keep large gaps too: a picture floats behind them at its PDF position, and the text must stay below it.
    actual = min(400, max(0, space))
    paragraph.paragraph_format.line_spacing = Pt(pitch)
    paragraph.paragraph_format.space_before = Pt(actual)
    return actual - space


def _render_table(container, grid: TableGrid, page_width: float, left_edge: float, previous: TextLine | None, paragraph, *, in_column: bool, start_new_page: bool, page_top_pt: float | None, vertical_scale: float) -> None:
    """Rebuild a ruled PDF grid as a bordered Word table at the same columns."""
    top = grid.tops[0]
    if paragraph is None:
        # A table starting a page (or following another table) needs its own paragraph for spacing and the page break.
        spacer = container.paragraphs[0] if in_column and previous is None else container.add_paragraph()
        spacer.paragraph_format.page_break_before = previous is None and start_new_page
        spacer.paragraph_format.space_after = Pt(0)
        spacer.paragraph_format.line_spacing = Pt(1)
        base = previous.table.tops[-1] if previous is not None and previous.table else page_top_pt
        if base is not None:
            spacer.paragraph_format.space_before = Pt(min(720, max(0, (top - base) * (vertical_scale if previous else 1))))
        spacer.add_run().font.size = Pt(1)
    else:
        paragraph.paragraph_format.space_after = Pt(min(72, max(0, (top - previous.y) * vertical_scale - previous.size * 0.3)))
    rows, cols = len(grid.tops) - 1, len(grid.xs) - 1
    table = container.add_table(rows=rows, cols=cols)
    table.style = "Table Grid"
    if grid.open:
        borders = table._tbl.tblPr.find(qn("w:tblBorders"))
        if borders is None:
            borders = OxmlElement("w:tblBorders")
            table._tbl.tblPr.insert_element_before(borders, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            border = OxmlElement(f"w:{side}")
            border.set(qn("w:val"), "nil" if side in ("left", "right", "insideV") else "single")
            if side not in ("left", "right", "insideV"):
                border.set(qn("w:sz"), "4")
                border.set(qn("w:color"), "auto")
            borders.append(border)
    table.autofit = False
    # Word's default 5.4pt side padding is wider than most PDF tables leave: short words would wrap in narrow columns.
    margins = OxmlElement("w:tblCellMar")
    for side in ("left", "right"):
        margin = OxmlElement(f"w:{side}")
        margin.set(qn("w:w"), str(round(CELL_PADDING * 20)))
        margin.set(qn("w:type"), "dxa")
        margins.append(margin)
    table._tbl.tblPr.insert_element_before(margins, "w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange")
    indent = OxmlElement("w:tblInd")
    indent.set(qn("w:w"), str(round(max(0, grid.xs[0] - left_edge) * 20)))
    indent.set(qn("w:type"), "dxa")
    table._tbl.tblPr.insert_element_before(indent, "w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange")
    for j, column in enumerate(table.columns):
        column.width = Pt(grid.xs[j + 1] - grid.xs[j])
    for i, row in enumerate(table.rows):
        row.height = Pt(grid.tops[i + 1] - grid.tops[i])
        row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
        for j, cell in enumerate(row.cells):
            cell.width = Pt(grid.xs[j + 1] - grid.xs[j])
            cell_lines = grid.cells[i][j]
            if not cell_lines:
                continue
            # Indents are measured from the padded text edge.
            _render_lines(cell, cell_lines, page_width, grid.xs[j] + CELL_PADDING, in_column=True)
            for cell_paragraph in cell.paragraphs:
                sizes = [run.font.size.pt for run in cell_paragraph.runs if run.font.size]
                if sizes and not isinstance(cell_paragraph.paragraph_format.line_spacing, Length):  # Not already an exact height.
                    # Fonts with tall lines (Arabic) would grow every row past its PDF height and push the table down the page.
                    cell_paragraph.paragraph_format.line_spacing = Pt(max(sizes) * 1.2)
            widths = [_line_width(line) for line in cell_lines]
            if all(widths):
                # An indent the PDF can afford may not leave room in Word: the text would wrap inside the cell.
                room = grid.xs[j + 1] - grid.xs[j] - 2 * CELL_PADDING - max(width for width, _ in widths) - 1
                for cell_paragraph in cell.paragraphs:
                    indent = cell_paragraph.paragraph_format.left_indent
                    if indent is not None and indent.pt > room:
                        cell_paragraph.paragraph_format.left_indent = Pt(max(0, room))
            if len(cell.paragraphs) == 1 and not cell.paragraphs[0]._p.findall(".//" + qn("w:br")) and cell.paragraphs[0].paragraph_format.line_spacing:
                # A one-line cell fits the PDF row: a taller line box would grow every row and push the table down the page.
                fitted = cell.paragraphs[0].paragraph_format
                fitted.line_spacing = Pt(max(max(span.size for line in cell_lines for span in line.spans), min(fitted.line_spacing.pt, grid.tops[i + 1] - grid.tops[i] - 1)))
            middle, width = (grid.xs[j] + grid.xs[j + 1]) / 2, grid.xs[j + 1] - grid.xs[j]
            if all(abs((line.x + line.x_end) / 2 - middle) <= max(3, width * 0.1) and line.x - grid.xs[j] > 8 for line in cell_lines):
                for cell_paragraph in cell.paragraphs:
                    cell_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    cell_paragraph.paragraph_format.left_indent = Pt(0)


def _column_region(lines: list[TextLine], page_width: float) -> tuple[float, float] | None:
    left = [line for line in lines if line.x_end < page_width * 0.52]
    right = [line for line in lines if line.x > page_width * 0.52]
    if len(left) < 2 or len(right) < 2:
        return None
    paired = [
        (left_line, right_line)
        for right_line in right
        for left_line in left
        if abs(left_line.y - right_line.y) <= max(left_line.size, right_line.size) * 1.25
    ]
    if len({id(pair[0]) for pair in paired}) < 2 or len({id(pair[1]) for pair in paired}) < 2:
        return None
    top = min(min(pair[0].y, pair[1].y) for pair in paired)
    bottom = max(max(pair[0].y, pair[1].y) for pair in paired)
    # Text running across the middle between the pairs means side notes around a body, not two columns.
    typical_size = max(8, min(line.size for pair in paired for line in pair))
    if any(top - typical_size * 0.5 < line.y < bottom + typical_size * 0.5 and line.x < page_width * 0.52 < line.x_end for line in lines):
        return None
    return top - typical_size * 0.5, bottom + typical_size * 0.5


def render_page(document, page, fallback_text: str, available_width_pt: float, *, start_new_page: bool = False, page_top_pt: float = 0, page_bottom_pt: float = 0, extraction: tuple[list[TextLine], bool] | None = None, footer_line: TextLine | None = None, header_line: TextLine | None = None, numbered_lines: set[int] | None = None, list_num_id: int | None = None, left_edge_pt: float = 54, right_margin_pt: float | None = None) -> None:
    """Render positioned text as editable paragraphs and optional two-column table."""
    lines, had_text_fragments = extraction if extraction is not None else extract_lines(page)
    if footer_line is not None or header_line is not None:
        lines = [line for line in lines if line is not footer_line and line is not header_line]
    page_width = float(page.cropbox.width)
    if not lines:
        first = True
        for text in fallback_text.splitlines() if not had_text_fragments else []:
            if text.strip():
                paragraph = document.add_paragraph(_clean_text(text.strip()))
                if first and start_new_page:
                    paragraph.paragraph_format.page_break_before = True
                first = False
        if first:
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.page_break_before = start_new_page
        return

    first_y = min(line.y for line in lines)
    last_line = max(lines, key=lambda line: line.y)
    target_last_y = float(page.cropbox.height) - page_bottom_pt - max(12, last_line.size * 0.9) - 5
    vertical_scale = min(1.0, max(0.75, (target_last_y - first_y) / (last_line.y - first_y))) if last_line.y > first_y else 1.0

    right_edge = justified_right_edge(lines)
    text_right = page_width - right_margin_pt if right_margin_pt is not None else None
    region = _column_region(lines, page_width)
    if region is None:
        _render_lines(document, lines, page_width, left_edge_pt, start_new_page=start_new_page, page_top_pt=page_top_pt, vertical_scale=vertical_scale, numbered_lines=numbered_lines, list_num_id=list_num_id, right_edge=right_edge, text_right=text_right)
        return

    top, bottom = region
    column_lines = [line for line in lines if top <= line.y <= bottom and (line.x_end < page_width * 0.52 or line.x > page_width * 0.52)]
    if len(column_lines) < 4:
        _render_lines(document, lines, page_width, left_edge_pt, start_new_page=start_new_page, page_top_pt=page_top_pt, vertical_scale=vertical_scale, numbered_lines=numbered_lines, list_num_id=list_num_id, right_edge=right_edge, text_right=text_right)
        return
    before = [line for line in lines if line.y < top]
    after = [line for line in lines if line.y > bottom]
    middle_other = [line for line in lines if top <= line.y <= bottom and line not in column_lines]
    opening_lines = before + [line for line in middle_other if line.y < min(item.y for item in column_lines)]
    _render_lines(document, opening_lines, page_width, left_edge_pt, start_new_page=start_new_page, page_top_pt=page_top_pt if opening_lines else None, vertical_scale=vertical_scale, numbered_lines=numbered_lines, list_num_id=list_num_id, right_edge=right_edge, text_right=text_right)
    if not opening_lines:
        # A page that begins with columns needs a body-level anchor before its table.
        anchor = document.add_paragraph()
        anchor.paragraph_format.page_break_before = start_new_page
        anchor.paragraph_format.space_after = Pt(0)
        anchor.paragraph_format.line_spacing = Pt(1)
        anchor.paragraph_format.space_before = Pt(max(0, min(item.y for item in column_lines) - page_top_pt))
        anchor.add_run().font.size = Pt(1)
    table = document.add_table(rows=1, cols=2)
    table.autofit = False
    for column in table.columns:
        column.width = Pt(available_width_pt / 2)
    left_cell, right_cell = table.rows[0].cells
    left_cell.width = right_cell.width = Pt(available_width_pt / 2)
    _render_lines(left_cell, sorted((line for line in column_lines if line.x_end < page_width * 0.52), key=lambda line: line.y), page_width, left_edge_pt, in_column=True, vertical_scale=vertical_scale, numbered_lines=numbered_lines, list_num_id=list_num_id)
    _render_lines(right_cell, sorted((line for line in column_lines if line.x > page_width * 0.52), key=lambda line: line.y), page_width, page_width * 0.52, in_column=True, vertical_scale=vertical_scale, numbered_lines=numbered_lines, list_num_id=list_num_id)
    _render_lines(document, [line for line in middle_other if line.y >= min(item.y for item in column_lines)] + after, page_width, left_edge_pt, vertical_scale=vertical_scale, numbered_lines=numbered_lines, list_num_id=list_num_id, right_edge=right_edge, text_right=text_right)
