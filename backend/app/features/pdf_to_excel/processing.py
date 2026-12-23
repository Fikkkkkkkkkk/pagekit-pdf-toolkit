"""PDF to Excel: the tables and text lines PDF to Word finds, placed in the cells of a sheet."""

import re
from io import BytesIO
from pathlib import Path
from statistics import median

from PIL import Image

from ...shared.progress import ProgressReporter
from ..pdf_to_word import ocr
from ..pdf_to_word.conversion import PDF_ERRORS, all_lines, open_pdf, picture_symbol_text
from ..pdf_to_word.layout import CELL_PADDING, TableGrid, TextLine, real_letters, with_gaps
from ..pdf_to_word.validation import WordConversionError
from .workbook import Sheet, Style, write_workbook

CURRENCY = r"RM|MYR|USD|SGD|Rp|\$|£|€|¥"
NUMBER = re.compile(rf"(?P<open>\()?\s*(?P<minus>[-−–])?\s*(?P<money>{CURRENCY})?\s*(?P<digits>\d{{1,3}}(?:,\d{{3}})+|\d+)(?P<decimals>\.\d+)?\s*(?P<percent>%)?\s*(?P<close>\))?")
PRIVATE_USE = re.compile("[\ue000-\uf8ff]")


def as_number(text: str) -> tuple[float, str] | None:
    """A figure as Excel can calculate with it, and how it is shown; None for text that only looks like one, such as a matric number."""
    match = NUMBER.fullmatch(text.strip())
    if not match or bool(match["open"]) != bool(match["close"]):
        return None
    digits, decimals = match["digits"].replace(",", ""), match["decimals"] or ""
    if len(digits) + len(decimals) > 15 or len(digits) > 1 and digits[0] == "0":
        return None  # Excel keeps 15 digits and drops leading zeros.
    value = float(digits + decimals) if decimals else int(digits)
    places = max(0, len(decimals) - 1)
    shown = ("#,##0" if "," in match["digits"] or match["money"] else "0") + ("." + "0" * places if places else "")
    if match["percent"]:
        value, shown = round(value / 100, places + 4), shown + "%"
    if match["money"]:
        shown = f'"{match["money"]}{" " if match["money"].isalpha() else ""}"{shown}'
    if match["open"]:
        return -value, f"{shown};({shown})"
    return -value if match["minus"] else value, "General" if shown == "0" else shown


def _read_symbols(pages: list[list[TextLine]], drawn_pdf) -> None:
    """Arabic stored with a font's private codes has no letters to copy, so it is read from how the PDF draws it."""
    for number, lines in enumerate(pages):
        picture_symbol_text(lines, drawn_pdf[number])
    found = [span for lines in pages for line in all_lines(lines) for span in line.spans if span.image]
    for span, word in zip(found, ocr.read_word_pictures([Image.open(span.image[0]) for span in found])):
        span.text = word or ""


def _text(line: TextLine) -> str:
    spans = sorted(line.spans, key=lambda span: -span.x if all(span.rtl for span in line.spans) else span.x)
    return PRIVATE_USE.sub("", real_letters("".join(prefix + span.text for prefix, span, _ in with_gaps(spans, line)))).strip()


def _style(lines: list[TextLine]) -> Style:
    spans = [span for line in lines for span in line.spans if span.text.strip()] or lines[0].spans
    most = max(spans, key=lambda span: len(span.text))
    return Style(most.font_name or "Calibri", min(409, max(1, round(most.size * 2) / 2)), all(span.bold for span in spans), all(span.italic for span in spans), all(span.underline for span in spans), most.color)


def _lines(cell: list[TextLine]) -> list[TextLine]:
    """A cell's lines; those of a table inside it follow in reading order."""
    return [inner for line in cell for inner in ([part for row in line.table.cells for part_cell in row for part in _lines(part_cell)] if line.table else [line])]


def _joined(lines: list[TextLine], width: float) -> str:
    """Wrapped lines become one text again; a line that ended early, although the next word had room, stays a line."""
    text = ""
    for previous, line in zip([None, *lines], lines):
        words = _text(line)
        if previous is not None and text and words:
            room = width - 2 * CELL_PADDING - (previous.x_end - previous.x)
            first = (line.x_end - line.x) * len(words.split()[0]) / len(words)
            text += "\n" if room > first + line.size * 0.6 else " "
        text += words
    return text


def _align(lines: list[TextLine], left: float, right: float) -> str:
    before, after = min(line.x for line in lines) - left, right - max(line.x_end for line in lines)
    if before > 8 and abs(before - after) <= max(6, (right - left) * 0.1):
        return "center"
    return "right" if before > max(12, after * 3) else "left"


def _put(sheet: Sheet, row: int, column: int, text: str, style: Style) -> None:
    number = as_number(text)
    sheet.cells[row, column] = (number[0], style._replace(number=number[1], wrap=False)) if number else (text, style)


