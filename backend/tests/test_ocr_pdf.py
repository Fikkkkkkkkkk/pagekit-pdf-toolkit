import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app import create_app
from app.features.ocr_pdf import processing, storage
from app.features.ocr_pdf.processing import _formula, _in_order, _read_formulas, _split_words
from app.features.pdf_to_word import ocr, validation


def scan(*lines: str, turn: int = 0) -> bytes:
    """One A5 page holding only a picture of the lines."""
    image = Image.new("RGB", (1240, 1754), "white")
    pen = ImageDraw.Draw(image)
    for number, line in enumerate(lines):
        pen.text((120, 200 + number * 90), line, "black", ImageFont.load_default(44))
    output = BytesIO()
    image.rotate(turn, expand=True).save(output, "PDF", resolution=210)
    if turn:
        writer = PdfWriter(clone_from=PdfReader(BytesIO(output.getvalue())))
        writer.pages[0].rotate(turn)
        output = BytesIO()
        writer.write(output)
    return output.getvalue()


def typed() -> bytes:
    writer = PdfWriter(clone_from=PdfReader(BytesIO(scan())))
    page = writer.pages[0]
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F"): DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F 12 Tf 40 300 Td (Typed words are here) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


class OcrPdfTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        own = patch.object(storage, "TEMP_ROOT", Path(root.name) / "ocr_pdf")
        own.start()
        self.addCleanup(own.stop)
        self.client = create_app().test_client()

    def post(self, data, name="scan.pdf", headers=None):
        response = self.client.post("/api/ocr-pdf", data={"file": (BytesIO(data), name)}, headers=headers)
        self.assertEqual(list(storage.TEMP_ROOT.glob("request-*")) if storage.TEMP_ROOT.exists() else [], [])
        return response

    def assert_refused(self, words, *args):
        response = self.post(*args)
        self.assertEqual(response.status_code, 400)
        self.assertIn(words, response.get_json()["error"])

    def test_refuses_wrong_files(self):
        self.assert_refused("PDF", b"not a pdf")
        self.assert_refused(".pdf extension", scan(), "scan.png")
        self.assertEqual(self.client.post("/api/ocr-pdf", data={}).status_code, 400)
        with patch.object(validation, "MAX_FILE_BYTES", 100):
            self.assert_refused("25 MB", scan())
        self.client.application.config["MAX_CONTENT_LENGTH"] = 100
        self.assertEqual(self.post(scan()).status_code, 413)

    def test_says_so_when_tesseract_is_missing(self):
        with patch.object(ocr, "available", return_value=False):
            self.assert_refused("not set up", scan("Hello"))

    @unittest.skipUnless(ocr.available(), "Tesseract is not installed")
    def test_refuses_what_it_cannot_help_with(self):
        self.assert_refused("already has text", typed())
        self.assert_refused("No readable text", scan())
        writer = PdfWriter(clone_from=PdfReader(BytesIO(scan("Hello"))))
        writer.encrypt("secret", algorithm="AES-256")
        locked = BytesIO()
        writer.write(locked)
        self.assert_refused("password", locked.getvalue())

    @unittest.skipUnless(ocr.available(), "Tesseract is not installed")
    def test_words_lie_where_they_are_seen_and_the_page_looks_the_same(self):
        for turn in (0, 90):
            with self.subTest(turn=turn):
                source = scan("The students read articles", "and compared the results", turn=turn)
                progress_id = self.client.post("/api/progress").get_json()["id"]
                response = self.post(source, headers={"X-PageKit-Progress-ID": progress_id})
                self.assertEqual(response.status_code, 200)
                self.assertRegex(response.headers["Content-Disposition"], r"PageKit-searchable-\w+\.pdf")
                progress = self.client.get(f"/api/progress/{progress_id}").get_json()
                self.assertEqual((progress["completed"], progress["total"]), (2, 2))
                before, after = (pdfium.PdfDocument(data)[0] for data in (source, response.data))
                self.assertIsNone(ImageChops.difference(*(page.render(scale=1).to_pil().convert("RGB") for page in (before, after))).getbbox())
                text = PdfReader(BytesIO(response.data)).pages[0].extract_text()
                self.assertIn("students", text)
                words = after.get_textpage()
                self.assertIn("compared the results", words.get_text_bounded())
                if not turn:
                    index = words.search("compared").get_next()[0]
                    left, bottom, right, top = words.get_charbox(index)
                    scale = 72 / 210
                    self.assertAlmostEqual(left, (120 + ImageFont.load_default(44).getlength("and ")) * scale, delta=6)
                    self.assertAlmostEqual((bottom + top) / 2, after.get_height() - 315 * scale, delta=8)

    def test_letters_of_a_list_must_follow_the_alphabet(self):
        self.assertEqual(_in_order(["a", "b", None, "d", "o"]), "abcde")
        self.assertIsNone(_in_order(["e", "e", "e", "o"]))  # Bullets.
        self.assertIsNone(_in_order(["a", None, None]))

    @unittest.skipUnless(ocr.available(), "Tesseract is not installed")
    def test_letters_before_the_lines_of_a_list_are_read(self):
        sheet, font = Image.new("L", (1700, 1200), 255), ImageFont.load_default(44)
        draw = ImageDraw.Draw(sheet)
        for index, text in enumerate(("Senarai Jadual", "Senarai Rajah", "Senarai Kes", "Teks Penulisan", "Rujukan utama")):
            draw.text((200, 200 + index * 60), "abcde"[index] + ".", font=font, fill=0)
            draw.text((270, 200 + index * 60), text, font=font, fill=0)
        output = BytesIO()
        sheet.save(output, "PDF", resolution=210)
        text = pdfium.PdfDocument(self.post(output.getvalue()).data)[0].get_textpage().get_text_range()
        self.assertRegex(text, r"a\. Senarai Jadual\s+b\. Senarai Rajah\s+c\. Senarai Kes\s+d\. Teks Penulisan\s+e\. Rujukan")

    @unittest.skipUnless(ocr.available(), "Tesseract is not installed")
    def test_formulas_and_words_with_a_missed_space_are_read(self):
        sheet, font, small = Image.new("L", (900, 200), 255), ImageFont.load_default(44), ImageFont.load_default(28)
        draw = ImageDraw.Draw(sheet)
        x = 40
        for text, look, drop in (("H", font, 0), ("2", small, 24), ("SO", font, 0), ("4", small, 24)):
            draw.text((x, 40 + drop), text, font=look, fill=0)
            x += look.getlength(text) + 2
        box = (38, 50, round(x), 92)
        lines = [[("H,SO,", box, 40, 84)]]
        _read_formulas(sheet, lines)
        self.assertEqual(lines[0][0][0], "H2SO4")
        draw.text((400, 40), "5", font=font, fill=0)
        draw.text((440, 40), "cm", font=font, fill=0)
        for text, expected in (("5cm", ["5", "cm"]), ("5om1", ["5om1"])):
            lines = [[(text, (398, 50, round(442 + font.getlength("cm")), 84), 90, 84)]]
            _split_words(sheet, lines)
            self.assertEqual([word[0] for word in lines[0]], expected)

    def test_a_quoted_letter_becomes_arabic_only_when_sure(self):
        sheet = Image.new("L", (600, 100), 255)
        draw = ImageDraw.Draw(sheet)
        for x, top, bottom in ((20, 20, 30), (45, 25, 55), (70, 20, 30), (200, 20, 55), (300, 20, 55)):  # Quotes and a letter between them, and two words.
            draw.rectangle((x, top, x + 10, bottom), fill=0)
        arabic = [("وعد", (198, 18, 212, 57), 95, 55), ("قوم", (298, 18, 312, 57), 95, 55)]
        for latin, beside, expected in (
            (("5 9", 40.0), [("قوماو", 90.0), ("وعدوقوم", 88.0)], "“و”"),
            (("sss", 93.0), [("قوماو", 90.0), ("وعدوقوم", 88.0)], "“s”"),
            (("5 9", 40.0), [("قومع", 90.0), ("وعدوقوم", 88.0)], "“s”"),
            (("5 9", 40.0), [("قوماو", 90.0), ("وعدوقوم", 40.0)], "“s”"),
        ):
            with self.subTest(latin=latin, beside=beside), patch.object(processing, "_texts", side_effect=lambda pictures, language: [latin] if language == "eng" else beside):
                lines = [[("“s”", (18, 18, 82, 57), 84, 55)], [arabic[0]], [arabic[1]]]
                processing._read_quoted(sheet, lines)
                self.assertEqual(lines[0][0][0], expected)

    def test_ink_after_a_line_is_noticed(self):
        sheet = Image.new("L", (900, 100), 255)
        ImageDraw.Draw(sheet).rectangle((210, 20, 260, 50), fill=0)
        lines = [[("Area", (100, 20, 200, 50), 90, 50)]]
        processing._after_lines(sheet, lines)
        self.assertEqual(lines[0][1][:2], ("", (210, 20, 261, 50)))
        processing._after_lines(sheet, lines)
        self.assertEqual(len(lines[0]), 2)

    def test_a_unit_most_readings_agree_on_is_taken(self):
        looks = [("(m2g-1)", 40.0), ("(mZg-1)", 55.0), ("(mzg-1)", 30.0)]
        for answers, expected in ((looks, "(m2g-1)"), ([("(mig-1)", 40.0), *looks[:1], ("(mjg-1)", 40.0)], "")):
            with self.subTest(answers=answers), patch.object(processing, "_levelled", side_effect=lambda grey, box, limit, plain: Image.new("L", (40, 40), 255) if limit == 150 else None), patch.object(processing, "_texts", return_value=answers):
                lines = [[("", (10, 10, 60, 30), 0, 28)]]
                processing._read_formulas(Image.new("L", (80, 40), 255), lines)
                self.assertEqual(lines[0][0][0], expected)

    def test_a_word_is_read_apart_from_the_arrow_it_touches(self):
        sheet = Image.new("L", (260, 60), 255)
        draw = ImageDraw.Draw(sheet)
        draw.rectangle((20, 20, 50, 42), fill=0)
        draw.line((50, 31, 200, 31), fill=0, width=2)
        for answer, expected in ((("40", 95.0), "40"), (("40", 30.0), "x("), ((">", 95.0), "x(")):
            with self.subTest(answer=answer), patch.object(processing, "_texts", side_effect=lambda pictures, language: [answer] * len(pictures)):
                lines = [[("x(", (20, 18, 200, 44), 42, 42)]]
                processing._off_arrows(sheet, lines)
                self.assertEqual(lines[0][0][0], expected)

    def test_tick_marks_are_told_from_letters(self):
        for name, points, expected in (("tick", ((12, 32), (20, 42), (44, 12)), True), ("v", ((12, 12), (28, 42), (44, 12)), False), ("slash", ((12, 42), (44, 12)), False), ("l", ((20, 12), (20, 42), (44, 42)), False)):
            with self.subTest(name):
                sheet = Image.new("L", (60, 60), 255)
                ImageDraw.Draw(sheet).line(points, fill=0, width=5)
                self.assertEqual(processing._tick(sheet, (5, 5, 55, 55)), expected)

    def test_a_nearly_certain_word_needs_two_surer_readings(self):
        for answers, expected in (([("Academic", 95.0), ("Academic", 96.0)], "Academic"), ([("Academic", 95.0), ("Academie", 96.0)], "Academie"), ([("Academic", 95.0), ("Academic", 80.0)], "Academie")):
            with self.subTest(answers=answers), patch.object(processing, "_texts", return_value=answers):
                lines = [[("Academie", (10, 10, 90, 40), 82, 38)]]
                processing._read_unsure(Image.new("L", (100, 50), 255), lines)
                self.assertEqual(lines[0][0][0], expected)

    def test_formula_letters_that_look_alike(self):
        for read, right in (("H2S04)", "H2SO4)"), ("H2S0O4", "H2SO4"), ("(cm3g-])", "(cm3g-1)"), ("K0", "K0"), ("x10", "x10")):
            self.assertEqual(_formula(read), right)

    def test_a_bullet_read_as_a_letter_is_known(self):
        word = lambda text, left, right: (text, (left, 0, right, 40), 90, 40)
        self.assertTrue(ocr.misread_bullet(word("e", 0, 20), word("Bahasa", 80, 200), 40))
        self.assertFalse(ocr.misread_bullet(word("e", 0, 20), word("Bahasa", 30, 200), 40))
        self.assertFalse(ocr.misread_bullet(word("a", 0, 20), word("book", 80, 200), 40))

    @unittest.skipUnless(ocr.available(), "Tesseract is not installed")
    def test_table_cells_pale_and_sideways_words(self):
        image = Image.new("RGB", (1240, 1754), "white")
        pen, font = ImageDraw.Draw(image), ImageFont.load_default(44)
        for number, (letter, word) in enumerate(zip("SDKM", ("sakhata", "daraba", "kitab", "malik"))):
            pen.text((160, 330 + number * 100), letter, "black", font)
            pen.text((420, 330 + number * 100), word, "black", font)
        for number in range(5):
            pen.line((100, 310 + number * 100, 900, 310 + number * 100), "black", 3)
        for left in (100, 300, 900):
            pen.line((left, 310, left, 710), "black", 3)
        pen.text((600, 100), "Student handbook", (190, 190, 190), font)
        side = Image.new("RGB", (400, 70), "white")
        ImageDraw.Draw(side).text((10, 5), "Muhammad", "black", font)
        image.paste(side.rotate(-90, expand=True), (1100, 900))
        output = BytesIO()
        image.save(output, "PDF", resolution=210)
        text = pdfium.PdfDocument(self.post(output.getvalue()).data)[0].get_textpage().get_text_bounded()
        for row in ("S sakhata", "D daraba", "K kitab", "M malik", "Student handbook", "Muhammad"):
            self.assertIn(row, text)

    @unittest.skipUnless(ocr.available(), "Tesseract is not installed")
    def test_only_pages_without_text_are_read(self):
        writer = PdfWriter()
        for data in (typed(), scan("Scanned page words")):
            writer.append(PdfReader(BytesIO(data)))
        both = BytesIO()
        writer.write(both)
        pages = PdfReader(BytesIO(self.post(both.getvalue()).data)).pages
        self.assertEqual(pages[0].extract_text().strip(), "Typed words are here")
        self.assertIn("Scanned page words", pages[1].extract_text())


if __name__ == "__main__":
    unittest.main()
