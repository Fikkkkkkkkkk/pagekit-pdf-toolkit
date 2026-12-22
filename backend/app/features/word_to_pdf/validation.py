"""Upload validation for Word to PDF. A Word file is a ZIP of XML parts, so it is checked, and cleaned of links to other places, before LibreOffice opens it."""

import re
import zipfile
from pathlib import Path

from werkzeug.datastructures import FileStorage

MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_UNPACKED_BYTES = 300 * 1024 * 1024
MAX_PART_BYTES = 100 * 1024 * 1024
MAX_PARTS = 5000
CHUNK_SIZE = 1024 * 1024
MAIN_TYPE = b"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
UNREADABLE = "This Word file is damaged or not a real .docx file. Open it in Word, save it again, and try once more."
RELATIONSHIP = re.compile(rb"<(?:[\w.-]+:)?Relationship\b[^>]*>")


class WordToPdfError(ValueError):
    """The file cannot be converted, with a message for the user."""


def save_upload(upload: FileStorage, target: Path) -> None:
    if not upload.filename or not upload.filename.lower().endswith(".docx"):
        raise WordToPdfError("Choose a Word file with a .docx extension. Save an older .doc file as .docx in Word first.")
    size = 0
    with target.open("wb") as output:
        while chunk := upload.stream.read(CHUNK_SIZE):
            size += len(chunk)
            if size > MAX_FILE_BYTES:
                raise WordToPdfError("This Word file is over the 25 MB file limit.")
            output.write(chunk)
    if not size:
        raise WordToPdfError("This Word file is empty. Choose another file.")
    with target.open("rb") as saved:
        if saved.read(8) == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":  # How Word stores a .docx with a password, and an old .doc.
            raise WordToPdfError("This Word file has a password, or is an older .doc file. In Word, remove the password or save it as .docx, then try again.")


def _without_links(name: str, data: bytes) -> bytes:
    """Take out what would make the converter open other files or web addresses. Links that a reader clicks stay."""
    if name.endswith(".rels"):
        def kept(match: re.Match) -> bytes:
            entry = match[0]
            outside = re.search(rb"TargetMode\s*=\s*[\"']\s*External", entry, re.IGNORECASE) is not None
            # A target that is not a part of this file, whatever it says about itself.
            outside |= re.search(rb"\bTarget\s*=\s*[\"']\s*(?:[a-z][a-z0-9+.-]*:|[\\/]{2})", entry, re.IGNORECASE) is not None
            return entry if not outside or re.search(rb"\bType\s*=\s*[\"'][^\"']*/hyperlink[\"']", entry) else re.sub(rb"(\bTarget\s*=\s*)(\"[^\"]*\"|'[^']*')", rb'\1"about:blank"', entry)
        return RELATIONSHIP.sub(kept, data)
    return data


def clean_document(source: Path, target: Path) -> None:
    try:
        with zipfile.ZipFile(source) as before, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as after:
            parts = before.infolist()
            if len(parts) > MAX_PARTS or sum(part.file_size for part in parts) > MAX_UNPACKED_BYTES or any(part.file_size > MAX_PART_BYTES for part in parts):
                raise WordToPdfError("This Word file is too large once it is unpacked. Make its pictures smaller, or split it, and try again.")
            if len({part.filename for part in parts}) != len(parts) or MAIN_TYPE not in before.read("[Content_Types].xml"):
                raise WordToPdfError(UNREADABLE)
            for part in parts:
                data = before.read(part)  # Reading stops with an error when a part is larger than it says.
                if part.filename.lower().endswith((".rels", ".xml")):
                    if b"<!DOCTYPE" in data or b"<!ENTITY" in data or data[:2] in (b"\xff\xfe", b"\xfe\xff"):
                        raise WordToPdfError(UNREADABLE)
                    data = _without_links(part.filename.lower(), data)
                after.writestr(part.filename, data)
    except WordToPdfError:
        raise
    except (zipfile.BadZipFile, KeyError, EOFError, NotImplementedError, RuntimeError, OSError, ValueError, zipfile.zlib.error) as exc:
        raise WordToPdfError(UNREADABLE) from exc
