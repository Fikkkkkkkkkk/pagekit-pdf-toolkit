"""Add form fields to a PDF, and move, rename, change, or take out the fields it has."""

import json
import math
from collections import Counter
from io import BytesIO

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from pypdf.generic import ArrayObject, BooleanObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject, TextStringObject

from ...shared.progress import ProgressReporter
from ..edit_pdf.existing import _inverse, _times
from ..edit_pdf.processing import _ellipse, _forget_unused, _page_matrix
from ..pdf_to_word.validation import WordConversionError
from ..redact_pdf.processing import _shown_size
from .validation import Field, parse_fields

ERRORS = (PyPdfError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, ZeroDivisionError)
REQUIRED, LINES, NO_OFF, RADIO, BUTTON, COMBO = 1 << 1, 1 << 12, 1 << 14, 1 << 15, 1 << 16, 1 << 17
DATE = "dd/mm/yyyy"
EDGE, PAPER = (0.55, 0.6, 0.68), (0.97, 0.98, 1)


def _open(data: bytes) -> PdfReader:
    reader = PdfReader(BytesIO(data), strict=False)
    if reader.is_encrypted:
        raise WordConversionError("This PDF is password protected. Unlock it first, then try again.")
    return reader


def _owner(widget: DictionaryObject) -> DictionaryObject:
    """The field a place on the page belongs to: several places can share one, which has the name."""
    while "/T" not in widget and widget.get("/Parent"):
        widget = widget["/Parent"].get_object()
    return widget


def _held(widget: DictionaryObject, name: str, default=None):
    """A setting of a field, which can be stored higher up."""
    for _ in range(20):
        if name in widget:
            return widget[name].get_object()
        if not widget.get("/Parent"):
            return default
        widget = widget["/Parent"].get_object()
    return default


def _widgets(pages) -> list[tuple[int, object, DictionaryObject]]:
    return [(number, entry, entry.get_object()) for number, page in enumerate(pages) for entry in page.get("/Annots", ArrayObject()).get_object()
            if entry.get_object().get("/Subtype") == "/Widget" and "/Rect" in entry.get_object()]


def _kind(widget: DictionaryObject) -> str:
    kind, flags = _held(widget, "/FT"), int(_held(widget, "/Ff", 0))
    if kind == "/Btn":
        return "radio" if flags & RADIO else "other" if flags & BUTTON else "check"
    return {"/Tx": "lines" if flags & LINES else "text", "/Ch": "choice", "/Sig": "sign"}.get(kind, "other")


def _options(widget: DictionaryObject) -> list[str]:
    """What a list shows. An entry can also hold a second text, which is what the form stores."""
    return [str(option[-1].get_object() if isinstance(option, list) else option) for option in (each.get_object() for each in _held(widget, "/Opt", ArrayObject()))]


def _on(widget: DictionaryObject) -> str:
    looks = widget.get("/AP", DictionaryObject()).get_object().get("/N", DictionaryObject()).get_object()
    return next((str(name)[1:] for name in looks if name != "/Off"), "") if type(looks) is DictionaryObject else ""


def read_form(data: bytes) -> BytesIO:
    try:
        reader = _open(data)
        fields, owners = [], {}
        for number, (page, _, widget) in enumerate(_widgets(reader.pages)):
            matrix, rect = _page_matrix(reader.pages[page]), list(map(float, widget["/Rect"].get_object()))
            wide, tall = _shown_size(reader.pages[page], matrix)
            (x0, y0), (x1, y1) = (_times((1, 0, 0, 1, *rect[at:at + 2]), _inverse(matrix))[4:] for at in (0, 2))
            owner, kind = _owner(widget), _kind(widget)
            fields.append({
                "id": number, "kind": kind, "name": str(owner.get("/T", "")), "page": page + 1, "group": owners.setdefault(id(owner), number),
                "left": min(x0, x1) / wide, "top": min(y0, y1) / tall, "right": max(x0, x1) / wide, "bottom": max(y0, y1) / tall,
                "required": bool(int(_held(widget, "/Ff", 0)) & REQUIRED), "options": _options(widget) if kind == "choice" else [], "value": _on(widget) if kind == "radio" else "",
            })
        return BytesIO(json.dumps({"fields": fields}).encode())
    except WordConversionError:
        raise
    except ERRORS as exc:
        raise WordConversionError("The form in this PDF could not be read. Try Repair PDF first, then try again.") from exc


