"""Makes every column of a sheet fit on one page, by setting what Excel calls Fit All Columns on One Page."""

import re

PORTRAIT_WIDTH = 95  # Characters across an upright page at normal size. A wider sheet is laid on its side.
# What may stand before the page setup in a sheet, last first: the order of the parts is fixed.
BEFORE = ("pageMargins", "printOptions", "hyperlinks", "dataValidations", "conditionalFormatting", "phoneticPr", "mergeCells", "customSheetViews", "dataConsolidate", "sortState",
          "autoFilter", "scenarios", "protectedRanges", "sheetProtection", "sheetCalcPr", "sheetData")


def _number(cell: str) -> int:
    total = 0
    for letter in cell:
        total = total * 26 + ord(letter) - 64
    return total


def _width(sheet: str) -> float:
    """Characters across the columns that hold something."""
    last = max(map(_number, set(re.findall(r'<(?:\w+:)?c\b[^>]*?\br="([A-Z]{1,3})\d+"', sheet))), default=0)
    usual = re.search(r'<(?:\w+:)?sheetFormatPr\b[^>]*\bdefaultColWidth="([\d.]+)"', sheet)
    widths = [float(usual[1]) if usual else 9.0] * last
    for column in re.findall(r"<(?:\w+:)?col\b[^>]*>", sheet):
        found = dict(re.findall(r'\b(min|max|width|hidden)="([^"]*)"', column))
        for index in range(int(found.get("min", 1)) - 1, min(int(found.get("max", 0)), last)):
            widths[index] = 0 if found.get("hidden") in ("1", "true") else float(found.get("width", widths[index]))
    return sum(widths)


def fit_width(name: str, data: bytes) -> bytes:
    if not re.fullmatch(r"xl/worksheets/[^/]+\.xml", name):
        return data
    sheet = data.decode("utf-8-sig")
    start = re.search(r"<(\w+:)?worksheet\b[^>]*>", sheet)
    if not start:
        return data
    prefix = start[1] or ""
    found = re.search(rf"<{prefix}pageSetup\b[^>]*?/?>(?:</{prefix}pageSetup>)?", sheet)
    kept = re.sub(r'\s(?:scale|fitToWidth|fitToHeight)="[^"]*"|</.*|/?>$', "", found[0]) if found else f"<{prefix}pageSetup"
    if _width(sheet) > PORTRAIT_WIDTH:
        kept = re.sub(r'\sorientation="[^"]*"', "", kept) + ' orientation="landscape"'
    setup = f'{kept} fitToWidth="1" fitToHeight="0"/>'
    if found:
        sheet = sheet.replace(found[0], setup, 1)
    else:
        for part in BEFORE:
            ends = [match.end() for match in re.finditer(rf"</{prefix}{part}>|<{prefix}{part}\b[^>]*/>", sheet)]
            if ends:
                sheet = sheet[:ends[-1]] + setup + sheet[ends[-1]:]
                break
    page = f'<{prefix}pageSetUpPr fitToPage="1"/>'
    sheet = re.sub(rf"<{prefix}pageSetUpPr\b[^>]*/>", "", sheet)
    whole = re.search(rf"<{prefix}sheetPr\b([^>]*?)(/?)>", sheet)
    if not whole:
        return (sheet[:start.end()] + f"<{prefix}sheetPr>{page}</{prefix}sheetPr>" + sheet[start.end():]).encode()
    if whole[2]:
        return sheet.replace(whole[0], f"<{prefix}sheetPr{whole[1]}>{page}</{prefix}sheetPr>", 1).encode()
    return sheet.replace(f"</{prefix}sheetPr>", f"{page}</{prefix}sheetPr>", 1).encode()
