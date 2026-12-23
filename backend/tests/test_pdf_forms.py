import json
import unittest
from io import BytesIO

import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, NameObject, TextStringObject

from app import create_app
from tests.test_redact_pdf import make


def field(kind, name, left=0.1, top=0.1, page=1, wide=0.4, tall=0.08, **more):
    return {"kind": kind, "name": name, "page": page, "left": left, "top": top, "right": left + wide, "bottom": top + tall, **more}


ALL = [
    field("text", "Name", required=True), field("lines", "Address", top=0.2, tall=0.2), field("check", "Agree", top=0.45, wide=0.05),
    field("radio", "Course", top=0.55, wide=0.05, value="Day time"), field("radio", "Course", left=0.3, top=0.55, wide=0.05, value="Évening"),
    field("choice", "Faculty", top=0.65, options=["Law", "Arts & Design"]), field("date", "Date", top=0.75), field("sign", "Signature", top=0.85),
]


class PdfFormsTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()
        self.source = make(b"BT /F1 12 Tf 50 200 Td (Words) Tj ET", pages=2)

    def post(self, data, fields):
        return self.client.post("/api/pdf-forms", data={"file": (BytesIO(data), "a.pdf"), "fields": fields if isinstance(fields, str) else json.dumps(fields)})

    def change(self, data, fields):
        response = self.post(data, fields)
        self.assertEqual(response.status_code, 200, response.get_data()[:200])
        return response.data

    def read(self, data):
        return self.client.post("/api/pdf-forms/read", data={"file": (BytesIO(data), "a.pdf")}).json["fields"]

    def test_every_kind_of_field_is_made_and_read_back(self):
        result = self.change(self.source, ALL)
        fields = PdfReader(BytesIO(result)).get_fields()
        self.assertEqual({name: entry["/FT"] for name, entry in fields.items()}, {"Name": "/Tx", "Address": "/Tx", "Agree": "/Btn", "Course": "/Btn", "Faculty": "/Ch", "Date": "/Tx", "Signature": "/Sig"})
        self.assertEqual(fields["Name"]["/Ff"], 2)
        back = self.read(result)
        self.assertEqual([(each["kind"], each["name"]) for each in back], [("text" if each["kind"] == "date" else each["kind"], each["name"]) for each in ALL])
        self.assertEqual([each["value"] for each in back if each["kind"] == "radio"], ["Day time", "Évening"])
        self.assertEqual(back[5]["options"], ["Law", "Arts & Design"])
        for one, other in zip(back, ALL):
            for edge in ("left", "top", "right", "bottom"):
                self.assertAlmostEqual(one[edge], other[edge], places=3)

    def test_the_new_form_can_be_filled_in(self):
        writer = PdfWriter(clone_from=PdfReader(BytesIO(self.change(self.source, ALL))))
        writer.update_page_form_field_values(writer.pages[0], {"Name": "Ali", "Agree": "/Yes", "Faculty": "Law"})
        output = BytesIO()
        writer.write(output)
        fields = PdfReader(BytesIO(output.getvalue())).get_fields()
        self.assertEqual((fields["Name"]["/V"], fields["Agree"]["/V"], fields["Faculty"]["/V"]), ("Ali", "/Yes", "Law"))

    def test_fields_lie_right_on_turned_pages(self):
        for turn in (90, 180, 270):
            result = self.change(make(b"", rotate=turn), [field("text", "Name", wide=0.3, tall=0.1)])
            document = pdfium.PdfDocument(result)
            document.init_forms()
            image = document[0].render(scale=1).to_pil().convert("RGB")
            document.close()
            self.assertNotEqual(image.getpixel((round(image.width * 0.25), round(image.height * 0.1))), (255, 255, 255))
            self.assertEqual(image.getpixel((round(image.width * 0.25), round(image.height * 0.3))), (255, 255, 255))
            self.assertEqual(self.read(result)[0]["left"], 0.1)

    def test_fields_are_moved_renamed_changed_and_removed(self):
        first = self.read(self.change(self.source, ALL))
        data = self.change(self.source, ALL)
        name, faculty, evening = first[0], first[5], first[4]
        name.update(name="Full name", top=0.02, bottom=0.08, required=False)
        faculty["options"] = ["Arts & Design", "Science"]
        result = self.change(data, [name, faculty, evening, field("text", "Extra", page=2)])
        back = self.read(result)
        self.assertEqual([(each["name"], each["page"], each["required"]) for each in back], [("Full name", 1, False), ("Course", 1, False), ("Faculty", 1, False), ("Extra", 2, False)])
        self.assertAlmostEqual(back[0]["top"], 0.02, places=3)
        self.assertEqual(back[2]["options"], ["Arts & Design", "Science"])
        self.assertEqual(self.read(self.change(result, [])), [])
        self.assertFalse(PdfReader(BytesIO(self.change(result, []))).get_fields())

    def test_totals_are_made_read_back_and_changed(self):
        fields = [field("number", "Price", decimals=0), field("number", "Tax (6%), \u201crate\u201d \\", top=0.2), field("total", "All", top=0.4, of=["Sum", "Price"], how="MAX"), field("total", "Sum", top=0.6, of=["Price", "Tax (6%), \u201crate\u201d \\"])]
        result = self.change(self.source, fields)
        form = PdfReader(BytesIO(result)).trailer["/Root"]["/AcroForm"]
        self.assertEqual([entry.get_object()["/T"] for entry in form["/CO"]], ["Sum", "All"])  # A total comes after the one it counts.
        made = {entry.get_object()["/T"]: entry.get_object() for entry in form["/Fields"]}
        self.assertEqual(made["All"]["/AA"]["/C"]["/JS"], 'AFSimple_Calculate("MAX", new Array("Sum", "Price"));')
        self.assertEqual(made["All"]["/Ff"], 1)
        self.assertEqual(made["Price"]["/AA"]["/F"]["/JS"], 'AFNumber_Format(0, 0, 0, 0, "", true);')
        back = self.read(result)
        self.assertEqual([(each["kind"], each["how"], each["of"]) for each in back[2:]], [("total", "MAX", ["Sum", "Price"]), ("total", "SUM", fields[3]["of"])])
        back[0]["name"], back[3]["of"], back[3]["how"] = "Cost", ["Cost"], "AVG"
        again = self.change(result, [back[0], back[3]])
        form = PdfReader(BytesIO(again)).trailer["/Root"]["/AcroForm"]
        self.assertEqual([entry.get_object()["/AA"]["/C"]["/JS"] for entry in form["/CO"]], ['AFSimple_Calculate("AVG", new Array("Cost"));'])
        self.assertEqual([(entry.get_object()["/T"], entry.get_object()["/TU"]) for entry in form["/Fields"]], [("Cost", "Cost"), ("Sum", "Sum")])
        self.assertNotIn("/CO", PdfReader(BytesIO(self.change(again, [self.read(again)[0]]))).trailer["/Root"]["/AcroForm"])

    def test_calculations_a_form_already_had_stay_as_they_were(self):
        made = self.change(self.source, [field("number", "A"), field("number", "Tax", top=0.3), field("total", "Sum", top=0.6, of=["A"])])
        for script in ('AFSimple_Calculate("SUM", new Array("A", "Gone"));', 'AFSimple_Calculate("SUM", new Array(""));', 'AFSimple_Calculate("SUM", new Array("Sum"));'):
            writer = PdfWriter(clone_from=PdfReader(BytesIO(made)))
            form = writer.root_object["/AcroForm"]
            entries = {entry.get_object()["/T"]: entry for entry in form["/Fields"]}
            entries["Sum"].get_object()["/AA"]["/C"][NameObject("/JS")] = TextStringObject(script)
            form[NameObject("/CO")] = ArrayObject([entries["Sum"], entries["Tax"]])  # The tax has its own script, which uses the sum.
            source = BytesIO()
            writer.write(source)
            with self.subTest(script=script):
                form = PdfReader(BytesIO(self.change(source.getvalue(), self.read(source.getvalue())))).trailer["/Root"]["/AcroForm"]
                self.assertEqual([entry.get_object()["/T"] for entry in form["/CO"]], ["Sum", "Tax"])
                self.assertEqual(form["/CO"][0].get_object()["/AA"]["/C"]["/JS"], script)

    def test_wrong_fields(self):
        for fields, message in (
            ("x", "cannot be used"), ([], "at least one field"), ([field("text", " ")], "no name"), ([field("text", "A.b")], "full stop"), ([field("text", "A"), field("check", "A", top=0.5)], "called “A”"),
            ([field("choice", "A")], "at least one choice"), ([field("radio", "A")], "stands for"), ([field("radio", "A", value="x"), field("radio", "A", value="x", top=0.5)], "stand for “x”"),
            ([field("text", "A", page=3)], "cannot be used"), ([field("text", "A", id=0)], "cannot be used"), ([field("script", "A")], "cannot be used"),
            ([field("total", "A")], "at least one field"), ([field("total", "A", of=["B"])], "no field has that name"), ([field("total", "A", of=["A"])], "its own result"),
            ([field("total", "A", of=["B"]), field("total", "B", of=["A"], top=0.5)], "its own result"), ([field("total", "A", of=["A"], how="EVAL")], "cannot be used"), ([field("number", "A", decimals=9)], "cannot be used"),
        ):
            self.assertIn(message, self.post(self.source, fields).json["error"], fields)


if __name__ == "__main__":
    unittest.main()
