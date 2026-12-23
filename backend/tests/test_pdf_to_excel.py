import re
import unittest
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

from app import create_app
from app.features.pdf_to_excel.processing import as_number
from tests.test_pdf_to_markdown import pdf

MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def table_pdf(pages=1) -> bytes:
    rows = (("Name", "Mark", "Share"), ("Ali & Siti", "1,250.50", "45%"), ("Matric", "0123456", "(12)"))
    drawing = ["1 w"] + [f"72 {y} m 372 {y} l S" for y in (700, 680, 660, 640)] + [f"{x} 640 m {x} 700 l S" for x in (72, 172, 272, 372)]
    drawing += [f"BT /F 10 Tf {76 + column * 100} {686 - row * 20} Td ({text}) Tj ET" for row, cells in enumerate(rows) for column, text in enumerate(text.replace("(", "\\(").replace(")", "\\)") for text in cells)]
    writer = PdfWriter()
    for _ in range(pages):
        writer.append(BytesIO(pdf((12, "Results"))))
        page = writer.pages[-1]
        stream = DecodedStreamObject()
        stream.set_data(page.get_contents().get_data() + "\n".join(["", *drawing]).encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


class PdfToExcelTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def post(self, data, **form):
        return self.client.post("/api/pdf-to-excel", data={"file": (BytesIO(data), "a.pdf"), **form})

    def cells(self, response, sheet=1):
        self.assertEqual(response.status_code, 200, response.get_data()[:200])
        with ZipFile(BytesIO(response.data)) as package:
            for name in package.namelist():
                ElementTree.fromstring(package.read(name))
            root = ElementTree.fromstring(package.read(f"xl/worksheets/sheet{sheet}.xml"))
        return {cell.get("r"): "".join(cell.itertext()) for cell in root.iter(f"{MAIN}c")}

    def test_table_becomes_cells_with_real_numbers(self):
        cells = self.cells(self.post(table_pdf()))
        self.assertEqual(cells["A1"], "Results")
        row = int(re.search(r"\d+", next(place for place, text in cells.items() if text == "Name"))[0])
        self.assertEqual([cells[f"{column}{row + 1}"] for column in "ABC"], ["Ali & Siti", "1250.5", "0.45"])
        self.assertEqual([cells[f"{column}{row + 2}"] for column in "ABC"], ["Matric", "0123456", "-12"])

    def test_sheets_for_pages_or_one_for_all(self):
        with ZipFile(BytesIO(self.post(table_pdf(2)).data)) as package:
            self.assertIn("xl/worksheets/sheet2.xml", package.namelist())
        response = self.post(table_pdf(2), layout="one")
        with ZipFile(BytesIO(response.data)) as package:
            self.assertNotIn("xl/worksheets/sheet2.xml", package.namelist())
        self.assertEqual(list(self.cells(response).values()).count("Ali & Siti"), 2)
        self.assertEqual(self.post(table_pdf(), layout="other").status_code, 400)

    def test_numbers(self):
        for text, expected in (("35.8", (35.8, "0.0")), ("2005", (2005, "General")), ("RM 1,200", (1200, '"RM "#,##0')), ("-5", (-5, "General")), ("12.5%", (0.125, "0.0%")), ("(1.50)", (-1.5, "0.00;(0.00)")),
                               ("007", None), ("012-345 6789", None), ("12345678901234567", None), ("(5", None), ("1,23", None), ("Table 5", None), ("", None), ("-", None)):
            self.assertEqual(as_number(text), expected, text)

    def test_wrong_files(self):
        writer = PdfWriter(clone_from=PdfReader(BytesIO(table_pdf())))
        writer.encrypt("secret")
        output = BytesIO()
        writer.write(output)
        self.assertIn("password", self.post(output.getvalue()).json["error"])
        self.assertIn("not a valid PDF", self.post(b"words").json["error"])


if __name__ == "__main__":
    unittest.main()
