"""Upload checks for Office files. They are ZIPs of XML parts, checked here, and cleaned of links to other places, before LibreOffice opens them."""

import re
import zipfile
from html import unescape
from pathlib import Path
from typing import NamedTuple

from werkzeug.datastructures import FileStorage

MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_UNPACKED_BYTES = 300 * 1024 * 1024
MAX_PART_BYTES = 100 * 1024 * 1024
MAX_PARTS = 5000
CHUNK_SIZE = 1024 * 1024
ATTRIBUTES = r"""(?:[^<>"']|"[^"<]*"|'[^'<]*')*"""
RELATIONSHIP = re.compile(r"<(?:[\w.-]+:)?Relationship\b" + ATTRIBUTES + ">")
FORMULA_START = r"<((?:\w+:)?(?:f|formula\d?|definedName|calculatedColumnFormula|totalsRowFormula))(?=[\s>])" + ATTRIBUTES + "(?<!/)>[^<]*"
FORMULA = re.compile(FORMULA_START + r"</\1\s*>")
HIDDEN_FORMULA = re.compile(FORMULA_START + "<!")  # Text split by a comment or CDATA, which Excel never writes, could hide a formula.
# Functions that fetch from the web or other programs, and cells of a workbook named by its path. A sheet's own name cannot hold \ / or :.
OUTSIDE_FORMULA = re.compile(r"WEBSERVICE|\bDDE\b|'[^']*[\\/:][^']*'\s*[!#]|\|", re.IGNORECASE)


class OfficeFileError(ValueError):
    """The file cannot be converted, with a message for the user."""


class Kind(NamedTuple):
    name: str
    extension: str
    older: str
    main_type: bytes
    pdf_filter: str

    @property
    def unreadable(self) -> str:
        return f"This {self.name} file is damaged or not a real {self.extension} file. Open it in {self.name}, save it again, and try once more."


def save_upload(upload: FileStorage, target: Path, kind: Kind) -> None:
    if not upload.filename or not upload.filename.lower().endswith(kind.extension):
        raise OfficeFileError(f"Choose a {kind.name} file with a {kind.extension} extension. Save an older {kind.older} file as {kind.extension} in {kind.name} first.")
    size = 0
    with target.open("wb") as output:
        while chunk := upload.stream.read(CHUNK_SIZE):
            size += len(chunk)
            if size > MAX_FILE_BYTES:
                raise OfficeFileError(f"This {kind.name} file is over the 25 MB file limit.")
            output.write(chunk)
    if not size:
        raise OfficeFileError(f"This {kind.name} file is empty. Choose another file.")
    with target.open("rb") as saved:
        if saved.read(8) == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":  # How Office stores a file with a password, and an older one.
            raise OfficeFileError(f"This {kind.name} file has a password, or is an older {kind.older} file. In {kind.name}, remove the password or save it as {kind.extension}, then try again.")


def _is_embedded_file(name: str, data: bytes) -> bool:
    """Another document or program inside this one. Its picture is a part of its own, and a chart keeps its numbers itself."""
    return "/embeddings/" in name or data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or data[:4] == b"PK\x03\x04"


def _without_links(name: str, data: bytes) -> bytes:
    """Take out what would make the converter open other files or web addresses. Links that a reader clicks stay."""
    if name.endswith(".rels"):
        def kept(match: re.Match) -> str:
            entry = unescape(match[0])
            # Marked as outside this file, or a target that is not a part of it, whatever it says about itself.
            outside = re.search(r"""TargetMode\s*=\s*["']\s*External""", entry, re.IGNORECASE) or re.search(r"""\bTarget\s*=\s*["']\s*(?:[a-z][a-z0-9+.-]*:|[\\/]{2})""", entry, re.IGNORECASE)
            if not outside or re.search(r"""\bType\s*=\s*["'][^"']*/hyperlink["']""", entry):
                return match[0]
            return re.sub(r"""(\bTarget\s*=\s*)("[^"]*"|'[^']*')""", r'\1"about:blank"', match[0])
        return RELATIONSHIP.sub(kept, data.decode("utf-8-sig")).encode()
    if name.startswith("xl/externallinks/"):
        return re.sub(rb"(?:dde|ole)Link", b"noLink", data)  # Asks another program for values.
    if name.startswith("xl/"):
        sheet = data.decode("utf-8-sig")
        if HIDDEN_FORMULA.search(sheet):
            raise ValueError("a formula in pieces")
        # The value Excel saved beside a formula stays, so the cell still shows it.
        return FORMULA.sub(lambda match: "" if OUTSIDE_FORMULA.search(unescape(match[0])) else match[0], sheet).encode()
    return data


def clean_document(source: Path, target: Path, kind: Kind, edit=None) -> None:
    try:
        with zipfile.ZipFile(source) as before, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as after:
            parts = before.infolist()
            if len(parts) > MAX_PARTS or sum(part.file_size for part in parts) > MAX_UNPACKED_BYTES or any(part.file_size > MAX_PART_BYTES for part in parts):
                raise OfficeFileError(f"This {kind.name} file is too large once it is unpacked. Make its pictures smaller, or split it, and try again.")
            if len({part.filename for part in parts}) != len(parts) or kind.main_type not in before.read("[Content_Types].xml"):
                raise OfficeFileError(kind.unreadable)
            for part in parts:
                data = before.read(part)  # Reading stops with an error when a part is larger than it says.
                if _is_embedded_file(part.filename.lower(), data):
                    data = b""
                if part.filename.lower().endswith((".rels", ".xml")):
                    if b"<!DOCTYPE" in data or b"<!ENTITY" in data or b"\0" in data:  # A zero byte: not UTF-8, so the checks below could not read it.
                        raise OfficeFileError(kind.unreadable)
                    if b"altChunk" in data:  # Word reads the other file in when it saves.
                        raise OfficeFileError(f"This {kind.name} file has another file inside its text. Open it in {kind.name}, save it again, and try once more.")
                    data = _without_links(part.filename.lower(), data)
                    if edit:
                        data = edit(part.filename, data)
                after.writestr(part.filename, data)
    except OfficeFileError:
        raise
    except (zipfile.BadZipFile, KeyError, EOFError, NotImplementedError, RuntimeError, OSError, ValueError, zipfile.zlib.error) as exc:
        raise OfficeFileError(kind.unreadable) from exc
