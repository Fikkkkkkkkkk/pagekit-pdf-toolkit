"""PDF to PowerPoint: each page becomes a slide with its text, tables, shapes, and pictures as separate parts at their places."""

import re
from collections import Counter
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from statistics import median
from xml.sax.saxutils import escape, quoteattr

from PIL import Image

from ...shared.progress import ProgressReporter
from ..pdf_to_word import ocr
from ..pdf_to_word.conversion import PDF_ERRORS, all_lines, emu, open_pdf, page_art, page_pictures, parsed_once, picture_symbol_text, shape_look
from ..pdf_to_word.layout import BULLETS, MARKER, TableGrid, TextLine, TextSpan, real_letters, table_side_notes, with_gaps
from ..pdf_to_word.marks import mark_lines
from ..pdf_to_word.validation import WordConversionError
from .presentation import Presentation, Slide

BASELINE = 0.8  # How far down a line of exact height PowerPoint puts the letters' feet.
SINGLE = 1.2  # Line height of one line of text, in font sizes.
SLIDE_LIMITS = (72, 4032)  # Points: the smallest and largest side PowerPoint allows.
CELL_MARGIN = 1.5
SAFE_LINK = re.compile(r"(?i)(https?://|mailto:)")


class _Page:
    """One slide being filled. Pages of another size than most are scaled to fit, in the middle."""

    def __init__(self, slide: Slide, number: int, scale: float, left: float, top: float):
        self.slide, self.number, self.scale, self.left, self.top = slide, number, scale, left, top

    def frame(self, left: float, top: float, width: float, height: float, tag: str = "a", turn: str = "") -> str:
        return (f'<{tag}:xfrm{turn}><a:off x="{emu(self.left + left * self.scale)}" y="{emu(self.top + top * self.scale)}"/>'
                f'<a:ext cx="{max(1, emu(width * self.scale))}" cy="{max(1, emu(height * self.scale))}"/></{tag}:xfrm>')

    def add_picture(self, stream: BytesIO, left: float, top: float, width: float, height: float) -> None:
        number = self.slide.next_id()
        self.slide.shapes.append(f'<p:pic><p:nvPicPr><p:cNvPr id="{number}" name="Picture {number}"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="{self.slide.picture(stream.getvalue())}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
                                 f'<p:spPr>{self.frame(left, top, width, height)}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')

    def add_shape(self, left: float, top: float, width: float, height: float, commands, fill, line) -> None:
        number = self.slide.next_id()
        line = line and (*line[:2], line[2] * self.scale)
        self.slide.shapes.append(f'<p:sp><p:nvSpPr><p:cNvPr id="{number}" name="Shape {number}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr>{self.frame(left, top, width, height)}{shape_look(width, height, commands, fill, line)}</p:spPr></p:sp>')

    def add_text(self, left: float, top: float, width: float, height: float, paragraphs: str, wrap: bool, direction: str = "") -> None:
        number = self.slide.next_id()
        self.slide.shapes.append(f'<p:sp><p:nvSpPr><p:cNvPr id="{number}" name="Text {number}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr>{self.frame(left, top, width, height)}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
                                 f'<p:txBody><a:bodyPr{direction} wrap="{"square" if wrap else "none"}" lIns="0" tIns="0" rIns="0" bIns="0" rtlCol="0" anchor="t"><a:noAutofit/></a:bodyPr><a:lstStyle/>{paragraphs}</p:txBody></p:sp>')

    def run(self, text: str, span: TextSpan) -> str:
        text = re.sub(r"[\x00-\x08\x0b-\x1f\ufffe\uffff]", "", real_letters(text))
        if not text:
            return ""
        size = span.size * self.scale
        half = round(size * 2) / 2  # In small print, half a point more or less would break the lines at other words.
        size = min(4000, max(1, half if abs(half - size) < 0.06 else round(size, 1)))
        looks = f' lang="en-US" sz="{round(size * 100)}"' + ' b="1"' * span.bold + ' i="1"' * span.italic + ' u="sng"' * span.underline + ' strike="sngStrike"' * span.strike
        looks += ' baseline="30000"' if span.superscript else ' baseline="-25000"' if span.subscript else ""
        inner = f'<a:solidFill><a:srgbClr val="{span.color or "000000"}"/></a:solidFill>'
        inner += f'<a:highlight><a:srgbClr val="{span.shade}"/></a:highlight>' if span.shade else ""
        if span.font_name and not set(text.strip()) <= set(BULLETS):  # Symbol fonts have other shapes for these codes.
            inner += "".join(f"<a:{kind} typeface={quoteattr(span.font_name)}/>" for kind in ("latin", "ea", "cs"))
        if span.link and SAFE_LINK.match(span.link):
            inner += f'<a:hlinkClick r:id="{self.slide.relation("hyperlink", span.link, True)}"/>'
        elif span.link and re.fullmatch(r"#\d+", span.link) and int(span.link[1:]) != self.number:
            inner += f'<a:hlinkClick r:id="{self.slide.relation("slide", f"slide{int(span.link[1:]) + 1}.xml")}" action="ppaction://hlinksldjump"/>'
        if span.rtl and not text[-1].isalnum():
            text += "\u200f"  # Or PowerPoint puts dots at the end behind a note number that follows them.
        return f'<a:r><a:rPr{looks} dirty="0">{inner}</a:rPr><a:t>{escape(text)}</a:t></a:r>'

    def line_runs(self, line: TextLine) -> str:
        rtl = all(span.rtl for span in line.spans)
        spans = sorted(line.spans, key=lambda span: -span.x if rtl else span.x)
        parts = []
        if line.marker_text is not None and line.marker_body_x is not None:
            first = spans[0]
            if line.marker_text not in BULLETS:  # A bullet is written as PowerPoint's own.
                parts.append(self.run(line.marker_text + "\t", first))
            if len(spans) == 1:
                return "".join(parts) + self.run(first.text[len(line.marker_text):].lstrip(), first)
            spans = [span for span in spans if span.x >= line.marker_body_x - 0.5]
        for prefix, span, _ in with_gaps(spans, line):
            if span is spans[0] and parts:
                prefix = ""  # The tab after the number is there already.
            if span.image:  # Letters with no real character: shown as the PDF draws them, over a gap in the text.
                stream, width, height, depth = span.image
                self.add_picture(stream, span.x, span.y + depth - height, width, height)
                parts.append(self.run(prefix + "\u00a0" * max(1, round(width / (span.size * 0.25))), span))
            else:
                parts.append(self.run(prefix + span.text, span))
        return "".join(parts)