def _numbers(values) -> ArrayObject:
    return ArrayObject(FloatObject(f"{value:.3f}") for value in values)


def _look(writer: PdfWriter, kind: str, wide: float, tall: float, turn: int, on: bool = False):
    """How an empty field, or a ticked box, is drawn."""
    colours = f"{' '.join(map(str, PAPER))} rg {' '.join(map(str, EDGE))} RG 1 w "
    if kind == "radio":
        size = min(wide, tall) - 1
        circle = lambda part: f"q {size * part / 2:.3f} 0 0 {size * part / 2:.3f} {wide / 2:.3f} {tall / 2:.3f} cm {_ellipse(1, 1)} f Q "
        drawing = f"{' '.join(map(str, EDGE))} rg {circle(1)}{' '.join(map(str, PAPER))} rg {circle(0.86)}" + (f"0 g {circle(0.5)}" if on else "")
    else:
        drawing = f"{colours}0.5 0.5 {wide - 1:.3f} {tall - 1:.3f} re B "
        if on:
            size = min(wide, tall)
            drawing += f"0 G {size * 0.11:.3f} w 1 J 1 j {wide / 2 - size * 0.27:.3f} {tall / 2:.3f} m {wide / 2 - size * 0.07:.3f} {tall / 2 - size * 0.22:.3f} l {wide / 2 + size * 0.29:.3f} {tall / 2 + size * 0.25:.3f} l S"
        elif kind == "sign":
            drawing += f"0.35 0.4 0.68 RG {tall * 0.15:.3f} {tall * 0.25:.3f} m {wide - tall * 0.15:.3f} {tall * 0.25:.3f} l S"
        elif kind in ("text", "lines", "choice", "date"):
            drawing += "/Tx BMC EMC"
    form = DecodedStreamObject()
    form.set_data(drawing.encode("ascii"))
    cosine, sine = round(math.cos(math.radians(turn))), round(math.sin(math.radians(turn)))
    form.update({
        NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
        NameObject("/BBox"): _numbers((0, 0, wide, tall)), NameObject("/Matrix"): _numbers((cosine, sine, -sine, cosine, 0, 0)),
    })
    return writer._add_object(form)


def _script(text: str) -> DictionaryObject:
    return DictionaryObject({NameObject("/S"): NameObject("/JavaScript"), NameObject("/JS"): TextStringObject(text)})


def _place(page, field: Field) -> tuple[ArrayObject, float, float]:
    matrix = _page_matrix(page)
    wide, tall = _shown_size(page, matrix)
    (x0, y0), (x1, y1) = (_times((1, 0, 0, 1, x * wide, y * tall), matrix)[4:] for x, y in ((field.left, field.top), (field.right, field.bottom)))
    return _numbers((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))), (field.right - field.left) * wide, (field.bottom - field.top) * tall


