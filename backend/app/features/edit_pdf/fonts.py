"""Fonts for added text outside the PDF's built-in Western letters, such as Arabic.

The font files come from the computer that runs PageKit. Only the glyphs used are put in the PDF.
Joining, ligatures, and vowel marks follow the font's own OpenType rules (GSUB and GPOS).
shortcut: covers what Arabic, Hebrew, Greek, and Cyrillic need; use a shaping library (HarfBuzz) for scripts such as Hindi or Thai.
"""

import struct
import unicodedata
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject, TextStringObject

from .validation import EditValidationError

FILES = {"helvetica": "arial", "times": "times", "courier": "cour"}
NAMES = {"arial": "Arial", "times": "TimesNewRoman", "cour": "CourierNew", "msyh": "MicrosoftYaHei", "malgun": "MalgunGothic", "seguisym": "SegoeUISymbol"}
# For letters that the chosen font lacks: signs such as ✓, Chinese and Japanese, and Korean. Each as regular and bold.
OTHERS = (("seguisym.ttf", "seguisym.ttf"), ("msyh.ttc", "msyhbd.ttc"), ("malgun.ttf", "malgunbd.ttf"))
# Fonts that many PDFs use, each as regular, bold, italic, and both. When the PDF's own copy lacks a letter, the whole font can take over.
SYSTEM = {
    "calibri": ("Calibri", "calibri.ttf", "calibrib.ttf", "calibrii.ttf", "calibriz.ttf"), "cambria": ("Cambria", "cambria.ttc", "cambriab.ttf", "cambriai.ttf", "cambriaz.ttf"),
    "georgia": ("Georgia", "georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf"), "verdana": ("Verdana", "verdana.ttf", "verdanab.ttf", "verdanai.ttf", "verdanaz.ttf"),
    "tahoma": ("Tahoma", "tahoma.ttf", "tahomabd.ttf"), "trebuchet": ("TrebuchetMS", "trebuc.ttf", "trebucbd.ttf", "trebucit.ttf", "trebucbi.ttf"),
    "segoe": ("SegoeUI", "segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf"), "candara": ("Candara", "candara.ttf", "candarab.ttf", "candarai.ttf", "candaraz.ttf"),
    "constantia": ("Constantia", "constan.ttf", "constanb.ttf", "constani.ttf", "constanz.ttf"), "corbel": ("Corbel", "corbel.ttf", "corbelb.ttf", "corbeli.ttf", "corbelz.ttf"),
    "garamond": ("Garamond", "gara.ttf", "garabd.ttf", "garait.ttf"), "bookman": ("BookmanOldStyle", "bookos.ttf", "bookosb.ttf", "bookosi.ttf", "bookosbi.ttf"),
}
SYSTEM_NAMES = {file.split(".")[0]: name + style for name, *files in SYSTEM.values() for file, style in zip(files, ("", "-Bold", "-Italic", "-BoldItalic"))}
MIRRORED = dict(zip("()[]{}<>«»", ")(][}{><»«"))
JOINER, NON_JOINER, TATWEEL, SHADDA = "\u200d", "\u200c", "\u0640", "\u0651"


