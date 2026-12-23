"""Add a text or image watermark to each PDF page without changing the source file."""

import math
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject

from ...shared.pdf_overlay import FONT_NAMES, page_range, pdf_literal, resource_dictionary, unique_name
from ...shared.progress import ProgressReporter
from ..edit_pdf.fonts import EmbeddedFont, choose
from ..edit_pdf.processing import _image_object, _western
from ..edit_pdf.validation import EditValidationError
from .validation import WatermarkOptions, WatermarkValidationError

PDF_ERRORS = (PdfReadError, OSError, ValueError, TypeError, KeyError, IndexError)
WIDTH_FACTORS = {"helvetica": 0.52, "times": 0.49, "courier": 0.60}


def _add_watermark(writer: PdfWriter, page, options: WatermarkOptions, image=None, words=None) -> None:
    """`words`: the font, the width in parts of the text size, and the glyphs of text that the built-in fonts cannot show."""
    crop = page.cropbox
    left, bottom = float(crop.left), float(crop.bottom)
    width, height = float(crop.width), float(crop.height)
    page_rotation = page.rotation % 360
    if page_rotation not in (0, 90, 180, 270):
        raise WatermarkValidationError("A page has an unsupported rotation. Rotate it to a 90-degree step first.")
    display_width, display_height = (height, width) if page_rotation in (90, 270) else (width, height)
    if options.mosaic:
        placements = [(display_width * x, display_height * y, "center")
                      for y in (0.12, 0.37, 0.62, 0.87) for x in (0.16, 0.5, 0.84)]
    else:
        vertical, horizontal = options.position.split("-")
        placements = [(display_width * {"left": 0.16, "center": 0.5, "right": 0.84}[horizontal],
                       display_height * {"bottom": 0.16, "middle": 0.5, "top": 0.84}[vertical], horizontal)]
    width_factor = WIDTH_FACTORS[options.font_family]
    available_width = display_width * (0.27 if options.mosaic else 0.82)
    units = words[1] if words else len(options.text) * width_factor
    font_size = min(float(options.font_size), available_width / max(units, 1))
    estimated_width = units * font_size

    display_matrix = {
        0: (1, 0, 0, 1, left, bottom),
        90: (0, 1, -1, 0, left + width, bottom),
        180: (-1, 0, 0, -1, left + width, bottom + height),
        270: (0, -1, 1, 0, left, bottom + height),
    }[page_rotation]
    radians = math.radians(options.rotation)
    cosine, sine = math.cos(radians), math.sin(radians)
    if image:
        pictures = resource_dictionary(page, "/XObject")
        image_name = unique_name(pictures, "/PKWatermarkImage")
        pictures[image_name] = image
        shape = int(image.get_object()["/Height"]) / int(image.get_object()["/Width"])
        image_width = display_width * min(options.image_size / 100, 0.3 if options.mosaic else 1)
        image_width = min(image_width, display_height * (0.24 if options.mosaic else 1) / shape)
    font_resources = resource_dictionary(page, "/Font")
    font_name = unique_name(font_resources, "/PKWatermark")
    variant = int(options.bold) + 2 * int(options.italic)
    font_resources[font_name] = words[0].reference if words else DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/" + FONT_NAMES[options.font_family][variant]),
        NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
    })
    states = resource_dictionary(page, "/ExtGState")
    state_name = unique_name(states, "/PKWatermarkAlpha")
    alpha = FloatObject(options.opacity / 100)
    states[state_name] = DictionaryObject({NameObject("/Type"): NameObject("/ExtGState"), NameObject("/ca"): alpha, NameObject("/CA"): alpha})
    red, green, blue = options.color
    a, b, c, d, tx, ty = display_matrix
    parts = [(f"q\n{state_name} gs\n{a} {b} {c} {d} {tx:.3f} {ty:.3f} cm\n"
              f"{red:.4f} {green:.4f} {blue:.4f} rg\n").encode("ascii")]
    for x, y, alignment in placements:
        if image:  # Its edge stays on the page where the text would start or end.
            middle = {"left": max(display_width * 0.04 + image_width / 2, 0), "center": display_width / 2, "right": display_width * 0.96 - image_width / 2}[alignment] if not options.mosaic else x
            level = y if options.mosaic else min(max(y, image_width * shape / 2 + display_height * 0.04), display_height * 0.96 - image_width * shape / 2) if image_width * shape < display_height * 0.92 else display_height / 2
            parts.append((f"q\n{cosine:.6f} {sine:.6f} {-sine:.6f} {cosine:.6f} {middle:.3f} {level:.3f} cm\n"
                          f"{image_width:.3f} 0 0 {image_width * shape:.3f} {-image_width / 2:.3f} {-image_width * shape / 2:.3f} cm\n{image_name} Do\nQ\n").encode("ascii"))
            continue
        offset_x = {"left": 0, "center": -estimated_width / 2, "right": -estimated_width}[alignment]
        baseline = -font_size * 0.35
        parts.append((f"q\n{cosine:.6f} {sine:.6f} {-sine:.6f} {cosine:.6f} {x:.3f} {y:.3f} cm\n"
                      f"BT\n{font_name} {font_size:.3f} Tf\n"
                      f"{offset_x:.3f} {baseline:.3f} Td\n").encode("ascii"))
        parts.append((words[2] if words else pdf_literal(options.text) + b" Tj") + b"\nET\n")
        if options.underline:
            underline_y = baseline - font_size * 0.1
            parts.append((f"{red:.4f} {green:.4f} {blue:.4f} RG\n"
                          f"{max(0.5, font_size * 0.05):.3f} w\n"
                          f"{offset_x:.3f} {underline_y:.3f} m\n"
                          f"{offset_x + estimated_width:.3f} {underline_y:.3f} l\nS\n").encode("ascii"))
        parts.append(b"Q\n")
    parts.append(b"Q\n")
    stream = DecodedStreamObject()
    stream.set_data(b"".join(parts))
    overlay = writer._add_object(stream)
    original = page.get("/Contents")
    if original is None:
        page[NameObject("/Contents")] = overlay
    else:
        resolved = original.get_object()
        existing = list(resolved) if isinstance(resolved, ArrayObject) else [original]
        page[NameObject("/Contents")] = ArrayObject([*existing, overlay] if options.layer == "over" else [overlay, *existing])


