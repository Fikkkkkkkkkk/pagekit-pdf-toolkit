import unittest
from io import BytesIO
from unittest.mock import patch

from PIL import Image, ImageCms
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject, TextStringObject

from app import create_app
from app.features.pdf_to_pdfa import processing
from app.features.pdf_to_pdfa.checker import find_checker
from app.features.pdf_to_pdfa.colors import cmyk_profile


def name(text):
    return NameObject(f"/{text}")


def make(content=b"BT /F1 20 Tf 20 200 Td (Hello caf\xe9) Tj ET", change=None, **font) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(400, 300)
    stream = DecodedStreamObject()
    stream.set_data(content)
    page[name("Contents")] = writer._add_object(stream)
    font = font or {"Subtype": name("Type1"), "BaseFont": name("Helvetica"), "Encoding": name("WinAnsiEncoding")}
    page[name("Resources")] = DictionaryObject({name("Font"): DictionaryObject({name("F1"): writer._add_object(DictionaryObject({name("Type"): name("Font"), **{name(key): value for key, value in font.items()}}))})})
    if change:
        change(writer, page)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def forbidden(writer, page):
    """Things that PDF/A does not allow."""
    writer.add_attachment("secret.txt", b"hi")
    writer.add_metadata({"/Title": "A & B <é> عدد", "/Author": "Me", "/CreationDate": "D:20230102030405+08'00'"})
    script = DictionaryObject({name("S"): name("JavaScript"), name("JS"): TextStringObject("app.alert(1)")})
    writer.root_object[name("OpenAction")] = script
    page[name("AA")] = DictionaryObject({name("O"): script})
    place = ArrayObject(map(NumberObject, (10, 10, 30, 30)))
    page[name("Annots")] = ArrayObject(writer._add_object(DictionaryObject({name("Type"): name("Annot"), name("Rect"): place, **more})) for more in (
        {name("Subtype"): name("Text"), name("Contents"): TextStringObject("A note")}, {name("Subtype"): name("Movie")},
        {name("Subtype"): name("Link"), name("A"): DictionaryObject({name("S"): name("Launch"), name("F"): TextStringObject("x.exe")})},
        {name("Subtype"): name("Link"), name("A"): DictionaryObject({name("S"): name("URI"), name("URI"): TextStringObject("https://example.com")})},
        {name("Subtype"): name("Link"), name("Dest"): name("p" * 200)}))
    writer.root_object[name("Dests")] = DictionaryObject({name("p" * 200): ArrayObject([page.indirect_reference, name("Fit")])})


class PdfToPdfaTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def convert(self, data, filename="notes.pdf"):
        return self.client.post("/api/pdf-to-pdfa", data={"file": (BytesIO(data), filename)})

    def test_rewrites_what_is_not_allowed_and_keeps_the_rest(self):
        reader = PdfReader(BytesIO(processing.rewrite(make(change=forbidden))))
        root, page = reader.trailer["/Root"], reader.pages[0]
        self.assertNotIn("/OpenAction", root)
        self.assertNotIn("/AA", page)
        self.assertEqual(reader.attachments, {})
        self.assertEqual([note.get_object()["/Subtype"] for note in page["/Annots"]], ["/Text", "/Link", "/Link", "/Link"])
        self.assertEqual([note.get_object().get("/A", {}).get("/S") for note in page["/Annots"]], [None, None, "/URI", None])
        target = page["/Annots"][3].get_object()["/Dest"]
        self.assertLess(len(target), 128)
        self.assertIn(target, root["/Dests"])
        self.assertEqual(reader.metadata.title, "A & B <é> عدد")
        about = root["/Metadata"].get_data().decode()
        self.assertIn("A &amp; B &lt;é&gt; عدد", about)
        self.assertIn("2023-01-01T19:04:05+00:00", about)

    def test_a_missing_font_is_put_in_with_the_same_widths(self):
        widths = ArrayObject(map(NumberObject, [300] * 224))
        data = make(Subtype=name("TrueType"), BaseFont=name("ArialNarrow"), Encoding=name("WinAnsiEncoding"), FirstChar=NumberObject(32), LastChar=NumberObject(255), Widths=widths)
        page = PdfReader(BytesIO(processing.rewrite(data))).pages[0]
        font = page["/Resources"]["/Font"]["/F1"]
        self.assertIn("/FontFile2", font["/FontDescriptor"])
        self.assertEqual({float(width) for width in font["/Widths"]} - {0}, {300})
        self.assertIn("Hello café", page.extract_text())

    def test_cmyk_keeps_its_look(self):
        profile, dot = ImageCms.ImageCmsProfile(BytesIO(cmyk_profile())), Image.new("CMYK", (1, 1))
        for ink, seen in (((0, 0, 0, 0), (255, 255, 255)), ((255, 0, 0, 0), (0, 174, 239)), ((0, 255, 255, 0), (237, 28, 36))):
            dot.putpixel((0, 0), ink)
            shown = ImageCms.profileToProfile(dot, profile, ImageCms.createProfile("sRGB"), outputMode="RGB").getpixel((0, 0))
            self.assertTrue(all(abs(one - other) < 12 for one, other in zip(shown, seen)), (ink, shown))

    def test_refuses_what_it_cannot_do(self):
        locked = PdfWriter(clone_from=BytesIO(make()))
        locked.encrypt("secret")
        output = BytesIO()
        locked.write(output)
        with patch.object(processing, "find_checker", return_value=["never"]):
            for data, message in ((output.getvalue(), "password protected"), (b"%PDF-1.7 broken", "cannot be read"), (b"hello", "not a valid PDF"), (b"", "empty")):
                response = self.convert(data)
                self.assertEqual(response.status_code, 400)
                self.assertIn(message, response.json["error"])
            with patch.object(processing, "broken_rules", return_value=["6.2.11.4.1"]):
                self.assertIn("font", self.convert(make()).json["error"])
        with patch.object(processing, "find_checker", return_value=None):
            self.assertIn("not set up", self.convert(make()).json["error"])
        self.assertEqual(self.convert(b"a" * (101 * 1024 * 1024 + 1)).status_code, 413)

    @unittest.skipUnless(find_checker(), "veraPDF is not installed")
    def test_the_checker_agrees(self):
        cmyk = make(b"1 0 0 0 k 20 20 80 80 re f BT /F1 20 Tf 20 200 Td (Hello) Tj ET", forbidden)
        response = self.convert(cmyk)
        self.assertEqual(response.status_code, 200, response.json if response.is_json else "")
        self.assertIn("PageKit-pdfa-", response.headers["Content-Disposition"])
        chinese = DictionaryObject({name("Type"): name("Font"), name("Subtype"): name("CIDFontType0"), name("BaseFont"): name("STSong-Light"), name("CIDSystemInfo"): DictionaryObject({
            name("Registry"): TextStringObject("Adobe"), name("Ordering"): TextStringObject("GB1"), name("Supplement"): NumberObject(4)})})
        response = self.convert(make(b"BT /F1 20 Tf 20 100 Td <4e2d6587> Tj ET", Subtype=name("Type0"), BaseFont=name("STSong-Light"), Encoding=name("UniGB-UCS2-H"), DescendantFonts=ArrayObject([chinese])))
        self.assertEqual(response.status_code, 400)
        self.assertIn("font", response.json["error"])


if __name__ == "__main__":
    unittest.main()