class Face:
    def __init__(self, path: Path):
        self.data = path.read_bytes()
        stem = path.stem.lower()
        family = next((name for name in NAMES if stem.startswith(name)), "")
        self.name = SYSTEM_NAMES[stem] if stem in SYSTEM_NAMES else NAMES[family] + {"": "", "bd": "-Bold", "i": "-Italic", "bi": "-BoldItalic"}.get(stem[len(family):], "")
        self.tables = {}
        start = self.u32(12) if self.data[:4] == b"ttcf" else 0  # Of several fonts in one file, the first.
        for index in range(self.u16(start + 4)):
            at = start + 12 + 16 * index
            self.tables[self.data[at:at + 4].decode("latin-1")] = (self.u32(at + 8), self.u32(at + 12))
        head, hhea = self.tables["head"][0], self.tables["hhea"][0]
        self.scale = 1000 / self.u16(head + 18)
        self.box = [self.s16(head + 36 + 2 * index) * self.scale for index in range(4)]
        self.ascent, self.descent = self.s16(hhea + 4) * self.scale, self.s16(hhea + 6) * self.scale
        self.metric_count, self.glyph_count = self.u16(hhea + 34), self.u16(self.tables["maxp"][0] + 4)
        self.long_offsets = self.s16(head + 50)
        self.characters = self._characters()
        self.forms = {tag: self._singles(tag) for tag in ("init", "medi", "fina", "isol")}
        self.ligatures = [self._ligatures(tag) for tag in ("rlig", "liga")]
        self.joined_marks = [self._ligatures("ccmp"), self.ligatures[0]]
        self.marks = self._marks()

    def u16(self, at: int) -> int:
        return struct.unpack_from(">H", self.data, at)[0]

    def s16(self, at: int) -> int:
        return struct.unpack_from(">h", self.data, at)[0]

    def u32(self, at: int) -> int:
        return struct.unpack_from(">I", self.data, at)[0]

    def list16(self, at: int) -> list[int]:
        count = self.u16(at)
        return list(struct.unpack_from(f">{count}H", self.data, at + 2))

    def width(self, glyph: int) -> float:
        return self.u16(self.tables["hmtx"][0] + 4 * min(glyph, self.metric_count - 1)) * self.scale

    def _characters(self) -> dict[int, int]:
        start = self.tables["cmap"][0]
        found = {}
        for index in range(self.u16(start + 2)):
            at = start + 4 + 8 * index
            if (self.u16(at), self.u16(at + 2)) in ((3, 1), (3, 10), (0, 3), (0, 4)):
                found[self.u16(start + self.u32(at + 4))] = start + self.u32(at + 4)
        result = {}
        if 4 in found:
            at = found[4]
            size = self.u16(at + 6)
            for index in range(0, size, 2):
                end, first = self.u16(at + 14 + index), self.u16(at + 16 + size + index)
                delta, place = self.u16(at + 16 + 2 * size + index), at + 16 + 3 * size + index
                offset = self.u16(place)
                for code in range(first, end + 1):
                    if code == 0xFFFF:
                        continue
                    glyph = self.u16(place + offset + 2 * (code - first)) if offset else code
                    if glyph or not offset:
                        result[code] = (glyph + delta) & 0xFFFF
        if 12 in found:
            at = found[12]
            for index in range(self.u32(at + 12)):
                first, end, glyph = struct.unpack_from(">III", self.data, at + 16 + 12 * index)
                result.update((code, glyph + code - first) for code in range(first, end + 1))
        return {code: glyph for code, glyph in result.items() if glyph}

    def _subtables(self, table: str, tag: str) -> list[tuple[int, int]]:
        """(kind, position) of each rule table of a feature, for Arabic where the font tells scripts apart."""
        if table not in self.tables:
            return []
        start = self.tables[table][0]
        scripts, features, lookups = (start + self.u16(start + at) for at in (4, 6, 8))
        chosen = range(self.u16(features))
        if table == "GSUB":
            names = {self.data[scripts + 2 + 6 * index:scripts + 6 + 6 * index]: scripts + self.u16(scripts + 6 + 6 * index) for index in range(self.u16(scripts))}
            script = names.get(b"arab")
            if script is None or not self.u16(script):
                return []
            chosen = self.list16(script + self.u16(script) + 4)
        rules = set()
        for index in chosen:
            at = features + 2 + 6 * index
            if self.data[at:at + 4] == tag.encode():
                rules.update(self.list16(features + self.u16(at + 4) + 2))
        result = []
        for rule in sorted(rules):
            at = lookups + self.u16(lookups + 2 + 2 * rule)
            kind = self.u16(at)
            for offset in self.list16(at + 4):
                if kind == (7 if table == "GSUB" else 9):  # The rule sits further away in the file.
                    result.append((self.u16(at + offset + 2), at + offset + self.u32(at + offset + 4)))
                else:
                    result.append((kind, at + offset))
        return result

    def _coverage(self, at: int) -> dict[int, int]:
        if self.u16(at) == 1:
            return {glyph: index for index, glyph in enumerate(self.list16(at + 2))}
        result = {}
        for index in range(self.u16(at + 2)):
            first, last, start = struct.unpack_from(">HHH", self.data, at + 4 + 6 * index)
            result.update((glyph, start + glyph - first) for glyph in range(first, last + 1))
        return result

    def _singles(self, tag: str) -> dict[int, int]:
        result = {}
        for kind, at in self._subtables("GSUB", tag):
            if kind != 1:
                continue
            covered = self._coverage(at + self.u16(at + 2))
            for glyph, index in covered.items():
                result.setdefault(glyph, (glyph + self.u16(at + 4)) & 0xFFFF if self.u16(at) == 1 else self.u16(at + 6 + 2 * index))
        return result

    def _ligatures(self, tag: str) -> dict[int, list[tuple[list[int], int]]]:
        result: dict[int, list] = {}
        for kind, at in self._subtables("GSUB", tag):
            if kind != 4:
                continue
            for glyph, index in self._coverage(at + self.u16(at + 2)).items():
                group = at + self.u16(at + 6 + 2 * index)
                for offset in self.list16(group):
                    count = self.u16(group + offset + 2) - 1
                    rest = list(struct.unpack_from(f">{count}H", self.data, group + offset + 4))
                    result.setdefault(glyph, []).append((rest, self.u16(group + offset)))
        return result

    def _marks(self) -> list[tuple]:
        result = []
        for tag in ("mark", "mkmk"):
            for kind, at in self._subtables("GPOS", tag):
                if kind in (4, 5, 6):
                    marks, bases, classes, mark_array, base_array = (self.u16(at + 2 + 2 * index) for index in range(5))
                    result.append((kind, self._coverage(at + marks), self._coverage(at + bases), classes, at + mark_array, at + base_array))
        return result

    def attach(self, mark: int, base: int, part: int, to_mark: bool) -> tuple[float, float] | None:
        """Where a mark goes, from the start of the glyph (or mark) that carries it."""
        for kind, marks, bases, classes, mark_array, base_array in self.marks:
            if mark not in marks or base not in bases or (kind == 6) != to_mark:
                continue
            group, own = self.u16(mark_array + 2 + 4 * marks[mark]), mark_array + self.u16(mark_array + 4 + 4 * marks[mark])
            table, row = base_array, bases[base]
            if kind == 5:  # A ligature has places for the marks of each of its letters.
                table += self.u16(base_array + 2 + 2 * row)
                row = min(part, self.u16(table) - 1)
            offset = self.u16(table + 2 + 2 * (row * classes + group))
            if offset:
                place = table + offset
                return (self.s16(place + 2) - self.s16(own + 2)) * self.scale, (self.s16(place + 4) - self.s16(own + 4)) * self.scale
        return None

    def missing(self, text: str) -> str | None:
        return next((char for char in text if char != "\n" and unicodedata.category(char) != "Cf" and ord(char) not in self.characters), None)

    def subset(self, used: set[int], joined: list[tuple[tuple, float]], stretch: list[float] | None = None, more: dict[str, bytes] | None = None) -> bytes:
        """The same font with the outlines of unused glyphs left out, and new glyphs added at the end: others joined at the given places, and a width.
        `stretch` makes each new glyph wider or narrower, and `more` adds tables."""
        glyf, loca = self.tables["glyf"][0], self.tables["loca"][0]

        def outline(glyph: int) -> bytes:
            first, last = (self.u32(loca + 4 * at) if self.long_offsets else 2 * self.u16(loca + 2 * at) for at in (glyph, glyph + 1))
            return self.data[glyf + first:glyf + last]

        waiting, kept = [0, *used, *(glyph for parts, _ in joined for glyph, _, _ in parts)], {}
        while waiting:
            glyph = waiting.pop()
            if glyph in kept:
                continue
            kept[glyph] = data = outline(glyph)
            if len(data) > 10 and struct.unpack_from(">h", data)[0] < 0:  # Built from other glyphs, as é is from e.
                at, flags = 10, 0x20
                while flags & 0x20:
                    flags, part = struct.unpack_from(">HH", data, at)
                    waiting.append(part)
                    at += (8 if flags & 1 else 6) + (2 if flags & 8 else 4 if flags & 0x40 else 8 if flags & 0x80 else 0)
        count, metrics = self.glyph_count + len(joined), b""
        for new, (parts, width) in enumerate(joined, self.glyph_count):
            boxes, places, wider = [], b"", stretch[new - self.glyph_count] if stretch else 1
            for index, (glyph, x, y) in enumerate(parts):
                x, y = round(x / self.scale), round(y / self.scale)
                if kept[glyph]:
                    left, bottom, right, top = struct.unpack_from(">4h", kept[glyph], 2)
                    boxes.append((round(left * wider) + x, bottom + y, round(right * wider) + x, top + y))
                    places += struct.pack(">HHhh", 0x3 | (0x20 if index < len(parts) - 1 else 0) | (0x200 if not index and wider == 1 else 0) | (0x40 if wider != 1 else 0), glyph, x, y)
                    places += struct.pack(">hh", round(wider * 0x4000), 0x4000) if wider != 1 else b""
            edges = [pick(values) for pick, values in zip((min, min, max, max), zip(*boxes))] or [0] * 4
            kept[new] = struct.pack(">5h", -1, *edges) + places if boxes else b""
            metrics += struct.pack(">Hh", round(width / self.scale), edges[0])
        outlines, offsets = bytearray(), []
        for glyph in range(count + 1):
            offsets.append(len(outlines))
            data = kept.get(glyph, b"")
            outlines += data + bytes(-len(data) % 4)
        tables = {tag: self.data[at:at + size] for tag, (at, size) in self.tables.items() if tag in ("cvt ", "fpgm", "head", "hhea", "hmtx", "maxp", "prep")}
        tables["head"] = tables["head"][:8] + bytes(4) + tables["head"][12:50] + b"\0\1" + tables["head"][52:]
        if joined:
            whole = b"".join(struct.pack(">Hh", self.u16(self.tables["hmtx"][0] + 4 * min(glyph, self.metric_count - 1)), self.s16(self.tables["hmtx"][0] + (4 * glyph + 2 if glyph < self.metric_count else 2 * (self.metric_count + glyph)))) for glyph in range(self.glyph_count))
            tables["hmtx"] = whole + metrics
            tables["hhea"] = tables["hhea"][:34] + struct.pack(">H", count)
            deepest, most = struct.unpack(">HH", tables["maxp"][30:32] + tables["maxp"][28:30])
            tables["maxp"] = tables["maxp"][:4] + struct.pack(">H", count) + tables["maxp"][6:28] + struct.pack(">HH", max(most, *(len(parts) for parts, _ in joined)), deepest + 1)
        tables["glyf"], tables["loca"] = bytes(outlines), struct.pack(f">{len(offsets)}I", *offsets)
        tables.update(more or {})
        power = len(tables).bit_length() - 1
        header = struct.pack(">IHHHH", 0x10000, len(tables), 16 << power, power, 16 * len(tables) - (16 << power))
        place, body = 12 + 16 * len(tables), b""
        for tag, data in sorted(tables.items()):
            padded = data + bytes(-len(data) % 4)
            header += tag.encode() + struct.pack(">III", sum(struct.unpack(f">{len(padded) // 4}I", padded)) & 0xFFFFFFFF, place + len(body), len(data))
            body += padded
        return header + body


