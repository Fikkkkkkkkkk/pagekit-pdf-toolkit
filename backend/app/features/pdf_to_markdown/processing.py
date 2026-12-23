"""PDF to Markdown: PDF to Word finds the headings, lists, tables, and links, and its document is written out as Markdown."""

import re
from collections import Counter
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from PIL import Image
from pypdf import PdfReader

from ...shared.progress import ProgressReporter
from ..pdf_to_word import ocr
from ..pdf_to_word.conversion import convert_pdf
from ..pdf_to_word.layout import BULLETS, MARKER

# Only what Markdown would read as a mark: an underscore inside a word and most brackets are safe.
WORD_PICTURE = (120, 30)  # Points: a larger picture is not a word.
STARS = re.compile(r"(?<!\\)\*")  # Marks of bold and italics.
SPECIAL = re.compile(r"[\\`*]|(?<!\w)_|_(?!\w)|<(?=[A-Za-z/!?])|(?<=\])\(")


def _styled(text: str, bold: bool, italic: bool) -> str:
    """Marks go right around the words: Markdown does not see them beside a space."""
    mark = ("**" if bold else "") + ("*" if italic else "")
    core = text.strip()
    if not mark or not re.search(r"\w", core):
        return text
    start = text.index(core)
    return text[:start] + mark + core + mark[::-1] + text[start + len(core):]


def _word_pictures(document) -> None:
    """PDF to Word shows letters with a private code, mostly Arabic, as small pictures. Read them, or the text would have holes."""
    found = []
    for inline in document.element.body.iter(qn("wp:inline")):
        size, blip = inline.find(qn("wp:extent")), next(inline.iter(qn("a:blip")), None)
        if blip is None or int(size.get("cy")) > WORD_PICTURE[1] * 12700 or int(size.get("cx")) > WORD_PICTURE[0] * 12700:
            continue
        with Image.open(BytesIO(document.part.related_parts[blip.get(qn("r:embed"))].blob)) as picture:
            picture = picture.convert("RGBA")
        found.append((inline, picture))
    for (inline, _), word in zip(found, ocr.read_word_pictures([picture for _, picture in found])):
        if word:
            text = OxmlElement("w:t")
            text.text = word
            inline.getparent().addprevious(text)


def _text(paragraph, plain: bool = False) -> str:
    """A paragraph's words with bold, italics, and links. `plain` leaves out bold, for headings. Only centred lines, such as names under each other, stay lines."""
    line_break = "\v" if paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER and not plain else " "
    pieces: list[tuple[str, bool, bool, str]] = []
    for element in paragraph._p.iter(qn("w:r")):
        if any(parent.tag == qn("w:txbxContent") for parent in element.iterancestors()) != any(parent.tag == qn("w:txbxContent") for parent in paragraph._p.iterancestors()):
            continue  # The words of a text box anchored here are paragraphs of their own.
        run, link = Run(element, paragraph), ""
        parent = element.getparent()
        if parent.tag == qn("w:hyperlink") and parent.get(qn("r:id")):
            link = paragraph.part.rels[parent.get(qn("r:id"))].target_ref
        words = "".join(" " if child.tag == qn("w:tab") else line_break if child.tag in (qn("w:br"), qn("w:cr")) else child.text or "" for child in element if child.tag in (qn("w:t"), qn("w:tab"), qn("w:br"), qn("w:cr")))
        if not words:
            continue
        look = (bool(run.bold) and not plain, bool(run.italic), link)
        if pieces and (pieces[-1][1:] == look or not words.strip() and not link):
            pieces[-1] = (pieces[-1][0] + words, *pieces[-1][1:])
        else:
            pieces.append((words, *look))
    done = []
    for words, bold, italic, link in pieces:
        words = _styled(SPECIAL.sub(r"\\\g<0>", words), bold, italic)
        if link and words.strip():
            words = f"[{words.strip()}](<{link}>)" + (" " if words[-1:] == " " else "")
        done.append(words)
    return "  \n".join(filter(None, (re.sub(r"\s+", " ", line).strip() for line in "".join(done).split("\v"))))


def _table(table: Table) -> list[list[str]]:
    rows = []
    for row in table.rows:
        cells, last = [], None
        for cell in row.cells:  # A joined cell comes back once for each column it covers.
            lines = [] if cell._tc is last else [_text(paragraph).replace("  \n", " ").replace("|", "\\|") for paragraph in cell.paragraphs]
            cells.append([line for line in lines if line])
            last = cell._tc
        count = len(cells[0])
        if rows and count > 1 and len(cells) > 1 and all(len(cell) == count for cell in cells) and any(all(re.search(r"\d", line) for line in cell) for cell in cells):
            rows += [[cell[index] for cell in cells] for index in range(count)]  # Rows of numbers with no rule between them.
        elif any(cells):
            rows.append(["<br>".join(cell) for cell in cells])
    wide = max(map(len, rows), default=0)
    return [row + [""] * (wide - len(row)) for row in rows]


def _rows(rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(row) + " |" for row in rows]