def _add_table(sheet: Sheet, grid: TableGrid, row: int) -> int:
    """The table from this row of the sheet on; returns the next free row."""
    columns, start = len(grid.xs) - 1, row
    first_rows = []  # Where each row of the PDF's table begins in the sheet.
    joined = {(top, left): (bottom, right) for top, left, bottom, right in grid.merges}
    for index, cells in enumerate(grid.cells):
        first_rows.append(row)
        contents = [_lines(cell) for cell in cells]
        filled = [content for content in contents if content]
        count = len(filled[0]) if filled else 0
        # Rows of figures with no rule between them stand in one row of the PDF's grid.
        split = count > 1 and len(filled) > 1 and all(len(content) == count for content in filled) and not any(top <= index <= bottom for top, _, bottom, _ in grid.merges) \
            and any(all(as_number(_text(line)) for line in content) for content in filled)
        parts = count if split else 1
        height = (grid.tops[index + 1] - grid.tops[index]) / parts
        needed = max((sum(line.size for line in content) * 1.25 for content in contents), default=0) / parts  # Excel's lines are taller than most PDFs'.
        for part in range(parts):
            for column, content in enumerate(contents):
                bottom, last = joined.get((index, column), (index, column))
                sides = "" if grid.plain else ("" if grid.open else "lr") + ("t" if part == 0 else "") + ("b" if part == parts - 1 else "")
                look = Style(borders=sides, fill=grid.fills.get((index, column)))
                lines = content[part:part + 1] if split else content
                if not lines:
                    sheet.cells[row, column] = ("", look)
                    continue
                text = _joined(lines, grid.xs[last + 1] - grid.xs[column])
                look = _style(lines)._replace(borders=sides, fill=look.fill, align=_align(lines, grid.xs[column], grid.xs[last + 1]), wrap=not split)
                _put(sheet, row, column, text, look)
            sheet.heights[row] = max(height, 12, needed)
            row += 1
    first_rows.append(row)
    sheet.merges += [(first_rows[top], left, first_rows[bottom + 1] - 1, right) for top, left, bottom, right in grid.merges]
    for column in range(columns):
        sheet.widths[column] = max(sheet.widths.get(column, 0), grid.xs[column + 1] - grid.xs[column])
    return row if row > start else start + 1


def _pieces(line: TextLine, starts: list[float] = ()) -> list[TextLine]:
    """A line cut where its texts stand far apart, as in a list of names and marks, or where other lines are cut."""
    pieces: list[list] = []
    for span in sorted(line.spans, key=lambda span: span.x):
        gap = span.x - (pieces[-1][-1].x + pieces[-1][-1].width) if pieces else 0
        if pieces and gap < span.size * 2 and (gap < span.size * 0.4 or not any(abs(span.x - start) < 2 for start in starts)):
            pieces[-1].append(span)
        else:
            pieces.append([span])
    return [TextLine(piece) for piece in pieces]


def _rows(lines: list[TextLine]) -> list[TextLine]:
    """The page's lines from top to bottom; texts on the same height are one line."""
    ordered = sorted(lines, key=lambda line: (line.column, line.table.tops[0] if line.table else line.y))
    rows: list[TextLine] = []
    for line in ordered:
        last = rows[-1] if rows else None
        if last and not last.table and not line.table and last.column == line.column and abs(last.y - line.y) < 2:
            rows[-1] = TextLine(last.spans + line.spans, column=line.column)
        else:
            rows.append(line)
    return rows


def _add_page(sheet: Sheet, lines: list[TextLine], row: int) -> int:
    ordered = _rows(lines)
    starts: list[float] = []  # Where the columns of lists begin, on a page without rules.
    for start in sorted(piece.x for line in ordered if not line.table for piece in _pieces(line)[1:]):
        if not starts or start - starts[-1] > 12:
            starts.append(start)
    pitches = [below.y - above.y for above, below in zip(ordered, ordered[1:]) if not above.table and not below.table and 0 < below.y - above.y < 40]
    usual, bottom = median(pitches) if pitches else 14, None
    for line in ordered:
        top = line.table.tops[0] if line.table else line.y - line.size
        if bottom is not None and top - bottom > usual * 0.9:
            row += 1  # An empty row where the page has a gap.
        if line.table:
            row, bottom = _add_table(sheet, line.table, row), line.table.tops[-1]
            continue
        bottom = line.y
        column, text = 0, ""
        pieces = _pieces(line, starts)
        for piece in pieces:
            if text := _text(piece):
                column = max(column, sum(start <= piece.x + 2 for start in starts) if len(pieces) > 1 else 0)
                if piece is not pieces[-1]:  # The next filled cell would cut this text off.
                    sheet.widths[column] = max(sheet.widths.get(column, 0), piece.x_end - piece.x + 8)
                _put(sheet, row, column, text, _style([piece]))
                column += 1
        if column or text:
            sheet.heights[row] = max(15, max(span.size for span in line.spans) * 1.35)
            row += 1
    return row


def convert_to_excel(source: Path, form, progress: ProgressReporter | None = None) -> BytesIO:
    layout = form.get("layout", "pages")
    if layout not in ("pages", "one"):
        raise WordConversionError("Choose one sheet for each page, or one sheet for everything.")
    try:
        reader, drawn_pdf, pages = open_pdf(source, progress)
        if drawn_pdf is not None:
            _read_symbols([lines for (lines, _), _text_only, _images in pages], drawn_pdf)
            drawn_pdf.close()
        sheets, row = [], 0
        for number, (page, ((lines, _), _text_only, _images)) in enumerate(zip(reader.pages, pages), start=1):
            if progress:
                progress.check()
            if layout == "pages" or not sheets:
                sheets.append(Sheet(f"Page {number}" if layout == "pages" else "PDF", landscape=page.cropbox.width > page.cropbox.height))
                row = 0
            row = _add_page(sheets[-1], lines, row) + 1
            if progress:
                progress.advance("Filling the sheets")
        if progress:
            progress.advance("Writing the workbook")
        return write_workbook(sheets)
    except WordConversionError:
        raise
    except PDF_ERRORS as exc:
        raise WordConversionError("This PDF could not be read. Choose a readable PDF and try again.") from exc
