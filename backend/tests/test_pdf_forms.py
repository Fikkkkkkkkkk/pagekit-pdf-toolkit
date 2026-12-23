import json
import unittest
from io import BytesIO

import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter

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

    def test_wrong_fields(self):
        for fields, message in (
            ("x", "cannot be used"), ([], "at least one field"), ([field("text", " ")], "no name"), ([field("text", "A.b")], "full stop"), ([field("text", "A"), field("check", "A", top=0.5)], "called “A”"),
            ([field("choice", "A")], "at least one choice"), ([field("radio", "A")], "stands for"), ([field("radio", "A", value="x"), field("radio", "A", value="x", top=0.5)], "stand for “x”"),
            ([field("text", "A", page=3)], "cannot be used"), ([field("text", "A", id=0)], "cannot be used"), ([field("script", "A")], "cannot be used"),
        ):
            self.assertIn(message, self.post(self.source, fields).json["error"], fields)


if __name__ == "__main__":
    unittest.main()