def _blocks(document):
    """The document's parts in reading order, as (kind, indent in points, text)."""
    for element in document.element.body.iterchildren():
        if element.tag == qn("w:tbl"):
            if rows := _table(Table(element, document._body)):
                yield "table", 0, "\n".join(_rows([rows[0], ["---"] * len(rows[0]), *rows[1:]]))
            continue
        if element.tag != qn("w:p"):
            continue
        boxes = [box for box in element.iter(qn("w:txbxContent")) if not any(parent.tag.endswith("}Fallback") for parent in box.iterancestors())]
        for part in [element] + [inner for box in boxes for inner in box.iter(qn("w:p"))]:
            paragraph = Paragraph(part, document._body)
            settings = part.pPr
            if settings is not None and settings.find(qn("w:framePr")) is not None:
                continue  # The page's number.
            level = re.fullmatch(r"Heading (\d)", paragraph.style.name)
            text = _text(paragraph, plain=bool(level))
            if not text:
                continue
            if level:
                yield "heading", 0, "#" * int(level[1]) + " " + text
                continue
            form = paragraph.paragraph_format
            indent = (form.left_indent.pt if form.left_indent else 0) + (form.first_line_indent.pt if form.first_line_indent else 0)
            marker = re.match(rf"(\**)({MARKER})(\**)\s+(?=\S)", text)
            if marker and not marker[2].startswith("["):
                sign, rest = marker[2], (marker[1] if not marker[3] else "") + text[marker.end():]
                section = re.fullmatch(r"\d+(\.\d+)+\.?", sign)
                title = STARS.sub("", rest)
                if section and re.match(r"[a-z]", title):
                    yield "text", indent, text  # Not a section but a size, such as 2.5 cm.
                elif section and len(title) <= 220 and sum(map(len, re.findall(r"\*\*(.+?)\*\*", rest))) * 2 > len(title):
                    title = re.sub(rf"^[{BULLETS}]\s*", "", title)
                    yield "heading", 0, "#" * min(sign.strip(".").count(".") + 1, 6) + f" {sign} {title}"
                elif sign in BULLETS:
                    yield "item", indent, "- " + rest
                elif re.fullmatch(r"\d{1,9}\.", sign):
                    yield "item", indent, f"{sign} {rest}"
                else:
                    yield "item", indent, f"- {sign} {rest}"  # Markdown has no a. or (i) lists: the sign stays as text.
                continue
            if re.fullmatch(r"\*\*[^\n*]{8,100}\*\*", text) and text.isupper() and not re.search(r"[.,;:]\*\*$", text):
                yield "capitals", 0, text[2:-2]  # The title of a part, such as LIST OF TABLES.
                continue
            yield "text", indent, re.sub(r"^([#+>-])(?=\s|$)", r"\\\1", text)


def _settle_headings(blocks: list[tuple]) -> list[tuple]:
    """Large or bold lines are not all headings: some are names on a cover, or sentences."""
    level = lambda block: len(block[2]) - len(block[2].lstrip("#")) if block[0] == "heading" else 0
    numbered = lambda block: re.match(r"#+ (?:\d+\.\d|[^\W\d]+ \d+\b)", block[2])  # 1.2, or BAB 1.
    bold = lambda block: ("text", 0, "**" + STARS.sub("", block[2].lstrip("# ")) + "**")
    done: list[tuple] = []
    depth, start = 1, 0
    while start < len(blocks):
        block, end = blocks[start], start + 1
        if block[0] == "capitals":
            done.append(("heading", 0, "#" * min(depth + 1, 6) + " " + block[2]))
        elif not level(block) or numbered(block):
            depth = 1 if level(block) == 1 else depth
            done.append(block)
        else:
            while end < len(blocks) and level(blocks[end]) == level(block) and not numbered(blocks[end]):
                end += 1
            run, after = blocks[start:end], level(blocks[end]) if end < len(blocks) else 0
            for index, line in enumerate(run):
                # Three or more in a row are the lines of a cover or a title page: only a first one in capitals names it.
                cover = len(run) >= 3 and (index > 0 or not line[2].isupper())
                empty = index == len(run) - 1 and level(line) > 1 and 0 < after < level(line)
                sentence = len(line[2].split()) > 13 and not line[2].isupper()
                done.append(bold(line) if cover or empty or sentence else line)
        start = end
    return done


def _same(text: str) -> str:
    return re.sub(r"\d+", "", text)  # Page numbers differ.


def write_markdown(document, page_count: int) -> str:
    parts: list[str] = []
    before, indents = "", []
    _word_pictures(document)
    blocks = _settle_headings([block for block in _blocks(document) if block[2]])
    # A line at the top or bottom of page after page is kept only once.
    seen = Counter(_same(text) for kind, _, text in blocks if kind == "text" and len(text) <= 120)
    running, shown = {text for text, times in seen.items() if times >= max(3, page_count / 3)}, set()
    for kind, indent, text in blocks:
        if kind == "text" and _same(text) in running:
            if _same(text) in shown:
                continue
            shown.add(_same(text))
        if kind == "item":
            if before != "item":
                indents = []
            while indents and indent < indents[-1] - 6:
                indents.pop()
            if not indents or indent > indents[-1] + 6:
                indents.append(indent)
            text = "    " * (len(indents) - 1) + text
            parts.append(("\n" if before == "item" else "\n\n" if parts else "") + text)
        elif kind == "text" and before == "text" and re.match(r"[a-z]", text) and re.search(r"[a-z,;-]$", parts[-1]):
            parts.append(("" if parts[-1].endswith("-") else " ") + text)  # A sentence that runs on over a page or column.
        elif kind == "table" and before == "table" and f"\n{text.splitlines()[1]}\n" in parts[-1] + "\n":
            rows = text.splitlines()  # A table with as many columns goes on over the page.
            header = parts[-1].strip().splitlines()[0]
            titled = all(cell.strip().startswith("**") for cell in header.strip("|").split("|") if cell.strip())
            parts[-1] += "".join("\n" + row for row in (rows[0], *rows[2:]) if not titled or row != header)  # A header printed again on the next page.
        else:
            parts.append(("\n\n" if parts else "") + text)
        before = kind
    return "".join(parts) + "\n"


def convert_to_markdown(source: Path, progress: ProgressReporter | None = None) -> BytesIO:
    document = Document(convert_pdf(source, progress, word_lists=False))
    return BytesIO(write_markdown(document, len(PdfReader(source, strict=False).pages)).encode("utf-8"))
