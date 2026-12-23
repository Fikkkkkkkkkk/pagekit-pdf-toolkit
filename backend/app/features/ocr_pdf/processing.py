"""Makes scanned pages searchable: Tesseract reads them, and its words are laid over the page unseen. The page itself does not change."""

import re
from array import array
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from io import BytesIO
from math import atan, cos, degrees, radians, sin
from statistics import median
from typing import NamedTuple

import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageStat
from pypdf import PageObject, PdfReader, PdfWriter, Transformation
from pypdf.errors import PyPdfError
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject

from ...shared.progress import ProgressReporter
from ..pdf_to_word import ocr
from ..pdf_to_word.conversion import MIN_PAGE_TEXT_CHARS
from ..pdf_to_word.layout import ARABIC
from ..pdf_to_word.prepare import MAX_SCAN_PIXELS, READERS
from ..pdf_to_word.validation import WordConversionError

LANGUAGES = "eng+msa+ara"
SURE = 70  # Confidence, out of 100, from which a line passed over at first is added.
WRONG = 25  # Below this, a word is noise.
LINE_HEIGHTS = (14, 120)  # Pixels, at 300 dpi: what could be a line of text.
INK = (150, 170, 190, 205)  # Of 255: darker is ink. In a coarse scan small figures are pale, or run together, so words are tried with each.
NEARLY = 90  # From here a word is left as it is.
MAX_UNSURE = 60  # Nearly certain words read again per page.
MAX_FORMULAS = 40  # Words with raised or lowered figures read again per page.
FORMULA_SIZES = (0.7, 1, 1.5)
GRID = (24, 6)  # Pixels: ink nearer than two of these belongs together. Wide, because words of a line stand apart.


class Word(NamedTuple):
    text: str
    left: float  # Where the word starts on its baseline, in pixels from the top left of the upright page.
    base: float
    wide: float
    size: float
    angle: float  # Degrees the word is turned against the clock.


def _bands(ink: Image.Image) -> list[tuple[int, int]]:
    """The rows of a picture that hold ink, in stretches parted by empty ones."""
    found: list[list[int]] = []
    for at, dark in enumerate(array("f", ink.convert("F").resize((1, ink.height), Image.Resampling.BOX).tobytes())):
        if dark > 0:
            if found and at - found[-1][1] <= 2:
                found[-1][1] = at + 1
            else:
                found.append([at, at + 1])
    return [(start, end) for start, end in found]


