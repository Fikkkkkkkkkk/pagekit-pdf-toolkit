"""Scanned pages: read with Tesseract and rebuilt as a page of text, rules and pictures the converter can read."""

import os
import re
import shutil
import subprocess
from html import unescape
from io import BytesIO
from pathlib import Path
from statistics import median

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject, StreamObject

from .layout import ARABIC, _standard_measure
from .validation import WordConversionError

TESSERACT = shutil.which("tesseract") or r"C:\Program Files\Tesseract-OCR\tesseract.exe"
TESSDATA = Path(__file__).resolve().parents[3] / "tessdata"
DPI = 300
UNSURE = 60  # Tesseract's word confidence, out of 100, below which a page is probably turned the wrong way.
SURE = 85  # Confidence from which a word read alone is taken as right.
MAX_REREADS = 200  # Words and cells read again on one page, per language.
MISREAD_BULLETS = set("eo=°*«»¢©®.·-—~")


def misread_bullet(first: tuple, second: tuple, size: float) -> bool:
    """Whether the first word of a line is really its bullet: one odd letter, well apart from the text."""
    return len(first[0]) == 1 and first[0] in MISREAD_BULLETS and second[1][0] - first[1][2] > size * 0.6


MIRRORED = str.maketrans("()[]{}«»", ")(][}{»«")
CELL = 4  # Points: the grid on which left-over ink is gathered into pictures.
SIDE_GAPS = 0.07  # Ems of white beside a word's first and last letters, outside the box Tesseract gives.
BLUR = 0.13  # Points a scan thickens every stroke by, which would make small print look bold.
FAMILIES = {"Times New Roman": "Times", "Arial": "Helvetica"}

PICTURE_SURE = 70  # Confidence, out of 100, from which a word in a picture is taken as read.


def available() -> bool:
    return os.path.isfile(TESSERACT) and (TESSDATA / "eng.traineddata").is_file()