def _with_marker(line: TextLine) -> TextLine:
    """The line knowing its bullet or number, which PDF to Word only notes where a list needs it."""
    spans = sorted(line.spans, key=lambda span: span.x)
    if line.tab_stops or line.page_ref:  # A row of a list: every wide gap leads to a column.
        return replace(line, tab_stops=[span.x for before, span in zip(spans, spans[1:]) if span.x - before.x - before.width > span.size * 0.8])
    if line.marker_text is not None or spans[0].rtl:
        return line
    text = spans[0].text.strip()
    if len(spans) > 1 and re.fullmatch(MARKER, text) and spans[1].x - spans[0].x < spans[0].size * 4:
        return replace(line, marker_text=text, marker_body_x=spans[1].x)
    if text[:1] in tuple(BULLETS) and text[1:2] == " ":
        return replace(line, marker_text=text[0], marker_body_x=spans[0].x + spans[0].width * 2 / len(text) + spans[0].size * 0.1)
    return line


def _join_bullets(lines: list[TextLine]) -> list[TextLine]:
    """A bullet drawn a little higher or lower than its text goes back to it."""
    alone = [line for line in lines if not line.table and "".join(span.text for span in line.spans).strip() in tuple(BULLETS)]
    joined = {}
    for bullet in alone:
        near = [line for line in lines if not line.table and line not in alone and id(line) not in joined and abs(line.y - bullet.y) < line.size * 0.6 and 0 < line.x - bullet.x < line.size * 5]
        if near:
            text = min(near, key=lambda line: abs(line.y - bullet.y))
            joined[id(text)] = replace(text, marker_text=bullet.spans[0].text.strip(), marker_body_x=text.x, spans=[replace(bullet.spans[0], y=text.y), *text.spans])
            joined[id(bullet)] = None
    return [line for line in (joined.get(id(line), line) for line in lines) if line is not None]


