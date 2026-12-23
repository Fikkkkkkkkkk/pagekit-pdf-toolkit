"""Rewrites a PDF to follow PDF/A-2b: the pages keep their look, and everything needed to show them is inside the file."""

import re
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore
from xml.sax.saxutils import escape

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, IndirectObject, NameObject, NumberObject, StreamObject, TextStringObject

from ...shared.progress import ProgressReporter
from ..pdf_to_word.validation import WordConversionError
from .checker import broken_rules, find_checker
from .colors import cmyk_profile, srgb_profile
from .lettering import is_missing, put_in

MAX_AT_ONCE = 2  # The checker is a Java program of a few hundred MB.
_running = BoundedSemaphore(MAX_AT_ONCE)

ALLOWED_ACTIONS = ("/GoTo", "/GoToR", "/GoToE", "/Thread", "/URI", "/Named", "/SubmitForm")
ALLOWED_NOTES = ("/Text", "/Link", "/FreeText", "/Line", "/Square", "/Circle", "/Polygon", "/PolyLine", "/Highlight", "/Underline", "/Squiggly", "/StrikeOut", "/Stamp", "/Caret", "/Ink", "/Popup", "/Widget", "/PrinterMark", "/TrapNet", "/Watermark", "/Redact")
CMYK_INK = re.compile(rb"(?:^|\s)-?[\d.]+\s+-?[\d.]+\s+-?[\d.]+\s+-?[\d.]+\s+[kK](?:\s|$)|/(?:DeviceCMYK|CMYK)\b")


def _objects(writer: PdfWriter):
    """Every dictionary in the file, also those inside others."""
    waiting, seen = [writer.root_object, *(item for item in writer._objects if item is not None)], set()
    while waiting:
        item = waiting.pop()
        if isinstance(item, IndirectObject) or id(item) in seen:
            continue
        seen.add(id(item))
        if isinstance(item, DictionaryObject):
            yield item
            waiting.extend(dict.values(item))
        elif isinstance(item, ArrayObject):
            waiting.extend(list.__iter__(item))


def _get(item: DictionaryObject, key: str):
    """The value itself, or None where it is missing or leads nowhere."""
    value = dict.get(item, key)
    value = value.get_object() if isinstance(value, IndirectObject) else value
    return None if value is None or type(value).__name__ == "NullObject" else value


def _drop(item: DictionaryObject, *keys: str) -> None:
    for key in keys:
        dict.pop(item, key, None)


def _profile(writer: PdfWriter, data: bytes, parts: int, stand_in: str) -> IndirectObject:
    stream = DecodedStreamObject()
    stream.set_data(data)
    stream[NameObject("/N")], stream[NameObject("/Alternate")] = NumberObject(parts), NameObject(stand_in)
    return writer._add_object(stream.flate_encode())


def _clean_notes(writer: PdfWriter, page: DictionaryObject) -> None:
    notes = _get(page, "/Annots")
    if notes is None:
        return
    kept = ArrayObject()
    for entry in list.__iter__(notes):
        note = entry.get_object()
        if not isinstance(note, DictionaryObject) or note.get("/Subtype") not in ALLOWED_NOTES:
            continue
        kept.append(entry)
        if note["/Subtype"] != "/Popup":
            note[NameObject("/F")] = NumberObject(int(_get(note, "/F") or 0) & ~(1 | 2 | 32 | 256) | 4)  # Shown on the screen and on paper.
        looks = _get(note, "/AP")
        button = note["/Subtype"] == "/Widget" and (_get(note, "/FT") or _get(_get(note, "/Parent") or DictionaryObject(), "/FT")) == "/Btn"
        if note["/Subtype"] == "/Widget":
            _drop(note, "/A", "/AA")
        if looks and _get(looks, "/N") is not None:
            _drop(looks, "/R", "/D")
            normal = _get(looks, "/N")
            if isinstance(normal, StreamObject) and button:
                looks[NameObject("/N")] = DictionaryObject({NameObject("/Off"): dict.get(looks, "/N")})
                note[NameObject("/AS")] = NameObject("/Off")
            elif not isinstance(normal, StreamObject) and not button:
                state = _get(note, "/AS")
                if state in normal:
                    looks[NameObject("/N")] = dict.get(normal, state)
        elif note["/Subtype"] not in ("/Popup", "/Link"):
            if note["/Subtype"] == "/Widget" and not button and _get(note, "/V") not in (None, ""):
                raise WordConversionError("This form has answers that are not drawn on the page. Open it in Edit PDF, save it, and try the new copy.")
            left, bottom, right, top = (float(number) for number in note["/Rect"])
            blank = DecodedStreamObject()
            blank.set_data(b"")
            blank.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"), NameObject("/BBox"): ArrayObject(map(FloatObject, (0, 0, abs(right - left), abs(top - bottom))))})
            place = writer._add_object(blank)
            note[NameObject("/AP")] = DictionaryObject({NameObject("/N"): DictionaryObject({NameObject("/Off"): place}) if button else place})
            if button:
                note[NameObject("/AS")] = NameObject("/Off")
    page[NameObject("/Annots")] = kept