@lru_cache(maxsize=12)
def load(name: str) -> Face | None:
    try:
        return Face(Path(ImageFont.truetype(name).path))
    except (OSError, KeyError, struct.error):
        return None


def choose(font: str, bold: bool, italic: bool, text: str, named: str | None = None) -> Face:
    """The font that has every letter. Where the italic lacks some, as for Arabic, the text stands upright, as in browsers."""
    if named and len(SYSTEM[named]) > 1 + bold + 2 * italic:
        face = load(SYSTEM[named][1 + bold + 2 * italic])
        if face is not None and face.missing(text) is None:
            return face
    lacking = None
    for leaning in ((True, False) if italic else (False,)):
        style = {(True, True): "bi", (True, False): "bd", (False, True): "i", (False, False): ""}[bold, leaning]
        face = load(f"{FILES[font]}{style}.ttf")
        if face is None:
            continue
        lacking = face.missing(text)
        if lacking is None:
            return face
    for names in OTHERS:
        face = load(names[bold])
        if face is not None and face.missing(text) is None:
            return face
    if lacking:
        raise EditValidationError(f"The character “{lacking}” is not in PageKit's fonts. Remove it, or add it as an image.")
    raise EditValidationError("PageKit does not have the font needed for that language. Use Western letters, or add the words as an image.")