def _new(writer: PdfWriter, field: Field):
    """A field with its one place on the page. A radio button is only a place: its group is the field."""
    page = writer.pages[field.page]
    rect, wide, tall = _place(page, field)
    turn = page.rotation % 360
    widget = DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Widget"), NameObject("/Rect"): rect, NameObject("/F"): NumberObject(4), NameObject("/P"): page.indirect_reference,
        NameObject("/MK"): DictionaryObject({NameObject("/BC"): _numbers(EDGE), NameObject("/BG"): _numbers(PAPER), NameObject("/R"): NumberObject(turn)}),
        NameObject("/BS"): DictionaryObject({NameObject("/W"): NumberObject(1), NameObject("/S"): NameObject("/S")}),
        NameObject("/DA"): TextStringObject("/Helv 0 Tf 0 g" if field.kind != "lines" else "/Helv 11 Tf 0 g"),
    })
    look = lambda on=False: _look(writer, field.kind, wide, tall, turn, on)
    if field.kind in ("check", "radio"):
        on = NameObject("/Yes" if field.kind == "check" else "/" + field.value)
        widget[NameObject("/AP")] = DictionaryObject({NameObject("/N"): DictionaryObject({on: look(True), NameObject("/Off"): look()})})
        widget[NameObject("/AS")] = NameObject("/Off")
        widget["/MK"][NameObject("/CA")] = TextStringObject("4" if field.kind == "check" else "l")  # The tick and the dot of the font ZapfDingbats.
        widget[NameObject("/DA")] = TextStringObject("/ZaDb 0 Tf 0 g")
    else:
        widget[NameObject("/AP")] = DictionaryObject({NameObject("/N"): look()})
    if field.kind != "radio":
        flags = REQUIRED * field.required | {"lines": LINES, "choice": COMBO}.get(field.kind, 0)
        widget.update({
            NameObject("/FT"): NameObject({"check": "/Btn", "choice": "/Ch", "sign": "/Sig"}.get(field.kind, "/Tx")), NameObject("/T"): TextStringObject(field.name), NameObject("/TU"): TextStringObject(field.name), NameObject("/Ff"): NumberObject(flags),
        })
    if field.kind == "check":
        widget[NameObject("/V")] = NameObject("/Off")
    elif field.kind == "choice":
        widget[NameObject("/Opt")] = ArrayObject(map(TextStringObject, field.options))
    elif field.kind == "date":  # Every PDF reader with form support knows these two.
        widget[NameObject("/AA")] = DictionaryObject({NameObject("/K"): _script(f'AFDate_KeystrokeEx("{DATE}");'), NameObject("/F"): _script(f'AFDate_FormatEx("{DATE}");')})
        widget[NameObject("/TU")] = TextStringObject(f"{field.name} ({DATE})")
    reference = writer._add_object(widget)
    page.setdefault(NameObject("/Annots"), ArrayObject()).get_object().append(reference)
    page[NameObject("/Tabs")] = NameObject("/R")  # The Tab key goes from row to row.
    return reference


def _change(widget: DictionaryObject, field: Field, page) -> None:
    rect, _, _ = _place(page, field)
    if max(abs(float(new) - float(old)) for new, old in zip(rect, widget["/Rect"].get_object())) > 0.05:
        widget[NameObject("/Rect")] = rect
    owner = _owner(widget)
    if field.name != str(owner.get("/T", "")):
        owner[NameObject("/T")] = TextStringObject(field.name)
    flags = int(_held(widget, "/Ff", 0))
    if bool(flags & REQUIRED) != field.required:
        owner[NameObject("/Ff")] = NumberObject(flags ^ REQUIRED)
        if owner is not widget:
            widget.pop("/Ff", None)
    if field.kind == "choice" and field.options != _options(widget):
        # A choice that is kept also keeps what the form stores for it.
        known = {str(option.get_object()[-1] if isinstance(option.get_object(), list) else option.get_object()): option for option in _held(widget, "/Opt", ArrayObject())}
        owner[NameObject("/Opt")] = ArrayObject(known.get(option, TextStringObject(option)) for option in field.options)
        if owner is not widget:
            widget.pop("/Opt", None)
        for name in ("/I", "/TI"):
            owner.pop(name, None)


def _remove(form: DictionaryObject, page, entry) -> None:
    """Take a place of a field off its page, and the field itself with its last place."""
    widget = entry.get_object()
    page[NameObject("/Annots")] = ArrayObject(each for each in page["/Annots"].get_object() if each.get_object() is not widget)
    while widget is not None:
        parent = widget["/Parent"].get_object() if widget.get("/Parent") else None
        holder, name = (parent, "/Kids") if parent is not None else (form, "/Fields")
        holder[NameObject(name)] = ArrayObject(each for each in holder.get(name, ArrayObject()).get_object() if each.get_object() is not widget)
        widget = parent if parent is not None and not holder[name] else None


