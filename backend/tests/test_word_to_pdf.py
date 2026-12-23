import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from pathlib import Path
from threading import Thread, Timer
from unittest.mock import patch

from docx import Document
from PIL import Image
from pypdf import PdfReader

from app import create_app
from app.features.word_to_pdf.routes import WORD
from app.shared import storage
from app.shared.office import office, processing, validation
from app.shared.office.office import find_office

RELATION = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def word_file(build=None) -> bytes:
    document = Document()
    document.add_paragraph("Hello from Word")
    if build:
        build(document)
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def rewrite(data: bytes, change) -> bytes:
    """The same Word file with its parts, a dict of name and bytes, changed by hand."""
    with zipfile.ZipFile(BytesIO(data)) as source:
        parts = {name: source.read(name) for name in source.namelist()}
    change(parts)
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for name, content in parts.items():
            target.writestr(name, content)
    return output.getvalue()


class WordToPdfCase(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()  # Not the folder of a PageKit that is running.
        self.addCleanup(root.cleanup)
        own = patch.object(storage, "TEMP_ROOT", Path(root.name) / "word_to_pdf")
        own.start()
        self.addCleanup(own.stop)
        self.client = create_app().test_client()

    def post(self, data, name="notes.docx", headers=None):
        return self.client.post("/api/word-to-pdf", data={"file": (BytesIO(data), name)}, headers=headers)

    def assert_nothing_left(self):
        self.assertEqual(list(storage.TEMP_ROOT.glob("request-*")) if storage.TEMP_ROOT.exists() else [], [])

    def assert_refused(self, data, words, name="notes.docx"):
        response = self.post(data, name)
        self.assertEqual(response.status_code, 400)
        self.assertIn(words, response.get_json()["error"])
        self.assert_nothing_left()


class WordToPdfTests(WordToPdfCase):
    def test_refuses_files_that_are_not_word_files(self):
        self.assert_refused(word_file(), ".docx extension", "notes.pdf")
        self.assert_refused(b"", "empty")
        self.assert_refused(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"x" * 600, "password")
        with patch.object(processing, "find_office", return_value="soffice"):
            self.assert_refused(b"not a zip", "damaged")
            self.assert_refused(word_file()[:-400], "damaged")
            self.assert_refused(rewrite(word_file(), lambda parts: parts.pop("[Content_Types].xml")), "damaged")
        with patch.object(validation, "MAX_FILE_BYTES", 100):
            self.assert_refused(word_file(), "25 MB")
        self.assertEqual(self.client.post("/api/word-to-pdf", data={}).status_code, 400)

    def test_refuses_a_file_that_unpacks_to_far_more(self):
        with patch.object(processing, "find_office", return_value="soffice"), patch.object(validation, "MAX_PART_BYTES", 1_000_000):
            self.assert_refused(rewrite(word_file(), lambda parts: parts.update({"word/media/big.bin": bytes(2_000_000)})), "once it is unpacked")

    def test_files_inside_the_file_are_not_passed_on(self):
        def chunk(parts):
            parts["word/document.xml"] = parts["word/document.xml"].replace(b"<w:sectPr", b'<w:altChunk r:id="a"/><w:sectPr', 1)
        with patch.object(processing, "find_office", return_value="soffice"):
            self.assert_refused(rewrite(word_file(), chunk), "another file inside")
        inside = {"word/embeddings/a.bin": b"anything", "word/media/a.png": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1ole", "word/b.dat": word_file(), "word/media/b.png": b"\x89PNG"}
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "a", Path(folder) / "b"
            source.write_bytes(rewrite(word_file(), lambda parts: parts.update(inside)))
            validation.clean_document(source, target, WORD)
            with zipfile.ZipFile(target) as cleaned:
                self.assertEqual([len(cleaned.read(name)) for name in inside], [0, 0, 0, 4])

    def test_links_to_other_places_are_taken_out_and_clickable_ones_kept(self):
        def links(*entries):
            return b"".join(f'<Relationship Id="a" Type="{RELATION}/{kind}" Target="{target}"{mode}/>'.encode() for kind, target, mode in entries)

        outside = ' TargetMode="External"'
        cleaned = validation._without_links("word/_rels/document.xml.rels", links(
            ("image", "http://10.0.0.1/a.png", outside), ("image", "file:///etc/passwd", ""), ("attachedTemplate", "//server/share/t.dotm", outside), ("oleObject", "other.xlsx", outside)))
        self.assertEqual(cleaned.count(b'Target="about:blank"'), 4)
        for kept in (links(("hyperlink", "https://example.com/", outside)), links(("image", "media/image1.png", ""), ("styles", "/word/styles.xml", ""))):
            self.assertEqual(validation._without_links("word/_rels/document.xml.rels", kept), kept)

    def test_says_so_when_libreoffice_is_missing(self):
        with patch.object(processing, "find_office", return_value=None):
            self.assert_refused(word_file(), "LibreOffice is missing")

    def test_too_large_request(self):
        self.client.application.config["MAX_CONTENT_LENGTH"] = 100
        response = self.post(word_file())
        self.assertEqual(response.status_code, 413)
        self.assertIn("Word file", response.get_json()["error"])

    def test_abandoned_folder_is_removed(self):
        folder = storage.TEMP_ROOT / "request-old"
        folder.mkdir(parents=True)
        storage.cleanup_stale_requests(time.time() + storage.RETENTION_SECONDS + 1)
        self.assertFalse(folder.exists())


@unittest.skipUnless(find_office(), "LibreOffice is not installed")
class ConversionTests(WordToPdfCase):
    def tearDown(self):
        office.close_spare()
        self.assert_nothing_left()

    def test_converts_text_pages_and_links(self):
        def build(document):
            document.add_page_break()
            paragraph = document.add_paragraph("Second page")
            link = paragraph.part.relate_to("https://example.com/", f"{RELATION}/hyperlink", is_external=True)
            element = paragraph._p.makeelement("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}hyperlink", {f"{{{RELATION}}}id": link})
            element.append(paragraph.runs[0]._r)
            paragraph._p.append(element)

        progress_id = self.client.post("/api/progress").get_json()["id"]
        response = self.post(word_file(build), headers={"X-PageKit-Progress-ID": progress_id})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertRegex(response.headers["Content-Disposition"], r"PageKit-converted-\w+\.pdf")
        pages = PdfReader(BytesIO(response.data)).pages
        self.assertEqual(len(pages), 2)
        self.assertIn("Hello from Word", pages[0].extract_text())
        self.assertIn("https://example.com/", [note.get_object()["/A"]["/URI"] for note in pages[1]["/Annots"]])
        progress = self.client.get(f"/api/progress/{progress_id}").get_json()
        self.assertEqual((progress["completed"], progress["total"]), (3, 3))

    def test_never_opens_other_files_or_web_addresses(self):
        asked = []

        class Listener(BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                self.send_error(404)
            do_HEAD = do_OPTIONS = do_PROPFIND = do_GET

            def log_message(self, *_):
                pass

        server = HTTPServer(("127.0.0.1", 0), Listener)
        Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{server.server_port}"
        secret = storage.TEMP_ROOT.parent / "word-to-pdf-secret.png"
        secret.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (40, 40), "red").save(secret)
        picture = BytesIO()
        Image.new("RGB", (40, 40), "blue").save(picture, "PNG")
        field = '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> {} </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>old</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'

        def change(parts):
            links = "word/_rels/document.xml.rels"
            image = next(name for name in parts if name.startswith("word/media/"))
            for number, target in enumerate((f"{address}/picture.png", secret.as_uri())):
                parts[links] = parts[links].replace(b"</Relationships>", f'<Relationship Id="out{number}" Type="{RELATION}/image" Target="{target}" TargetMode="External"/></Relationships>'.encode())
            parts[links] = parts[links].replace(b"</Relationships>", (
                f'<Relationship Id="tpl" Type="{RELATION}/attachedTemplate" Target="{address}/template.dotm" TargetMode="External"/></Relationships>').encode())
            body = parts["word/document.xml"]
            drawing = body[body.index(b"<w:drawing>"):body.index(b"</w:drawing>") + 12]
            used = drawing[drawing.index(b'r:embed="'):].split(b'"')[1]
            extra = b"".join(b"<w:p><w:r>" + drawing.replace(b'r:embed="' + used + b'"', b'r:link="out%d"' % number) + b"</w:r></w:p>" for number in range(2))
            extra += "".join(field.format(text) for text in (
                f'INCLUDEPICTURE "{address}/field.png" \\d', f'INCLUDEPICTURE "{secret.as_posix()}" \\d', f'INCLUDETEXT "{address}/text.docx"',
                f'DDEAUTO soffice "{secret.as_posix()}" "A1"', f'LINK Word.Document.12 "{address}/link.docx" "" \\a')).encode()
            at = body.rindex(b"<w:sectPr")
            parts["word/document.xml"] = body[:at] + extra + body[at:]
            self.assertTrue(image)

        try:
            response = self.post(rewrite(word_file(lambda document: document.add_picture(picture)), change))
        finally:
            server.shutdown()
            server.server_close()
            secret.unlink()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(asked, [])
        colours = {image.image.convert("RGB").getpixel((5, 5)) for page in PdfReader(BytesIO(response.data)).pages for image in page.images}
        self.assertTrue(any(blue > 200 > red for red, _, blue in colours))
        self.assertFalse(any(red > 200 > blue for red, _, blue in colours), "a file of the server is in the PDF")

    def test_cancel_and_time_limit_stop_libreoffice(self):
        used = []
        take = processing.take

        def remember(program):
            used.append(take(program))
            return used[-1]

        progress_id = self.client.post("/api/progress").get_json()["id"]
        other = self.client.application.test_client()
        with patch.object(processing, "take", side_effect=remember):
            Timer(1, lambda: other.delete(f"/api/progress/{progress_id}")).start()
            self.assertEqual(self.post(word_file(), headers={"X-PageKit-Progress-ID": progress_id}).status_code, 409)
            with patch.object(processing, "TIMEOUT_SECONDS", 0.3):
                response = self.post(word_file())
            self.assertIn("too long", response.get_json()["error"])
        self.assertEqual(len(used), 2)
        self.assertFalse(any(item.thread.is_alive() for item in used))

    def test_opens_one_ahead_uses_it_once_and_closes_it_when_idle(self):
        self.assertEqual(self.client.post("/api/word-to-pdf/prepare").status_code, 204)
        first = office._spare
        self.client.post("/api/word-to-pdf/prepare")
        self.assertIs(office._spare, first)
        self.assertEqual(self.post(word_file()).status_code, 200)
        self.assertFalse(first.thread.is_alive())
        second = office._spare
        self.assertIsNot(second, first)
        second.expires = 0
        second.thread.join(10)
        self.assertFalse(second.thread.is_alive())
        self.assertIsNone(office._spare)

    def test_a_libreoffice_that_stopped_is_not_handed_out(self):
        with patch.object(office, "find_office", return_value=sys.executable):  # Ends at once: it does not know the options.
            office.prepare()
        broken = office._spare
        if broken:
            broken.thread.join(20)
        self.assertIsNone(office._spare)


class KeeperTests(unittest.TestCase):
    def test_ends_the_program_when_the_server_is_gone(self):
        keeper = subprocess.Popen([sys.executable, "-I", str(office.KEEPER), sys.executable, "-c", "import time; time.sleep(60)"], stdin=subprocess.PIPE)
        time.sleep(1)
        self.assertIsNone(keeper.poll())
        keeper.stdin.close()
        keeper.wait(10)


if __name__ == "__main__":
    unittest.main()