def _apart(line: TextLine) -> list[TextLine]:
    """A line cut where its texts stand far apart, such as the labels of two boxes."""
    if line.tab_stops or line.page_ref or line.marker_text is not None:
        return [line]
    pieces: list[list[TextSpan]] = []
    for span in sorted(line.spans, key=lambda span: span.x):
        if pieces and span.x - (pieces[-1][-1].x + pieces[-1][-1].width) < span.size * 2.5:
            pieces[-1].append(span)
        else:
            pieces.append([span])
    return [replace(line, spans=piece) for piece in pieces]


def _read_symbols(lines: list[TextLine], drawn_pdf, number: int) -> None:
    """Arabic stored with a font's private codes: text where it can be read with certainty, else the picture of it stays."""
    picture_symbol_text(lines, drawn_pdf[number])
    found = [span for line in all_lines(lines) for span in line.spans if span.image]
    for span, word in zip(found, ocr.read_word_pictures([Image.open(span.image[0]) for span in found])):
        if word:
            span.text, span.image, span.font_name = word, None, None


def _look(line: TextLine) -> tuple:
    most = max(line.spans, key=lambda span: len(span.text))
    return round(most.size), line.bold, most.color


def _blocks(lines: list[TextLine]) -> list[list[TextLine]]:
    """Lines that belong in one text box: under each other, at an even distance, and of about the same size."""
    blocks: list[list[TextLine]] = []
    for line in sorted(lines, key=lambda line: (line.column, line.y, line.x)):
        for block in reversed(blocks[-4:]):
            last = block[-1]
            pitch = line.y - last.y
            usual = block[1].y - block[0].y if len(block) > 1 else pitch
            left, right = min(item.x for item in block), max(item.x_end for item in block)
            if last.column == line.column and 0 < pitch <= max(line.size, last.size) * 2.1 and pitch <= max(usual * 1.7, line.size * 1.5) and max(line.size, last.size) <= min(line.size, last.size) * 1.3 and line.x < right and line.x_end > left:
                block.append(line)
                break
        else:
            blocks.append([line])
    return blocks


def _setting(lines: list[TextLine], left: float, right: float) -> str:
    """How the lines stand between these edges: l, ctr, r, or just."""
    near = lambda values, by: max(values) - min(values) <= by
    starts, ends = [line.x for line in lines], [line.x_end for line in lines]
    middles = [(start + end) / 2 for start, end in zip(starts, ends)]
    if len(lines) == 1 or near(starts, 1.5) and near(ends, 1.5):
        before, after = starts[0] - left, right - ends[0]
        if before > 8 and abs(before - after) <= max(4, (right - left) * 0.02):
            return "ctr"
        return "r" if len(lines) == 1 and before > max(12, (right - left) * 0.4) and after < 3 else "l"
    if near(middles, 3) and not near(starts, 3):
        return "ctr"
    if near(ends, 1.5) and not near(starts, 3):
        return "r"
    return "l"


def _line_height(pitch: float, count: int, size: float) -> tuple[str, float, float]:
    """The setting for lines at this distance, the distance PowerPoint makes of it, and how much of it is above the letters' feet.

    PowerPoint rounds a distance to whole points, and a share of the letter size to whole percents, which is closer in long paragraphs.
    """
    points, percent = max(1, round(pitch)), max(1, round(pitch / size / SINGLE * 100))
    share = percent * size * SINGLE / 100
    if abs(points - pitch) * (count - 1) <= 1 or abs(share - pitch) >= abs(points - pitch):
        return f'<a:spcPts val="{points * 100}"/>', points, points * BASELINE
    return f'<a:spcPct val="{percent * 1000}"/>', share, share * 0.757 if percent > 100 else share - size * 0.235


