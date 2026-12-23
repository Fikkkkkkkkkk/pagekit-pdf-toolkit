"""Puts fonts into a PDF that only names them. Every letter keeps the width it had, so no line moves."""

import re
import struct

from pypdf._codecs import adobe_glyphs, charset_encoding
from pypdf._codecs.core_font_metrics import CORE_FONT_METRICS
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject

from ..edit_pdf import fonts


def is_missing(font: DictionaryObject) -> bool:
    descriptor = font.get("/FontDescriptor")
    descriptor = descriptor.get_object() if descriptor is not None else {}
    return font.get("/Subtype") in ("/Type1", "/TrueType", "/MMType1", "/CIDFontType0", "/CIDFontType2") and not any(key in descriptor for key in ("/FontFile", "/FontFile2", "/FontFile3"))


def _letters(font: DictionaryObject, name: str) -> dict[int, str]:
    """What each code stands for."""
    encoding = font["/Encoding"] if "/Encoding" in font else None
    base = encoding.get("/BaseEncoding") if isinstance(encoding, DictionaryObject) else encoding
    if re.search("symbol", name, re.I) and base is None:
        base = "/Symbol"
    elif re.search("dingbats", name, re.I):
        base = "/ZapfDingbats"
    elif base is None:
        base = "/WinAnsiEncoding" if font.get("/Subtype") == "/TrueType" else "/StandardEncoding"
    letters = dict(enumerate(charset_encoding.get(base) or charset_encoding["/StandardEncoding"]))
    if isinstance(encoding, DictionaryObject) and "/Differences" in encoding:
        code = 0
        for item in encoding["/Differences"]:
            if isinstance(item, (int, float)):
                code = int(item)
                continue
            found = adobe_glyphs.get(str(item)) or (chr(int(match[1], 16)) if (match := re.fullmatch(r"/uni([0-9A-Fa-f]{4})", str(item))) else "")
            letters[code] = found
            code += 1
    return {code: letter for code, letter in letters.items() if len(letter) == 1 and (ord(letter) > 32 or letter == " ")}


def _face(name: str, flags: int, letters: str) -> fonts.Face | None:
    plain = re.sub(r"[^a-z]", "", name.lower())
    bold, italic = bool(re.search("bold|black|heavy", plain)), bool(re.search("italic|oblique", plain) or flags & 64)
    named = next((key for key in fonts.SYSTEM if plain.startswith(key)), None)
    family = "courier" if "courier" in plain or flags & 1 else "times" if re.search("times|roman|serif|georgia|garamond", plain) and "sans" not in plain or flags & 2 else "helvetica"
    style = {(True, True): "bi", (True, False): "bd", (False, True): "i", (False, False): ""}[bold, italic]
    choices = [fonts.SYSTEM[named][min(1 + bold + 2 * italic, len(fonts.SYSTEM[named]) - 1)]] if named else []
    if re.search("symbol|dingbats", plain):
        choices.append("seguisym.ttf")
    faces = [face for face in map(fonts.load, [*choices, f"{fonts.FILES[family]}{style}.ttf"]) if face and "glyf" in face.tables]
    return max(faces, key=lambda face: sum(ord(letter) in face.characters for letter in letters), default=None)


def put_in(writer, font: DictionaryObject) -> bool:
    """Gives a simple font its letters. Fonts for Chinese, Japanese, and Korean, or with unknown letters, are left as they are."""
    if font["/Subtype"].startswith("/CID"):
        return False
    descriptor = font["/FontDescriptor"] if "/FontDescriptor" in font else DictionaryObject()
    name = re.sub(r"^/([A-Z]{6}\+)?", "", str(font.get("/BaseFont", "/Arial")))
    letters = _letters(font, name)
    face = _face(name, int(descriptor.get("/Flags", 0)), "".join(letters.values()))
    if face is None:
        return False
    letters = {code: letter for code, letter in letters.items() if ord(letter) in face.characters}
    own = {int(font.get("/FirstChar", 0)) + index: float(width) for index, width in enumerate(font["/Widths"])} if "/Widths" in font else {}
    core = CORE_FONT_METRICS.get(name) if not own else None
    widths, parts, stretch = [], [], []
    for code, letter in letters.items():
        natural = face.width(face.characters[ord(letter)])
        width = own.get(code) or (core.character_widths.get(letter) if core else None) or natural
        widths.append(width)
        parts.append((((face.characters[ord(letter)], 0, 0),), width))
        stretch.append(1 if not natural or width / natural > 0.98 else max(width / natural, 0.4))  # Squeezed when it would run into the next letter.
    # A table that says which glyph each code draws, as for a font of symbols: no other encoding can get in between.
    glyphs = [0] * 256
    for index, code in enumerate(letters):
        glyphs[code] = face.glyph_count + index
    rows = struct.pack(">HHHHHHH", 4, 32 + 512, 0, 4, 4, 1, 0) + struct.pack(">HHHHHhhHH", 0xF0FF, 0xFFFF, 0, 0xF000, 0xFFFF, 0, 1, 4, 0) + struct.pack(">256H", *glyphs)
    codes = struct.pack(">HHHHI", 0, 1, 3, 0, 12) + rows
    program = DecodedStreamObject()
    program.set_data(face.subset(set(), parts, stretch, {"cmap": codes}))
    program[NameObject("/Length1")] = NumberObject(len(program.get_data()))
    base = NameObject(f"/PKPDFA+{re.sub('[^A-Za-z0-9-]', '', name) or 'Font'}")
    first, last = min(letters), max(letters)
    by_code = dict(zip(letters, widths))
    font.update({
        NameObject("/Subtype"): NameObject("/TrueType"), NameObject("/BaseFont"): base, NameObject("/FirstChar"): NumberObject(first), NameObject("/LastChar"): NumberObject(last),
        NameObject("/Widths"): ArrayObject(FloatObject(round(by_code.get(code, 0), 3)) for code in range(first, last + 1)),
        NameObject("/FontDescriptor"): writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/FontDescriptor"), NameObject("/FontName"): base, NameObject("/Flags"): NumberObject(int(descriptor.get("/Flags", 0)) & ~32 | 4),
            NameObject("/FontBBox"): ArrayObject(FloatObject(round(value, 1)) for value in face.box), NameObject("/ItalicAngle"): NumberObject(int(descriptor.get("/ItalicAngle", 0))),
            NameObject("/Ascent"): FloatObject(round(face.ascent, 1)), NameObject("/Descent"): FloatObject(round(face.descent, 1)), NameObject("/CapHeight"): NumberObject(700), NameObject("/StemV"): NumberObject(80),
            NameObject("/FontFile2"): writer._add_object(program.flate_encode())})),
    })
    if "/ToUnicode" not in font:  # Without the encoding, this keeps the text searchable.
        lines = [f"<{code:02X}> <{letter.encode('utf-16-be').hex().upper()}>" for code, letter in letters.items()]
        blocks = "\n".join(f"{len(part)} beginbfchar\n" + "\n".join(part) + "\nendbfchar" for part in (lines[at:at + 100] for at in range(0, len(lines), 100)))
        table = DecodedStreamObject()
        table.set_data(f"/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CMapName /PageKit def\n/CMapType 2 def\n1 begincodespacerange\n<00> <FF>\nendcodespacerange\n{blocks}\nendcmap\nend\nend".encode())
        font[NameObject("/ToUnicode")] = writer._add_object(table.flate_encode())
    font.pop("/Encoding", None)
    return True