def _names(fields: ArrayObject, start: str = "", depth: int = 0) -> list[str]:
    """The full names of all fields."""
    names = []
    for entry in fields:
        field = entry.get_object()
        name = start + "." * bool(start and "/T" in field) + str(field.get("/T", ""))
        kids = [kid for kid in field.get("/Kids", ArrayObject()).get_object() if "/T" in kid.get_object()]
        names += _names(kids, name, depth + 1) if kids and depth < 20 else [name]
    return names


def change_form(data: bytes, raw_fields: str, progress: ProgressReporter | None = None) -> BytesIO:
    try:
        reader = _open(data)
        known = _widgets(reader.pages)
        fields = parse_fields(raw_fields, len(reader.pages), len(known))
        if not fields and not known:
            raise WordConversionError("Place at least one field on a page.")
        if progress:
            progress.start(len(fields) + len(known) + 1, "Building the form")
        writer = PdfWriter(clone_from=reader)
        root = writer.root_object
        if "/AcroForm" not in root:
            root[NameObject("/AcroForm")] = writer._add_object(DictionaryObject())
        form = root["/AcroForm"].get_object()
        form.pop("/XFA", None)  # A second copy of the form, which would still have the old fields.
        form.setdefault(NameObject("/Fields"), ArrayObject())
        form.setdefault(NameObject("/DA"), TextStringObject("/Helv 0 Tf 0 g"))
        fonts = form.setdefault(NameObject("/DR"), DictionaryObject()).get_object().setdefault(NameObject("/Font"), DictionaryObject()).get_object()
        for short, name in (("/Helv", "/Helvetica"), ("/ZaDb", "/ZapfDingbats")):
            if short not in fonts:
                fonts[NameObject(short)] = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject(name)}))
                if short == "/Helv":
                    fonts[short][NameObject("/Encoding")] = NameObject("/WinAnsiEncoding")
        form[NameObject("/NeedAppearances")] = BooleanObject(True)

        before = Counter(_names(form["/Fields"].get_object()))
        kept = {field.id: field for field in fields if field.id is not None}
        for number, (page, entry, widget) in enumerate(_widgets(writer.pages)):
            if number not in kept:
                _remove(form, writer.pages[page], entry)
            elif kept[number].page == page:
                _change(widget, kept[number], writer.pages[page])
            else:
                raise WordConversionError("A field cannot be moved to another page. Remove it and place a new one.")
            if progress:
                progress.advance("Building the form")
        groups: dict[str, DictionaryObject] = {}
        for field in (field for field in fields if field.id is None):
            place = _new(writer, field)
            if field.kind != "radio":
                form["/Fields"].get_object().append(place)
            else:
                if field.name not in groups:
                    groups[field.name] = DictionaryObject({
                        NameObject("/FT"): NameObject("/Btn"), NameObject("/T"): TextStringObject(field.name), NameObject("/TU"): TextStringObject(field.name), NameObject("/Ff"): NumberObject(RADIO | NO_OFF), NameObject("/V"): NameObject("/Off"), NameObject("/Kids"): ArrayObject(),
                    })
                    form["/Fields"].get_object().append(writer._add_object(groups[field.name]))
                group = groups[field.name]
                if field.required:
                    group[NameObject("/Ff")] = NumberObject(RADIO | NO_OFF | REQUIRED)
                if any(_on(kid.get_object()) == field.value for kid in group["/Kids"]):
                    raise WordConversionError(f"Two buttons of “{field.name}” stand for “{field.value}”. Give each its own answer.")
                place.get_object()[NameObject("/Parent")] = group.indirect_reference
                group["/Kids"].append(place)
            if progress:
                progress.advance("Building the form")
        double = [name for name, count in Counter(_names(form["/Fields"].get_object())).items() if count > max(1, before[name])]
        if double:
            raise WordConversionError(f"More than one field is called “{double[0]}”. Give each field its own name; only the buttons of one question share theirs.")
        _forget_unused(writer)
        output = BytesIO()
        writer.write(output)
        if progress:
            progress.advance("Writing the PDF")
        output.seek(0)
        return output
    except WordConversionError:
        raise
    except ERRORS as exc:
        raise WordConversionError("The form could not be made. Try Repair PDF first, then try again.") from exc