def _paragraphs(page: _Page, lines: list[TextLine], left: float, right: float, setting: str, scale: float, tight: bool = False) -> tuple[str, float]:
    """The lines as paragraphs: wrapped lines stay one paragraph. In a table they flow; elsewhere they end where the PDF ends them.

    Also gives how far the first line's feet are below the top."""
    pitches = [below.y - above.y for above, below in zip(lines, lines[1:])]
    usual = min(pitches) if pitches else lines[0].size * SINGLE
    usual = median([pitch for pitch in pitches if pitch < usual * 1.2]) if pitches else usual
    if tight:  # A table row grows with its lines, so what is between them is given as space before them.
        usual = min(usual, max(line.size for line in lines) * SINGLE)
    groups: list[list[TextLine]] = []

    def even(index: int) -> bool:
        """Whether this line follows at the distance of its paragraph. Each paragraph in a box can have its own."""
        pitch = pitches[index - 1]
        if tight:
            return pitch <= usual * 1.2
        own = groups[-1][1].y - groups[-1][0].y if len(groups[-1]) > 1 else min(pitches[index - 1:index + 1])
        return own * 0.8 <= pitch <= own * 1.2

    for index, line in enumerate(lines):
        previous = lines[index - 1] if index else None
        if previous is not None and line.marker_text is None and setting in ("l", "just") and even(index) and _look(previous)[:2] == _look(line)[:2] and not line.tab_stops and not previous.tab_stops and not previous.page_ref and not line.page_ref:
            text = "".join(span.text for span in line.spans)
            first = (line.x_end - line.x) * len(text.split()[0]) / len(text) if text.split() else 0
            body = previous.marker_body_x if previous.marker_text is not None else groups[-1][-1].x
            hanging = not tight and len(groups[-1]) > 1 and groups[-1][1].x > groups[-1][0].x + 3  # As in a list of sources: back at the edge, the next one starts.
            if right - previous.x_end < first + line.size * 0.6 and (line.x <= groups[-1][0].x + 1 and not hanging or body is None or abs(line.x - body) < 3 or len(groups[-1]) == 1 and line.x - previous.x < (0 if tight else line.size * 6)):
                groups[-1].append(line)
                continue
        groups.append([line])
    written, top, foot, below = [], 0.0, 0.0, 0.0  # On the slide: the first line's feet, the last line's feet so far, and what its height leaves under them.
    for group in groups:
        first = group[0]
        body = first.marker_body_x if first.marker_text is not None and first.marker_body_x else (group[1].x if len(group) > 1 else first.x)
        stops = [*(first.tab_stops or []), *([first.page_ref.x] if first.page_ref else [])]
        if len(group) > 1 and abs(group[1].x - body) > 3:  # The text goes on under its number, not beside it.
            stops.append(body)
            body = group[1].x
        margin, indent = (body - left, first.x - body) if setting in ("l", "just") else (0, 0)
        full = setting == "l" and len(group) > 1 and all(abs(right - line.x_end) < 2 for line in group[:-1])
        if tight:
            height, before = f'<a:spcPts val="{round(min(1584, usual * scale) * 100)}"/>', 0 if first is lines[0] else max(0, pitches[lines.index(first) - 1] - usual) * scale
        else:
            size = max(span.size for span in first.spans) * scale
            height, pitch, above = _line_height((group[-1].y - first.y) / (len(group) - 1) * scale if len(group) > 1 else size * SINGLE, len(group), size)
            before, room = 0, (first.y - lines[0].y) * scale - foot + top - below  # What is left between the line before and these feet.
            if first is lines[0]:
                top = foot = above
            elif room < above and len(group) == 1:  # A single line can also stand closer than usual.
                pitch = max(1, round(room / BASELINE))
                height, above = f'<a:spcPts val="{pitch * 100}"/>', pitch * BASELINE
                foot += below + above
            else:
                before = max(0, round(room - above))
                foot += below + before + above
            foot, below = foot + pitch * (len(group) - 1), pitch - above
        tabs = "<a:tabLst>" + "".join(f'<a:tab pos="{emu((stop - left) * scale)}" algn="l"/>' for stop in sorted(set(stops))) + "</a:tabLst>" if stops else ""
        rtl = all(span.rtl for span in first.spans)
        colour = f'<a:buClr><a:srgbClr val="{first.spans[0].color or "000000"}"/></a:buClr>'
        bullet = f'{colour}<a:buFont typeface="Arial"/><a:buChar char="{first.marker_text}"/>' if first.marker_text and first.marker_text in BULLETS else "<a:buNone/>"
        properties = (f'<a:pPr marL="{max(0, emu(margin * scale))}" indent="{emu(max(indent, -margin) * scale)}" algn="{"just" if full else setting if tight or not rtl or setting != "l" else "r"}"{" rtl=" + quoteattr("1") if rtl else ""}>'
                      f'<a:lnSpc>{height}</a:lnSpc><a:spcBef><a:spcPts val="{round(min(1584, before) * 100)}"/></a:spcBef><a:spcAft><a:spcPts val="0"/></a:spcAft>{bullet}{tabs}</a:pPr>')
        runs = []
        for line in group:
            run = page.line_runs(line)
            if not tight and line.x_end > right - 2:  # Letters up to 0.1 points closer: if the line were wider than its box, its last word would wrap.
                run = run.replace("<a:rPr ", f'<a:rPr spc="{-10 if full else -5}" ')
            runs.append(run)
        # PowerPoint squeezes the spaces of a justified line to fit one more word, so the lines end where the PDF ends them. It still stretches them.
        between = page.run(" ", group[0].spans[-1]) if tight else "<a:br/>"
        written.append(f"<a:p>{properties}{between.join(runs)}</a:p>")
    return "".join(written), top


