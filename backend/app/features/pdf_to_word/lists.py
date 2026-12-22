"""Turn typed numbers and bullets at the start of paragraphs into real Word lists."""

from copy import deepcopy
import re

from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Pt
from docx.text.paragraph import Paragraph

from .layout import MARKER, SYMBOL_BULLETS

ROMAN = "i ii iii iv v vi vii viii ix x xi xii xiii xiv xv xvi xvii xviii xix xx".split()
SYMBOL_CODES = {bullet: chr(code) for code, bullet in SYMBOL_BULLETS.items()}


class _Sequence:
    """Markers that count on from each other, followed as Word counts them, so no number can change."""

    def __init__(self, family: tuple, parts: list[int], x: float) -> None:
        self.family, self.x, self.level = family, x, len(parts) - 1
        self.starts, self.now, self.items = list(parts), list(parts), []

    def fits(self, family: tuple, parts: list[int], x: float) -> bool:
        level = len(parts) - 1
        if family != self.family or level < self.level or (level == 0 and abs(x - self.x) > 10):
            return False
        if level < len(self.now):
            return parts[:level] == self.now[:level] and parts[level] == self.now[level] + 1
        return level == len(self.now) and parts[:level] == self.now and (level == len(self.starts) or parts[level] == self.starts[level])

    def add(self, item: tuple, parts: list[int]) -> None:
        self.now = list(parts)
        self.starts += parts[len(self.starts):]
        self.items.append((item, len(parts) - 1))


def _readings(marker: str) -> list[tuple[tuple, list[int]]]:
    """What a marker can count as: "i." is a roman 1 or the ninth letter."""
    prefix, core, suffix = re.fullmatch(r"([\[(]?)(.+?)([\].)]?)", marker).groups()
    if core[0].isdigit():
        parts = core.split(".")
        if any(part != str(int(part)) for part in parts):
            return []  # Word would drop a leading zero.
        return [((prefix, "decimal", suffix, len(parts) > 1), [int(part) for part in parts])]
    readings = [((prefix, "lowerLetter", suffix, False), [ord(core) - 96])] if len(core) == 1 else []
    if core in ROMAN:
        readings.append(((prefix, "lowerRoman", suffix, False), [ROMAN.index(core) + 1]))
    return sorted(readings, key=lambda reading: reading[1] != [1])


def make_lists(document) -> None:
    """A number that follows no other and starts no list stays typed text."""
    sequences: list[_Sequence] = []
    bullets: dict[tuple[str, str], list] = {}
    for element in document.element.body.iter(qn("w:p")):
        paragraph = Paragraph(element, document._body)
        runs = paragraph.runs
        stops = paragraph.paragraph_format.tab_stops
        match = re.match(rf"({MARKER})(\s+\S|$)", runs[0].text) if runs else None
        if match is None or not len(stops) or paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER or any(stop.alignment == WD_TAB_ALIGNMENT.RIGHT for stop in stops):
            continue  # A right tab leads to a contents row's page number.
        if not match.group(2) and (len(runs) < 3 or runs[1].text != "\t"):
            continue
        marker, item = match.group(1), (paragraph, match.group(1))
        if not marker.strip("[(.)]").isalnum() and not marker[0].isdigit():
            font = runs[0].font.name
            bullets.setdefault((marker, font if font in ("Symbol", "Wingdings") else ""), []).append((item, 0))
            continue
        settings = paragraph.paragraph_format
        x = (settings.left_indent or Pt(0)).pt + (settings.first_line_indent or Pt(0)).pt
        readings = _readings(marker)
        found = next(((sequence, parts) for sequence in reversed(sequences) for family, parts in readings if sequence.fits(family, parts, x)), None)
        if found is None and readings:
            found = _Sequence(readings[0][0], readings[0][1], x), readings[0][1]
            sequences.append(found[0])
        if found is not None:
            found[0].add(item, found[1])
    for (bullet, font), items in bullets.items():
        fonts = f'<w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:hint="default"/></w:rPr>' if font else ""
        _apply(document, [("bullet", 1, SYMBOL_CODES[bullet] if font else bullet, fonts)], items)
    for sequence in sequences:
        if len(sequence.items) > 1 or sequence.starts[-1] <= 1:
            prefix, number_format, suffix, _multilevel = sequence.family
            _apply(document, [
                (number_format, start, prefix + ".".join(f"%{part + 1}" for part in range(level + 1)) + suffix, "")
                for level, start in enumerate(sequence.starts)
            ], sequence.items)


def _apply(document, levels: list[tuple[str, int, str, str]], items: list) -> None:
    """Add one Word list and move its paragraphs' typed markers into it. Indents and tabs stay the paragraphs' own."""
    numbering = document.part.numbering_part.element
    abstract_id = max((int(value) for value in numbering.xpath("./w:abstractNum/@w:abstractNumId")), default=-1) + 1
    abstract = parse_xml(
        f'<w:abstractNum {nsdecls("w")} w:abstractNumId="{abstract_id}"><w:multiLevelType w:val="multilevel"/>'
        + "".join(
            f'<w:lvl w:ilvl="{level}"><w:start w:val="{start}"/><w:numFmt w:val="{number_format}"/><w:lvlText w:val="{text}"/><w:lvlJc w:val="left"/>{fonts}</w:lvl>'
            for level, (number_format, start, text, fonts) in enumerate(levels)
        ) + "</w:abstractNum>"
    )
    first_num = numbering.find(qn("w:num"))
    if first_num is not None:
        first_num.addprevious(abstract)  # Word requires every definition before the lists that use it.
    else:
        numbering.append(abstract)
    num_id = numbering.add_num(abstract_id).numId
    for (paragraph, marker), level in items:
        first, second = (paragraph.runs + [None])[:2]
        properties = paragraph._p.get_or_add_pPr()
        num_pr = properties.get_or_add_numPr()
        num_pr.get_or_add_ilvl().val = level
        num_pr.get_or_add_numId().val = num_id
        if first._r.rPr is not None:
            # Word draws the number with the paragraph mark's formatting.
            properties.insert_element_before(deepcopy(first._r.rPr), "w:sectPr", "w:pPrChange")
        if first.text == marker:
            first._r.getparent().remove(first._r)
            second._r.getparent().remove(second._r)
        else:
            first.text = first.text[len(marker):].lstrip()
