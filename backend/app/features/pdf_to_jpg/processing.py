"""Package ordered JPG pages, or the pictures inside a PDF, into a ZIP without storing them as files."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

from pypdf import PdfReader
from werkzeug.datastructures import FileStorage

from ...shared.progress import ProgressReporter
from ..pdf_to_word.validation import WordConversionError
from .validation import MAX_TOTAL_BYTES, PdfToJpgValidationError, read_jpg_page

MIN_SIDE = 16  # Pixels: smaller pictures are lines, dots, and other parts of the design.
SHOWN_ANYWHERE = {"RGB", "L", "RGBA", "LA", "P", "1"}


def _picture(image) -> tuple[bytes, str]:
    """The picture as it is stored in the PDF when that is a JPG any program shows, else a PNG that loses nothing."""
    picture = image.image
    if picture.format == "JPEG" and picture.mode in ("RGB", "L") and "/SMask" not in image.indirect_reference.get_object():
        return image.data, "jpg"
    output = BytesIO()
    (picture if picture.mode in SHOWN_ANYWHERE else picture.convert("RGB")).save(output, "PNG")
    return output.getvalue(), "png"


def extract_pictures(source: Path, progress: ProgressReporter | None = None) -> BytesIO:
    try:
        reader = PdfReader(source, strict=False)
        if reader.is_encrypted:
            raise WordConversionError("This PDF is password protected. Choose an unlocked PDF.")
        pages = list(reader.pages)
    except WordConversionError:
        raise
    except Exception as exc:
        raise WordConversionError("This PDF cannot be read. Choose a readable PDF and try again.") from exc
    if progress:
        progress.start(len(pages), "Collecting pictures")
    archive, seen, total = BytesIO(), set(), 0
    with ZipFile(archive, "w", compression=ZIP_STORED) as zipped:
        for number, page in enumerate(pages, start=1):
            count = 0
            try:
                names = list(page.images.keys())
            except Exception:
                names = []
            for name in names:
                if progress:
                    progress.check()
                try:
                    image = page.images[name]
                    if image.image is None or min(image.image.size) < MIN_SIDE:
                        continue
                    content, extension = _picture(image)
                except Exception:
                    continue  # A picture in a form no reader here knows does not stop the others.
                if (mark := sha256(content).digest()) in seen:
                    continue  # A logo used on every page is saved once.
                seen.add(mark)
                total += len(content)
                if total > MAX_TOTAL_BYTES:
                    raise WordConversionError("The pictures in this PDF are over 100 MB together. Split the PDF and try again.")
                count += 1
                zipped.writestr(f"page-{number:03d}-image-{count:02d}.{extension}", content)
            if progress:
                progress.advance("Collecting pictures")
    if not total:
        raise WordConversionError("There are no pictures in this PDF. Choose “Pages” to save its pages as JPG.")
    archive.seek(0)
    return archive


def package_pages(files: list[FileStorage], progress: ProgressReporter | None = None) -> BytesIO:
    if not files:
        raise PdfToJpgValidationError("No converted pages were received. Choose a PDF and try again.")
    archive = BytesIO()
    total_bytes = 0
    digits = max(3, len(str(len(files))))
    if progress:
        progress.start(len(files) + 1, "Packaging JPG pages")
    try:
        with ZipFile(archive, "w", compression=ZIP_STORED) as zipped:
            for position, upload in enumerate(files, start=1):
                if progress:
                    progress.check()
                content = read_jpg_page(upload, position, total_bytes)
                total_bytes += len(content)
                zipped.writestr(f"page-{position:0{digits}d}.jpg", content)
                if progress:
                    progress.advance("Packaging JPG pages")
        if progress:
            progress.advance("Finalizing ZIP")
    except PdfToJpgValidationError:
        raise
    except (OSError, ValueError, TypeError) as exc:
        raise PdfToJpgValidationError("The JPG pages could not be packaged. Try converting again.") from exc
    archive.seek(0)
    return archive