def _add_block(page: _Page, lines: list[TextLine], page_width: float) -> None:
    left, right = min(line.x for line in lines), max(line.x_end for line in lines)
    setting = _setting(lines, 0, page_width) if len(lines) == 1 else _setting(lines, left, right)
    if len(lines) == 1:
        setting = setting if setting == "ctr" else "l"
    text, foot = _paragraphs(page, lines, left, right, setting, page.scale)
    wrap = text.count("<a:p>") < len(lines)
    top = lines[0].y - foot / page.scale
    # Room to spare, because another font version may be wider than the PDF's. Justified lines fill the box, so there it is only a hair.
    spare = 0.006 if 'algn="just"' in text else 0.03
    more = 2 if setting == "ctr" else max(2, (right - left) * spare)
    before = more / 2 if setting == "ctr" else more if 'algn="l"' not in text and 'algn="r"' in text else 0  # Text on the right keeps its right edge.
    page.add_text(left - before, top, right - left + more, lines[-1].y - top + lines[-1].size * SINGLE * (1 - BASELINE), text, wrap)


def _add_sideways(page: _Page, line: TextLine) -> None:
    span = line.spans[0]
    long, thick = span.width, span.size * SINGLE
    properties = f'<a:pPr><a:lnSpc><a:spcPts val="{round(thick * page.scale * 100)}"/></a:lnSpc><a:buNone/></a:pPr>'
    page.add_text(span.x, span.y, thick, long + 1, f"<a:p>{properties}{page.run(span.text, span)}</a:p>", False, f' vert="{"vert270" if line.rotation == 90 else "vert"}"')


def _add_table(page: _Page, grid: TableGrid) -> None:
    rows, columns = len(grid.tops) - 1, len(grid.xs) - 1
    spans = {(top, left): (bottom - top + 1, right - left + 1) for top, left, bottom, right in grid.merges}
    covered = {(row, column): (row > top, column > left) for top, left, bottom, right in grid.merges for row in range(top, bottom + 1) for column in range(left, right + 1) if (row, column) != (top, left)}
    ink, bare = f'<a:solidFill><a:srgbClr val="{grid.color or "000000"}"/></a:solidFill>', "<a:noFill/>"
    body, inside = [], []
    for row in range(rows):
        cells = []
        for column in range(columns):
            down, across = spans.get((row, column), (1, 1))
            lines = [line for line in grid.cells[row][column] if line.table is None]
            inside += [line.table for line in grid.cells[row][column] if line.table is not None]
            left, right = grid.xs[column], grid.xs[column + across]
            text, anchor = "<a:p><a:pPr><a:lnSpc><a:spcPts val=\"100\"/></a:lnSpc></a:pPr><a:endParaRPr lang=\"en-US\" sz=\"100\"/></a:p>", "t"
            margin = CELL_MARGIN
            if lines:
                setting = _setting(lines, left, right)
                before, after = min(line.x for line in lines) - left, right - max(line.x_end for line in lines)
                if setting == "l" and before > 4 and before > after * 3 and after < 4:
                    setting = "r"
                if setting == "l":  # Never so far in that a slightly wider letter would break the line.
                    margin = max(0, min(before, before + after - 3))
                elif setting == "r":
                    margin = 0
                text = _paragraphs(page, lines, min(line.x for line in lines) if setting == "l" else left, right - CELL_MARGIN, setting, page.scale, True)[0]
                above, below = lines[0].y - lines[0].size - grid.tops[row], grid.tops[row + down] - lines[-1].y - lines[-1].size * 0.2
                anchor = "ctr" if abs(above - below) <= max(4, (above + below) * 0.25) else "b" if above > below else "t"
            merge = (f' rowSpan="{down}"' if down > 1 else "") + (f' gridSpan="{across}"' if across > 1 else "")
            if (row, column) in covered:
                merge = "".join(f' {name}="1"' for name, on in zip(("vMerge", "hMerge"), covered[row, column]) if on)
            sides = "".join(f'<a:{side} w="6350">{bare if grid.plain or grid.open and side in ("lnL", "lnR") else ink}</a:{side}>' for side in ("lnL", "lnR", "lnT", "lnB"))
            fill = f'<a:solidFill><a:srgbClr val="{grid.fills[row, column]}"/></a:solidFill>' if (row, column) in grid.fills else "<a:noFill/>"
            cells.append(f'<a:tc{merge}><a:txBody><a:bodyPr/><a:lstStyle/>{text}</a:txBody><a:tcPr marL="{emu(max(0, margin) * page.scale)}" marR="{emu(max(0, min(CELL_MARGIN, after)) * page.scale) if lines else 0}" marT="0" marB="0" anchor="{anchor}">{sides}{fill}</a:tcPr></a:tc>')
        body.append(f'<a:tr h="{emu((grid.tops[row + 1] - grid.tops[row]) * page.scale)}">{"".join(cells)}</a:tr>')
    number = page.slide.next_id()
    page.slide.shapes.append(f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="{number}" name="Table {number}"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
                             f'{page.frame(grid.xs[0], grid.tops[0], grid.xs[-1] - grid.xs[0], grid.tops[-1] - grid.tops[0], "p")}<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl><a:tblPr/><a:tblGrid>'
                             + "".join(f'<a:gridCol w="{emu((end - start) * page.scale)}"/>' for start, end in zip(grid.xs, grid.xs[1:])) + f'</a:tblGrid>{"".join(body)}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>')
    for table in inside:
        _add_table(page, table)