def run_tesseract(image: Image.Image, *options: str, more: list[Image.Image] | None = None) -> subprocess.CompletedProcess:
    """The page (or several small pictures) goes in and the text comes out through pipes: nothing is written to disk."""
    stream = BytesIO()
    if more:
        image.save(stream, format="TIFF", save_all=True, append_images=more)
    else:
        image.save(stream, format="PPM")
    try:
        return subprocess.run(
            [TESSERACT, "stdin", "stdout", "--tessdata-dir", str(TESSDATA), "--dpi", str(DPI), *options],
            input=stream.getvalue(), capture_output=True, timeout=120, check=False,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise WordConversionError("A scanned page could not be read. Try a clearer or smaller scan.") from exc


def _tesseract(image: Image.Image, *options: str, more: list[Image.Image] | None = None) -> str:
    done = run_tesseract(image, *options, more=more)
    return done.stdout.decode("utf-8", "replace") + (done.stderr.decode("utf-8", "replace") if "0" in options else "")


def _straight(image: Image.Image) -> Image.Image:
    """Turn a slightly tilted scan level: text rows are sharpest when they run along the pixels."""
    small = image.convert("L").resize((600, max(1, round(600 * image.height / image.width))))

    def sharpness(angle: float) -> float:
        rows = small.rotate(angle, Image.Resampling.BILINEAR, fillcolor=255).crop((60, 40, 540, small.height - 40)).resize((1, small.height - 80), Image.Resampling.BOX)
        return ImageStat.Stat(ImageChops.difference(rows, ImageChops.offset(rows, 0, 1))).sum2[0]

    if small.height < 120:
        return image
    best = max((step / 2 for step in range(-8, 9)), key=sharpness)
    best = max((best + step / 10 for step in range(-4, 5)), key=sharpness)
    if abs(best) < 0.15 or sharpness(best) < sharpness(0) * 1.05:
        return image
    return image.rotate(best, Image.Resampling.BICUBIC, fillcolor="white")


def _read(image: Image.Image) -> tuple[list[list[tuple]], list[tuple[int, ...]]]:
    """The page's lines of words (text, box, confidence, baseline), and the boxes of its rules, in pixels."""
    found = _tesseract(image.convert("L"), "-l", "eng+msa+ara", "--psm", "3", "-c", "tessedit_create_hocr=1")
    rules = [tuple(map(int, box)) for box in re.findall(r"ocr_separator'[^>]*?bbox (\d+) (\d+) (\d+) (\d+)", found)]
    lines = []
    for part in re.split(r"<span class='ocr_(?=line|header|caption|textfloat)", found)[1:]:
        place = re.match(r"[^>]*?bbox (\d+) (\d+) (\d+) (\d+)(?:; baseline (\S+) ([-\d.]+))?", part)
        words = []
        for x0, y0, x1, y1, confidence, text in re.findall(r"ocrx_word'[^>]*?bbox (\d+) (\d+) (\d+) (\d+); x_wconf (\d+)[^>]*>(.*?)</span>", part, re.S):
            text = re.sub(r"[\u200e\u200f\s]", "", unescape(re.sub(r"<[^>]+>", "", text)))
            if text:
                words.append((text, (int(x0), int(y0), int(x1), int(y1)), int(confidence)))
        if place and words:
            left, bottom = int(place[1]), int(place[4])
            slope, offset = float(place[5] or 0), float(place[6] or 0)
            words = [(text, box, sure, bottom + offset + slope * ((box[0] + box[2]) / 2 - left)) for text, box, sure in words]
            uprights = [(rule[0] + rule[2]) / 2 for rule in rules if rule[3] - rule[1] > rule[2] - rule[0] and rule[1] <= (int(place[2]) + bottom) / 2 <= rule[3]]
            words = [word for word in words if word[0] not in ("|", "||", "[", "]") or not any(word[1][0] - 12 <= x <= word[1][2] + 12 for x in uprights)]  # A table line read as a letter.
            words.sort(key=lambda word: word[1][0])
            if not words:
                continue
            tall = median(word[1][3] - word[1][1] for word in words)
            words = [word for word in words if not re.fullmatch("[_—–-]+", word[0]) or word[0] != "_" and word[1][2] - word[1][0] <= tall * 2]  # The shaft of an arrow.
            start = 0
            for index in range(1, len(words) + 1):  # Table cells on one row are lines of their own.
                if index == len(words) or words[index][1][0] - words[index - 1][1][2] > tall * 2 or any(words[index - 1][1][2] - 6 <= x <= words[index][1][0] + 6 for x in uprights):
                    lines.append(words[start:index])
                    start = index
    return lines, rules


def _read_alone(grey: Image.Image, boxes: list, language: str) -> list[tuple[str, int] | None]:
    """Words or table cells each read by itself, which is surer than within the page, as (text, lowest confidence)."""
    cells = []
    for box in boxes:
        cells.append(Image.new("L", (box[2] - box[0] + 40, box[3] - box[1] + 40), 255))
        cells[-1].paste(grey.crop(box), (20, 20))
    if not cells:
        return []
    answers = []
    # One run for all: starting the program takes longer than reading a word.
    for found in _tesseract(cells[0], "-l", language, "--psm", "7", "-c", "tessedit_create_hocr=1", more=cells[1:]).split("class='ocr_page'")[1:]:
        words = [(int(sure), re.sub(r"[\u200e\u200f\s]", "", unescape(re.sub(r"<[^>]+>", "", text)))) for sure, text in re.findall(r"x_wconf (\d+)[^>]*>(.*?)</span>", found, re.S)]
        words = [word for word in words if word[1]]
        answers.append((" ".join(text for _, text in words), min(sure for sure, _ in words)) if words else None)
    return answers if len(answers) == len(cells) else [None] * len(cells)


def read_arabic_shape(pictures: list[Image.Image]) -> str | None:
    """Joined Arabic letters, drawn alone in several sizes on small grey pictures; None unless every size reads the same."""
    found = [_read_alone(picture, [(0, 0, *picture.size)], "ara")[0] for picture in pictures]
    if all(word and word[1] >= PICTURE_SURE and re.fullmatch("[\u0621-\u064a]{2,}", word[0]) for word in found) and len({word[0] for word in found}) == 1:
        return found[0][0]
    return None


def read_word_pictures(pictures: list[Image.Image]) -> list[str | None]:
    """Arabic words that a PDF gives only as pictures (RGBA); None for one that is not certain, because a hole is better than a wrong letter."""
    if not pictures or not available():
        return [None] * len(pictures)
    sheet = Image.new("L", (max(picture.width for picture in pictures), sum(picture.height for picture in pictures)), 255)
    boxes, top = [], 0
    for picture in pictures:
        sheet.paste(picture.convert("L"), (0, top), picture.getchannel("A"))
        boxes.append((0, top, picture.width, top + picture.height))
        top += picture.height
    return [word[0] if word and word[1] >= PICTURE_SURE else None for word in _read_alone(sheet, boxes, "ara")]


def _cell(box, rules) -> tuple[int, int, int, int] | None:
    """The inside of the ruled table cell around a box."""
    middle_x, middle_y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    upright = [rule for rule in rules if rule[3] - rule[1] > rule[2] - rule[0] and rule[1] - 10 <= middle_y <= rule[3] + 10]
    flat = [rule for rule in rules if rule[2] - rule[0] >= rule[3] - rule[1] and rule[0] - 10 <= middle_x <= rule[2] + 10]
    left, right = [rule[2] for rule in upright if rule[2] <= middle_x], [rule[0] for rule in upright if rule[0] >= middle_x]
    above, below = [(rule[1] + rule[3]) // 2 + 6 for rule in flat if rule[3] <= middle_y], [(rule[1] + rule[3]) // 2 - 6 for rule in flat if rule[1] >= middle_y]
    return (max(left) + 4, max(above), min(right) - 4, min(below)) if left and right and above and below and min(right) - max(left) > 20 and min(below) - max(above) > 20 else None


def _arabic_word(found) -> bool:
    return found is not None and found[1] >= SURE and len(found[0]) >= 2 and all(ARABIC.match(char) or char in " ()" for char in found[0])


def _reread(image: Image.Image, lines: list, rules: list) -> list:
    """Read again, alone, what Tesseract stumbles over: table columns in Arabic, single letters, and odd words in a line.

    What stays unsure is taken out, so that it is kept as a picture instead of wrong text."""
    cells: dict[tuple, list] = {}
    rest = []
    for line in lines:
        cell = _cell((line[0][1][0], line[0][1][1], line[-1][1][2], line[0][1][3]), rules)
        cells.setdefault(cell, []).append(line) if cell else rest.append(line)
    columns: dict[int, list] = {}
    for cell in list(cells):
        if len(cells[cell]) > 5:  # Not a table cell but a frame: around text it changes nothing, and around a chart the labels stay in its picture.
            framed = cells.pop(cell)
            if median(word[2] for line in framed for word in line) >= SURE:
                rest += [line for line in framed if _legible(line)]
    for cell in cells:
        columns.setdefault(next((x for x in columns if abs(x - cell[0]) <= 25), cell[0]), []).append(cell)
    doubtful: dict[str, list] = {"ara": [], "eng": []}  # What to read again: (box, where the answer goes, word, and for Arabic: kept if unsure, otherwise: must be a letter).
    grey = image.convert("L")
    for column in columns.values():
        lettered = sum("".join(word[0] for line in cells[cell] for word in line).isalpha() for cell in column) * 2 > len(column)
        arabic = sum(any(ARABIC.search(word[0]) for line in cells[cell] for word in line) for cell in column) >= 2
        for cell in column:
            words = [word for line in cells[cell] for word in line]
            text = "".join(word[0] for word in words)
            certain = min(word[2] for word in words) >= SURE
            if arabic and not (certain and text.isascii() and len(text) >= 4) or len(text) == 1 and (lettered or not text.isdigit()) or len(text) <= 2 and not certain:
                ink = grey.crop(cell).point(lambda value: 255 if value < 150 else 0).getbbox() or (0, 0, cell[2] - cell[0], cell[3] - cell[1])
                around = (cell[0] + ink[0], cell[1] + ink[1], cell[0] + ink[2], cell[1] + ink[3])
                rest.append([])
                doubtful["ara" if arabic else "eng"].append((cell, rest[-1], (text, around, min(word[2] for word in words) if arabic else 0, words[0][3] if arabic else around[3]), lettered and not arabic))
            else:
                rest += cells[cell]
    checked = []
    any_arabic = any(ARABIC.search(word[0]) for line in lines for word in line)
    for line in rest:
        checked.append(line if not line else [])
        for word in line:
            if word[2] < SURE and (ARABIC.search(word[0]) or word[2] < (UNSURE if len(word[0]) > 2 else 70)) and any(char.isalnum() for char in word[0]):
                doubtful["ara" if any_arabic or len(word[0]) > 2 else "eng"].append((word[1], checked[-1], word, not ARABIC.search(word[0]) and sum(char.isalnum() for char in word[0]) > 2))
            else:
                checked[-1].append(word)
    for language, asked in doubtful.items():
        asked = asked[:MAX_REREADS]
        for (_, line, word, choice), found in zip(asked, _read_alone(grey, [box for box, *_ in asked], language)):
            # Read alone, a letter can lose its dots or its hamza to the cell's edge. Two readings of the same letters are certain enough.
            # And a word read with certainty on the page is not given up for an uncertain second look.
            if language == "ara" and (found and word[2] >= SURE and _bare(found[0]) == _bare(word[0]) or word[2] >= 90 and re.fullmatch("[\u0621-\u064a]{3,}", word[0]) and (not found or found[1] < SURE)):
                line.append(word)
            elif _arabic_word(found) if language == "ara" else found is not None and found[1] >= SURE and (found[0].isalpha() if choice else found[0].isalnum()):
                line.append((found[0], word[1], found[1], word[3]))
            elif choice and language == "ara":
                line.append(word)
        for line in checked:
            line.sort(key=lambda word: word[1][0])
    return [line for line in checked if line]


def _bare(text: str) -> str:
    return text.translate(str.maketrans("أإآي", "اااى"))


def _legible(line) -> bool:
    """False for a line Tesseract could not make out, such as Arabic with all its vowel marks: it stays a picture, not wrong text."""
    return sum(sure * len(text) for text, _, sure, _ in line) / sum(len(text) for text, _, _, _ in line) >= (75 if any(ARABIC.search(word[0]) for word in line) else 45)


def _turned(image: Image.Image, lines: list) -> int:
    """How far to turn a page that lies on its side or upside down, in degrees."""
    sure = [word[2] for line in lines for word in line]
    # Tesseract can read a sideways page as it lies: its words are then taller than wide.
    long = [box[3] - box[1] > box[2] - box[0] for line in lines for text, box, _, _ in line if len(text) >= 4]
    if len(sure) < 5 or median(sure) < UNSURE or sum(long) * 2 > len(long):
        turn = re.search(r"Rotate: (\d+)", _tesseract(image.convert("L"), "--psm", "0"))
        return int(turn[1]) if turn else 0
    return 0


def read_scan(image: Image.Image) -> tuple[Image.Image, list, list, list]:
    """The page turned upright and level, its lines of words, its rules, and the boxes of text that could not be read."""
    image = _straight(image)
    lines, rules = _read(image)
    turn = _turned(image, lines)
    if turn:
        image = _straight(image.rotate(-turn, expand=True))
        lines, rules = _read(image)
    from ..ocr_pdf import processing as finer  # Here, because that tool is built on this one.

    grey = image.convert("L")
    finer._off_arrows(grey, lines)
    for line in lines:  # A tick is this list's bullet, and a letter Tesseract knows between quotes is one.
        for index, (text, box, sure, base) in enumerate(line):
            if index == 0 and len(text) <= 3 and finer._tick(grey, box):
                line[index] = ("✓", box, 100, base)
    quoted = [[word] for line in lines for word in line if word[2] >= PICTURE_SURE and re.fullmatch("[“”\"][\u0621-\u064a][“”\"]", word[0])]
    read = [line for line in lines if _legible(line) or _cell((line[0][1][0], line[0][1][1], line[-1][1][2], line[0][1][3]), rules)]
    lines_read = _reread(image, read, rules)
    kept = [word[1] for line in lines_read for word in line]
    for word, in quoted:
        if word[1] not in kept:
            kept.append(word[1])
            beside = next((line for line in lines_read if line[0][1][1] < (word[1][1] + word[1][3]) / 2 < line[0][1][3]), None)
            if beside:
                beside.append(word)
                beside.sort(key=lambda word: word[1][0])
            else:
                lines_read.append([word])
    unread = [
        (line[0][1][0], min(word[1][1] for word in line), line[-1][1][2], max(word[1][3] for word in line)) for line in
        [line for line in lines if line not in read] + [[word] for line in read for word in line if not any(box[0] < word[1][2] and word[1][0] < box[2] and box[1] < word[1][3] and word[1][1] < box[3] for box in kept)]
    ]
    # What is left is read once more, each piece alone, and taken only when it is certain; in a longer line one word may be less so.
    lying = finer._missed(grey, lines_read, rules)[0]
    pieces = [finer._piece(grey, box) for box in lying]
    for box, (_, left, top), words in zip(lying, pieces, finer._read_lines([piece for piece, _, _ in pieces])):
        text = "".join(word[0] for word in words)
        if (len(text) >= 3 or len(text) == 2 and text.isdigit()) and text.isascii() and sorted(word[2] for word in words)[len(words) > 3] >= SURE and min(word[2] for word in words) >= UNSURE:
            base = box[3] - (box[3] - box[1]) * 0.22
            lines_read.append([(text, (left + at[0], top + at[1], left + at[2], top + at[3]), sure, base) for text, at, sure in words])
            unread = [other for other in unread if not (box[0] < other[2] and other[0] < box[2] and box[1] < (other[1] + other[3]) / 2 < box[3])]
    before = [list(line) for line in lines_read]
    finer._read_formulas(grey, lines_read)
    for line, old in zip(lines_read, before):  # Formulas stay as they look, with their raised figures; only labels such as 5cm are taken.
        line[:] = [new if re.fullmatch(r"\(?\d+[a-z]{2}\)?", new[0]) else word for new, word in zip(line, old)]
    finer._read_unsure(grey, lines_read)
    finer._read_quoted(grey, lines_read)
    finer._split_words(grey, lines_read)
    apart = []
    for line in lines_read:  # Where a word was taken out, what follows may be a label of its own.
        tall = median(word[1][3] - word[1][1] for word in line)
        apart.append([line[0]])
        for before, word in zip(line, line[1:]):
            apart.append([word]) if word[1][0] - before[1][2] > tall * 3 else apart[-1].append(word)
    return image, apart, rules, unread


def _ink(image: Image.Image, box) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """A word's paper and ink colours."""
    x0, y0, x1, y1 = box
    rim = image.crop((x0, max(y0 - 3, 0), x1, max(y0 - 3, 0) + 1)), image.crop((x0, min(y1 + 2, image.height - 1), x1, min(y1 + 2, image.height - 1) + 1))
    paper = max((tuple(ImageStat.Stat(edge).median) for edge in rim), key=sum) if x1 > x0 else (255, 255, 255)
    return paper, max((colour for _, colour in image.crop(box).quantize(4).convert("RGB").getcolors()), key=lambda colour: sum(abs(a - b) for a, b in zip(colour, paper)))


def _stroke(grey: Image.Image, box, paper) -> float:
    """How thick a word's strokes are, in pixels."""
    crop = grey.crop(box)
    light = sum(paper) / 3
    mask = crop.point(lambda value: 255 if abs(value - light) > 90 else 0)
    area = mask.histogram()[255]
    core = mask.filter(ImageFilter.MinFilter(3)).histogram()[255]
    return 2 * area / max(area - core, 1)


def _lean(grey: Image.Image, box, paper) -> float:
    """How far a word's strokes lean to the right: they gather in the fewest columns once it is leaned back that far."""
    crop = ImageChops.difference(grey.crop(box), Image.new("L", (box[2] - box[0], box[3] - box[1]), round(sum(paper) / 3)))
    width, height = crop.size

    def gathered(lean: float) -> float:
        turned = crop.transform((width + height, height), Image.Transform.AFFINE, (1, -lean, lean * height / 2 - height / 2, 0, 1, 0), Image.Resampling.BILINEAR)
        return ImageStat.Stat(turned.resize((width + height, 1), Image.Resampling.BOX)).sum2[0]

    return max((0, 0.07, 0.14, 0.2, 0.26, 0.32), key=gathered)


def _left_over(image: Image.Image, lines, rules, unit: float) -> tuple[list[tuple[int, ...]], Image.Image]:
    """Boxes of what was not read as text or rules (photos, logos, signatures), and the page without its words."""
    clean = image.copy()
    draw = ImageDraw.Draw(clean)
    for line in lines:
        for _, box, _, _ in line:
            edge = (max(box[0] - 3, 0), max(box[1] - 3, 0), min(box[2] + 3, image.width - 1), min(box[3] + 3, image.height - 1))
            draw.rectangle(edge, fill=_ink(image, box)[0])
    bare = clean.copy()
    draw = ImageDraw.Draw(bare)
    for x0, y0, x1, y1 in rules:
        flat = x1 - x0 > y1 - y0
        middle = (y0 + y1) / 2 if flat else (x0 + x1) / 2
        half = min(((y1 - y0) if flat else (x1 - x0)) / 2 + 2, 2 * unit)
        draw.rectangle((x0 - 3, middle - half, x1 + 3, middle + half) if flat else (middle - half, y0 - 3, middle + half, y1 + 3), fill="white")
    darkest = ImageChops.darker(ImageChops.darker(*bare.split()[:2]), bare.split()[2])
    paper = ImageStat.Stat(darkest).median[0]
    darkest = darkest.filter(ImageFilter.BoxBlur(2)).point(lambda value: 255 if value < paper - 18 else 0)  # Blurred, so the scan's grain is not ink.
    columns, rows = max(1, round(image.width / unit / CELL)), max(1, round(image.height / unit / CELL))
    grid = darkest.resize((columns, rows), Image.Resampling.BOX).load()
    left = {(x, y) for x in range(columns) for y in range(rows) if grid[x, y] > 30}
    boxes = []
    while left:
        group, queue = [], [left.pop()]
        while queue:
            x, y = queue.pop()
            group.append((x, y))
            near = {(x + dx, y + dy) for dx in (-2, -1, 0, 1, 2) for dy in (-2, -1, 0, 1, 2)} & left
            left -= near
            queue += near
        xs, ys = [x for x, _ in group], [y for _, y in group]
        area = (round(min(xs) * CELL * unit), round(min(ys) * CELL * unit), min(image.width, round((max(xs) + 1) * CELL * unit)), min(image.height, round((max(ys) + 1) * CELL * unit)))
        inside = darkest.crop(area).getbbox()
        if inside:
            boxes.append((area[0] + inside[0], area[1] + inside[1], area[0] + inside[2], area[1] + inside[3]))
    return boxes, clean


def _hex(colour) -> str:
    return " ".join(f"{value / 255:.3f}" for value in colour)


def _text_colour(paper, ink) -> tuple[int, int, int]:
    if max(ink) - min(ink) >= 60:
        return ink
    if sum(paper) > sum(ink) > 3 * 150:
        return ink  # Pale on purpose, as a running title.
    return (255, 255, 255) if sum(ink) > sum(paper) else (0, 0, 0)  # Blurred edges make black look grey.


def _unicode_font(family: str, characters: set[str]) -> DictionaryObject:
    """A font for letters outside Western European text, such as Arabic; the converter only reads its text map."""
    mapping = DecodedStreamObject()
    entries = [f"<{ord(char):04X}> <{ord(char):04X}>" for char in sorted(characters)]
    mapping.set_data(("1 begincodespacerange <0000> <FFFF> endcodespacerange\n" + "\n".join(f"1 beginbfchar {entry} endbfchar" for entry in entries)).encode())
    name = NameObject("/" + family.replace(" ", ""))
    descendant = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/CIDFontType2"), NameObject("/BaseFont"): name, NameObject("/DW"): NumberObject(500)})
    return DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type0"), NameObject("/BaseFont"): name,
        NameObject("/Encoding"): NameObject("/Identity-H"), NameObject("/DescendantFonts"): ArrayObject([descendant]), NameObject("/ToUnicode"): mapping,
    })


