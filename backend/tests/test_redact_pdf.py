import json
import logging
import unittest
from io import BytesIO

import pypdfium2 as pdfium
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject, TextStringObject

from app import create_app
from app.shared.pdf_overlay import image_stream

FONT = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})


def make(content, pages=1, rotate=0, extra=None):
    """Pages of 400 by 300 points that share one list of resources."""
    writer = PdfWriter()
    resources = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): FONT}), NameObject("/XObject"): DictionaryObject()})
    shared = writer._add_object(resources)
    if extra:
        extra(writer, resources)
    for number in range(pages):
        page = writer.add_blank_page(400, 300)
        page[NameObject("/Resources")] = shared
        stream = DecodedStreamObject()
        stream.set_data(content if number == 0 else b"BT /F1 12 Tf 50 200 Td (Other page) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
        if rotate:
            page.rotate(rotate)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def area(left, top, right, bottom, page=1):
    """Points from the top left of an upright page."""
    return {"page": page, "left": left / 400, "top": top / 300, "right": right / 400, "bottom": bottom / 300}


def everything(data):
    """All that is stored in the PDF, unpacked."""
    logging.disable(logging.CRITICAL)  # Numbers that are no longer in use.
    reader, parts = PdfReader(BytesIO(data)), []
    for number in range(1, reader.trailer["/Size"]):
        try:
            value = reader.get_object(number)
        except Exception:
            continue
        parts.append(repr(value).encode())
        if hasattr(value, "get_data"):
            parts.append(value.get_data())
    logging.disable(logging.NOTSET)
    return b"\n".join(parts)


class RedactPdfTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def post(self, data, boxes):
        return self.client.post("/api/redact-pdf", data={"file": (BytesIO(data), "a.pdf"), "boxes": boxes if isinstance(boxes, str) else json.dumps(boxes)})

    def redact(self, data, boxes):
        response = self.post(data, boxes)
        self.assertEqual(response.status_code, 200, response.get_data()[:200])
        return response.data

    def find(self, data, words):
        return self.client.post("/api/redact-pdf/find", data={"file": (BytesIO(data), "a.pdf"), "words": words})

    def text(self, data, page=0):
        document = pdfium.PdfDocument(data)
        try:
            return document[page].get_textpage().get_text_range()
        finally:
            document.close()

    def pixel(self, data, x, y, page=0):
        document = pdfium.PdfDocument(data)
        try:
            return document[page].render(scale=2).to_pil().convert("RGB").getpixel((x * 2, y * 2))
        finally:
            document.close()

    def test_found_words_are_gone_everywhere_on_every_rotation(self):
        for rotate in (0, 90, 180, 270):
            data = make(b"BT /F1 12 Tf 50 200 Td (Open ) Tj /Span <</ActualText (Secret Name)>> BDC (Secret Name) Tj EMC ( text) Tj ET", rotate=rotate)
            boxes = self.find(data, "secret name").json["boxes"]
            self.assertEqual(len(boxes), 1)
            result = self.redact(data, boxes)
            self.assertNotIn(b"Secret", everything(result))
            self.assertEqual(sorted(self.text(result).split()), ["Open", "text"])  # Turned text is read in another order.
            box, document = boxes[0], pdfium.PdfDocument(result)
            wide, tall = document[0].get_size()
            document.close()
            self.assertEqual(self.pixel(result, (box["left"] + box["right"]) / 2 * wide, (box["top"] + box["bottom"]) / 2 * tall), (0, 0, 0))

    def test_letters_placed_one_by_one_leave_no_widths(self):
        data = make(b"BT /F1 12 Tf 50 200 Td (S) Tj 8 0 Td (e) Tj 6.7 0 Td (c) Tj 20 0 Td (after) Tj ET")
        result = self.redact(data, [area(45, 80, 75, 110)])
        stored = everything(result)
        self.assertNotIn(b"58", stored.split(b"(after)")[0].rsplit(b"BT", 1)[-1])
        self.assertEqual(self.text(result).strip(), "after")

    def test_pictures_lose_only_the_marked_part(self):
        def extra(writer, resources):
            resources["/XObject"][NameObject("/Im1")] = image_stream(writer, Image.new("RGB", (100, 100), (200, 30, 40)).tobytes(), 100, 100, False)
        data = make(b"q 100 0 0 100 50 100 cm /Im1 Do Q", pages=2, extra=extra)
        result = self.redact(data, [area(50, 100, 100, 200)])
        images = [image.image.convert("RGB") for image in PdfReader(BytesIO(result)).pages[0].images]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0].getpixel((20, 50)), (0, 0, 0))
        self.assertEqual(images[0].getpixel((80, 50)), (200, 30, 40))
        # The second page lists the same picture without showing it.
        self.assertEqual(len(PdfReader(BytesIO(result)).pages[1].images), 0)

    def test_words_in_a_shared_form_go_only_where_marked(self):
        def extra(writer, resources):
            form = DecodedStreamObject()
            form.set_data(b"BT /F1 12 Tf 0 0 Td (Secret stamp) Tj ET")
            form.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"), NameObject("/BBox"): ArrayObject(map(FloatObject, (-10, -10, 200, 30))), NameObject("/Resources"): DictionaryObject({NameObject("/Font"): resources["/Font"]})})
            resources["/XObject"][NameObject("/Fm1")] = writer._add_object(form)
        result = self.redact(make(b"q 1 0 0 1 50 200 cm /Fm1 Do Q", extra=extra), [area(40, 80, 200, 110)])
        self.assertNotIn(b"Secret", everything(result))

    def test_letters_stored_as_drawings_turn_the_page_into_a_picture(self):
        shape = b"60 190 m 65 210 l 70 190 l 75 210 l 80 190 l 85 210 l 90 190 l 95 210 l 100 190 l 160 210 l f"
        result = self.redact(make(b"BT /F1 12 Tf 50 100 Td (Stays) Tj ET " + shape), [area(50, 85, 90, 115)])
        self.assertNotIn(b"65 210", everything(result))
        self.assertIn("Stays", self.text(result))
        self.assertEqual(self.pixel(result, 70, 100), (0, 0, 0))

    def test_field_values_bookmarks_and_details_go(self):
        writer = PdfWriter(clone_from=PdfReader(BytesIO(make(b"BT /F1 12 Tf 50 200 Td (Secret plan) Tj ET", pages=2))))
        field = writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Widget"), NameObject("/FT"): NameObject("/Tx"), NameObject("/T"): TextStringObject("name"),
            NameObject("/V"): TextStringObject("Hidden value"), NameObject("/Rect"): ArrayObject(map(NumberObject, (50, 90, 200, 110))),
        }))
        writer.pages[0][NameObject("/Annots")] = ArrayObject([field])
        writer.root_object[NameObject("/AcroForm")] = DictionaryObject({NameObject("/Fields"): ArrayObject([field])})
        writer.add_outline_item("1. Secret plan", 0)
        writer.add_outline_item("Next", 1)
        writer.add_metadata({"/Title": "Secret plan"})
        writer.add_attachment("source.txt", b"Secret plan")
        output = BytesIO()
        writer.write(output)
        self.assertEqual(len(self.find(output.getvalue(), "hidden VALUE").json["boxes"]), 1)
        result = self.redact(output.getvalue(), [area(40, 80, 200, 110), area(60, 195, 80, 205)])
        stored = everything(result)
        for words in (b"Secret", b"Hidden"):
            self.assertNotIn(words, stored)
        self.assertEqual([entry.title for entry in PdfReader(BytesIO(result)).outline], ["Removed", "Next"])

    def test_wrong_input(self):
        data = make(b"BT /F1 12 Tf 50 200 Td (Words) Tj ET")
        self.assertIn("at least one area", self.post(data, "[]").json["error"])
        for wrong in ("x", '[{"page":2,"left":0,"top":0,"right":1,"bottom":1}]', '[{"page":1,"left":"nan","top":0,"right":1,"bottom":1}]', '[{"page":1,"left":1,"top":0,"right":0,"bottom":1}]', '[1]'):
            self.assertIn("marked area", self.post(data, wrong).json["error"])
        self.assertEqual(self.find(data, "nothing").json, {"boxes": [], "text": True})
        self.assertIn("Enter the words", self.find(data, " ").json["error"])
        writer, locked = PdfWriter(clone_from=PdfReader(BytesIO(data))), BytesIO()
        writer.encrypt("key")
        writer.write(locked)
        self.assertIn("password", self.post(locked.getvalue(), [area(0, 0, 9, 9)]).json["error"])


if __name__ == "__main__":
    unittest.main()
