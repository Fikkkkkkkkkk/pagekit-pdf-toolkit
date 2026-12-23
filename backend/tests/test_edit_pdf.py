"""Edit PDF endpoint checks. Pages are drawn with pdfium, so the checks see what a reader sees."""

import io
import json
import unicodedata
import unittest
from unittest.mock import patch

import pypdfium2 as pdfium
from PIL import Image, ImageChops
from pypdf import PdfReader, PdfWriter
from pypdf._codecs.core_font_metrics import CORE_FONT_METRICS
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject, TextStringObject

from app import create_app
from app.features.edit_pdf import fonts, storage
from app.features.pdf_to_word import ocr


def source_pdf(rotation=0, crop=None, content=b"", inherited=False, password=None) -> bytes:
    writer = PdfWriter()
    for _ in range(2):
        page = writer.add_blank_page(width=300, height=400)
        if rotation:
            page[NameObject("/Rotate")] = NumberObject(rotation)
        if crop:
            page[NameObject("/CropBox")] = ArrayObject([FloatObject(value) for value in crop])
        if content:
            stream = DecodedStreamObject()
            stream.set_data(content)
            page[NameObject("/Contents")] = writer._add_object(stream)
        resources = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica"),
        })})})
        if inherited:
            page.pop("/Resources", None)
            page["/Parent"].get_object()[NameObject("/Resources")] = resources
        else:
            page[NameObject("/Resources")] = resources
    writer.add_metadata({"/Title": "Original"})
    if password:
        writer.encrypt(password)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def picture(kind="PNG", size=(40, 20), color=(0, 0, 255), **options) -> bytes:
    output = io.BytesIO()
    Image.new("RGBA" if len(color) == 4 else "RGB", size, color).save(output, kind, **options)
    return output.getvalue()


def rectangle(**changes) -> dict:
    return {"type": "rectangle", "page": 1, "x": 20, "y": 30, "width": 60, "height": 40, "angle": 0, "opacity": 1, "color": None, "fill": "#ff0000", "line": 2, **changes}


def text(text="Hello\nCafé", replaces=None, push=None, x=30, y=50, page=1, **style) -> dict:
    """A text the way the page editor sends it: each line as a piece with its place and width."""
    style = {"font": "helvetica", "size": 20, "bold": False, "italic": False, "color": "#000000", "own": None, "underline": False, **style}
    known = CORE_FONT_METRICS["Helvetica"].character_widths
    pieces = [{"text": line, "x": 0, "y": (index * 1.2 + 0.95) * style["size"], "width": sum(known.get(char, 500) for char in line) * style["size"] / 1000,
               **{name: style[name] for name in ("font", "size", "bold", "italic", "color", "own", "underline")}} for index, line in enumerate(text.split("\n") if text else [])]
    return {"type": "text", "page": page, "x": x, "y": y, "width": 100, "height": 48, "angle": 0, "opacity": 1, "size": style["size"], "pieces": pieces,
            "background": style.get("background"), **({"replaces": {"boxes": replaces if isinstance(replaces, list) else [replaces], "pushes": [push] if push else []}} if replaces else {})}


def form_pdf(rotation=0) -> bytes:
    """A page with a text field, a second one of that name, a larger one, one with cells, a check box, two radio buttons, and a list."""
    writer = PdfWriter(clone_from=io.BytesIO(source_pdf(rotation, content=b"BT /F1 12 Tf 20 370 Td (Name) Tj ET")))
    page, name = writer.pages[0], NameObject
    fields = ArrayObject()

    def look(content: bytes, width: float, height: float):
        stream = DecodedStreamObject()
        stream.set_data(content)
        stream.update({name("/Type"): name("/XObject"), name("/Subtype"): name("/Form"), name("/BBox"): ArrayObject(map(FloatObject, (0, 0, width, height)))})
        return writer._add_object(stream)

    def widget(rect, on=None, **entries):
        entry = DictionaryObject({name("/Type"): name("/Annot"), name("/Subtype"): name("/Widget"), name("/F"): NumberObject(4), name("/Rect"): ArrayObject(map(FloatObject, rect)),
                                  name("/DA"): TextStringObject("/Helv 0 Tf 0 0 1 rg"), name("/MK"): DictionaryObject({name("/BC"): ArrayObject([FloatObject(0)]), name("/BG"): ArrayObject([FloatObject(.9)])})})
        entry.update({name("/" + key): value for key, value in entries.items()})
        if on:
            size = rect[2] - rect[0]
            entry[name("/AS")] = name("/Off")
            entry[name("/AP")] = DictionaryObject({name("/N"): DictionaryObject({name(on): look(b"0 0.6 0 rg 2 2 %d %d re f" % (size - 4, size - 4), size, size), name("/Off"): look(b"0 G 1 1 %d %d re S" % (size - 2, size - 2), size, size)})})
        return writer._add_object(entry)

    text = {"FT": name("/Tx")}
    shared = DictionaryObject({name("/FT"): name("/Tx"), name("/T"): TextStringObject("name"), name("/V"): TextStringObject("Old name")})
    shared_reference = writer._add_object(shared)
    kids = [widget((60, 360, 200, 380), Parent=shared_reference), widget((60, 20, 200, 40), Parent=shared_reference)]
    shared[name("/Kids")] = ArrayObject(kids)
    radio = DictionaryObject({name("/FT"): name("/Btn"), name("/Ff"): NumberObject(1 << 15), name("/T"): TextStringObject("size"), name("/V"): name("/Off")})
    radio_reference = writer._add_object(radio)
    radios = [widget((20 + 40 * index, 200, 36 + 40 * index, 216), on, Parent=radio_reference) for index, on in enumerate(("/Small", "/Large"))]
    radio[name("/Kids")] = ArrayObject(radios)
    plain = [widget((60, 290, 240, 350), **text, T=TextStringObject("story"), Ff=NumberObject(1 << 12)), widget((60, 250, 180, 270), **text, T=TextStringObject("code"), Ff=NumberObject(1 << 24), MaxLen=NumberObject(6)),
             widget((20, 230, 36, 246), "/Yes", FT=name("/Btn"), T=TextStringObject("agree"), V=name("/Off")),
             widget((60, 150, 200, 170), FT=name("/Ch"), Ff=NumberObject(1 << 17), T=TextStringObject("color"), V=TextStringObject("r"), Opt=ArrayObject(ArrayObject(map(TextStringObject, each)) for each in (("r", "Red"), ("g", "Green"))))]
    fields.extend([shared_reference, radio_reference, *plain])
    page[name("/Annots")] = ArrayObject([*kids, *radios, *plain])
    writer.root_object[name("/AcroForm")] = writer._add_object(DictionaryObject({name("/Fields"): fields, name("/XFA"): TextStringObject("old"), name("/DR"): DictionaryObject({name("/Font"): DictionaryObject({name("/Helv"): DictionaryObject({
        name("/Type"): name("/Font"), name("/Subtype"): name("/Type1"), name("/BaseFont"): name("/Helvetica")})})})}))
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


class EditPdfTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def post(self, edits, pdf=None, images=(), emoji=()):
        return self.client.post("/api/edit-pdf", data={
            "file": (io.BytesIO(source_pdf() if pdf is None else pdf), "source.pdf"),
            "images": [(io.BytesIO(data), "photo") for data in images],
            "emoji": [(io.BytesIO(data), "emoji.png") for data in emoji],
            "edits": edits if isinstance(edits, str) else json.dumps(edits),
        })

    def shown(self, response, page=0):
        self.assertEqual(response.status_code, 200, response.json)
        document = pdfium.PdfDocument(response.data)
        document.init_forms()
        image = document[page].render().to_pil().convert("RGB")
        document.close()
        return image

    def test_puts_a_shape_where_it_was_placed_on_any_page(self):
        # The same spot on the page as it is shown, whatever turn, crop, or leftover scale the PDF has.
        for options in ({}, {"rotation": 90}, {"rotation": 180}, {"rotation": 270}, {"crop": (50, 60, 250, 360)}, {"crop": (50, 60, 250, 360), "rotation": 90}, {"content": b"3 0 0 3 40 40 cm 0 1 0 rg"}):
            with self.subTest(options):
                image = self.shown(self.post([rectangle()], source_pdf(**options)))
                red = image.convert("RGB").split()[1].point(lambda value: 255 if value < 128 else 0).getbbox()
                self.assertEqual(red, (20, 30, 80, 70))

    def test_draws_every_kind_of_item(self):
        white = (255, 255, 255)
        image = self.shown(self.post([
            rectangle(type="ellipse", x=10, y=10, width=40, height=40),
            {"type": "line", "page": 1, "points": [[100, 20], [200, 20]], "opacity": 1, "color": "#00ff00", "line": 6},
            {"type": "arrow", "page": 1, "points": [[100, 60], [200, 60]], "opacity": 1, "color": "#0000ff", "line": 2},
            {"type": "pen", "page": 1, "points": [[100, 100], [150, 140], [200, 100]], "opacity": 1, "color": "#000000", "line": 6},
            {"type": "pen", "page": 1, "points": [[250, 100]], "opacity": 1, "color": "#000000", "line": 10},
            rectangle(x=10, y=200, width=100, height=10, angle=90, fill="#000000"),
            {"type": "highlight", "page": 1, "x": 20, "y": 300, "width": 50, "height": 20, "angle": 0, "opacity": 1, "color": "#ffff00"},
            {"type": "image", "page": 1, "x": 200, "y": 300, "width": 80, "height": 40, "angle": 0, "opacity": 1, "image": 0},
        ], images=[picture()]))
        self.assertEqual((image.getpixel((30, 30)), image.getpixel((12, 12))), ((255, 0, 0), white))
        self.assertEqual(image.getpixel((150, 20)), (0, 255, 0))
        self.assertEqual((image.getpixel((192, 60)), image.getpixel((190, 57)), image.getpixel((150, 57))), ((0, 0, 255), (0, 0, 255), white))
        self.assertEqual((image.getpixel((150, 139)), image.getpixel((250, 100))), ((0, 0, 0), (0, 0, 0)))
        self.assertEqual((image.getpixel((60, 160)), image.getpixel((20, 205))), ((0, 0, 0), white))  # Turned about its middle.
        self.assertEqual(image.getpixel((40, 310)), (255, 255, 0))
        self.assertEqual((image.getpixel((240, 320)), image.getpixel((195, 320))), ((0, 0, 255), white))

    def test_adds_real_text_and_keeps_what_was_there(self):
        pdf = source_pdf(content=b"BT /F1 12 Tf 50 100 Td (Original words) Tj ET", inherited=True)
        response = self.post([text(), text(page=2, font="times", bold=True, italic=True, text="(x) \\ € “q”")], pdf)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertIn("PageKit-edited.pdf", response.headers["Content-Disposition"])
        reader = PdfReader(io.BytesIO(response.data))
        first, second = (page.extract_text() for page in reader.pages)
        for words in ("Original words", "Hello", "Café"):
            self.assertIn(words, first)
        self.assertIn("(x) \\ € “q”", second)
        self.assertEqual(reader.metadata.title, "Original")
        fonts = {str(font.get_object()["/BaseFont"]) for font in reader.pages[1]["/Resources"]["/Font"].values()}
        self.assertEqual(fonts, {"/Helvetica", "/Times-BoldItalic"})  # The page keeps the font it took from its parent.
        # Upright, and starting at the top left of its box.
        image = self.shown(self.post([text(text="L")]))
        left, top, right, bottom = image.convert("L").point(lambda value: 255 if value < 128 else 0).getbbox()
        self.assertTrue(30 <= left <= 33 and 53 <= top <= 57 and 67 <= bottom <= 70, (left, top, right, bottom))

    def test_highlight_leaves_text_dark_and_photos_lose_their_hidden_details(self):
        dark = source_pdf(content=b"0 0 0 rg 20 340 20 20 re f")
        image = self.shown(self.post([{"type": "highlight", "page": 1, "x": 10, "y": 30, "width": 60, "height": 40, "angle": 0, "opacity": 1, "color": "#ffff00"}], dark))
        self.assertEqual((image.getpixel((30, 50)), image.getpixel((60, 50))), ((0, 0, 0), (255, 255, 0)))
        exif = Image.Exif()
        exif[0x0112], exif[0x010E] = 6, "secret place"  # Turned a quarter, with a description.
        response = self.post([{"type": "image", "page": 1, "x": 0, "y": 0, "width": 20, "height": 40, "angle": 0, "opacity": 1, "image": 0}], images=[picture("JPEG", exif=exif)])
        self.assertEqual(response.status_code, 200, response.json)
        self.assertNotIn(b"secret place", response.data)
        photo = next(iter(PdfReader(io.BytesIO(response.data)).pages[0]["/Resources"]["/XObject"].values())).get_object()
        self.assertEqual((photo["/Width"], photo["/Height"]), (20, 40))
        clear = self.shown(self.post([{"type": "image", "page": 1, "x": 0, "y": 0, "width": 40, "height": 40, "angle": 0, "opacity": 1, "image": 0}], images=[picture(color=(0, 0, 0, 0))]))
        self.assertEqual(clear.getpixel((20, 20)), (255, 255, 255))

    def test_underlines_and_backs_text_and_keeps_its_width(self):
        ink = lambda image: image.convert("L").point(lambda value: 255 if value < 128 else 0).getbbox()
        image = self.shown(self.post([text(text="LL", background="#ffff00", underline=True)]))
        self.assertEqual(image.getpixel((120, 90)), (255, 255, 0))
        plain = ink(self.shown(self.post([text(text="LL")])))
        self.assertGreater(ink(image)[3], plain[3])
        self.assertAlmostEqual(ink(image)[2], 30 + 2 * 0.556 * 20, delta=1.5)
        for words in ("LL LL", "LLLL", "\u0416\u0416 \u0416\u0416"):  # Wider than the font makes it, by wider spaces or letters.
            wide = text(text=words)
            wide["pieces"][0]["width"] = 90
            self.assertAlmostEqual(ink(self.shown(self.post([wide])))[2], 119, delta=3)

    @unittest.skipUnless(fonts.load("arial.ttf"), "needs the Arial font")
    def test_joins_arabic_letters_and_keeps_the_words_readable(self):
        face = fonts.load("arial.ttf")
        _, glyphs = fonts.set_line(face, "سلام")
        self.assertEqual([letters for *_, letters in glyphs], ["م", "لا", "س"])  # Seen from the left, with lam and alef as one.
        self.assertNotIn(face.characters[ord("س")], [glyph for glyph, *_ in glyphs])  # The joined shape, not the lone one.
        _, marked = fonts.set_line(face, "مُ")
        self.assertGreater(len(marked), 1)
        order = lambda line: "".join(letters for *_, letters in fonts.set_line(face, line)[1])
        self.assertEqual(order("ab אב 25% c"), "ab 25% בא c")
        self.assertEqual(order("دد 12.5 ab"), "ab 12.5 دد")
        response = self.post([text(text="abc سلام\nЖизнь", bold=True, italic=True), text(page=2, text="سلام", font="times")])
        self.assertEqual(response.status_code, 200, response.json)
        self.assertLess(len(response.data), 120_000)  # Only the glyphs used are put in.
        words = pdfium.PdfDocument(response.data)[0].get_textpage().get_text_range()
        self.assertIn("Жизнь", words)
        self.assertIn("سلام", words)
        words = unicodedata.normalize("NFC", "قَالَ رَسُولُ اللَّهِ الثِّيَابِ لَا إِلَهَ")
        marked = self.post([text(text=words, font="times")])
        self.assertEqual(marked.status_code, 200, marked.json)
        for copied in (pdfium.PdfDocument(marked.data)[0].get_textpage().get_text_range(), PdfReader(io.BytesIO(marked.data)).pages[0].extract_text()):
            self.assertEqual(unicodedata.normalize("NFC", copied).strip(), words)
        self.assertIsNotNone(self.shown(response, 1).convert("L").point(lambda value: 255 if value < 128 else 0).getbbox())

    def test_changes_words_already_there_and_moves_nothing_else(self):
        content = b"BT /F1 12 Tf 50 300 Td (Keep SECRET keep) Tj 0 -20 Td [(Se) -500 (cond)] TJ 14 TL (Third) ' ET 0 0 1 rg 50 200 20 20 re f"
        for rotation in (0, 90):
            with self.subTest(rotation=rotation):
                pdf = source_pdf(rotation, content=content)
                # "Keep " is 30.68 wide and "SECRET" 50.0, both at 12 points.
                box = {"x": 80, "y": 88, "width": 51, "height": 16, "angle": 0} if not rotation else {"x": 277.5, "y": 97.5, "width": 51, "height": 16, "angle": 90}
                response = self.post([text(text="", replaces=box)], pdf)
                self.assertEqual(response.status_code, 200, response.json)
                words = PdfReader(io.BytesIO(response.data)).pages[0].extract_text()
                self.assertNotIn("SECRET", words)
                self.assertNotIn(b"SECRET", PdfReader(io.BytesIO(response.data)).pages[0].get_contents().get_data())
                self.assertIn("Third", words)
                before, after = pdfium.PdfDocument(pdf)[0].render().to_pil().convert("RGB"), self.shown(response)
                changed = ImageChops.difference(before, after).getbbox()
                self.assertTrue(changed[2] - changed[0] <= 54 if not rotation else changed[3] - changed[1] <= 54, changed)
                self.assertIn("SECRET", PdfReader(io.BytesIO(response.data)).pages[1].extract_text())

    def test_moves_what_is_below_a_longer_paragraph(self):
        content = (b"BT /F1 12 Tf 50 300 Td (First) Tj 0 -30 Td (Second) Tj T* (Third) Tj 0 -240 Td (Foot) Tj 150 210 Td (Beside) Tj ET "
                   b"1 0 0 rg 50 200 20 20 re f 0 0 1 RG 40 250 100 70 re S 0 1 0 rg q 20 0 0 20 100 200 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x00 EI Q")
        writer = PdfWriter(clone_from=io.BytesIO(source_pdf(content=content)))
        writer.pages[0][NameObject("/Annots")] = ArrayObject([DictionaryObject({NameObject("/Subtype"): NameObject("/Link"), NameObject("/Rect"): ArrayObject([FloatObject(value) for value in (50, 200, 70, 220)])})])
        output = io.BytesIO()
        writer.write(output)
        box = {"x": 48, "y": 88, "width": 40, "height": 16, "angle": 0}
        push = {"left": 0, "right": 180, "top": 105, "bottom": 350, "by": 40}
        response = self.post([text(text="New", replaces=box, push=push)], output.getvalue())
        image = self.shown(response)
        self.assertEqual((image.getpixel((60, 180)), image.getpixel((60, 230))), ((255, 255, 255), (255, 0, 0)))
        self.assertEqual((image.getpixel((110, 180)), image.getpixel((110, 230))), ((255, 255, 255), (0, 0, 0)))
        frame = image.split()[0].point(lambda value: 255 if value < 60 else 0).crop((38, 72, 45, 300)).getbbox()
        self.assertTrue(7 <= frame[1] <= 8 and 117 <= frame[3] <= 120, frame)  # Its lower side moved, its upper side did not.
        page = PdfReader(io.BytesIO(response.data)).pages[0]
        words = pdfium.PdfDocument(response.data)[0].get_textpage()
        for name, height in (("Second", 230), ("Third", 230), ("Foot", 30), ("Beside", 240)):
            self.assertAlmostEqual(words.get_charbox(words.search(name).get_next()[0])[1], height, delta=0.6, msg=name)
        self.assertEqual([round(float(value)) for value in page["/Annots"][0].get_object()["/Rect"]], [50, 160, 70, 180])

    def test_keeps_a_page_number_whose_frame_reaches_into_the_part_that_moves(self):
        content = b"BT /F1 12 Tf 50 300 Td (First) Tj ET q 45 25 60 30 re W n BT /F1 20 Tf 50 30 Td (HH) Tj ET Q 1 0 0 rg 150 25 40 30 re f"
        box, push = {"x": 48, "y": 88, "width": 40, "height": 16, "angle": 0}, {"left": -10000, "right": 10000, "top": 105, "bottom": 350, "by": 40}
        image = self.shown(self.post([text(text="New", replaces=box, push=push)], source_pdf(content=content)))
        self.assertLess(min(image.crop((48, 356, 80, 370)).convert("L").getextrema()), 60)
        self.assertEqual(image.getpixel((170, 350)), (255, 0, 0))

    def test_underlines_markers_and_links_go_with_their_words(self):
        content = b"1 1 0 rg 50 296 30 14 re f 0 g BT /F1 12 Tf 50 300 Td (Words) Tj ET 50 298 30 1 re f 1 0 0 rg 50 290 100 1 re f 0 0 1 RG 50 303 m 80 303 l S"
        writer = PdfWriter(clone_from=io.BytesIO(source_pdf(content=content)))
        rect = lambda *values: DictionaryObject({NameObject("/Subtype"): NameObject("/Link"), NameObject("/Rect"): ArrayObject([FloatObject(value) for value in values])})
        writer.pages[0][NameObject("/Annots")] = ArrayObject([rect(50, 296, 80, 310), rect(10, 10, 20, 20)])
        output = io.BytesIO()
        writer.write(output)
        edit = text(text="New", x=150, y=78, size=12, underline=True, replaces={"x": 48, "y": 88, "width": 40, "height": 16, "angle": 0})
        edit["pieces"][0] |= {"marker": "#00ff00", "strike": True, "spacing": 0.1}
        edit["replaces"] |= {"marks": [{"x": 50, "y": y, "width": 30, "height": height} for y, height in ((90, 14), (101, 1), (97, 0))],
                             "links": [{"at": [65, 97], "areas": [{"x": 150, "y": 85, "width": 20, "height": 12}, {"x": 150, "y": 99, "width": 10, "height": 12}]}]}
        response = self.post([edit], output.getvalue())
        image = self.shown(response)
        self.assertEqual([color for _, color in image.crop((45, 85, 100, 107)).getcolors()], [(255, 255, 255)])  # All of it is gone,
        self.assertEqual(image.getpixel((100, 109)), (255, 0, 0))  # but not a line that is wider than the words.
        self.assertEqual(image.getpixel((160, 79)), (0, 255, 0))
        rects = lambda data: [[round(float(value)) for value in each.get_object()["/Rect"]] for each in PdfReader(io.BytesIO(data)).pages[0]["/Annots"]]
        self.assertEqual(rects(response.data), [[150, 303, 170, 315], [10, 10, 20, 20], [150, 289, 160, 301]])
        edit["replaces"]["links"][0]["areas"] = []
        self.assertEqual(rects(self.post([edit], output.getvalue()).data), [[10, 10, 20, 20]])

    @unittest.skipUnless(fonts.load("arialbd.ttf"), "needs the Arial font")
    def test_arabic_brackets_and_font_names_can_be_read_again(self):
        response = self.post([text(text="\u0641\u0642\u0637 (\u0645\u062b\u0627\u0644)", bold=True)])
        self.assertIn("(\u0645\u062b\u0627\u0644)", pdfium.PdfDocument(response.data)[0].get_textpage().get_text_range())
        names = [str(each.get_object()["/BaseFont"]) for each in PdfReader(io.BytesIO(response.data)).pages[0]["/Resources"]["/Font"].values()]
        self.assertIn("/PKEDIT+Arial-Bold", names)

    def test_uses_the_font_of_the_pdf_itself(self):
        writer = PdfWriter(clone_from=io.BytesIO(source_pdf(content=b"BT /F1 12 Tf 50 300 Td (AB) Tj ET")))
        font = writer.pages[0]["/Resources"]["/Font"]["/F1"]
        font.update({NameObject("/Encoding"): DictionaryObject({NameObject("/Differences"): ArrayObject([NumberObject(65), NameObject("/X"), NameObject("/Y")])}), NameObject("/FirstChar"): NumberObject(65),
                     NameObject("/Widths"): ArrayObject([NumberObject(667), NumberObject(667)])})
        output = io.BytesIO()
        writer.write(output)
        box = {"x": 48, "y": 88, "width": 20, "height": 16, "angle": 0}
        response = self.post([text(text="YX X", own={"at": [54, 97], "codes": [66, 65, None, 65]}, replaces=box)], output.getvalue())
        self.assertEqual(response.status_code, 200, response.json)
        page = PdfReader(io.BytesIO(response.data)).pages[0]
        self.assertIn("YX", page.extract_text())
        self.assertEqual({str(each.get_object()["/BaseFont"]) for each in page["/Resources"]["/Font"].values()}, {"/Helvetica"})
        self.assertIn(b"<4241", page.get_contents().get_data())
        # A letter that is not where the editor says leaves the closest standard font.
        self.assertIn("YX X", PdfReader(io.BytesIO(self.post([text(text="YX X", own={"at": [200, 200], "codes": [66, 65, None, 65]}, replaces=box)], output.getvalue()).data)).pages[0].extract_text())

    def test_changes_words_inside_a_shared_form_on_one_page_only(self):
        writer = PdfWriter(clone_from=io.BytesIO(source_pdf(content=b"q 1 0 0 1 0 50 cm /Fm Do Q")))
        form = DecodedStreamObject()
        form.set_data(b"BT /F1 12 Tf 50 250 Td (Header) Tj ET")
        form.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"), NameObject("/BBox"): ArrayObject([FloatObject(value) for value in (0, 0, 300, 400)]),
                     NameObject("/Resources"): writer.pages[0]["/Resources"]})
        shared = writer._add_object(form)
        for page in writer.pages:
            page["/Resources"][NameObject("/XObject")] = DictionaryObject({NameObject("/Fm"): shared})
        output = io.BytesIO()
        writer.write(output)
        response = self.post([text(text="New", replaces={"x": 48, "y": 88, "width": 50, "height": 16, "angle": 0})], output.getvalue())
        self.assertEqual(response.status_code, 200, response.json)
        first, second = (page.extract_text() for page in PdfReader(io.BytesIO(response.data)).pages)
        self.assertNotIn("Header", first)
        self.assertIn("New", first)
        self.assertIn("Header", second)

    def test_writes_chinese_korean_signs_and_emoji(self):
        if not fonts.load("msyh.ttc") or not fonts.load("malgun.ttf") or not fonts.load("seguisym.ttf"):
            self.skipTest("Needs the fonts of Windows.")
        smile = text("a", y=200)
        smile["pieces"][0].update(text="\U0001f600", emoji=0, width=20)
        lines = ["\u4f60\u597d\uff0c\u4e16\u754c\u3002", "\ud55c\uad6d\uc5b4", "\u2713 \u2610 \u25b3 \u2605"]
        response = self.post([*(text(line, y=20 + 40 * index, bold=index == 0) for index, line in enumerate(lines)), smile], emoji=[picture(color=(255, 0, 0))])
        self.assertGreater(self.shown(response).getpixel((40, 212))[0], 240)
        self.assertLess(self.shown(response).getpixel((40, 212))[1], 30)
        self.assertEqual(PdfReader(io.BytesIO(response.data)).pages[0].extract_text().strip().split("\n"), [*lines, "\U0001f600"])
        self.assertEqual(self.post([smile]).status_code, 400)

    def test_moves_deletes_and_copies_a_picture_of_the_pdf(self):
        for rotation in (0, 90):
            # The picture is drawn inside a cut-out half as wide, over a yellow page, under words.
            first = self.post([{"type": "image", "page": 1, "image": 0, "x": 20, "y": 30, "width": 80, "height": 40, "angle": 0, "opacity": 1}], source_pdf(rotation), [picture()]).data
            writer = PdfWriter(clone_from=io.BytesIO(first))
            page = writer.pages[0]
            stream = DecodedStreamObject()
            stream.set_data(b"q 1 1 0 rg 0 0 300 400 re f Q q " + (b"0 0 300 60" if rotation else b"0 0 60 400") + b" re W n " + page.get_contents().get_data() + b" Q BT /F1 20 Tf 150 200 Td (Stays) Tj ET")
            page[NameObject("/Contents")] = writer._add_object(stream)
            output = io.BytesIO()
            writer.write(output)
            source = {"x": 20, "y": 30, "width": 80, "height": 40}
            item = {"type": "image", "page": 1, "image": -1, "source": source, "x": 100, "y": 200, "width": 160, "height": 80, "angle": 0, "opacity": 1}
            blue, yellow = (0, 0, 255), (255, 255, 0)
            for changes, old, new in (({}, yellow, blue), ({"gone": True}, yellow, yellow), ({"copy": True}, blue, blue)):
                with self.subTest(rotation=rotation, changes=changes):
                    response = self.post([{**item, **changes}], output.getvalue())
                    image = self.shown(response)
                    self.assertEqual([image.getpixel(at) for at in ((30, 50), (140, 240))], [old, new])
                    self.assertEqual(image.getpixel((220, 240)), yellow)  # Still cut to half.
                    self.assertEqual(PdfReader(io.BytesIO(response.data)).pages[0].extract_text().strip(), "Stays")

    def test_fills_in_a_form(self):
        for rotation in (0, 90):
            pdf = form_pdf(rotation)
            place = (lambda x, y: [x, 400 - y]) if not rotation else (lambda x, y: [y, x])
            words = lambda value, at: {**text(value, x=at[0] - 20, y=at[1] - 10, size=10), "page": 9}
            fill = lambda x, y, value: {"type": "field", "page": 1, "at": place(x, y), "value": value, "words": words(value, place(x, y)) if isinstance(value, str) else None}
            response = self.post([fill(130, 370, "Ali"), fill(130, 30, "Ali"), fill(28, 238, True), fill(28, 208, False), fill(68, 208, True), fill(130, 160, "g")], pdf)
            image = self.shown(response)
            fields = PdfReader(io.BytesIO(response.data)).get_fields()
            self.assertEqual({name: field.get("/V") for name, field in fields.items()}, {"name": "Ali", "size": "/Large", "story": None, "code": None, "agree": "/Yes", "color": "g"})
            self.assertEqual([image.getpixel(tuple(map(round, place(*at))))[1] for at in ((28, 238), (28, 208), (68, 208))], [153, 255, 153])
            x, y = map(round, place(130, 370))
            self.assertLess(image.crop((x - 25, y - 8, x + 5, y + 8)).convert("L").getextrema()[0], 100)
            self.assertNotIn("/XFA", PdfReader(io.BytesIO(response.data)).trailer["/Root"]["/AcroForm"])
            self.assertEqual(self.post([fill(130, 100, "Nowhere")], pdf).status_code, 400)

    def test_adds_a_comment(self):
        note = {"type": "note", "page": 1, "x": 50, "y": 60, "width": 20, "height": 20, "angle": 0, "opacity": 1, "color": "#ffe45c", "text": "Check this \u2713"}
        for rotation in (0, 270):
            response = self.post([note], source_pdf(rotation))
            [annotation] = PdfReader(io.BytesIO(response.data)).pages[0]["/Annots"]
            self.assertEqual((annotation.get_object()["/Subtype"], annotation.get_object()["/Contents"]), ("/Text", "Check this \u2713"))
            document = pdfium.PdfDocument(response.data)
            image = document[0].render(may_draw_forms=True).to_pil().convert("RGB")
            document.close()
            self.assertEqual(image.getpixel((66, 64)), (255, 228, 92))
        self.assertEqual(self.post([{**note, "text": " "}]).status_code, 400)

    def test_does_not_pretend_to_change_words_in_a_scan(self):
        unseen = source_pdf(content=b"BT 3 Tr /F1 12 Tf 50 300 Td (Scanned) Tj ET")
        response = self.post([text(replaces={"x": 48, "y": 88, "width": 60, "height": 16, "angle": 0})], unseen)
        self.assertIn("cannot be changed", response.json["error"])

    def test_continues_on_the_next_page_or_a_new_one(self):
        content = b"BT /F1 12 Tf 20 370 Td (Stays) Tj ET BT /F1 12 Tf 20 60 Td (Leaves) Tj ET BT /F1 9 Tf 150 15 Td (7) Tj ET"
        flow = {"page": 1, "take": [{"left": -9999, "right": 9999, "top": 300, "bottom": 370, "by": 10000}], "from": 10328, "at": 20}
        room = {"left": -9999, "right": 9999, "top": 10, "bottom": 370, "by": 40}
        for rotation in (0, 90):
            for insert in (False, True):
                with self.subTest(rotation=rotation, insert=insert):
                    source = PdfWriter(clone_from=io.BytesIO(source_pdf(content=content)))
                    if rotation:  # The same places as shown, on a turned page.
                        for page in source.pages:
                            page.add_transformation((0, 1, -1, 0, 400, 0))
                            page.mediabox.upper_right = page.cropbox.upper_right = (400, 300)
                            page[NameObject("/Rotate")] = NumberObject(rotation)
                    link = DictionaryObject({NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Link"), NameObject("/Rect"): ArrayObject(map(FloatObject, (330, 20, 345, 60) if rotation else (20, 55, 60, 70)))})
                    if not rotation:
                        source.pages[0][NameObject("/Annots")] = ArrayObject([source._add_object(link)])
                    pdf = io.BytesIO()
                    source.write(pdf)
                    response = self.client.post("/api/edit-pdf", data={"file": (io.BytesIO(pdf.getvalue()), "a.pdf"), "edits": json.dumps([text(text="Added", y=10340)]), "flow": json.dumps({**flow, "insert": insert, "room": room})}, content_type="multipart/form-data")
                    self.assertEqual(response.status_code, 200, response.json if response.is_json else "")
                    document = pdfium.PdfDocument(response.data)
                    words = [page.get_textpage().get_text_range().split() for page in document]
                    self.assertEqual([tuple(page.get_size()) for page in document], [(300, 400)] * len(document))
                    document.close()
                    self.assertEqual([sorted(page) for page in words], [["7", "Stays"], ["Added", "Leaves"], ["7", "Leaves", "Stays"]] if insert else [["7", "Stays"], ["7", "Added", "Leaves", "Leaves", "Stays"]])
                    if not rotation:
                        first, second = PdfReader(io.BytesIO(response.data)).pages[:2]
                        self.assertFalse(first.get("/Annots"))
                        self.assertEqual([float(value) for value in second["/Annots"][0].get_object()["/Rect"]], [20, 363, 60, 378])
        self.assertIn("no next page", self.client.post("/api/edit-pdf", data={"file": (io.BytesIO(source_pdf()), "a.pdf"), "edits": json.dumps([rectangle()]), "flow": json.dumps({**flow, "page": 2, "insert": False, "room": room})}, content_type="multipart/form-data").json["error"])
        self.assertEqual(list(storage.TEMP_ROOT.iterdir()), [])

    def test_covers_words_of_a_scan_and_moves_the_rest(self):
        scan = Image.new("RGB", (300, 400), (240, 235, 220))
        scan.paste((0, 0, 0), (50, 100, 110, 112))  # The words to change.
        scan.paste((200, 0, 0), (50, 150, 110, 162))  # What is below them.
        pdf = io.BytesIO()
        scan.save(pdf, "PDF", resolution=72)
        change = text(text="New", x=50, y=95, replaces={"x": 48, "y": 98, "width": 64, "height": 16, "angle": 0}, push={"left": -9999, "right": 9999, "top": 120, "bottom": 400, "by": 30})
        change["replaces"].update(scan=True, paper="#f0ebdc")
        image = self.shown(self.post([change], pdf.getvalue()))
        near = lambda at, color: self.assertLess(max(abs(a - b) for a, b in zip(image.getpixel(at), color)), 25)
        near((105, 106), (240, 235, 220))
        near((80, 156), (240, 235, 220))
        near((80, 186), (200, 0, 0))
        # The old words are gone from the picture itself, and from the file.
        pictures = list(PdfWriter(clone_from=io.BytesIO(self.post([change], pdf.getvalue()).data))._objects)
        pictures = [each.decode_as_image().convert("L") for each in pictures if isinstance(each, DictionaryObject) and each.get("/Subtype") == "/Image"]
        self.assertEqual(len(pictures), 1)
        self.assertGreater(pictures[0].crop((49, 99, 111, 113)).getextrema()[0], 200)

    def test_words_follow_the_direction_of_their_line(self):
        self.assertEqual([run for run, _ in fonts._runs("(\u05d0\u05d1) ab", False)], ["(", "\u05d0\u05d1", ") ab"])
        self.assertEqual([run for run, _ in fonts._runs("\u05d0 (\u05d1) ab", False)][0], "\u05d0 (\u05d1)")

    def test_a_watermark_across_changed_words_stays_whole(self):
        page = source_pdf(content=b"BT /F1 12 Tf 50 300 Td (Old words here) Tj ET BT /F1 40 Tf 0.7 0.7 -0.7 0.7 60 260 Tm (DRAFT) Tj ET")
        words = pdfium.PdfDocument(self.post([text(text="New", x=50, y=80, size=12, replaces={"x": 48, "y": 86, "width": 100, "height": 16, "angle": 0})], page).data)[0].get_textpage().get_text_range()
        self.assertEqual(sorted("".join(words.split())), sorted("DRAFTNew"))

    def test_puts_a_picture_behind_the_words(self):
        blue = {"type": "image", "page": 1, "image": 0, "x": 20, "y": 80, "width": 100, "height": 40, "angle": 0, "opacity": 1}
        page = source_pdf(content=b"1 0 0 rg 40 290 20 20 re f")
        self.assertEqual(self.shown(self.post([blue], page, [picture()])).getpixel((50, 100)), (0, 0, 255))
        image = self.shown(self.post([{**blue, "behind": True}], page, [picture()]))
        self.assertEqual([image.getpixel(at) for at in ((50, 100), (90, 100))], [(255, 0, 0), (0, 0, 255)])

    def test_moves_a_drawing_with_its_words(self):
        page = source_pdf(content=b"1 0 0 rg 40 290 20 20 re f 0 1 0 rg 60 290 20 10 re f BT 0 g /F1 8 Tf 42 280 Td (Label) Tj ET 0 0 1 rg 200 290 20 20 re f BT /F1 12 Tf 40 200 Td (Stays) Tj ET")
        area = {"x": 39, "y": 89, "width": 42, "height": 34, "all": True}
        item = {"type": "image", "page": 1, "image": -1, "source": area, **{**area, "x": 139, "y": 289}, "angle": 0, "opacity": 1}
        for gone in (False, True):
            response = self.post([{**item, "gone": gone}], page)
            image, white = self.shown(response), (255, 255, 255)
            self.assertEqual([image.getpixel(at) for at in ((50, 100), (150, 300), (170, 305), (210, 100))], [white, white if gone else (255, 0, 0), white if gone else (0, 255, 0), (0, 0, 255)])
            words = pdfium.PdfDocument(response.data)[0].get_textpage().get_text_range()
            self.assertEqual(("Label" in words, "Stays" in words), (not gone, True))

    def test_changes_and_deletes_a_comment_of_the_pdf(self):
        note = {"type": "note", "page": 1, "x": 50, "y": 60, "width": 20, "height": 20, "angle": 0, "opacity": 1, "color": "#ffe45c", "text": "First"}
        for rotation in (0, 90):
            writer = PdfWriter(clone_from=io.BytesIO(self.post([note, {**note, "y": 200, "text": "Other"}], source_pdf(rotation)).data))
            first = writer.pages[0]["/Annots"][0]
            answer = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Text"), NameObject("/IRT"): first, NameObject("/Contents"): TextStringObject("Answer"), NameObject("/Rect"): ArrayObject(map(FloatObject, (0, 0, 5, 5)))}))
            writer.pages[0]["/Annots"].append(answer)
            pdf = io.BytesIO()
            writer.write(pdf)
            words = lambda response: [each.get_object()["/Contents"] for each in PdfReader(io.BytesIO(response.data)).pages[0]["/Annots"]]
            change = {**note, "source": {"x": 50, "y": 60, "width": 20, "height": 20}}
            self.assertEqual(words(self.post([{**change, "text": "Second"}], pdf.getvalue())), ["Second", "Other", "Answer"])
            if not rotation:  # PDF.js makes comments without a drawing 22 points large.
                self.assertEqual(words(self.post([{**change, "text": "Third", "source": {"x": 50, "y": 60, "width": 22, "height": 22}}], pdf.getvalue()))[0], "Third")
            deleted = self.post([{**change, "gone": True}], pdf.getvalue())
            self.assertEqual(words(deleted), ["Other"])
            self.assertNotIn(b"Answer", deleted.data)
            self.assertIn("could not be found", self.post([{**change, "gone": True, "source": {**change["source"], "x": 90}}], pdf.getvalue()).json["error"])

    def test_continues_one_column_and_cuts_a_frame_in_two(self):
        # The left column goes on; the right one stays. The frame around the left one is drawn on both pages.
        page = source_pdf(content=b"0.5 g 15 50 100 330 re f 200 100 50 50 re f 0 g BT /F1 12 Tf 20 60 Td (Left) Tj 130 0 Td (Right) Tj ET BT /F1 9 Tf 150 15 Td (7) Tj ET")
        flow = {"page": 1, "insert": True, "take": [{"left": 18, "right": 110, "top": 325, "bottom": 370, "by": 10000}], "from": 10328, "at": 20}
        response = self.client.post("/api/edit-pdf", data={"file": (io.BytesIO(page), "a.pdf"), "edits": json.dumps([text(text="More", y=10340)]), "flow": json.dumps(flow)}, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 200, response.json if response.is_json else "")
        document = pdfium.PdfDocument(response.data)
        self.assertEqual([sorted(document[at].get_textpage().get_text_range().split()) for at in (0, 1)], [["7", "Right"], ["Left", "More"]])
        first, second = (document[at].render().to_pil().convert("L") for at in (0, 1))
        self.assertEqual([first.getpixel((100, y)) for y in (30, 320, 340)], [128, 128, 255])
        self.assertEqual([first.getpixel((225, y)) for y in (240, 275, 310)], [255, 128, 255])  # The next shape stays.
        self.assertEqual([second.getpixel((100, y)) for y in (15, 25, 38, 60)], [255, 128, 128, 255])

    def test_a_new_page_gets_the_header_and_footer(self):
        page = source_pdf(content=b"BT /F1 9 Tf 20 385 Td (Header) Tj ET BT /F1 12 Tf 20 300 Td (Body) Tj ET BT /F1 9 Tf 150 12 Td (Page 7) Tj ET")
        flow = {"page": 1, "insert": True, "take": [{"left": -9999, "right": 9999, "top": 60, "bottom": 370, "by": 10000}], "from": 10060, "at": 30, "keep": {"top": 25, "bottom": 370}}
        send = lambda flow: self.client.post("/api/edit-pdf", data={"file": (io.BytesIO(page), "a.pdf"), "edits": json.dumps([rectangle()]), "flow": json.dumps(flow)}, content_type="multipart/form-data")
        pages = [each.get_textpage().get_text_range().split() for each in list(pdfium.PdfDocument(send(flow).data))[:2]]
        self.assertEqual([sorted(each) for each in pages], [["7", "Header", "Page"], ["7", "Body", "Header", "Page"]])
        self.assertEqual(send({**flow, "keep": {"top": "x"}}).status_code, 400)

    def test_a_page_number_stays_on_top_when_the_page_is_too_full(self):
        page = source_pdf(content=b"BT /F1 12 Tf 20 370 Td (Old) Tj ET 0.8 g 20 60 200 60 re f 0 g BT /F1 9 Tf 150 15 Td (7) Tj ET")
        push = {"left": -9999, "right": 9999, "top": 40, "bottom": 370, "filled": 340, "by": 50}
        image = self.shown(self.post([text(text="New", x=20, y=15, size=12, replaces={"x": 18, "y": 18, "width": 40, "height": 16, "angle": 0}, push=push)], page)).convert("L")
        self.assertLess(image.crop((148, 376, 158, 387)).getextrema()[0], 100)

    def test_uses_the_whole_font_when_this_computer_has_it(self):
        if fonts.load("calibri.ttf") is None:
            self.skipTest("needs Calibri")
        change = text(text="Hello")
        change["pieces"][0]["face"] = "calibri"
        self.assertEqual([str(each.get_object()["/BaseFont"]) for each in PdfReader(io.BytesIO(self.post([change]).data)).pages[0]["/Resources"]["/Font"].values() if "PKEDIT" in str(each.get_object()["/BaseFont"])], ["/PKEDIT+Calibri"])
        change["pieces"][0]["face"] = "../secret"
        self.assertEqual(self.post([change]).status_code, 400)

    def test_reads_a_scan_in_place(self):
        send = lambda pdf, page="1": self.client.post("/api/edit-pdf/scan", data={"file": (io.BytesIO(pdf), "a.pdf"), "page": page}, content_type="multipart/form-data")
        with patch("app.features.pdf_to_word.ocr.available", return_value=False):
            self.assertIn("Tesseract", send(source_pdf()).json["error"])
        if not ocr.available():
            self.skipTest("Tesseract is not installed")
        self.assertIn("from 1 to 2", send(source_pdf(), "3").json["error"])
        self.assertEqual(send(b"%PDF-broken").status_code, 400)
        self.assertEqual(send(source_pdf()).json["lines"], [])
        found = send(source_pdf(content=b"BT /F1 16 Tf 40 300 Td (The quick brown fox jumps) Tj ET")).json
        scale = 300 / found["width"]
        [line] = found["lines"]
        self.assertEqual(" ".join(word["text"] for word in line["words"]), "The quick brown fox jumps")
        self.assertAlmostEqual(line["words"][0]["left"] * scale, 40, delta=2)
        self.assertAlmostEqual(line["base"] * scale, 100, delta=2)
        self.assertAlmostEqual(line["size"] * scale, 16, delta=2)
        rows = b"".join(b"BT /F1 12 Tf 30 %d Td (The quick brown fox jumps over the lazy dog) Tj ET " % y for y in range(40, 380, 16))
        self.assertIn("Rotate PDF", send(source_pdf(90, content=rows)).json["error"])
        self.assertEqual(list(storage.TEMP_ROOT.iterdir()), [])

    def test_accepts_long_pen_drawings(self):
        stroke = {"type": "pen", "page": 1, "points": [[index % 300 + 0.25, index % 400 + 0.25] for index in range(45_000)], "opacity": 1, "color": "#000000", "line": 1}
        self.assertGreater(len(json.dumps([stroke])), 500_000)
        self.assertEqual(self.post([stroke]).status_code, 200)

    def test_rejects_bad_input_and_leaves_no_files(self):
        for edits, message in (
            ("nonsense", "malformed"), ([], "at least one"), ([{"type": "script", "page": 1}], "malformed"), ([rectangle(page=3)], "from 1 to 2"),
            ([rectangle(page=True)], "from 1 to 2"), ([rectangle(x=float("nan"))], "invalid position"), ([rectangle(width=-5)], "invalid position"), ([rectangle(fill="red")], "invalid color"),
            ([rectangle(fill=None)], "line or fill"), ([rectangle()] * 501, "no more than 500"), ([text(text="  ")], "characters in each text"),
            ([text(text="ไทย")], "not in PageKit's fonts"), ([text(own={"at": [1, 2], "codes": [1]})], "malformed"), ([text(text="a\x00b")], "cannot be added"),
            ([text(replaces="all")], "malformed"), ([{**text(), "pieces": [5]}], "malformed"), ([text(replaces={"x": 1, "y": 1, "width": 5, "height": 5, "angle": 0})], "cannot be changed"), ([text(font="comic")], "Helvetica"), ([{"type": "image", **{key: value for key, value in rectangle().items() if key != "type"}, "image": 0}], "missing"),
            ([{"type": "line", "page": 1, "points": [[1, 2]], "opacity": 1, "color": "#000000", "line": 1}], "line is malformed"),
        ):
            with self.subTest(message=message):
                response = self.post(edits)
                self.assertEqual(response.status_code, 400)
                self.assertIn(message, response.json["error"])
        item = {"type": "image", "page": 1, "x": 0, "y": 0, "width": 20, "height": 40, "angle": 0, "opacity": 1, "image": 0}
        self.assertIn("PNG or JPG", self.post([item], images=[b"GIF89a"]).json["error"])
        self.assertIn("cannot be read", self.post([item], images=[b"\x89PNG\r\n\x1a\nbroken"]).json["error"])
        self.assertIn("password protected", self.post([rectangle()], source_pdf(password="secret")).json["error"])
        self.assertIn("cannot be read", self.post([rectangle()], b"%PDF-broken").json["error"])
        self.assertIn("not a valid PDF", self.post([rectangle()], b"hello").json["error"])
        self.assertIn("25 MB", self.post([rectangle()], b"%PDF-" + bytes(25 * 1024 * 1024)).json["error"])
        self.assertEqual(list(storage.TEMP_ROOT.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