def watermark_document(path: Path, options: WatermarkOptions, progress: ProgressReporter | None = None) -> BytesIO:
    try:
        reader = PdfReader(path, strict=False)
        if reader.is_encrypted:
            raise WatermarkValidationError("This PDF is password protected. Choose an unlocked PDF.")
        page_count = len(reader.pages)
        if not page_count:
            raise WatermarkValidationError("This PDF has no pages to watermark.")
        try:
            chosen = page_range(options.first_page, options.last_page, page_count)
        except ValueError as exc:
            raise WatermarkValidationError(str(exc)) from exc
    except WatermarkValidationError:
        raise
    except PDF_ERRORS as exc:
        raise WatermarkValidationError("This PDF cannot be read. Replace it and try again.") from exc

    writer = None
    output = BytesIO()
    if progress:
        progress.start(len(chosen) + 2, "Copying document")
    try:
        writer = PdfWriter(clone_from=reader)
        if progress:
            progress.advance("Copying document")
        image = _image_object(writer, options.image) if options.image else None
        words = None
        if not options.image and not _western(options.text):  # Arabic, for one: joined and ordered as in Edit PDF.
            font = EmbeddedFont(writer, choose(options.font_family, options.bold, options.italic, options.text))
            width, glyphs = font.show(options.text, 0)
            words = font, width / 1000, ("[" + "".join(f"{back:.1f} <{glyph:04X}>" for glyph, back in glyphs) + "] TJ").encode("ascii")
            font.finish()
        for page in writer.pages[chosen.start:chosen.stop]:
            if progress:
                progress.check()
            _add_watermark(writer, page, options, image, words)
            if progress:
                progress.advance("Adding watermarks")
        if progress:
            progress.set_phase("Writing watermarked PDF")
        writer.write(output)
        if progress:
            progress.advance("Writing watermarked PDF")
    except WatermarkValidationError:
        raise
    except EditValidationError as exc:
        raise WatermarkValidationError(str(exc)) from exc
    except PDF_ERRORS as exc:
        raise WatermarkValidationError("The watermark could not be added. Choose another PDF and try again.") from exc
    finally:
        if writer is not None:
            writer.close()
    output.seek(0)
    return output
