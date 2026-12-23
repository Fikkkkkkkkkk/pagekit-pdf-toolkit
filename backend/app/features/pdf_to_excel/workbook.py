"""Write an Excel workbook: the few parts of the format this tool needs, with Python's own ZIP and XML help."""

from dataclasses import dataclass, field
from io import BytesIO
from typing import NamedTuple
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZipFile

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELATIONS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
MAX_CELL_TEXT = 32767  # Excel refuses longer text in a cell.


class Style(NamedTuple):
    font: str = "Calibri"
    size: float = 11
    bold: bool = False
    italic: bool = False
    underline: bool = False
    color: str | None = None
    fill: str | None = None
    borders: str = ""  # The ruled sides: any of l, r, t, b.
    align: str = ""
    wrap: bool = False
    number: str = "General"


@dataclass
class Sheet:
    name: str
    cells: dict[tuple[int, int], tuple[str | float, Style]] = field(default_factory=dict)
    widths: dict[int, float] = field(default_factory=dict)  # Points.
    heights: dict[int, float] = field(default_factory=dict)  # Points.
    merges: list[tuple[int, int, int, int]] = field(default_factory=list)
    landscape: bool = False


def column_name(index: int) -> str:
    name = ""
    while index >= 0:
        name, index = chr(65 + index % 26) + name, index // 26 - 1
    return name


def _numbered(values) -> dict:
    return {value: number for number, value in enumerate(dict.fromkeys(values))}


def _styles(styles: list[Style]) -> str:
    plain = Style()
    fonts = _numbered(style[:6] for style in [plain, *styles])
    fills = _numbered(style.fill for style in styles if style.fill)
    borders = _numbered(style.borders for style in [plain, *styles])
    numbers = _numbered(style.number for style in styles if style.number != "General")

    def font(name, size, bold, italic, underline, color):
        return f"<font>{'<b/>' * bold}{'<i/>' * italic}{'<u/>' * underline}<sz val=\"{size:g}\"/><color rgb=\"FF{color or '000000'}\"/><name val={quoteattr(name)}/></font>"

    def border(sides):
        return "<border>" + "".join(f'<{side} style="thin"><color auto="1"/></{side}>' if side[0] in sides else f"<{side}/>" for side in ("left", "right", "top", "bottom")) + "<diagonal/></border>"

    def cell(style):
        horizontal = f' horizontal="{style.align}"' if style.align else ""
        return (f'<xf numFmtId="{numbers[style.number] + 164 if style.number in numbers else 0}" fontId="{fonts[style[:6]]}" fillId="{fills[style.fill] + 2 if style.fill else 0}" borderId="{borders[style.borders]}" xfId="0" '
                f'applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"{horizontal}{" wrapText=" + chr(34) + "1" + chr(34) if style.wrap else ""}/></xf>')

    return (f'{HEAD}<styleSheet xmlns="{MAIN}">'
            + (f'<numFmts count="{len(numbers)}">' + "".join(f'<numFmt numFmtId="{number + 164}" formatCode={quoteattr(code)}/>' for code, number in numbers.items()) + "</numFmts>" if numbers else "")
            + f'<fonts count="{len(fonts)}">' + "".join(font(*key) for key in fonts) + "</fonts>"
            + f'<fills count="{len(fills) + 2}"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>' + "".join(f'<fill><patternFill patternType="solid"><fgColor rgb="FF{colour}"/></patternFill></fill>' for colour in fills) + "</fills>"
            + f'<borders count="{len(borders)}">' + "".join(map(border, borders)) + "</borders>"
            + '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            + f'<cellXfs count="{len(styles)}">' + "".join(map(cell, styles)) + "</cellXfs></styleSheet>")


def _sheet(sheet: Sheet, styles: dict[Style, int]) -> str:
    rows: dict[int, list[str]] = {row: [] for row in sheet.heights}
    for (row, column), (value, style) in sorted(sheet.cells.items()):
        place = f'r="{column_name(column)}{row + 1}" s="{styles[style]}"'
        if value == "":
            text = f"<c {place}/>"
        elif isinstance(value, str):
            text = f'<c {place} t="inlineStr"><is><t xml:space="preserve">{escape(value[:MAX_CELL_TEXT])}</t></is></c>'
        else:
            text = f"<c {place}><v>{value!r}</v></c>"
        rows.setdefault(row, []).append(text)
    columns = "".join(f'<col min="{index + 1}" max="{index + 1}" width="{min(255, max(1.0, (width * 96 / 72 - 5) / 7)):.2f}" customWidth="1"/>' for index, width in sorted(sheet.widths.items()))
    data = "".join(f'<row r="{row + 1}"' + (f' ht="{min(409, sheet.heights[row]):.1f}" customHeight="1"' if row in sheet.heights else "") + f'>{"".join(cells)}</row>' for row, cells in sorted(rows.items()))
    merges = "".join(f'<mergeCell ref="{column_name(left)}{top + 1}:{column_name(right)}{bottom + 1}"/>' for top, left, bottom, right in sheet.merges)
    return (f'{HEAD}<worksheet xmlns="{MAIN}"><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><sheetFormatPr defaultRowHeight="15"/>'
            + (f"<cols>{columns}</cols>" if columns else "") + f"<sheetData>{data}</sheetData>"
            + (f'<mergeCells count="{len(sheet.merges)}">{merges}</mergeCells>' if merges else "")
            + f'<pageMargins left="0.5" right="0.5" top="0.5" bottom="0.5" header="0.3" footer="0.3"/><pageSetup orientation="{"landscape" if sheet.landscape else "portrait"}" fitToHeight="0"/></worksheet>')


def write_workbook(sheets: list[Sheet]) -> BytesIO:
    styles = _numbered([Style(), *(style for sheet in sheets for _, style in sheet.cells.values())])
    numbers = range(1, len(sheets) + 1)
    office = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", f'{HEAD}<Types xmlns="{PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                         f'<Override PartName="/xl/workbook.xml" ContentType="{office}.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="{office}.styles+xml"/>'
                         + "".join(f'<Override PartName="/xl/worksheets/sheet{number}.xml" ContentType="{office}.worksheet+xml"/>' for number in numbers) + "</Types>")
        package.writestr("_rels/.rels", f'{HEAD}<Relationships xmlns="{PACKAGE}/relationships"><Relationship Id="rId1" Type="{RELATIONS}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        package.writestr("xl/workbook.xml", f'{HEAD}<workbook xmlns="{MAIN}" xmlns:r="{RELATIONS}"><sheets>' + "".join(f'<sheet name={quoteattr(sheet.name)} sheetId="{number}" r:id="rId{number}"/>' for number, sheet in zip(numbers, sheets)) + "</sheets></workbook>")
        package.writestr("xl/_rels/workbook.xml.rels", f'{HEAD}<Relationships xmlns="{PACKAGE}/relationships">' + "".join(f'<Relationship Id="rId{number}" Type="{RELATIONS}/worksheet" Target="worksheets/sheet{number}.xml"/>' for number in numbers)
                         + f'<Relationship Id="rId{len(sheets) + 1}" Type="{RELATIONS}/styles" Target="styles.xml"/></Relationships>')
        package.writestr("xl/styles.xml", _styles(list(styles)))
        for number, sheet in zip(numbers, sheets):
            package.writestr(f"xl/worksheets/sheet{number}.xml", _sheet(sheet, styles))
    output.seek(0)
    return output