def convert_to_powerpoint(source: Path, progress: ProgressReporter | None = None) -> BytesIO:
    try:
        reader, drawn_pdf, pages = open_pdf(source, progress)
        sizes = [(float(page.cropbox.width), float(page.cropbox.height)) for page in reader.pages]
        width, height = Counter((round(wide), round(high)) for wide, high in sizes).most_common(1)[0][0]
        fit = min(1, SLIDE_LIMITS[1] / max(width, height)) * max(1, SLIDE_LIMITS[0] / min(width, height))
        width, height = min(width * fit, SLIDE_LIMITS[1]), min(height * fit, SLIDE_LIMITS[1])
        presentation = Presentation(emu(width), emu(height))
        page_numbers = {page.indirect_reference.idnum: number for number, page in enumerate(reader.pages)}
        for number, (page, (wide, high), ((lines, _), _text, images)) in enumerate(zip(reader.pages, sizes, pages)):
            if progress:
                progress.check()
            mark_lines(page, lines, page_numbers)
            if drawn_pdf is not None:
                _read_symbols(lines, drawn_pdf, number)
            fixed = [line for line in lines if line.rotation or line.note]
            fixed += table_side_notes([line for line in lines if not line.note])
            lines = [line for line in lines if not any(line is other for other in fixed)]
            lines, fixed, drawings, shapes = page_art(page, lines, fixed, drawn_pdf, number)
            scale = min(width / wide, height / high)
            slide = _Page(presentation.add_slide(), number, scale, (width - wide * scale) / 2, (height - high * scale) / 2)
            for shape in shapes:
                slide.add_shape(*shape)
            for picture in drawings:
                slide.add_picture(*picture)
            if images[0]:
                with parsed_once(page):
                    for picture in page_pictures(page, images, drawn_pdf[number] if drawn_pdf is not None else None):
                        if isinstance(picture, tuple):
                            slide.add_picture(*picture)
            for line in lines:
                if line.table:
                    _add_table(slide, line.table)
            for block in _blocks([piece for line in _join_bullets(lines) if not line.table for piece in _apart(_with_marker(line))]):
                _add_block(slide, block, wide)
            for line in fixed:
                _add_sideways(slide, line) if line.rotation else _add_block(slide, [line], 0)
            if progress:
                progress.advance("Building slides")
        if drawn_pdf is not None:
            drawn_pdf.close()
        if progress:
            progress.advance("Writing the presentation")
        return presentation.save()
    except WordConversionError:
        raise
    except PDF_ERRORS as exc:
        raise WordConversionError("This PDF could not be read. Choose a readable PDF and try again.") from exc
