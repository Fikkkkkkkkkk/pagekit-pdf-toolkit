import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app import create_app
from app.features.pdf_to_markdown import storage
from app.features.pdf_to_markdown.processing import write_markdown
from app.features.pdf_to_word import ocr, validation


def pdf(*lines: tuple[int, str]) -> bytes:
    """A page with (size, text) lines."""
    writer = PdfWriter()
    page = writer.add_blank_page(595, 842)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F"): DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})})})
    stream = DecodedStreamObject()
    stream.set_data("\n".join(f"BT /F {size} Tf 72 {760 - number * 40} Td ({text}) Tj ET" for number, (size, text) in enumerate(lines)).encode())
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


class WriteMarkdownTests(unittest.TestCase):
    def setUp(self):
        self.document = Document()

    def written(self, pages=1):
        return write_markdown(self.document, pages)

    def test_headings_and_styled_words(self):
        self.document.add_heading("1.1 Method", 2)
        paragraph = self.document.add_paragraph("Read ")
        paragraph.add_run("this part ").bold = True
        paragraph.add_run("now").italic = True
        self.document.add_paragraph().add_run("2.1.3 Results").bold = True
        self.assertEqual(self.written(), "## 1.1 Method\n\nRead **this part** *now*\n\n### 2.1.3 Results\n")

    def test_section_number_before_a_bold_title_is_a_heading(self):
        self.document.add_paragraph("1.7.1 ").add_run("Hyphen").bold = True
        self.assertEqual(self.written(), "### 1.7.1 Hyphen\n")

    def test_lists_with_levels(self):
        for indent, text in ((18, "• One"), (36, "◦ Inner"), (18, "• Two"), (18, "3. Three"), (18, "a) Letter")):
            self.document.add_paragraph(text).paragraph_format.left_indent = Pt(indent)
        self.assertEqual(self.written(), "- One\n    - Inner\n- Two\n3. Three\n- a) Letter\n")

    def test_table_with_joined_cells_and_bars(self):
        table = self.document.add_table(2, 3)
        table.cell(0, 0).merge(table.cell(0, 1)).text = "Name"
        table.cell(0, 2).text = "a|b"
        table.cell(1, 0).text = "x"
        table.cell(1, 2).text = "one\ntwo"
        self.assertEqual(self.written(), "| Name |  | a\\|b |\n| --- | --- | --- |\n| x |  | one two |\n")

    def test_links_and_special_characters(self):
        paragraph = self.document.add_paragraph("2 * 3 and snake_case ")
        link = OxmlElement("w:hyperlink")
        link.set(qn("r:id"), paragraph.part.relate_to("https://example.com/a_(b)", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink", is_external=True))
        link.append(paragraph.add_run("the site")._r)
        paragraph._p.append(link)
        self.document.add_paragraph("# not a heading")
        self.document.add_paragraph("<script>")
        self.assertEqual(self.written(), "2 \\* 3 and snake_case [the site](<https://example.com/a_(b)>)\n\n\\# not a heading\n\n\\<script>\n")

    def test_centred_lines_stay_lines_and_split_sentences_are_joined(self):
        self.document.add_paragraph("Ali\nSiti").alignment = WD_ALIGN_PARAGRAPH.CENTER
        self.document.add_paragraph("A sentence that")
        self.document.add_paragraph("goes on.")
        self.assertEqual(self.written(), "Ali  \nSiti\n\nA sentence that goes on.\n")

    def test_line_repeated_on_every_page_is_kept_once(self):
        for number in range(4):
            self.document.add_paragraph(f"My report {number}")
            self.document.add_paragraph(f"Different text {'abcd'[number]}.")
        self.assertEqual(self.written(4).count("My report"), 1)
        self.assertEqual(self.written(4).count("Different text"), 4)


    def test_names_on_a_cover_and_sentences_are_not_headings(self):
        for text, level in (("Between", 1), ("1. Ali", 1), ("And", 1), ("Chapter 1", 1), ("Method", 2), ("See appendix 1", 3), ("1.2 Results", 2)):
            self.document.add_heading(text, level)
            if text == "Method":
                self.document.add_paragraph("We read.")
        self.document.add_paragraph("Done.")
        self.document.add_paragraph().add_run("LIST OF TABLES").bold = True
        self.assertEqual(self.written(), "**Between**\n\n**1. Ali**\n\n**And**\n\n# Chapter 1\n\n## Method\n\nWe read.\n\n**See appendix 1**\n\n## 1.2 Results\n\nDone.\n\n## LIST OF TABLES\n")

    def test_section_title_that_is_partly_bold_and_a_size(self):
        paragraph = self.document.add_paragraph("4.2.1 ")
        paragraph.add_run("Chapters in a book").bold = True
        paragraph.add_run(":")
        self.document.add_paragraph("2.5 cm")
        self.assertEqual(self.written(), "### 4.2.1 Chapters in a book:\n\n2.5 cm\n")

    def test_table_goes_on_over_the_page_without_its_header(self):
        for rows in ((("Name", "Mark"), ("Ali", "5")), (("Name", "Mark"), ("Ali", "5"), ("2005\n2006", "7\n8"))):
            table = self.document.add_table(len(rows), 2)
            for row, words in zip(table.rows, rows):
                for cell, text in zip(row.cells, words):
                    cell.text = ""
                    for index, line in enumerate(text.split("\n")):
                        paragraph = cell.paragraphs[0] if index == 0 else cell.add_paragraph()
                        paragraph.add_run(line).bold = text in ("Name", "Mark")
        self.assertEqual(self.written(), "| **Name** | **Mark** |\n| --- | --- |\n| Ali | 5 |\n| Ali | 5 |\n| 2005 | 7 |\n| 2006 | 8 |\n")

    def test_words_shown_as_small_pictures_are_read_when_certain(self):
        paragraph = self.document.add_paragraph("The word ")
        for _ in range(2):
            picture = BytesIO()
            Image.new("RGBA", (60, 50)).save(picture, "PNG")
            paragraph.add_run().add_picture(picture, height=Pt(14))
        with patch.object(ocr, "available", return_value=True), patch.object(ocr, "_read_alone", return_value=[("kitab", 92), ("x", 30)]):
            self.assertEqual(self.written(), "The word kitab\n")


class PdfToMarkdownTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        own = patch.object(storage, "TEMP_ROOT", Path(root.name) / "pdf_to_markdown")
        own.start()
        self.addCleanup(own.stop)
        self.client = create_app().test_client()

    def post(self, data, name="notes.pdf", headers=None):
        response = self.client.post("/api/pdf-to-markdown", data={"file": (BytesIO(data), name)}, headers=headers)
        self.assertEqual(list(storage.TEMP_ROOT.glob("request-*")) if storage.TEMP_ROOT.exists() else [], [])
        return response

    def test_converts_a_pdf(self):
        progress_id = self.client.post("/api/progress").get_json()["id"]
        response = self.post(pdf((24, "My report"), (11, "The students read several articles and compared them."), (11, "1. First point"), (11, "2. Second point")), headers={"X-PageKit-Progress-ID": progress_id})
        self.assertEqual(response.status_code, 200)
        self.assertRegex(response.headers["Content-Disposition"], r"PageKit-converted-\w+\.md")
        self.assertEqual(response.mimetype, "text/markdown")
        text = response.data.decode()
        self.assertTrue(text.startswith("# My report\n\nThe students read"), text)
        self.assertIn("1. First point\n2. Second point", text)
        progress = self.client.get(f"/api/progress/{progress_id}").get_json()
        self.assertEqual(progress["completed"], progress["total"])

    def test_refuses_wrong_files(self):
        writer = PdfWriter(clone_from=PdfReader(BytesIO(pdf((11, "Hello there")))))
        writer.encrypt("secret", algorithm="AES-256")
        locked = BytesIO()
        writer.write(locked)
        for data, name, words in ((b"not a pdf", "a.pdf", "PDF"), (pdf((11, "Hello")), "a.docx", ".pdf extension"), (locked.getvalue(), "a.pdf", "password")):
            response = self.post(data, name)
            self.assertEqual(response.status_code, 400)
            self.assertIn(words, response.get_json()["error"])
        with patch.object(validation, "MAX_FILE_BYTES", 100):
            self.assertIn("25 MB", self.post(pdf((11, "Hello"))).get_json()["error"])
        self.client.application.config["MAX_CONTENT_LENGTH"] = 100
        self.assertEqual(self.post(pdf((11, "Hello"))).status_code, 413)


if __name__ == "__main__":
    unittest.main()
