"""Colour information that PDF/A asks for: what RGB means, and what CMYK means."""

import struct
from functools import lru_cache
from io import BytesIO

import pypdfium2 as pdfium
from PIL import Image, ImageCms
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

STEPS = 9


@lru_cache(maxsize=1)
def srgb_profile() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def _cmyk_on_screen() -> Image.Image:
    """Every mix of the four inks in even steps, as PDFium shows it: 81 × 81 pixels."""
    writer = PdfWriter()
    page = writer.add_blank_page(STEPS * STEPS, STEPS * STEPS)
    content = DecodedStreamObject()
    content.set_data(b"\n".join(b"%.4f %.4f %.4f %.4f k %d %d 1 1 re f" % (*(ink / (STEPS - 1) for ink in (c, m, y, k)), y * STEPS + k, c * STEPS + m)
                                for c in range(STEPS) for m in range(STEPS) for y in range(STEPS) for k in range(STEPS)))
    page[NameObject("/Contents")] = writer._add_object(content)
    data = BytesIO()
    writer.write(data)
    document = pdfium.PdfDocument(data.getvalue())
    try:
        return document[0].render(scale=1).to_pil().convert("RGB").transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    finally:
        document.close()


@lru_cache(maxsize=1)
def cmyk_profile() -> bytes:
    """An ICC profile that gives CMYK the look it has in PDFium, so that a file does not change its colours by becoming PDF/A."""
    lab = ImageCms.profileToProfile(_cmyk_on_screen(), ImageCms.createProfile("sRGB"), ImageCms.createProfile("LAB"), outputMode="LAB")
    straight = bytes(range(256))
    table = b"mft1" + bytes(4) + bytes((4, 3, STEPS, 0)) + struct.pack(">9i", *(65536 * (at % 4 == 0) for at in range(9))) + straight * 4 + bytes(value for color in lab.get_flattened_data() for value in color) + straight * 3

    def text(kind: bytes, words: bytes) -> bytes:
        return kind + bytes(4) + (struct.pack(">I", len(words) + 1) + words + b"\0" + bytes(79) if kind == b"desc" else words + b"\0")

    tags = {b"desc": text(b"desc", b"PageKit CMYK"), b"cprt": text(b"text", b"Public domain"), b"wtpt": b"XYZ " + bytes(4) + struct.pack(">3i", 63190, 65536, 54061), b"A2B0": table}
    place, index, body = 128 + 4 + 12 * len(tags), struct.pack(">I", len(tags)), b""
    for name, data in tags.items():
        index += name + struct.pack(">II", place + len(body), len(data))
        body += data + bytes(-len(data) % 4)
    size = place + len(body)
    head = struct.pack(">I4sI4s4s4s", size, bytes(4), 0x02400000, b"prtr", b"CMYK", b"Lab ") + struct.pack(">6H", 2026, 1, 1, 0, 0, 0) + b"acsp" + bytes(28) + struct.pack(">3i", 63190, 65536, 54061)
    return head.ljust(128, b"\0") + index + body
