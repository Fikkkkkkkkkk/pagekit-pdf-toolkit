"""Opens a web page in Chrome on the server and prints it."""

import base64
import time
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from pypdf.generic import ArrayObject, DecodedStreamObject, FloatObject, NameObject, RectangleObject

from ...shared.progress import ProgressReporter
from .browser import Browser, BrowserError, find_browser
from .gate import UPLOAD_HOST, Gate
from .validation import HtmlConversionError, PageOptions

TIMEOUT_SECONDS = 90
LOAD_SECONDS = 25  # Some pages never finish loading. What is there by then gets printed.
MAX_AT_ONCE = 2  # Chrome needs a few hundred MB of memory for each page.
MAX_OUTPUT = 100 * 1024 * 1024
LONGEST = 14390  # A PDF page can be 14400 points long. Chrome rounds up a little.
_running = BoundedSemaphore(MAX_AT_ONCE)

# Scrolls through the page, because many pages load pictures only when they come into view.
SETTLE = """(async () => {
  const wait = time => new Promise(done => setTimeout(done, time)), root = document.scrollingElement || document.documentElement
  for (let y = 0; y < Math.min(root.scrollHeight, 40000); y += 700) { scrollTo(0, y); await wait(40) }
  scrollTo(0, 0)
  await Promise.race([Promise.all([document.fonts.ready, ...[...document.images].filter(image => !image.complete).map(image => new Promise(done => { image.onload = image.onerror = done }))]), wait(5000)])
  await wait(400)
})()"""
# Print repeats what stays in place on the screen, such as a menu bar, over the text of every page.
UNPIN = """for (const item of document.querySelectorAll('body *')) if (getComputedStyle(item).position === 'fixed') item.style.setProperty('position', 'absolute', 'important')"""
ONE_PAGE = """{ const sheet = new CSSStyleSheet(); sheet.replaceSync('*{break-before:auto!important;break-after:auto!important;break-inside:auto!important}'); document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet] }"""


def _open(browser: Browser, address: str, own_file: bool) -> None:
    if browser.call("Page.navigate", url=address).get("errorText"):
        raise HtmlConversionError("This page could not be opened. Check the address. PageKit opens only public web pages that need no sign-in.")
    end = time.monotonic() + LOAD_SECONDS
    for attempt in range(3):
        try:
            while browser.run("document.readyState") != "complete" and time.monotonic() < end:
                time.sleep(0.1)
            kind, status = browser.run("[document.contentType, performance.getEntriesByType('navigation')[0]?.responseStatus || 200]")
            if kind == "application/pdf":
                raise HtmlConversionError("This address is already a PDF. Open it and save it from your browser.")
            if status >= 400 and not own_file:
                raise HtmlConversionError(f"The website did not give the page to PageKit (error {status}). It may be gone, need a sign-in, or refuse automatic visitors.")
            browser.run(SETTLE)
            return
        except BrowserError:  # The page went on to another one meanwhile.
            if attempt == 2:
                raise
            time.sleep(0.5)


def _print(browser: Browser, options: PageOptions) -> bytes:
    """Prints on paper that is as large as the screen was wide. Chrome's own scaling cuts right-to-left pages off."""
    paper_width, paper_height = options.paper
    grow = options.width / 96 / (paper_width - 2 * options.margin)
    height, tries = paper_height * grow, 1
    browser.run(UNPIN)
    if options.long:
        browser.run(ONE_PAGE)
        height = max(browser.run("Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0)"), 96) / 96 + 2 * options.margin * grow + 0.05
        tries = 4
    limit = LONGEST / 72 * grow
    for left in reversed(range(tries)):
        height = min(height, limit) if options.long else height
        data = base64.b64decode(browser.call("Page.printToPDF", printBackground=True, paperWidth=paper_width * grow, paperHeight=height,
                                             **{f"margin{side}": options.margin * grow for side in ("Top", "Bottom", "Left", "Right")})["data"])
        # On paper a page can come out a little longer than on the screen.
        if not left or height >= limit or len(PdfReader(BytesIO(data)).pages) == 1:
            break
        height *= 1.06
    return data