def _missed(grey: Image.Image, lines: list, rules: list) -> tuple[list, list]:
    """Boxes of what looks like lines of text, lying and standing, among the ink where no words were found."""
    paper = ImageStat.Stat(grey).median[0]
    ink = grey.point(lambda value: 255 if value < paper - 40 else 0)
    pen = ImageDraw.Draw(ink)
    for line in lines:
        for _, (left, top, right, bottom), _, _ in line:
            pen.rectangle((left - 8, top - 6, right + 8, bottom + 6), fill=0)
    for left, top, right, bottom in rules:
        pen.rectangle((left - 4, top - 4, right + 4, bottom + 4), fill=0)
    columns, rows = -(-grey.width // GRID[0]), -(-grey.height // GRID[1])
    values = array("f", ink.convert("F").resize((columns, rows), Image.Resampling.BOX).tobytes())
    left_over = {(at % columns, at // columns) for at, value in enumerate(values) if value > 8}
    lying, standing = [], []
    while left_over:
        group, queue = [], [left_over.pop()]
        while queue:
            x, y = queue.pop()
            group.append((x, y))
            near = {(x + dx, y + dy) for dx in (-2, -1, 0, 1, 2) for dy in (-2, -1, 0, 1, 2)} & left_over
            left_over -= near
            queue += near
        across, down = grey.width / columns, grey.height / rows
        xs, ys = [x for x, _ in group], [y for _, y in group]
        area = (round(min(xs) * across), round(min(ys) * down), round((max(xs) + 1) * across), round((max(ys) + 1) * down))
        found = ink.crop(area).getbbox()
        if not found:
            continue
        box = (area[0] + found[0], area[1] + found[1], area[0] + found[2], area[1] + found[3])
        wide, tall = box[2] - box[0], box[3] - box[1]
        if tall > wide * 1.5:
            turned = ink.crop(box).transpose(Image.Transpose.ROTATE_90)
            standing += [(box[2] - bottom, box[1] + left, box[2] - top, box[1] + right) for left, top, right, bottom in _lines_in(turned)]
        else:
            lying += [(box[0] + left, box[1] + top, box[0] + right, box[1] + bottom) for left, top, right, bottom in _lines_in(ink.crop(box))]
    return lying, standing


def _lines_in(ink: Image.Image) -> list[tuple[int, int, int, int]]:
    boxes = []
    for top, bottom in _bands(ink):
        inside = ink.crop((0, top, ink.width, bottom)).getbbox()
        if inside and LINE_HEIGHTS[0] <= bottom - top <= LINE_HEIGHTS[1] and inside[2] - inside[0] > (bottom - top) * 0.3:
            boxes.append((inside[0], top, inside[2], bottom))
    return boxes


def _read_lines(pieces: list[Image.Image]) -> list[list[tuple]]:
    """Each picture read as one line, as (text, box, confidence); nothing for a line that is probably not text."""
    best: list[list[tuple]] = [[] for _ in pieces]
    if not pieces:
        return best
    sure = lambda line: median(word[2] for word in line) if line else 0
    # The first layout is better at Latin letters; only the second sees some lines of Arabic.
    with ThreadPoolExecutor(2) as pool:
        runs = list(pool.map(lambda layout: ocr.run_tesseract(pieces[0], "-l", LANGUAGES, "--psm", layout, "-c", "tessedit_create_tsv=1", more=pieces[1:]), ("7", "13")))
    for run in runs:
        lines: list[list[tuple]] = [[] for _ in pieces]
        found = run.stdout.decode("utf-8", "replace")
        for row in found.splitlines()[1:]:
            cells = row.split("\t")
            if len(cells) == 12 and cells[0] == "5" and re.search(r"\w", word := re.sub(r"[\u200e\u200f\s]", "", cells[11])):
                left, top, wide, tall = map(int, cells[6:10])
                lines[int(cells[1]) - 1].append((word, (left, top, left + wide, top + tall), float(cells[10])))
        best = [max(pair, key=sure) for pair in zip(best, lines)]
    # Shapes in photos and drawings are read as letters too, but rarely with certainty. A page number can be a single digit.
    return [line if sure(line) >= SURE and (sum(len(re.findall(r"\w", word[0])) for word in line) >= 3 or line[0][0].isdigit()) else [] for line in best]


def _piece(grey: Image.Image, box: tuple) -> tuple[Image.Image, int, int]:
    """A line cut out with white around it, and where on the page its corner lies."""
    piece = Image.new("L", (box[2] - box[0] + 40, box[3] - box[1] + 24), ImageStat.Stat(grey).median[0])
    piece.paste(grey.crop(box), (20, 12))
    return piece, box[0] - 20, box[1] - 12


def _letters(grey: Image.Image, lines: list, rules: list) -> tuple[list, list]:
    """Table cells with one letter are often misread in the page, so each is read alone. Returns those, and the other lines."""
    cells: dict[tuple, list] = {}
    # A cell passed over takes part with no text: a letter alone is easily missed.
    unseen = [[("", box, 0, box[3])] for box in _missed(grey, lines, rules)[0] if box[2] - box[0] < (box[3] - box[1]) * 2.5]
    for line in lines + unseen:
        cell = ocr._cell((line[0][1][0], line[0][1][1], line[-1][1][2], line[0][1][3]), rules)
        cells.setdefault(cell, []).append(line)
    others = [line for line in cells.pop(None, []) if line not in unseen]
    text = {cell: "".join(word[0] for line in found for word in line) for cell, found in cells.items()}
    columns: dict[int, list] = {}
    for cell in cells:
        columns.setdefault(next((x for x in columns if abs(x - cell[0]) <= 25), cell[0]), []).append(cell)
    asked: dict[bool, list] = {True: [], False: []}
    for column in columns.values():
        short = [cell for cell in column if len(text[cell]) <= 2]
        arabic = sum(bool(ARABIC.search(text[cell])) for cell in column) >= 2
        if len(short) > 1 and (arabic or sum(not text[cell].isdigit() for cell in short) * 2 > len(short)):
            asked[arabic] += short
    letters = []
    for arabic, found in asked.items():
        pieces = []
        for cell in found:
            part = grey.crop(cell)
            ink = part.point(lambda value: 255 if value < 150 else 0).getbbox() or (0, 0, *part.size)
            pieces.append(Image.new("L", (ink[2] - ink[0] + 40, ink[3] - ink[1] + 40), 255))
            pieces[-1].paste(part.crop(ink), (20, 20))
        # For Arabic, reading as a line knows more letters, but puts an alef or a digit beside them.
        answers = [_one_letter(pieces, *way) for way in ((("ara", "13"), ("ara", "10")) if arabic else (("eng", "10"),))]
        for index, cell in enumerate(found):
            letter = next((answer[index] for answer in answers if answer[index] and bool(ARABIC.search(answer[index])) == arabic), None)
            line = cells[cell][0]
            if letter:
                letters.append([(letter, (line[0][1][0], line[0][1][1], line[-1][1][2], line[0][1][3]), SURE, line[0][3])])
                del cells[cell]
    return letters, others + [line for found in cells.values() for line in found if line not in unseen]


def _one_letter(pieces: list[Image.Image], language: str, layout: str) -> list[str | None]:
    if not pieces:
        return []
    answers: list[str | None] = [None] * len(pieces)
    found = ocr.run_tesseract(pieces[0], "-l", language, "--psm", layout, "-c", "tessedit_create_tsv=1", more=pieces[1:]).stdout.decode("utf-8", "replace")
    for row in found.splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) == 12 and cells[0] == "5":
            text = re.sub(r"[^\w‘’']|[\d_]", "", cells[11])
            text = re.sub(r"^[اأإ](?=.)", "", text) if language == "ara" else text
            text = text[:1] if text[:1].lower() == text[1:].lower() else text  # S read as Ss.
            answers[int(cells[1]) - 1] = text if len(text) == 1 or language == "eng" and len(text) == 2 else None
    return answers


def _in_order(letters: list[str | None]) -> str | None:
    """The letters of a list, when most of what was read follows the alphabet: what was misread is then known too."""
    starts = [ord(letter[0].lower()) - index for index, letter in enumerate(letters) if letter]
    start = max(starts, key=starts.count, default=0)
    if starts.count(start) < 3 or starts.count(start) * 2 <= len(letters) or not ord("a") <= start <= ord("z") - len(letters) + 1:
        return None
    return "".join(chr(start + index) for index in range(len(letters)))


def _list_letters(grey: Image.Image, lines: list) -> None:
    """Put the letters of a list, "a." to "p.", before its lines. Tesseract takes such a column for one upright word and drops it."""
    columns: dict[tuple, list] = {}
    for line in sorted(lines, key=lambda line: line[0][1][1]):
        left, top, _, bottom = min((word[1] for word in line if re.search(r"\w", word[0])), key=lambda box: box[0], default=(0, 0, 0, 0))
        high = bottom - top
        area = (max(0, round(left - high * 2.5)), round(top), round(left - high * 0.2), round(bottom))
        if high <= 0 or area[2] - area[0] < high or any(_touch(word[1], area) and word[1][3] - word[1][1] < high * 1.6 for other in lines for word in other if word[2] >= ocr.SURE and re.search(r"\w", word[0])):
            continue
        ink = grey.crop(area).point(lambda value: 255 if value < 150 else 0).getbbox()
        if ink and ink[0] > 1 and ink[2] - ink[0] < high * 1.4:
            box = (area[0] + ink[0], area[1] + ink[1], area[0] + ink[2], area[1] + ink[3])
            columns.setdefault(next((at for at in columns if abs(at[0] - box[0]) < high * 0.4 and abs(at[1] - left) < high * 0.4), (box[0], left)), []).append((line, box))
    lists = [found for found in columns.values() if len(found) >= 3]
    pieces = [ImageOps.expand(grey.crop(box), 20, 255) for found in lists for _, box in found]
    answers = iter(_one_letter(pieces, "eng", "10"))  # One run for all: starting the program takes the longest.
    for found, read in [(found, [next(answers) for _ in found]) for found in lists]:
        letters = _in_order(read)
        if not letters:
            continue
        for line in lines:  # What was made of the same ink before.
            line[:] = [word for word in line if not any(_touch(word[1], box) for _, box in found)]
        lines[:] = [line for line in lines if line]
        for letter, (line, box) in zip(letters, found):
            line.insert(0, (letter + ".", box, SURE, min(line, key=lambda word: word[1][0])[3]))


def _strokes(grey: Image.Image, box: tuple, dark_below: int = 150) -> list[tuple[tuple[int, int, int, int], Image.Image]]:
    """The letters of a word that do not touch, from left to right: where each is, and a picture of only its own ink."""
    left, top, right, bottom = (round(value) for value in box)
    picture = grey.crop((left, top, right, bottom))
    wide, high = picture.size
    # A row that is dark all along is a table line, which the letters may touch.
    ruled = {row for row in range(high) if wide > high and max(picture.crop((0, row, wide, row + 1)).tobytes(), default=255) < dark_below}
    dark = {index for index, value in enumerate(picture.tobytes()) if value < dark_below and index // wide not in ruled}
    parts: list[tuple[list[int], set[int]]] = []
    while dark:
        reach, ink = [dark.pop()], set()
        while reach:
            at = reach.pop()
            ink.add(at)
            for near in (at - wide - 1, at - wide, at - wide + 1, at - 1, at + 1, at + wide - 1, at + wide, at + wide + 1):
                if near in dark and abs(near % wide - at % wide) <= 1:
                    dark.remove(near)
                    reach.append(near)
        across = [at % wide for at in ink]
        if max(across) - min(across) > high and max(ink) // wide - min(ink) // wide < 4:
            continue  # A table line.
        parts.append(([min(across), max(across) + 1], ink))
    parts.sort(key=lambda part: part[0])
    joined: list[tuple[list[int], set[int]]] = []
    for (start, end), ink in parts:
        before = joined[-1] if joined else None
        if before and min(before[0][1], end) - max(before[0][0], start) > min(before[0][1] - before[0][0], end - start) * 0.6:  # The dot of an i.
            before[0][1] = max(before[0][1], end)
            before[1].update(ink)
        else:
            joined.append(([start, end], ink))
    found = []
    for (start, end), ink in joined:
        upper, lower = min(ink) // wide, max(ink) // wide + 1
        mask = Image.new("L", (wide, high))
        mask.putdata([255 if index in ink else 0 for index in range(wide * high)])
        alone = Image.composite(picture, Image.new("L", (wide, high), 255), mask.filter(ImageFilter.MaxFilter(3)))
        found.append(((left + start, top + upper, left + end, top + lower), alone.crop((start, upper, end, lower))))
    return found


def _split_words(grey: Image.Image, lines: list) -> None:
    """Part words read as one, such as "5cm" or "diawal", where the page has a clear gap between them."""
    unsure = []
    for line in lines:
        for word in list(line):
            text, box = word[0], word[1]
            if len(text) < 3 or ARABIC.search(text) or box[2] - box[0] > (box[3] - box[1]) * 12:
                continue
            high = box[3] - box[1]
            columns = grey.crop(tuple(round(value) for value in box)).point(lambda value: 255 if value < 150 else 0).resize((round(box[2]) - round(box[0]), 1), Image.Resampling.BOX).tobytes()
            if max(map(len, re.findall(rb"\0+", columns.strip(b"\0"))), default=0) < high * 0.2:
                continue  # Most words: no gap in sight.
            strokes = [stroke for stroke, _ in _strokes(grey, box)]
            gaps = [after[0] - max(stroke[2] for stroke in strokes[:index + 1]) for index, after in enumerate(strokes[1:])]
            if not gaps:
                continue
            at = gaps.index(max(gaps))
            others = gaps[:at] + gaps[at + 1:]
            unit = re.fullmatch(r"(\W*\d+)([A-Za-z]{2}\W*)", text)
            if gaps[at] < high * (0.22 if unit else 0.3) or gaps[at] < (1.4 if unit else 2) * max(others, default=0):
                continue
            halves = (box[0], box[1], max(stroke[2] for stroke in strokes[:at + 1]), box[3]), (strokes[at + 1][0], box[1], box[2], box[3])
            if unit:
                _put(line, word, [unit[1], unit[2]], halves)
            elif text.isalpha():
                unsure.append((line, word, halves))
    unsure = unsure[:ocr.MAX_REREADS // 2]
    answers = ocr._read_alone(grey, [half for _, _, halves in unsure for half in halves], "eng+msa")
    for (line, word, halves), one, other in zip(unsure, answers[::2], answers[1::2]):
        # Only when both halves, read apart, give the letters of the whole.
        if one and other and len(one[0]) >= 2 and len(other[0]) >= 2 and (one[0] + other[0]).lower() == word[0].lower():
            _put(line, word, [one[0], other[0]], halves)


def _put(line: list, word: tuple, texts: list[str], boxes: tuple) -> None:
    index = next(index for index, other in enumerate(line) if other is word)
    line[index:index + 1] = [(text, box, *word[2:]) for text, box in zip(texts, boxes)]


def _levelled(grey: Image.Image, box: tuple, dark_below: int, plain: bool = False) -> Image.Image | None:
    """A word with its small raised or lowered figures, as in a formula, drawn as large and as high as the rest.

    None if it has none, unless a plain word is wanted too."""
    margin = round((box[3] - box[1]) * 0.25)  # A lowered figure can stick out of the box.
    strokes = _strokes(grey, (box[0], max(0, box[1] - margin), box[2], min(grey.height, box[3] + margin)), dark_below)
    if len(strokes) < 2:
        return None
    tall = max(stroke[3] - stroke[1] for stroke, _ in strokes)
    whole = [stroke for stroke, _ in strokes if stroke[3] - stroke[1] >= tall * 0.6]
    base = median(stroke[3] for stroke in whole)
    capital = median(base - stroke[1] for stroke in whole)
    gap, more, found = max(1, round(capital * 0.06)), 20 - strokes[0][0][0], plain  # The letters keep their distances, and make room for larger figures.
    sheet = Image.new("L", (round((box[2] - box[0]) * 2.5) + 60, round(tall * 2) + 40), 255)
    foot = round(tall * 1.4) + 20
    for (left, top, right, bottom), piece in strokes:
        high = bottom - top
        lowered = bottom > base + capital * 0.08 and top > base - capital * 0.55
        raised = bottom < base - capital * 0.25
        y = foot + round(top - base)
        if capital * 0.5 <= high <= capital * 0.8 and (lowered or raised) and right - left <= high * 1.1:
            piece = piece.resize((max(1, round((right - left) * capital / high)), round(capital)), Image.Resampling.LANCZOS)
            y, found, more = foot - round(capital), True, more + gap
        elif raised and high < capital * 0.2:
            piece = Image.new("L", (round(capital * 0.35), max(1, round(capital * 0.1))), 0)  # A small minus.
            y, more = foot - round(capital * 0.4), more + gap
        sheet.paste(piece, (left + more, y), piece.point(lambda value: 255 if value < 250 else 0))
        more += piece.width - (right - left) + (gap if piece.width > right - left else 0)
    sheet = sheet.crop((0, 0, min(sheet.width, strokes[-1][0][2] + more + 20), sheet.height))
    ratio = 32 / capital  # Every word at one letter height, in pixels.
    return sheet.resize((round(sheet.width * ratio), round(sheet.height * ratio)), Image.Resampling.LANCZOS) if found else None


def _formula(text: str) -> str:
    text = re.sub(r"O0(?=\d)|0O(?=\d)|(?<=[A-Z])0(?=\d)", "O", text)  # H2S04 is H2SO4.
    return re.sub(r"-[\]}|l'’](?=\W|$)", "-1", text)  # A raised 1 is a bare stroke.


def _after_lines(grey: Image.Image, lines: list) -> None:
    """Ink straight after a line that nothing was made of, as a word with no text: Tesseract passes over m²g⁻¹ under a table line."""
    for line in lines:
        last = max(line, key=lambda word: word[1][2])
        _, top, right, bottom = last[1]
        high = bottom - top
        start, end = round(right + high * 0.15), min(grey.width, round(right + high * 9))
        if not 14 <= high <= 80 or end - start < high:
            continue
        columns = grey.crop((start, round(top), end, round(bottom))).point(lambda value: 255 if value < INK[2] else 0).resize((end - start, 1), Image.Resampling.BOX).tobytes()
        inked = [x for x, column in enumerate(columns) if column]
        if not inked or inked[0] > high * 0.8:
            continue
        stop = next((x for x, after in zip(inked, inked[1:]) if after - x > high * 0.4), inked[-1])
        if stop - inked[0] < high or stop == len(columns) - 1:
            continue
        box = (start + inked[0], top, start + stop + 1, bottom)
        # A raised figure alone may have been taken for a sign, such as +.
        if not any(_touch(word[1], box) and not re.fullmatch(r"\W", word[0]) for other in lines for word in other):
            line.append(("", box, 0, last[3]))


def _read_formulas(grey: Image.Image, lines: list) -> None:
    """Read words with raised or lowered figures again, such as H₂SO₄, which come out as H,SO, at first, and very unsure words."""
    asked = []
    for line in lines:
        for index, word in enumerate(line):
            if word[2] < ocr.SURE and len(word[0]) != 1 and not ARABIC.search(word[0]):
                looks = [picture for limit in INK if (picture := _levelled(grey, word[1], limit, 0 < word[2] < ocr.UNSURE))]
                if looks:
                    asked.append((line, index, looks))
    asked = asked[:MAX_FORMULAS]
    if not asked:
        return
    # One reading can be wrong with certainty, so each word is read in several ways, and most must agree.
    pictures = [picture.resize((round(picture.width * size), round(picture.height * size)), Image.Resampling.LANCZOS) for _, _, looks in asked for picture in looks for size in FORMULA_SIZES]
    answers = iter(_texts(pictures, "eng"))
    for line, index, looks in asked:
        readings = [(re.sub(r"(?<=[a-z])[Zz](?=[a-z]+-\d)", "2", _formula(text)), sure) for text, sure in (next(answers) for _ in range(len(looks) * len(FORMULA_SIZES)))]
        texts = [text for text, _ in readings]
        text = max(texts, key=texts.count)
        surest = max(sure for other, sure in readings if other == text)
        unit = re.fullmatch(r"\(?[a-z]+\d[a-z]+-\d\)?", text)  # m2g-1: hardly by chance.
        if (texts.count(text) * 2 > len(texts) and (unit or surest >= SURE) or texts.count(text) == len(texts) and surest >= ocr.UNSURE) and re.search(r"[A-Za-z]", text) and (re.search(r"\d", text) or 0 < line[index][2] < ocr.UNSURE and re.search(r"[A-Za-z]{2}", text)):
            line[index] = (text, line[index][1], SURE, line[index][3])


def _read_unsure(grey: Image.Image, lines: list) -> None:
    """A word that is nearly certain can still have one letter wrong, such as Academie: read alone, twice the same and surer, it is replaced."""
    asked = [(line, index) for line in lines for index, word in enumerate(line) if SURE <= word[2] < NEARLY and re.fullmatch(r"[A-Za-z]{4,}", word[0])][:MAX_UNSURE]
    pieces = [_piece(grey, line[index][1])[0] for line, index in asked]
    answers = _texts([piece.resize((round(piece.width * size), round(piece.height * size)), Image.Resampling.LANCZOS) for piece in pieces for size in (1, 1.5)], "eng+msa")
    for number, (line, index) in enumerate(asked):
        (one, sure), (other, surer) = answers[number * 2:number * 2 + 2]
        text, box, _, base = line[index]
        if one == other != text and len(one) == len(text) and one.isalpha() and min(sure, surer) >= NEARLY:
            line[index] = (one, box, sure, base)


def _off_arrows(grey: Image.Image, lines: list) -> None:
    """A word that touches the shaft of an arrow is read as one odd word with it: read what stands before or after the shaft."""
    asked = []
    for line in lines:
        for index, (text, box, sure, _) in enumerate(line):
            left, top, right, bottom = box
            high = bottom - top
            if sure >= ocr.UNSURE or right - left < high * 3:
                continue
            columns = grey.crop(box).point(lambda value: 255 if value < INK[1] else 0).resize((right - left, 1), Image.Resampling.BOX).tobytes()
            shaft = max(re.finditer(b"[\x01-\x40]+", columns), key=lambda run: len(run[0]), default=None)  # Ink in up to a quarter of the height.
            if shaft and len(shaft[0]) >= high * 2:
                for start, end in ((left, left + shaft.start()), (left + shaft.end(), right)):
                    if end - start >= high * 0.4:
                        asked.append((line, index, (start, top, end, bottom)))
    for (line, index, box), (text, sure) in zip(asked, _texts([_piece(grey, box)[0] for _, _, box in asked], "eng")):
        if sure >= SURE and re.search(r"\w", text):
            line[index] = (text, box, sure, line[index][3])


def _tick(grey: Image.Image, box: tuple) -> bool:
    """Whether a sign is a tick mark: one stroke that goes down a little and then up, to the right, much higher."""
    strokes = _strokes(grey, box)
    if len(strokes) != 1:
        return False
    piece = strokes[0][1]
    wide, high = piece.size
    if min(wide, high) < 10 or not 0.6 < wide / high < 2:
        return False
    tops, middles = [], []
    for x in range(wide):
        ink = [y for y, value in enumerate(piece.crop((x, 0, x + 1, high)).tobytes()) if value < 150]
        if not ink or ink[-1] - ink[0] > high * 0.6:
            return False
        tops.append(ink[0])
        middles.append((ink[0] + ink[-1]) / 2)
    low = middles.index(max(middles))
    rising = middles[low:]
    return wide * 0.1 <= low <= wide * 0.5 and tops[0] > high * 0.3 and tops[-1] < high * 0.15 and middles[low] - middles[0] > high * 0.1 and all(after <= before + 1 for before, after in zip(rising, rising[1:]))


def _read_quoted(grey: Image.Image, lines: list) -> None:
    """A single Arabic letter in quotes, as in “و”, comes out as “5” or “s”: Tesseract needs words around a letter to know its script.

    It becomes Arabic only if it does not read as a Latin letter next to itself, and twice as the same letter next to Arabic words of this page.
    Without any on the page it stays as it is: among other Arabic words, “o” reads as an Arabic letter too."""
    words = sorted((word for line in lines for word in line if word[2] >= ocr.SURE and re.fullmatch("[\u0621-\u064a]{3,}", word[0])), key=lambda word: -word[2])[:2]
    asked = []
    for line in lines:
        for index, word in enumerate(line):
            if words and word[2] < NEARLY and re.fullmatch(r"[“”\"‘’'][^\u0600-\u06ff?]{1,2}[“”\"‘’']", word[0]):
                middle = (word[1][1] + word[1][3]) / 2
                inner = [(stroke, piece) for stroke, piece in _strokes(grey, word[1]) if stroke[3] > middle]
                if len(inner) == 1:
                    asked.append((line, index, inner[0][1]))
    if not asked:
        return

    def beside(pieces: list[Image.Image]) -> Image.Image:
        high = max(piece.height for piece in pieces)
        sheet, x = Image.new("L", (sum(piece.width + 22 for piece in pieces) + 40, high + 40), 255), 20
        for piece in pieces:
            sheet.paste(piece, (x, 20 + high - piece.height))
            x += piece.width + 22
        return sheet

    before, after = words[0][0], words[-1][0]
    first, second = _tight(grey, words[0][1]), _tight(grey, words[-1][1])
    tripled = [beside([letter] * 3) for _, _, letter in asked]
    among = [sheet for _, _, letter in asked for sheet in (beside([letter, second]), beside([first, letter, second]))]
    with ThreadPoolExecutor(2) as pool:
        latin, arabic = pool.map(_texts, (tripled, among), ("eng", "ara"))
    for number, (line, index, _) in enumerate(asked):
        repeated = latin[number][0].upper().replace("0", "O")
        if re.fullmatch(r"(\S)\1\1", repeated) and latin[number][1] >= 45 or re.search(r"([A-Z])\1", repeated):
            continue
        found = []
        for text, _ in arabic[number * 2:number * 2 + 2]:
            letter = re.sub(r"[^\u0621-\u064a]", "", text.replace(before, "", 1).replace(after, "", 1))
            found.append(letter[1:] if len(letter) == 2 and letter[0] == "ا" else letter)  # It likes to see an alef in the space before.
        if len(found[0]) == 1 and found[0] == found[1] != "ى" and min(sure for _, sure in arabic[number * 2:number * 2 + 2]) >= ocr.UNSURE:
            line[index] = (line[index][0][0] + found[0] + line[index][0][-1], line[index][1], SURE, line[index][3])


def _tight(grey: Image.Image, box: tuple) -> Image.Image:
    part = grey.crop(tuple(round(value) for value in box))
    return part.crop(part.point(lambda value: 255 if value < 150 else 0).getbbox() or (0, 0, *part.size))


def _texts(pictures: list[Image.Image], language: str) -> list[tuple[str, float]]:
    """Each picture read as one line: all its text without spaces, and the lowest confidence."""
    answers = [("", 0.0)] * len(pictures)
    if not pictures:
        return answers
    found = ocr.run_tesseract(pictures[0], "-l", language, "--psm", "7", "-c", "tessedit_create_tsv=1", more=pictures[1:]).stdout.decode("utf-8", "replace")
    for row in found.splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) == 12 and cells[0] == "5" and cells[11].strip():
            text, sure = answers[int(cells[1]) - 1]
            answers[int(cells[1]) - 1] = (text + cells[11].strip(), min(sure or 100, float(cells[10])))
    return answers


def _read(image: Image.Image) -> tuple[list[Word], int, tuple[int, int]]:
    """The words of a page, how far it was turned to stand upright, and its size then."""
    grey = image.convert("L")
    lines, rules = ocr._read(grey)
    turn = ocr._turned(grey, lines)
    if turn:
        grey = grey.rotate(-turn, expand=True, fillcolor=255)
        lines, rules = ocr._read(grey)
    _off_arrows(grey, lines)
    # Words that stand on their side come out as noise; they are read again below.
    usual = median([word[1][3] - word[1][1] for line in lines for word in line] or [0])
    lines = [line for line in lines if sum(box[3] - box[1] > max((box[2] - box[0]) * (1 if len(text) > 3 else 1.5), usual * 1.5 if len(text) == 1 else 0) for text, box, _, _ in line) * 2 <= len(line)]
    lines = [line for line in ([(text.strip("|") or text, *rest) for text, *rest in line if text.strip("|")] for line in lines) if line]
    first = [word for line in lines for word in line]
    letters, lines = _letters(grey, lines, rules)
    likely = [word for line in lines for word in line if word[2] >= WRONG and (len(re.findall(r"\w", word[0])) >= 2 or word[2] >= SURE)]
    lines = letters + ocr._reread(grey, lines, rules)  # Table cells and odd words, each alone.
    boxes = [word[1] for line in lines for word in line]
    # A picture is better than a wrong word in a Word file. Here a likely word is better than none.
    lines += [[word] for word in likely if not any(_touch(word[1], box) for box in boxes)]
    place = {id(line): next((index for index, word in enumerate(first) if _touch(word[1], line[0][1])), None) for line in lines}
    late = [line for line in lines if place[id(line)] is None]
    lines = sorted((line for line in lines if place[id(line)] is not None), key=lambda line: place[id(line)])
    for line in late:
        _insert(lines, line)
    lying, standing = _missed(grey, lines, rules)
    pieces = [_piece(grey, box) for box in lying]
    upended = []
    for box in standing:
        piece, left, top = _piece(grey.transpose(Image.Transpose.ROTATE_90), (box[1], grey.width - box[2], box[3], grey.width - box[0]))
        upended.append((piece, left, top))
    turned = [piece.transpose(Image.Transpose.ROTATE_180) for piece, _, _ in upended]
    answers = _read_lines([piece for piece, _, _ in pieces] + [piece for piece, _, _ in upended] + turned)
    for (_, left, top), box, line in zip(pieces, lying, answers):
        if line:
            _insert(lines, [(text, (left + at[0], top + at[1], left + at[2], top + at[3]), sure, box[3] - (box[3] - box[1]) * 0.22) for text, at, sure in line])
    _read_as_arabic(grey, lines)
    _list_letters(grey, lines)
    for box, line in zip(lying, answers):
        if not line and box[2] - box[0] < (box[3] - box[1]) * 10:  # Seen but not made out: perhaps a formula.
            _insert(lines, [("", box, 0, box[3])])
    _after_lines(grey, lines)
    _read_formulas(grey, lines)
    lines = [line for line in ([word for word in line if word[0] and not (len(word[0]) <= 3 and _tick(grey, word[1]))] for line in lines) if line]
    arabic = [word for line in lines for word in line if ARABIC.search(word[0])]
    guesses = len(arabic) <= 3 and all(word[2] < ocr.SURE for word in arabic)
    if guesses:  # A few guesses, as in a logo, on a page without Arabic.
        lines = [line for line in ([word for word in line if word not in arabic] for line in lines) if line]
    _read_unsure(grey, lines)
    _read_quoted(grey, lines)
    _split_words(grey, lines)
    words = []
    for line in lines:
        size = median(word[1][3] - word[1][1] for word in line) * 1.1
        start, end = min(line, key=lambda word: word[1][0]), max(line, key=lambda word: word[1][0])
        slope = (end[3] - start[3]) / (end[1][0] - start[1][0]) if end[1][0] - start[1][0] > 200 else 0
        others = [word for word in line if word is not start]
        if others and ocr.misread_bullet(start, min(others, key=lambda word: word[1][0]), size):
            line = others  # A bullet is nothing to search for.
        words += [Word(text, box[0], base, box[2] - box[0], size, -degrees(atan(slope))) for text, box, _, base in line]
    count = len(pieces)
    for index, (piece, left, top) in enumerate(upended):
        up, down = answers[count + index], answers[count + len(upended) + index]
        line = max(up, down, key=lambda line: sum(sure * len(text) for text, _, sure in line))
        base = piece.height - 12 - (piece.height - 24) * 0.22
        for text, at, sure in line:
            if guesses and sure < ocr.SURE and ARABIC.search(text):
                continue
            if line is up:  # Read after a quarter turn against the clock: it runs down the page.
                words.append(Word(text, grey.width - (top + base), left + at[0], at[2] - at[0], piece.height - 24, -90))
            else:
                words.append(Word(text, grey.width - (top + piece.height - base), left + piece.width - at[0], at[2] - at[0], piece.height - 24, 90))
    return [word for word in words if re.search(r"\w", word.text)], turn, grey.size


def _read_as_arabic(grey: Image.Image, lines: list) -> None:
    """A word in the middle of Arabic is sometimes taken for a Latin one: read the line again by itself."""
    def strange(line: list) -> int:
        return sum(bool(re.search(r"[A-Za-z]", word[0])) for word in line)

    asked = [line for line in lines if strange(line) and sum(bool(ARABIC.search(word[0])) for word in line) > max(strange(line), 1)]
    pieces = [_piece(grey, (min(word[1][0] for word in line), min(word[1][1] for word in line), max(word[1][2] for word in line), max(word[1][3] for word in line))) for line in asked]
    for line, (_, left, top), again in zip(asked, pieces, _read_lines([piece for piece, _, _ in pieces])):
        if len(again) >= len(line) and strange(again) < strange(line):
            line[:] = [(text, (left + at[0], top + at[1], left + at[2], top + at[3]), sure, line[0][3]) for text, at, sure in again]


def _touch(one: tuple, other: tuple) -> bool:
    return one[0] < other[2] and other[0] < one[2] and one[1] < other[3] and other[1] < one[3]


def _insert(lines: list, line: list) -> None:
    """A line found later goes before the one to its right, or else the one that stands under it."""
    left, right = min(word[1][0] for word in line), max(word[1][2] for word in line)
    top, bottom = median(word[1][1] for word in line), median(word[1][3] for word in line)
    beside = under = None
    for index, other in enumerate(lines):
        start, end = min(word[1][0] for word in other), max(word[1][2] for word in other)
        high, low = min(word[1][1] for word in other), max(word[1][3] for word in other)
        if beside is None and start >= right and high < (top + bottom) / 2 < low:
            beside = index
        if under is None and high >= bottom - 8 and start < right and end > left:
            under = index
    lines.insert(next((at for at in (beside, under) if at is not None), len(lines)), line)


@cache
def _font() -> bytes:
    """A small PDF by Tesseract, for its font without shapes, which holds every character under its own number."""
    return ocr.run_tesseract(Image.new("L", (100, 100), 255), "-l", "eng", "--psm", "6", "-c", "tessedit_create_pdf=1", "-c", "textonly_pdf=1").stdout


def _lay_over(writer: PdfWriter, page: PageObject, font, words: list[Word], turn: int, size: tuple[int, int]) -> None:
    """Put the words, read from the page as it is shown, on the page as it is stored: it may be turned or cropped."""
    box, turn = page.cropbox, (page.rotation + turn) % 360
    left, bottom, wide, tall = float(box.left), float(box.bottom), float(box.width), float(box.height)
    shown_wide, shown_tall = (tall, wide) if turn % 180 else (wide, tall)
    across, up = shown_wide / size[0], shown_tall / size[1]
    place = Transformation().rotate(turn).translate(left + (wide if turn in (90, 180) else 0), bottom + (tall if turn in (180, 270) else 0))
    lines = ["Q q", " ".join(f"{value:.5f}" for value in place.ctm) + " cm BT 3 Tr"]
    for word in words:
        text = word.text[::-1].translate(ocr.MIRRORED) if ARABIC.search(word.text) else word.text  # PDF text runs left to right, whatever the script.
        points = max(word.size * up, 1)
        stretch = max(word.wide, 1) * across / (len(text) * points / 2) * 100  # The font's letters are half as wide as they are tall.
        cosine, sine = cos(radians(word.angle)), sin(radians(word.angle))
        lines.append(f"/PageKitText {points:.2f} Tf {stretch:.1f} Tz {cosine:.4f} {sine:.4f} {-sine:.4f} {cosine:.4f} {word.left * across:.2f} {(size[1] - word.base) * up:.2f} Tm <{(text + ' ').encode('utf-16-be').hex()}> Tj")
    lines.append("ET Q")
    fonts = page.setdefault(NameObject("/Resources"), DictionaryObject()).get_object().setdefault(NameObject("/Font"), DictionaryObject()).get_object()
    fonts[NameObject("/PageKitText")] = font
    before, after = DecodedStreamObject(), DecodedStreamObject()
    before.set_data(b"q\n")
    after.set_data(("\n" + "\n".join(lines)).encode("ascii"))
    content = page.get("/Contents")
    content = content.get_object() if content is not None else ArrayObject()
    parts = list(content) if isinstance(content, ArrayObject) else [page.raw_get("/Contents")]
    page[NameObject("/Contents")] = ArrayObject([writer._add_object(before), *parts, writer._add_object(after.flate_encode())])


def make_searchable(data: bytes, progress: ProgressReporter | None = None) -> BytesIO:
    if not ocr.available():
        raise WordConversionError("Reading scans is not set up on this server: the Tesseract program is missing.")
    try:
        reader = PdfReader(BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise WordConversionError("This PDF is password protected. Unlock it first, then try again.")
        drawn = pdfium.PdfDocument(data)
        try:
            scans = [number for number in range(len(drawn)) if len(re.findall(r"\w", drawn[number].get_textpage().get_text_bounded())) < MIN_PAGE_TEXT_CHARS]
            if not scans:
                raise WordConversionError("Every page of this PDF already has text you can search and select, so there is nothing to read.")
            if progress:
                progress.start(len(scans) + 1, "Reading scanned pages")
            writer, found = PdfWriter(clone_from=reader), False
            font = PdfReader(BytesIO(_font())).pages[0]["/Resources"]["/Font"]
            font = next(iter(font.values())).get_object().clone(writer).indirect_reference
            with ThreadPoolExecutor(READERS) as pool:
                for start in range(0, len(scans), READERS):  # A few pages in memory at a time.
                    batch = scans[start:start + READERS]
                    images = [drawn[number].render(scale=min(ocr.DPI / 72, MAX_SCAN_PIXELS / max(drawn[number].get_size()))).to_pil() for number in batch]
                    for number, (words, turn, size) in zip(batch, pool.map(_read, images)):
                        if words:
                            _lay_over(writer, writer.pages[number], font, words, turn, size)
                            found = True
                        if progress:
                            progress.advance("Reading scanned pages")
        finally:
            drawn.close()
        if not found:
            raise WordConversionError("No readable text was found in this scan. Try a clearer one.")
        if progress:
            progress.set_phase("Writing the PDF")
        output = BytesIO()
        writer.write(output)
        if progress:
            progress.advance("Writing the PDF")
        output.seek(0)
        return output
    except WordConversionError:
        raise
    except (PyPdfError, pdfium.PdfiumError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError) as exc:
        raise WordConversionError("This PDF could not be read. Choose a readable PDF and try again.") from exc