def _clean_layers(root: DictionaryObject) -> None:
    layers = _get(root, "/OCProperties")
    if layers is None:
        return
    names = set()
    for number, setup in enumerate([_get(layers, "/D"), *(item.get_object() for item in _get(layers, "/Configs") or ())]):
        if setup is None:
            continue
        _drop(setup, "/AS")
        name = str(_get(setup, "/Name") or "Layers")
        name = f"{name} {number}" if name in names else name
        names.add(name)
        setup[NameObject("/Name")] = TextStringObject(name)
        if "/Order" in setup:  # It must list every layer. Without it, readers list them all.
            _drop(setup, "/Order")


def _shorten_names(items: list[DictionaryObject]) -> None:
    """PDF/A allows 127 bytes for a name. Web pages make longer ones for places to jump to, and every use must change alike."""
    def short(name):
        return NameObject(f"/{sha256(name.encode()).hexdigest()}") if isinstance(name, NameObject) and len(name.encode()) > 120 else name

    for item in items:
        for key, value in list(dict.items(item)):
            if short(key) is not key:
                del item[key]
            if isinstance(value, ArrayObject):
                for index, inner in enumerate(list.__iter__(value)):
                    if short(inner) is not inner:
                        value[index] = short(inner)
            if short(key) is not key or short(value) is not value:
                item[short(key)] = short(value)


