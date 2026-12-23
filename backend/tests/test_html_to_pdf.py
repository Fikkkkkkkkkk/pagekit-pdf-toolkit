import socket
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from pypdf import PdfReader

from app import create_app
from app.features.html_to_pdf import gate, processing
from app.features.html_to_pdf.browser import find_browser
from app.features.html_to_pdf.validation import read_options
from app.shared.progress import ProgressCancelled, ProgressReporter
from app.shared import storage
from app.shared.storage import request_directory


class ConvertCase(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        patcher = patch.object(storage, "TEMP_ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def convert(self, html=None, name="page.html", **form):
        if html is not None:
            form["file"] = (BytesIO(html if isinstance(html, bytes) else html.encode()), name)
        return self.client.post("/api/html-to-pdf", data=form)


class HtmlToPdfTests(ConvertCase):
    def test_only_public_addresses_are_let_through(self):
        for address in ("127.0.0.1", "10.0.0.1", "192.168.1.1", "172.16.0.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1", "255.255.255.255",
                        "::1", "::", "fe80::1%4", "fd00::1", "ff02::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::"):
            self.assertFalse(gate.is_public(address), address)
        for address in ("93.184.216.34", "2606:4700::1111", "::ffff:93.184.216.34", "64:ff9b::5db8:d822"):
            self.assertTrue(gate.is_public(address), address)

    def test_a_name_with_any_private_address_and_other_ports_are_refused(self):
        found = [(2, 1, 6, "", ("93.184.216.34", 80)), (2, 1, 6, "", ("127.0.0.1", 80))]
        with patch.object(gate.socket, "getaddrinfo", return_value=found), patch.object(gate.socket, "create_connection") as opened:
            for port in (80, 22):
                with self.assertRaises(OSError):
                    gate.connect("example.com", port)
        opened.assert_not_called()

    def test_rejects_bad_input_without_starting_the_browser(self):
        page = "<p>Hello</p>"
        cases = [
            (self.convert(), "Enter one web address"), (self.convert(page, url="https://example.com"), "Enter one web address"),
            (self.convert(url="file:///C:/secret.txt"), "Enter the address"), (self.convert(url="javascript:alert(1)"), "Enter the address"),
            (self.convert(url="https://user:pass@example.com"), "Enter the address"), (self.convert(url="https://exa mple.com"), "Enter the address"),
            (self.convert(url="https://example.com/" + "a" * 2000), "Enter the address"),
            (self.convert(page, "page.txt"), ".html"), (self.convert(" "), "empty"), (self.convert(b"PK\0\1"), "not an HTML file"),
            (self.convert(page, width="5"), "page options"), (self.convert(page, size="b9"), "page options"), (self.convert(page, direction="up"), "page options"),
        ]
        with patch.object(processing, "Browser", side_effect=AssertionError("started")):
            for response, message in cases:
                self.assertEqual(response.status_code, 400)
                self.assertIn(message, response.json["error"])

    def test_says_when_chrome_is_missing_or_the_file_is_too_large(self):
        with patch.object(processing, "find_browser", return_value=None):
            self.assertIn("Chrome is missing", self.convert("<p>Hello</p>").json["error"])
        self.assertEqual(self.convert(b"a" * (101 * 1024 * 1024 + 1)).status_code, 413)


@unittest.skipUnless(find_browser(), "Chrome is not installed")
class HtmlToPdfBrowserTests(ConvertCase):
    def test_converts_a_file_and_keeps_links_and_letters(self):
        response = self.convert("<a href='https://example.com/a'>Café link</a> <a href='#there'>Jump</a><p id=there style='break-before:page;padding-top:300px'>Second</p><script>alert(1)</script>", size="letter", direction="landscape")
        self.assertEqual(response.status_code, 200, response.json if response.is_json else "")
        self.assertIn("PageKit-webpage-", response.headers["Content-Disposition"])
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        pages = PdfReader(BytesIO(response.data)).pages
        self.assertEqual(len(pages), 2)
        self.assertAlmostEqual(float(pages[0].mediabox.width), 792, delta=2)
        self.assertAlmostEqual(float(pages[0].mediabox.height), 612, delta=2)
        self.assertIn("Café link", pages[0].extract_text())
        link = pages[0]["/Annots"][0].get_object()
        self.assertEqual(link["/A"]["/URI"], "https://example.com/a")
        self.assertLess(float(link["/Rect"][2]), 200)  # It shrank along with the page.
        places = [place.get_object() for place in PdfReader(BytesIO(response.data)).trailer["/Root"]["/Dests"].values()]
        self.assertTrue(places and all(0 < float(place[3]) <= 613 for place in places), places)
        self.assertFalse(list(self.root.glob("request-*")))

    def test_one_long_page(self):
        response = self.convert("<p>line</p>" * 120 + "<p style='break-before:page'>end</p>", long="yes", margin="none", width="768")
        pages = PdfReader(BytesIO(response.data)).pages
        self.assertEqual(len(pages), 1)
        self.assertGreater(float(pages[0].mediabox.height), 2000)
        self.assertIn("end", pages[0].extract_text())

    def test_a_page_cannot_reach_the_server_or_its_files(self):
        door = socket.create_server(("127.0.0.1", 0))
        reached = []

        def listen():
            try:
                while True:
                    reached.append(door.accept())
            except OSError:
                pass

        Thread(target=listen, daemon=True).start()
        secret = self.root / "secret.txt"
        secret.write_text("TOPSECRET")
        there = f"127.0.0.1:{door.getsockname()[1]}"
        html = f"""<p id=o>start</p><img src="http://{there}/a"><iframe src="http://{there}/b"></iframe><iframe src="{secret.as_uri()}"></iframe>
        <script>new WebSocket("ws://{there}/c"); fetch("http://{there}/d").then(() => o.textContent = "REACHED", () => o.textContent = "blocked")</script>"""
        with patch.object(gate, "PORTS", (80, 443, door.getsockname()[1])):
            text = PdfReader(BytesIO(self.convert(html).data)).pages[0].extract_text()
        door.close()
        self.assertEqual(reached, [])
        self.assertIn("blocked", text)
        self.assertNotIn("TOPSECRET", text)

    def test_private_address_and_cancelling(self):
        response = self.convert(url="http://127.0.0.1/")
        self.assertEqual(response.status_code, 400)
        self.assertIn("could not be opened", response.json["error"])

        class Stopping(ProgressReporter):
            def advance(self, phase):
                super().advance(phase)
                self.cancelled.set()

        with self.assertRaises(ProgressCancelled), request_directory() as folder:
            processing.convert_page(None, b"<p>Hello</p>", folder, read_options({}), Stopping())
        self.assertFalse(list(self.root.glob("request-*")))
        self.assertTrue(processing._running.acquire(blocking=False))
        processing._running.release()


if __name__ == "__main__":
    unittest.main()