def _shrink(data: bytes, scale: float) -> bytes:
    writer = PdfWriter(clone_from=BytesIO(data))
    start, end = DecodedStreamObject(), DecodedStreamObject()
    start.set_data(f"q {scale:.6f} 0 0 {scale:.6f} 0 0 cm\n".encode())
    end.set_data(b"\nQ")
    start, end = writer._add_object(start), writer._add_object(end)

    def smaller(numbers) -> list[FloatObject]:
        return [FloatObject(round(float(number) * scale, 3)) for number in numbers]

    def move(target) -> None:
        """A place inside the document: [page, /XYZ, left, top, zoom]."""
        target = target.get_object()
        if isinstance(target, ArrayObject) and len(target) > 3 and target[1] == "/XYZ":
            for index in (2, 3):
                if isinstance(target[index], (int, float)):
                    target[index] = smaller([target[index]])[0]

    for page in writer.pages:
        content = page.get("/Contents")
        if content is not None:
            parts = content.get_object()
            page[NameObject("/Contents")] = ArrayObject([start, *(parts if isinstance(parts, ArrayObject) else [page.raw_get("/Contents")]), end])
        for box in ("/MediaBox", "/CropBox", "/TrimBox", "/BleedBox", "/ArtBox"):
            if box in page:
                page[NameObject(box)] = RectangleObject(smaller(page[box]))
        for note in page["/Annots"] if "/Annots" in page else ():
            note = note.get_object()
            for key in ("/Rect", "/QuadPoints"):
                if key in note:
                    note[NameObject(key)] = ArrayObject(smaller(note[key]))
            if "/Dest" in note:
                move(note["/Dest"])
    if "/Dests" in writer.root_object:
        for target in writer.root_object["/Dests"].values():
            move(target)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def convert_page(address: str | None, upload: bytes | None, directory: Path, options: PageOptions, progress: ProgressReporter | None = None) -> BytesIO:
    program = find_browser()
    if program is None:
        raise HtmlConversionError("HTML to PDF is not set up on this server: Chrome is missing.")
    if progress:
        progress.start(4, "Waiting for another page to finish")
    while not _running.acquire(timeout=0.2):
        if progress:
            progress.check()
    gate = browser = None
    try:
        end = time.monotonic() + TIMEOUT_SECONDS

        def check() -> None:
            if progress:
                progress.check()
            if time.monotonic() > end:
                raise HtmlConversionError("This page took too long. Try again, or try a smaller page.")

        def step(phase: str) -> None:
            if progress:
                progress.advance(phase)

        gate = Gate(upload)
        browser = Browser(program, directory, gate.port, check)
        step("Loading the page")
        browser.call("Emulation.setDeviceMetricsOverride", width=options.width, height=900, deviceScaleFactor=1, mobile=options.width < 1000)
        browser.call("Emulation.setEmulatedMedia", media="screen")
        _open(browser, address or f"http://{UPLOAD_HOST}/", upload is not None)
        step("Making the PDF")
        data = _print(browser, options)
        if len(data) > MAX_OUTPUT:
            raise HtmlConversionError("The PDF would be larger than 100 MB. Try a smaller page.")
        step("Checking the PDF")
    except BrowserError as exc:
        raise HtmlConversionError("This page could not be converted. Try again in a moment.") from exc
    finally:
        try:
            if browser:
                browser.close()
            if gate:
                gate.close()
        finally:
            _running.release()
    try:
        result = _shrink(data, (options.paper[0] - 2 * options.margin) * 96 / options.width)
    except (PyPdfError, ValueError, KeyError) as exc:
        raise HtmlConversionError("This page could not be converted. Try again in a moment.") from exc
    if progress:
        progress.advance("Checking the PDF")
    return BytesIO(result)