def right_to_left(line: str) -> bool:
    """A line reads the way of its first letter."""
    return next((kind != "L" for kind in map(unicodedata.bidirectional, line) if kind in ("L", "R", "AL")), False)


def _runs(line: str, rightward: bool | None = None) -> list[tuple[str, bool]]:
    """Pieces of a line from left to right as they are seen, each with whether it reads right to left (Unicode bidi, without embeddings)."""
    base = int(right_to_left(line) if rightward is None else rightward)  # A few Arabic words can be part of an English line.
    kinds = [unicodedata.bidirectional(char) for char in line]
    strong = "R" if base else "L"
    before, numbers = strong, "EN"
    for index, kind in enumerate(kinds):
        if kind == "NSM":
            kinds[index] = kinds[index - 1] if index else strong
        elif kind in ("L", "R", "AL"):
            before, numbers = "L" if kind == "L" else "R", "AN" if kind == "AL" else "EN"
            kinds[index] = before
        elif kind == "EN":
            kinds[index] = "L" if before == "L" else numbers  # After an Arabic letter, digits follow the Arabic rules.
    for index, kind in enumerate(kinds[1:-1], 1):  # 12.5 and 3/4 stay in one piece.
        if kind in ("CS", "ES") and kinds[index - 1] == kinds[index + 1] and kinds[index - 1] in ("EN", "AN") and (kind == "CS" or kinds[index - 1] == "EN"):
            kinds[index] = kinds[index - 1]
    for step in (1, -1):  # So does 25%, after a letter that is not Arabic.
        for index in range(len(kinds))[::step]:
            if kinds[index] == "ET" and 0 <= index - step < len(kinds) and kinds[index - step] == "EN":
                kinds[index] = "EN"
    kinds = ["N" if kind in ("EN", "AN") else kind for kind in kinds]
    waiting: list[int] = []
    pairs = []
    for index, char in enumerate(line):  # Both brackets of a pair go the same way.
        if char in "([{":
            waiting.append(index)
        elif char in ")]}":
            while waiting:
                start = waiting.pop()
                if line[start] + char in ("()", "[]", "{}"):
                    pairs.append((start, index))
                    break
    for start, end in sorted(pairs):
        inside = {"R" if kind == "N" else kind for kind in kinds[start + 1:end]} & {"L", "R"}
        if inside:
            earlier = next(("R" if kind == "N" else kind for kind in reversed(kinds[:start]) if kind in ("L", "R", "N")), strong)
            kinds[start] = kinds[end] = strong if strong in inside else inside.pop() if earlier != strong else strong
    index = 0
    while index < len(kinds):
        if kinds[index] in ("L", "R", "N"):
            index += 1
            continue
        end = index
        while end < len(kinds) and kinds[end] not in ("L", "R", "N"):
            end += 1
        sides = {"R" if side == "N" else side for side in (kinds[index - 1] if index else strong, kinds[end] if end < len(kinds) else strong)}
        kinds[index:end] = [sides.pop() if len(sides) == 1 else strong] * (end - index)
        index = end
    levels = [{"R": 1, "N": 2, "L": 2 * base}[kind] for kind in kinds]
    pieces: list[list] = []
    for char, level in zip(line, levels):
        if pieces and pieces[-1][1] == level:
            pieces[-1][0] += char
        else:
            pieces.append([char, level])
    for lowest in range(max(levels, default=0), 0, -1):
        start = 0
        while start < len(pieces):
            end = start
            while end < len(pieces) and pieces[end][1] >= lowest:
                end += 1
            pieces[start:end] = pieces[start:end][::-1]
            start = end + 1
    return [(text, level == 1) for text, level in pieces]


