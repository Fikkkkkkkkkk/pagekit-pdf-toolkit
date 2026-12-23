"""Checks what the visitor sends to HTML to PDF."""

from dataclasses import dataclass
from urllib.parse import urlsplit

MAX_BYTES = 25 * 1024 * 1024
MAX_ADDRESS = 2000
WIDTHS = (1200, 1920, 1440, 768, 320)
PAPER = {"a4": (8.27, 11.69), "a3": (11.69, 16.54), "a5": (5.83, 8.27), "letter": (8.5, 11)}  # inches
MARGINS = {"none": 0, "small": 0.4, "big": 1}


class HtmlConversionError(ValueError):
    """A problem that is safe to show to the visitor."""


@dataclass(frozen=True)
class PageOptions:
    width: int
    paper: tuple[float, float]
    margin: float
    long: bool


def read_options(form) -> PageOptions:
    try:
        width = int(form.get("width", "1200"))
        paper = PAPER[form.get("size", "a4")]
        margin = MARGINS[form.get("margin", "small")]
    except (ValueError, KeyError) as exc:
        raise HtmlConversionError("Choose one of the listed page options.") from exc
    direction, long = form.get("direction", "portrait"), form.get("long", "no")
    if width not in WIDTHS or direction not in ("portrait", "landscape") or long not in ("yes", "no"):
        raise HtmlConversionError("Choose one of the listed page options.")
    return PageOptions(width, paper if direction == "portrait" else paper[::-1], margin, long == "yes")


def read_address(text: str) -> str:
    address = text.strip()
    if "://" not in address:
        address = f"https://{address}"
    try:
        parts = urlsplit(address)
        parts.port  # Raises an error when it is not a number.
        valid = parts.scheme.lower() in ("http", "https") and parts.hostname and parts.username is None and parts.password is None
    except ValueError:
        valid = False
    if not valid or len(address) > MAX_ADDRESS or any(ord(letter) < 33 for letter in address):
        raise HtmlConversionError("Enter the address of a web page, such as https://example.com.")
    return address


def read_html(upload) -> bytes:
    if not (upload.filename or "").lower().endswith((".html", ".htm")):
        raise HtmlConversionError("Choose an HTML file with a .html or .htm extension.")
    data = upload.stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HtmlConversionError("The HTML file is too large. Choose a file up to 25 MB.")
    if not data.strip():
        raise HtmlConversionError("The HTML file is empty.")
    if b"\0" in data and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise HtmlConversionError("This is not an HTML file. Choose a web page saved as HTML.")
    return data
