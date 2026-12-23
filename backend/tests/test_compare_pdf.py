import json
import unittest
from base64 import b64decode
from io import BytesIO

import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter

from app import create_app
from tests.test_redact_pdf import make


def words(text):
    return f"BT /F1 12 Tf 50 200 Td ({text}) Tj ET".encode()


def joined(*files, turn=None):
    writer, output = PdfWriter(), BytesIO()
    for data in files:
        writer.append(BytesIO(data))
    if turn is not None:
        writer.pages[turn].rotate(90)
    writer.write(output)
    return output.getvalue()


class ComparePdfTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def post(self, old, new, mode="words"):
        return self.client.post("/api/compare-pdf", data={"file": (BytesIO(old), "a.pdf"), "other": (BytesIO(new), "b.pdf"), "mode": mode})

    def compare(self, *args):
        response = self.post(*args)
        self.assertEqual(response.status_code, 200, response.get_data()[:200])
        result = json.loads(response.data)
        return result, b64decode(result["report"])

    def test_changed_words_are_listed_and_marked(self):
        old, new = make(words("The exam is on Monday in hall two")), make(words("The exam is on Friday in hall two please"))
        result, report = self.compare(old, new)
        self.assertEqual([(each["old"], each["new"]) for each in result["changes"]], [("Monday", "Friday"), ("", "please")])
        document = pdfium.PdfDocument(report)
        page = document[0]
        text = page.get_textpage()
        image = page.render(scale=2).to_pil().convert("RGB")
        for word, colour in (("Monday", 0), ("Friday", 1), ("exam", None)):
            at, count = text.search(word).get_next()
            left, bottom, right, top = text.get_charbox(at)
            # Just above the first letter, inside the mark.
            red, green, blue = image.getpixel((round((left + right)), round((page.get_height() - top - 0.8) * 2)))
            if colour is None:
                self.assertGreater(min(red, green, blue), 250)
            else:
                self.assertGreater((red, green)[colour], (green, red)[colour] + 30)
        # Words stay dark on the page of the report.
        self.assertLess(image.crop((0, 100, image.width // 2, image.height)).convert("L").getextrema()[0], 60)
        document.close()

    def test_added_page_and_turned_page_do_not_disturb_the_rest(self):
        one, two, three = (make(words(f"{name} page of the report with its own words {name}")) for name in ("First", "Second", "Third"))
        result, report = self.compare(joined(one, three), joined(one, two, three, turn=2))
        self.assertEqual(result["count"], 1)
        self.assertEqual((result["changes"][0]["old"], result["changes"][0]["newPage"], result["changes"][0]["sheet"]), ("", 2, 2))
        self.assertEqual(len(PdfReader(BytesIO(report)).pages), 3)
        self.assertEqual(self.compare(one, one)[0]["count"], 0)

    def test_looks(self):
        old, new = make(words("Same") + b" 1 0 0 rg 200 50 40 40 re f"), make(words("Same"))
        result, report = self.compare(old, new, "looks")
        self.assertEqual((result["pages"], result["total"]), ([1], 1))
        document = pdfium.PdfDocument(report)
        red, green, blue = document[0].render(scale=1).to_pil().convert("RGB").getpixel((220, 230))
        document.close()
        self.assertGreater(red, green + 80)
        self.assertEqual(self.compare(new, new, "looks")[0]["pages"], [])

    def test_wrong_input(self):
        data = make(words("Words"))
        self.assertIn("no text to compare", self.post(data, make(b"0 0 10 10 re f")).json["error"])
        self.assertIn("words or the looks", self.post(data, data, "x").json["error"])
        self.assertIn("two PDFs", self.client.post("/api/compare-pdf", data={"file": (BytesIO(data), "a.pdf")}).json["error"])
        writer, locked = PdfWriter(clone_from=PdfReader(BytesIO(data))), BytesIO()
        writer.encrypt("key")
        writer.write(locked)
        self.assertIn("new PDF is password", self.post(data, locked.getvalue()).json["error"])


if __name__ == "__main__":
    unittest.main()