def _styles(image: Image.Image, lines: list, unit: float) -> tuple[str, list, list[bool], list[float]]:
    """The page's typeface, and for each line its words' colours, whether it is bold, and its size in points."""
    grey = image.convert("L")

    # The typeface whose letter widths fit the words best also gives each line's size.
    def fit(line, family: str, heavy: bool = False) -> tuple[float, float, float] | None:
        measure = _standard_measure(family, heavy, False, 1)
        pairs = [(box[2] - box[0], measure(text) - SIDE_GAPS) for text, box, _, _ in line if len(text) > 2 and not ARABIC.search(text)]
        if not pairs:
            return None
        scale = sum(seen for seen, _ in pairs) / sum(natural for _, natural in pairs)
        return scale / unit, sum(abs(seen - natural * scale) for seen, natural in pairs), sum(seen for seen, _ in pairs)

    def misfit(family: str) -> float:
        fits = [found for line in lines if (found := fit(line, family))]
        return sum(error for _, error, _ in fits) / max(1, sum(seen for _, _, seen in fits))

    family = min(FAMILIES, key=misfit)
    looks = [[(_ink(image, box), box) for _, box, _, _ in line] for line in lines]

    def line_size(line, heavy: bool) -> float:
        found = fit(line, family, heavy)
        tall = median(box[3] - box[1] for _, box, _, _ in line) / unit
        # The height misleads where an arrow or a line runs through the words; widths that all fit do not.
        return found[0] if found and (0.5 <= tall / found[0] <= 1.5 or len(line) >= 3 and found[1] < found[2] * 0.05) else tall * 1.15

    sizes = [line_size(line, False) for line in lines]
    strokes = []
    for line, row, size in zip(lines, looks, sizes):
        long = [look for word, look in zip(line, row) if sum(char.isalpha() for char in word[0]) > 2] or row  # Signs and figures say less.
        strokes.append(max(0.1, median(_stroke(grey, box, colours[0]) for colours, box in long) / unit - BLUR) / size)
    letters = [sum(char.isalpha() for word in line for char in word[0]) for line in lines]
    counted = sorted(stroke for stroke, line in zip(strokes, lines) for word in line if not ARABIC.search(word[0])) or [1]
    # Much of the page can be bold: its thinner part is the ordinary text.
    usual = median(stroke for stroke in counted if stroke <= counted[len(counted) // 5] * 1.2)
    # Bold is judged over a line; a few digits are too little to tell by.
    heavies = [stroke > usual * (1.19 if count >= 12 else 1.22 if count >= 5 else 1.4) and sum(len(word[0]) for word in line) > 2 for stroke, count, line in zip(strokes, letters, lines)]
    for index, line in enumerate(lines):  # A number before a line is like the line.
        _, top, right, bottom = line[-1][1]
        if not letters[index]:
            after = [other for other, near in enumerate(lines) if letters[other] >= 5 and near[0][1][1] < (top + bottom) / 2 < near[0][1][3] and 0 <= near[0][1][0] - right < (bottom - top) * 5]
            if after:
                heavies[index] = heavies[min(after, key=lambda other: lines[other][0][1][0])]
    sizes = [line_size(line, True) if heavy else size for line, heavy, size in zip(lines, heavies, sizes)]
    weights = sorted((size, sum(len(word[0]) for word in line)) for size, line in zip(sizes, lines))
    body, half = 0.0, sum(weight for _, weight in weights) / 2
    for size, weight in weights:
        half -= weight
        if half <= 0:
            body = round(size * 2) / 2
            break
    # One or two letters say little about their size, and so does an Arabic word without tall letters.
    pale = [all(_text_colour(*colours) not in ((0, 0, 0), (255, 255, 255)) for colours, _ in row) for row in looks]  # A running title, often a little smaller.
    sizes = [body if not faint and abs(size - body) <= body * (0.12 if any(len(word[0]) > 2 and not ARABIC.search(word[0]) for word in line) else 0.4) else max(4, round(size * 2) / 2) for size, line, faint in zip(sizes, lines, pale)]
    return family, looks, heavies, sizes


def read_in_place(image: Image.Image, unit: float) -> dict:
    """The words of a scan where they are, for a tool that keeps the scan itself. All places are in pixels."""
    lines, rules = _read(image)
    if _turned(image, lines):
        raise WordConversionError("This scan lies on its side or upside down. Turn it with Rotate PDF first, then change its words here.")
    lines = _reread(image, [line for line in lines if _legible(line)], rules)
    words = [word for line in lines for word in line]
    if not words or median(word[2] for word in words) < UNSURE:
        return {"width": image.width, "lines": [], "rules": []}
    family, looks, heavies, sizes = _styles(image, lines, unit)
    colour = lambda values: "#" + "".join(f"{value:02x}" for value in values)
    return {
        "width": image.width, "rules": rules,
        "lines": [{
            "size": size * unit, "bold": heavy, "font": FAMILIES[family].lower(), "base": median(word[3] for word in line),
            "words": [{"text": text, "left": box[0], "right": box[2], "paper": colour(paper), "color": colour(_text_colour(paper, ink))} for (text, box, _, _), ((paper, ink), _) in zip(line, row)],
        } for line, row, heavy, size in zip(lines, looks, heavies, sizes)],
    }


def write_scanned_page(writer, page, scan: tuple[Image.Image, list, list, list], width: float) -> None:
    """Replace a page's content with what was read: text at its place and size, rules, and pictures of the rest."""
    image, lines, rules, unread = scan
    unit = image.width / width  # Pixels per point.
    height = image.height / unit
    boxes, clean = _left_over(image, lines, rules, unit)
    # Words read inside a photo or chart are often wrong: unless they are certain, they stay part of the picture.
    drawings = [box for box in boxes if (box[2] - box[0]) * (box[3] - box[1]) >= image.width * image.height * 0.02]
    sure = [line for line in lines if not any(box[0] <= line[0][1][0] and box[1] <= line[0][1][1] and line[-1][1][2] <= box[2] and line[0][1][3] <= box[3] for box in drawings) or min(word[2] for word in line) >= 85]
    if len(sure) < len(lines):
        lines = sure
        boxes, clean = _left_over(image, lines, rules, unit)
    boxes = [box for box in boxes if max(box[2] - box[0], box[3] - box[1]) >= 2 * unit]
    # Text that could not be read is shown as it is, however small, unless a larger picture already holds it.
    pad = round(unit * 1.5)
    unread = [(max(box[0] - pad, 0), max(box[1] - pad, 0), min(box[2] + pad, image.width), min(box[3] + pad, image.height)) for box in unread]
    unread = [box for box in unread if not any(other[0] <= box[0] + pad and other[1] <= box[1] + pad and box[2] - pad <= other[2] and box[3] - pad <= other[3] and max(other[2] - other[0], other[3] - other[1]) > 12 * unit for other in boxes)]
    boxes = [box for box in boxes if not any(other[0] < box[2] and box[0] < other[2] and other[1] < box[3] and box[1] < other[3] and (box[2] - box[0]) * (box[3] - box[1]) <= (other[2] - other[0]) * (other[3] - other[1]) * 2 for other in unread)]
    grey = image.convert("L")

    family, looks, heavies, sizes = _styles(image, lines, unit)

    content, unicode_characters = [], set()

    def show(text: str, x: float, y: float, size: float, wide: float, bold: bool, colour, slanted: bool = False) -> None:
        try:
            code, font = text.encode("cp1252").hex(), ("/BI" if slanted else "/B") if bold else "/I" if slanted else "/R"
            natural = _standard_measure(family, bold, slanted, size)(text)
            x, wide = x - SIDE_GAPS / 2 * size, wide + SIDE_GAPS * size
            word_gap = text.count(" ")
        except UnicodeEncodeError:
            text = text[::-1].translate(MIRRORED) if ARABIC.search(text) else text  # PDF text runs left to right, whatever the script.
            unicode_characters.update(text)
            code, font, natural, word_gap = text.encode("utf-16-be").hex(), "/U", len(text) * size / 2, 0
        spread = wide - natural
        spacing = f"{spread / word_gap:.3f} Tw 100 Tz" if word_gap and -0.15 * size <= spread / word_gap <= size else f"0 Tw {min(max(wide / max(natural, 1) * 100, 60), 160):.1f} Tz"
        content.append(f"BT {_hex(colour)} rg {font} {size} Tf {spacing} 1 0 0 1 {x:.2f} {height - y:.2f} Tm <{code}> Tj ET")

    marks = [box for box in boxes if max(box[2] - box[0], box[3] - box[1]) <= 8 * unit]
    used = set()
    for line, row, heavy, size in zip(lines, looks, heavies, sizes):
        words = sorted(zip(line, row), key=lambda item: item[0][1][0])
        first = words[0][0]
        if len(words) > 1 and misread_bullet(first, words[1][0], size * unit):
            words[0] = (("•", *first[1:]), *words[0][1:])
        for mark in marks:  # A bullet Tesseract did not read at all.
            if mark[3] - mark[1] >= 2 * unit and 0 < first[1][0] - mark[2] <= 40 * unit and first[3] - size * unit <= (mark[1] + mark[3]) / 2 <= first[3] and mark not in used:
                used.add(mark)
                show("•", mark[0] / unit, first[3] / unit, size, size * 0.35, False, (0, 0, 0))
        baseline = median(word[3] for word, _ in words) / unit
        mixed = sum(char.isalpha() and not ARABIC.match(char) for word in line for char in word[0]) * 2 > sum(char.isalpha() for word in line for char in word[0])
        # Italic is judged over neighbouring words: the longer part of a line's run of leaning or upright words decides.
        leans = [None if ARABIC.search(word[0]) or sum(char.isalpha() for char in word[0]) < 3 else _lean(grey, box, colours[0]) >= 0.14 for word, (colours, box) in words]
        for index, lean in enumerate(leans):
            if lean is None:  # Too short to tell: like the word before, or else the one after.
                leans[index] = leans[index - 1] if index else next((other for other in leans if other is not None), False)
        for index in range(1, len(leans) - 1):
            if leans[index - 1] == leans[index + 1]:
                leans[index] = leans[index - 1]
        leans = iter(leans + [False])
        dark = any(_text_colour(*colours) == (0, 0, 0) for _, (colours, _) in words)
        group = []
        for word, (colours, _) in words + [((None, (10**9,) * 4, 0, 0), ((0, 0), None))]:
            leaning = next(leans)
            text, colour = word[0], _text_colour(*colours) if word[0] else None
            if dark and colour and max(colour) - min(colour) < 60 and colour != (255, 255, 255):
                colour = (0, 0, 0)  # A short word in a black line only looks pale.
            if text and mixed and ARABIC.search(text) and len(text) > 2:  # Among Latin text, brackets around an Arabic word belong to the line, not to the word.
                x0, y0, x1, y1 = word[1]
                wide = round(size * unit * 0.33)
                if text[0] in "“”\"" and text[-1] in "“”\"":
                    show("“", x0 / unit, baseline, size, wide / unit, heavy, colour)
                    show("”", (x1 - wide) / unit, baseline, size, wide / unit, heavy, colour)
                    word = (text[1:-1], (x0 + wide, y0, x1 - wide, y1), *word[2:])
                    text, (x0, y0, x1, y1) = word[:2]
                for closes, x in ((text[-1] == ")", x0), (text[0] == "(", x1 - wide)):
                    if closes:
                        show("(" if x == x0 else ")", x / unit, baseline, size, wide / unit, heavy, colour)
                word = (text.strip("()"), (x0 + wide * (text[-1] == ")"), y0, x1 - wide * (text[0] == "("), y1), *word[2:])
                text = word[0]
            plain = text is not None and not ARABIC.search(text) and not text.encode("cp1252", "ignore").decode("cp1252") != text
            if group and (text is None or not plain or not group[-1][2] or leaning != group[-1][4] or colour != group[-1][3] and max(abs(a - b) for a, b in zip(colour, group[-1][3])) > 90 or word[1][0] - group[-1][1][2] > size * unit * 0.9):
                shown = " ".join(item[0] for item in group)
                show(shown, group[0][1][0] / unit, baseline, size, (group[-1][1][2] - group[0][1][0]) / unit, heavy, group[0][3], group[0][4])
                group = []
            if text is not None:
                group.append((text, word[1], plain, colour, leaning))

    for x0, y0, x1, y1 in rules:
        flat = x1 - x0 > y1 - y0
        middle = (y0 + y1) / 2 / unit if flat else (x0 + x1) / 2 / unit
        content.append(f"0 G 0.75 w {x0 / unit:.2f} {height - middle:.2f} m {x1 / unit:.2f} {height - middle:.2f} l S" if flat else f"0 G 0.75 w {middle:.2f} {height - y0 / unit:.2f} m {middle:.2f} {height - y1 / unit:.2f} l S")

    for key in ("/Annots", "/Rotate", "/CropBox", "/TrimBox", "/BleedBox", "/ArtBox"):
        page.pop(key, None)
    page[NameObject("/MediaBox")] = ArrayObject([FloatObject(0), FloatObject(0), FloatObject(round(width, 2)), FloatObject(round(height, 2))])
    pictures = DictionaryObject()
    placed = []
    for box in boxes + unread:
        wide, tall = (box[2] - box[0]) / unit, (box[3] - box[1]) / unit
        if box in used or box not in unread and (max(wide, tall) < 7 or min(wide, tall) < 1.5):
            continue  # Specks and dust.
        stream = BytesIO()
        clean.crop(box).save(stream, format="JPEG", quality=88)
        picture = StreamObject()
        picture.set_data(stream.getvalue())
        picture.update({
            NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"), NameObject("/Width"): NumberObject(box[2] - box[0]), NameObject("/Height"): NumberObject(box[3] - box[1]),
            NameObject("/ColorSpace"): NameObject("/DeviceRGB"), NameObject("/BitsPerComponent"): NumberObject(8), NameObject("/Filter"): NameObject("/DCTDecode"),
        })
        name = f"/Im{len(placed)}"
        pictures[NameObject(name)] = writer._add_object(picture)
        placed.append(f"q {wide:.2f} 0 0 {tall:.2f} {box[0] / unit:.2f} {height - box[3] / unit:.2f} cm {name} Do Q")
    base = FAMILIES[family]
    slant = "Italic" if base == "Times" else "Oblique"
    fonts = DictionaryObject({
        NameObject(key): DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject(name), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})
        for key, name in (("/R", "/Times-Roman" if base == "Times" else "/Helvetica"), ("/B", f"/{base}-Bold"), ("/I", f"/{base}-{slant}"), ("/BI", f"/{base}-Bold{slant}"))
    })
    if unicode_characters:
        font = _unicode_font(family, unicode_characters)
        font[NameObject("/ToUnicode")] = writer._add_object(font["/ToUnicode"])
        fonts[NameObject("/U")] = font
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts, NameObject("/XObject"): pictures})
    stream = DecodedStreamObject()
    stream.set_data("\n".join(placed + content).encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(stream.flate_encode())
