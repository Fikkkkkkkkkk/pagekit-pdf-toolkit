import unittest
from io import BytesIO

import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter

from app import create_app
from tests.test_pdf_to_markdown import pdf


def five_pages(packed: bool) -> bytes:
    writer = PdfWriter()
    for number in range(5):
        writer.append(BytesIO(pdf((12, f"Page number {number}"))))
    writer.add_blank_page(100, 100)
    output = BytesIO()
    writer.write(output)
    if not packed:
        return output.getvalue()
    packed_file = BytesIO()
    document = pdfium.PdfDocument(output.getvalue())
    document.save(packed_file)
    document.close()
    return packed_file.getvalue()


class RepairPdfTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def post(self, data, name="broken.pdf"):
        return self.client.post("/api/repair-pdf", data={"file": (BytesIO(data), name)})

    def texts(self, data):
        response = self.post(data)
        self.assertEqual(response.status_code, 200, response.get_data()[:200])
        PdfReader(BytesIO(response.data), strict=True)
        return [page.get_textpage().get_text_bounded().strip() for page in pdfium.PdfDocument(response.data)]

    def test_missing_index_wrong_start_and_lost_first_bytes(self):
        for packed in (False, True):
            whole = five_pages(packed)
            wanted = [f"Page number {number}" for number in range(5)]
            index = whole.rfind(b"startxref")
            for broken in (whole, whole[:index], whole[:index] + b"startxref\n7\n%%EOF", b"noise\n" * 9 + whole, b"\0" * 8 + whole[8:], whole[:whole.rfind(b"xref", 0, index)]):
                self.assertEqual(self.texts(broken)[:5], wanted)

    def test_file_cut_short_keeps_the_pages_before_the_cut(self):
        whole = five_pages(False)
        found = self.texts(whole[:whole.find(b"Page number 3")])
        self.assertIn("Page number 0", found)
        self.assertNotIn("Page number 4", found)

    def test_nothing_to_recover_and_wrong_files(self):
        for data, name, words in ((b"just some words", "a.pdf", "Nothing could be recovered"), (b"", "a.pdf", "empty"), (b"x", "a.txt", ".pdf extension")):
            response = self.post(data, name)
            self.assertEqual(response.status_code, 400)
            self.assertIn(words, response.json["error"])

    def test_password_protected(self):
        writer = PdfWriter(clone_from=BytesIO(five_pages(False)))
        writer.encrypt("secret")
        output = BytesIO()
        writer.write(output)
        self.assertIn("password", self.post(output.getvalue()).json["error"])


if __name__ == "__main__":
    unittest.main()