def _shape(face: Face, text: str, reversed_: bool, space: float) -> list[tuple[float, list[tuple[int, float, float, str]], str]]:
    """Letters with their marks, from left to right: (width, [(glyph, x, y, text)], the letters and marks as typed, but brackets as they are seen, which viewers turn around when copying)."""
    letters: list[dict] = []
    for char in text:
        if unicodedata.category(char) == "Cf":
            if letters and char in (JOINER, NON_JOINER):
                letters[-1]["after"] = char
            continue
        glyph = face.characters[ord(MIRRORED.get(char, char) if reversed_ else char)]
        if letters and unicodedata.category(char) in ("Mn", "Me"):
            letters[-1]["marks"].append((glyph, char, 0))
            letters[-1]["typed"] += char
        else:
            letters.append({"glyph": glyph, "text": char, "typed": MIRRORED.get(char, char) if reversed_ else char, "marks": [], "after": "", "parts": 1})
    init, medi, fina, isol = (face.forms[tag] for tag in ("init", "medi", "fina", "isol"))
    joins = lambda letter: letter["text"] == TATWEEL or letter["glyph"] in init
    links = [joins(first) and first["after"] != NON_JOINER and (second["glyph"] in fina or second["text"] == TATWEEL) for first, second in zip(letters, letters[1:])]
    for index, letter in enumerate(letters):
        left, right = index > 0 and links[index - 1], index < len(links) and links[index] or letter["after"] == JOINER
        table = medi if left and right else fina if left else init if right else isol
        letter["form"] = table.get(letter["glyph"], letter["glyph"])
    for letter in letters:
        letter["glyph"] = letter["form"]
    if any(unicodedata.bidirectional(char) == "AL" for char in text):
        for table in face.ligatures:
            index = 0
            while index < len(letters):
                for rest, ligature in table.get(letters[index]["glyph"], ()):
                    following = letters[index + 1:index + 1 + len(rest)]
                    if rest and [letter["glyph"] for letter in following] == rest:
                        whole = letters[index]
                        for letter in following:
                            whole["marks"] += [(glyph, char, part + whole["parts"]) for glyph, char, part in letter["marks"]]
                            whole["text"] += letter["text"]
                            whole["typed"] += letter["typed"]
                            whole["parts"] += letter["parts"]
                        whole["glyph"] = ligature
                        del letters[index + 1:index + 1 + len(rest)]
                        break
                index += 1
    result = []
    for letter in letters:
        width = face.width(letter["glyph"])
        letter["marks"].sort(key=lambda mark: (mark[2], mark[1] != SHADDA))
        for table in face.joined_marks:  # Some fonts draw a doubled letter's two marks as one glyph.
            index = 0
            while index + 1 < len(letter["marks"]):
                (first, char, part), (second, other, next_part) = letter["marks"][index:index + 2]
                whole = next((glyph for pair in ((first, second), (second, first)) for rest, glyph in table.get(pair[0], ()) if rest == [pair[1]]), None)
                if whole is not None and part == next_part:
                    letter["marks"][index:index + 2] = [(whole, char + other, part)]
                index += 1
        drawn, carrier = [(letter["glyph"], 0.0, 0.0, letter["text"])], None
        for glyph, char, part in letter["marks"]:
            place = carrier and carrier[3] == part and face.attach(glyph, carrier[0], 0, True)
            if place:
                x, y = carrier[1] + place[0], carrier[2] + place[1]
            else:
                x, y = face.attach(glyph, letter["glyph"], part, False) or ((width - face.width(glyph)) / 2, 0.0)
            carrier = (glyph, x, y, part)
            drawn.append((glyph, x, y, char))
        result.append((width + (space if letter["text"] == " " else 0), drawn, letter["typed"]))
    return result[::-1] if reversed_ else result