def _describe(writer: PdfWriter, info: dict[str, str]) -> None:
    """Title, author, and dates, said the same way in both places a PDF has for them."""
    now = datetime.now(timezone.utc).replace(microsecond=0)

    def date(key: str) -> datetime:
        match = re.match(r"D:(\d{4})(\d\d)?(\d\d)?(\d\d)?(\d\d)?(\d\d)?(?:([+-])(\d\d)'?(\d\d)?)?", info.get(key, ""))
        try:
            text = "".join((part or first) for part, first in zip(match.groups()[:6], ("2000", "01", "01", "00", "00", "00")))
            zone = f"{match[7]}{match[8]}{match[9] or '00'}" if match[7] else "+0000"
            return datetime.strptime(text + zone, "%Y%m%d%H%M%S%z").astimezone(timezone.utc)
        except (AttributeError, ValueError):
            return now

    made = date("/CreationDate")
    words = {key: "".join(char for char in info.get(key, "") if char.isprintable()).strip() for key in ("/Title", "/Author", "/Subject", "/Keywords", "/Creator")}
    entries = DictionaryObject({NameObject(key): TextStringObject(value) for key, value in words.items() if value})
    entries.update({NameObject("/Producer"): TextStringObject("PageKit"), NameObject("/CreationDate"): TextStringObject(f"{made:D:%Y%m%d%H%M%S}+00'00'"), NameObject("/ModDate"): TextStringObject(f"{now:D:%Y%m%d%H%M%S}+00'00'")})
    writer._info = entries
    said = {key: escape(value) for key, value in words.items() if value}
    lines = [
        "<pdfaid:part>2</pdfaid:part><pdfaid:conformance>B</pdfaid:conformance><pdf:Producer>PageKit</pdf:Producer>",
        f"<xmp:CreateDate>{made:%Y-%m-%dT%H:%M:%S}+00:00</xmp:CreateDate><xmp:ModifyDate>{now:%Y-%m-%dT%H:%M:%S}+00:00</xmp:ModifyDate>",
        *(f'<{tag}><rdf:Alt><rdf:li xml:lang="x-default">{said[key]}</rdf:li></rdf:Alt></{tag}>' for tag, key in (("dc:title", "/Title"), ("dc:description", "/Subject")) if key in said),
        *(f"<{tag}>{said[key]}</{tag}>" for tag, key in (("pdf:Keywords", "/Keywords"), ("xmp:CreatorTool", "/Creator")) if key in said),
        *([f"<dc:creator><rdf:Seq><rdf:li>{said['/Author']}</rdf:li></rdf:Seq></dc:creator>"] if "/Author" in said else []),
    ]
    note = DecodedStreamObject()
    note.set_data(('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" '
                   'xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/" xmlns:pdf="http://ns.adobe.com/pdf/1.3/" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   + "".join(lines) + '</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>').encode())
    note.update({NameObject("/Type"): NameObject("/Metadata"), NameObject("/Subtype"): NameObject("/XML")})
    writer.root_object[NameObject("/Metadata")] = writer._add_object(note)


def _uses_cmyk(items: list[DictionaryObject], pages) -> bool:
    for item in items:
        if any(value == "/DeviceCMYK" or isinstance(value, ArrayObject) and "/DeviceCMYK" in list.__iter__(value) for value in dict.values(item)):
            return True
        if isinstance(item, StreamObject) and (item.get("/Subtype") == "/Form" or "/PatternType" in item) and CMYK_INK.search(item.get_data()):
            return True
    return any(CMYK_INK.search(content.get_data()) for page in pages if (content := page.get_contents()) is not None)


def _name_cmyk(items: list[DictionaryObject], pages, profile: IndirectObject) -> None:
    """Every use of plain CMYK then means the CMYK of the profile."""
    space = ArrayObject([NameObject("/ICCBased"), profile])
    for item in items:
        for key, value in list(dict.items(item)):
            if value == "/DeviceCMYK" and key in ("/ColorSpace", "/CS"):
                item[NameObject(key)] = space
            if isinstance(value, ArrayObject) and not isinstance(value, str) and value and value[0] in ("/Separation", "/DeviceN", "/Indexed", "/Pattern"):
                _in_array(value, space)
            elif key == "/ColorSpace" and isinstance(value, DictionaryObject):
                for name, inner in list(dict.items(value)):
                    if inner == "/DeviceCMYK":
                        value[NameObject(name)] = space
        if "/OPM" in item:  # Overprinting by leaving out zeros is only for plain CMYK.
            item[NameObject("/OPM")] = NumberObject(0)
    homes = [*pages, *(item for item in items if item.get("/Subtype") == "/Form" or item.get("/PatternType") == 1 or item.get("/Subtype") == "/Type3")]
    for home in homes:
        resources = home["/Resources"] if "/Resources" in home else None
        if resources is None:
            continue
        spaces = _get(resources, "/ColorSpace")
        if spaces is None:
            spaces = resources[NameObject("/ColorSpace")] = DictionaryObject()
        spaces[NameObject("/DefaultCMYK")] = space


def _in_array(space: ArrayObject, cmyk: ArrayObject) -> None:
    for index, value in enumerate(list.__iter__(space)):
        if value == "/DeviceCMYK":
            space[index] = cmyk
        elif isinstance(value, ArrayObject):
            _in_array(value, cmyk)


def rewrite(data: bytes, progress: ProgressReporter | None = None) -> bytes:
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise WordConversionError("This PDF is password protected. Choose an unlocked PDF.")
        info = {key: str(value) for key, value in (reader.metadata or {}).items() if value is not None}
        writer = PdfWriter(clone_from=reader)
        pages = list(writer.pages)
    except WordConversionError:
        raise
    except Exception as exc:
        raise WordConversionError("This PDF cannot be read. Try Repair PDF first.") from exc
    if not pages:
        raise WordConversionError("This PDF has no pages.")
    root = writer.root_object
    _drop(root, "/OpenAction", "/AA", "/AF", "/Perms", "/Requirements", "/Collection", "/OutputIntents", "/NeedsRendering", "/Legal")
    names = _get(root, "/Names")
    if names is not None:
        _drop(names, "/JavaScript", "/EmbeddedFiles", "/AlternatePresentations", "/Renditions")
    form = _get(root, "/AcroForm")
    if form is not None:
        _drop(form, "/XFA", "/NeedAppearances", "/SigFlags", "/CO")
    _clean_layers(root)
    for page in pages:
        if progress:
            progress.check()
        _drop(page, "/AA", "/PresSteps")
        _clean_notes(writer, page)

    items = list(_objects(writer))
    _shorten_names(items)
    for item in items:
        if item is not root:
            _drop(item, "/Metadata")  # Notes of other programs about a picture or font. Broken ones make the file invalid.
        kind = item.get("/Subtype")
        if "/AA" in item and item.get("/Type") != "/Font":
            _drop(item, "/AA")
        for key in ("/A", "/Next"):
            action = _get(item, key)
            if isinstance(action, DictionaryObject) and "/S" in action and action["/S"] not in ALLOWED_ACTIONS:
                _drop(item, key)
        if item.get("/FT") == "/Sig":
            _drop(item, "/V", "/Lock")  # A signature is for the original file only.
        if kind == "/Image":
            _drop(item, "/Alternates", "/OPI")
            if "/Interpolate" in item:
                _drop(item, "/Interpolate")
        elif kind == "/Form":
            _drop(item, "/OPI", "/PS", "/Subtype2", "/Ref")
        elif kind == "/CIDFontType2" and "/CIDToGIDMap" not in item:
            item[NameObject("/CIDToGIDMap")] = NameObject("/Identity")
        if "/FontName" in item and ("/FontFile" in item or "/FontFile2" in item or "/FontFile3" in item or item.get("/Type") == "/FontDescriptor"):
            _drop(item, "/CIDSet", "/CharSet")  # Lists of letters that are often wrong, and that PDF/A does not need.
        if "/TR" in item or "/TR2" in item or "/HTP" in item:
            _drop(item, "/TR", "/TR2", "/HTP")
        if "/EF" in item:
            _drop(item, "/EF", "/RF")
        if isinstance(item, StreamObject) and "LZWDecode" in str(item.get("/Filter")) and kind != "/Image":
            content = item.get_data()
            _drop(item, "/Filter", "/DecodeParms")
            item._data = content
            if hasattr(item, "decoded_self"):
                item.decoded_self = None
    if progress:
        progress.advance("Putting in missing fonts")
    for item in items:
        if progress:
            progress.check()
        if is_missing(item) and item.get("/BaseFont"):
            put_in(writer, item)
    if progress:
        progress.advance("Describing the colours")
    if _uses_cmyk(items, pages):
        _name_cmyk(items, pages, _profile(writer, cmyk_profile(), 4, "/DeviceCMYK"))
    root[NameObject("/OutputIntents")] = ArrayObject([writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/OutputIntent"), NameObject("/S"): NameObject("/GTS_PDFA1"), NameObject("/OutputConditionIdentifier"): TextStringObject("sRGB"),
        NameObject("/Info"): TextStringObject("sRGB"), NameObject("/DestOutputProfile"): _profile(writer, srgb_profile(), 3, "/DeviceRGB")}))])
    _describe(writer, info)
    writer.pdf_header = "%PDF-1.7"
    writer.generate_file_identifiers()
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def convert(source: Path, progress: ProgressReporter | None = None) -> BytesIO:
    checker = find_checker()
    if checker is None:
        raise WordConversionError("PDF to PDF/A is not set up on this server: the veraPDF checker or Java is missing.")
    if progress:
        progress.start(4, "Reading the PDF")
    try:
        data = rewrite(source.read_bytes(), progress)
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, IndexError, NotImplementedError) as exc:
        if isinstance(exc, WordConversionError):
            raise
        raise WordConversionError("This PDF is built in a way PageKit cannot turn into PDF/A.") from exc
    target = source.with_name("pdfa.pdf")
    target.write_bytes(data)
    if progress:
        progress.advance("Checking it against the PDF/A rules (the longest step)")
    while not _running.acquire(timeout=0.2):
        if progress:
            progress.check()
    try:
        broken = broken_rules(checker, target, progress.check if progress else lambda: None)
    finally:
        _running.release()
    if broken:
        reason = "it uses a font that is not in the file, or is damaged" if any(rule.startswith("6.2.11") for rule in broken) else "it holds something that PDF/A does not allow and PageKit cannot fix"
        raise WordConversionError(f"This PDF cannot become valid PDF/A: {reason} (rule {broken[0]}). Nothing was created.")
    if progress:
        progress.advance("Valid PDF/A-2b")
    return BytesIO(data)
