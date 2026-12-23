import re
import unittest
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Link

from app import create_app
from tests.test_pdf_to_excel import table_pdf
from tests.test_pdf_to_markdown import pdf


class PdfToPowerPointTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def post(self, data):
        return self.client.post("/api/pdf-to-powerpoint", data={"file": (BytesIO(data), "a.pdf")})

    def parts(self, data):
        response = self.post(data)
        self.assertEqual(response.status_code, 200, response.get_data()[:200])
        with ZipFile(BytesIO(response.data)) as package:
            parts = {name: package.read(name).decode() for name in package.namelist() if name.endswith((".xml", ".rels"))}
        for text in parts.values():
            ElementTree.fromstring(text)
        for name, text in parts.items():  # Every part that is pointed to is there.
            if name.endswith(".rels"):
                folder = name.split("_rels/")[0]
                for target in re.findall(r'Target="([^"]+)"(?! TargetMode)', text):
                    path = re.sub(r"[^/]+/\.\./", "", folder + target)
                    self.assertIn(path, package.namelist())
        return parts

    def test_table_and_text_become_slide_parts(self):
        slide = self.parts(table_pdf())["ppt/slides/slide1.xml"]
        self.assertEqual(slide.count("<a:tr "), 3)
        self.assertEqual(slide.count("<a:tc>"), 9)
        self.assertIn("<a:t>Ali &amp; Siti</a:t>", slide)
        self.assertIn("<a:t>Results</a:t>", slide)

    def test_pages_of_another_size_are_scaled_to_the_slide(self):
        writer = PdfWriter()
        for _ in range(3):
            writer.append(BytesIO(pdf((12, "Page"))))
        writer.pages[2].scale_by(0.5)
        output = BytesIO()
        writer.write(output)
        parts = self.parts(output.getvalue())
        self.assertIn(f'cx="{595 * 12700}" cy="{842 * 12700}"', parts["ppt/presentation.xml"])
        self.assertIn('sz="1200"', parts["ppt/slides/slide3.xml"])

    def test_only_safe_links_are_kept(self):
        writer = PdfWriter(clone_from=PdfReader(BytesIO(pdf((12, "Website"), (12, "Program")))))
        writer.add_annotation(0, Link(rect=(70, 755, 130, 775), url="https://example.com/?a=1&b=2"))
        writer.add_annotation(0, Link(rect=(70, 715, 130, 735), url="file:///C:/Windows/notepad.exe"))
        output = BytesIO()
        writer.write(output)
        links = self.parts(output.getvalue())["ppt/slides/_rels/slide1.xml.rels"]
        self.assertIn("https://example.com/?a=1&amp;b=2", links)
        self.assertNotIn("notepad", links)

    def test_empty_and_wrong_files(self):
        writer, output = PdfWriter(), BytesIO()
        writer.add_blank_page(300, 300)
        writer.write(output)
        self.assertIn("No readable text", self.post(output.getvalue()).json["error"])
        self.assertIn("not a valid PDF", self.post(b"words").json["error"])


if __name__ == "__main__":
    unittest.main()