def set_line(face: Face, line: str, space: float = 0) -> tuple[float, list[tuple[int, float, float, str]]]:
    """A line's width and its glyphs from left to right, in thousandths of the text size."""
    at, glyphs = 0.0, []
    for text, reversed_ in _runs(line):
        for width, drawn, _ in _shape(face, text, reversed_, space):
            glyphs += [(glyph, at + x, y, char) for glyph, x, y, char in drawn]
            at += width
    return at, glyphs


class EmbeddedFont:
    """One font in the finished PDF. Its glyphs are filled in once all pages are drawn."""

    def __init__(self, writer: PdfWriter, face: Face):
        self.writer, self.face, self.used, self.widths, self.joined = writer, face, {}, {}, {}
        self.dictionary = DictionaryObject()
        self.reference = writer._add_object(self.dictionary)

    def _code(self, parts: tuple, text: str, width: float) -> int:
        """The number of a glyph of the face, or of a new one that joins several or shows nothing."""
        plain = len(parts) == 1 and parts[0][1:] == (0, 0) and self.used.get(parts[0][0], text) == text
        code = parts[0][0] if plain else self.joined.setdefault((parts, text, width), self.face.glyph_count + len(self.joined))
        self.used[code] = text
        self.widths[code] = width
        return code

    def unseen(self, text: str, width: float) -> int:
        """A glyph that shows nothing, for the words of a picture, so that they can be searched and copied."""
        return self._code((), text, width)

    def show(self, line: str, space: float, rightward: bool | None = None) -> tuple[float, list[tuple[int, float]]]:
        """The line's width, and its glyphs with the step back before each."""
        width, step, glyphs = 0.0, 0.0, []
        for text, reversed_ in _runs(line, rightward):
            for wide, drawn, typed in _shape(self.face, text, reversed_, space):
                # Joined letters and their marks are drawn as one glyph. The others of them go on unseen glyphs, because viewers
                # turn right-to-left words around when copying, one code at a time, and mix up marks placed one by one.
                own = self.face.width(drawn[0][0])
                share = own / sum(unicodedata.category(char) not in ("Mn", "Me") for char in typed)  # Viewers drop a letter that repeats in the same place.
                codes = [self._code(tuple((glyph, x + share - own, y) if reversed_ else (glyph, x, y) for glyph, x, y, _ in drawn), typed[0], share)]
                codes += [self._code((), char, 0 if unicodedata.category(char) in ("Mn", "Me") else share) for char in typed[1:]]
                codes = codes[::-1] if reversed_ else codes
                glyphs += [(code, 0 if index else step) for index, code in enumerate(codes)]
                step = own - wide
                width += wide
        return width, glyphs

    def finish(self) -> None:
        name = NameObject(f"/PKEDIT+{self.face.name}")  # Tells editors, this one too, what kind of font it is.
        program = DecodedStreamObject()
        program.set_data(self.face.subset({glyph for glyph in self.used if glyph < self.face.glyph_count}, [(parts, width) for parts, _, width in self.joined]))
        program = program.flate_encode()
        program[NameObject("/Length1")] = NumberObject(len(program.get_data()))
        descriptor = DictionaryObject({
            NameObject("/Type"): NameObject("/FontDescriptor"), NameObject("/FontName"): name, NameObject("/Flags"): NumberObject(4),
            NameObject("/FontBBox"): ArrayObject(FloatObject(round(value)) for value in self.face.box), NameObject("/ItalicAngle"): NumberObject(0),
            NameObject("/Ascent"): FloatObject(round(self.face.ascent)), NameObject("/Descent"): FloatObject(round(self.face.descent)),
            NameObject("/CapHeight"): FloatObject(round(self.face.ascent)), NameObject("/StemV"): NumberObject(80),
            NameObject("/FontFile2"): self.writer._add_object(program),
        })
        widths = ArrayObject()
        for glyph in sorted(self.used):
            widths += [NumberObject(glyph), ArrayObject([FloatObject(f"{self.widths[glyph]:.2f}")])]
        inner = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/CIDFontType2"), NameObject("/BaseFont"): name,
            NameObject("/CIDSystemInfo"): DictionaryObject({NameObject("/Registry"): TextStringObject("Adobe"), NameObject("/Ordering"): TextStringObject("Identity"), NameObject("/Supplement"): NumberObject(0)}),
            NameObject("/FontDescriptor"): self.writer._add_object(descriptor), NameObject("/CIDToGIDMap"): NameObject("/Identity"),
            NameObject("/DW"): NumberObject(0), NameObject("/W"): widths,
        })
        # Lets readers search and copy the words.
        lines = [f"<{glyph:04X}> <{text.encode('utf-16-be').hex()}>" for glyph, text in sorted(self.used.items())]
        blocks = "".join(f"{len(block)} beginbfchar\n" + "\n".join(block) + "\nendbfchar\n" for block in (lines[at:at + 100] for at in range(0, len(lines), 100)))
        names = DecodedStreamObject()
        names.set_data(("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
                        "/CMapName /Adobe-Identity-UCS def /CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
                        f"{blocks}endcmap CMapName currentdict /CMap defineresource pop end end").encode("ascii"))
        self.dictionary.update({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type0"), NameObject("/BaseFont"): name, NameObject("/Encoding"): NameObject("/Identity-H"),
            NameObject("/DescendantFonts"): ArrayObject([self.writer._add_object(inner)]), NameObject("/ToUnicode"): self.writer._add_object(names.flate_encode()),
        })
