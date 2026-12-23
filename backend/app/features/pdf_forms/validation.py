"""Read the fields the visitor placed."""

import json
import math
from dataclasses import dataclass, field

from ..pdf_to_word.validation import WordConversionError

KINDS = ("text", "lines", "check", "radio", "choice", "date", "sign", "other")
MAX_FIELDS = 1000
MAX_OPTIONS = 200


@dataclass
class Field:
    kind: str
    name: str
    page: int  # Counted from 0.
    left: float  # The edges are parts of the page as it is shown.
    top: float
    right: float
    bottom: float
    required: bool = False
    options: list[str] = field(default_factory=list)
    value: str = ""  # What choosing this radio button means.
    id: int | None = None  # The place in the list of fields the PDF already had.


def parse_fields(raw: str, page_count: int, known: int) -> list[Field]:
    try:
        entries = json.loads(raw)
        if not isinstance(entries, list) or len(entries) > MAX_FIELDS:
            raise WordConversionError(f"A form can have up to {MAX_FIELDS} fields here.")
        fields, ids = [], set()
        for entry in entries:
            kind, name, page, number = entry["kind"], entry["name"], entry["page"], entry.get("id")
            edges = [min(max(float(entry[edge]), 0), 1) for edge in ("left", "top", "right", "bottom")]
            options, value = entry.get("options") or [], entry.get("value") or ""
            if kind not in KINDS or type(page) is not int or not 1 <= page <= page_count or not all(map(math.isfinite, edges)) or edges[2] <= edges[0] or edges[3] <= edges[1]:
                raise ValueError
            if number is not None and (type(number) is not int or not 0 <= number < known or number in ids) or number is None and kind == "other":
                raise ValueError
            if not all(isinstance(text, str) and len(text) <= 200 and text.isprintable() for text in (name, value, *options)):
                raise ValueError
            ids.add(number)
            name, value, options = name.strip(), value.strip(), [option.strip() for option in options if option.strip()]
            if not name:
                raise WordConversionError(f"A field on page {page} has no name. Every field needs one.")
            if number is None and "." in name:
                raise WordConversionError(f"Take the full stop out of the field name “{name}”. PDF forms use it to group fields.")
            if len(options) > MAX_OPTIONS:
                raise WordConversionError(f"A list can have up to {MAX_OPTIONS} choices.")
            if kind == "choice" and not options:
                raise WordConversionError(f"Add at least one choice to the list “{name}”.")
            if kind == "radio" and number is None and not value:
                raise WordConversionError(f"Say what each button of “{name}” stands for.")
            fields.append(Field(kind, name, page - 1, *edges, entry.get("required") is True, options, value, number))
        return fields
    except WordConversionError:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        raise WordConversionError("A form field has settings that cannot be used. Place it again.") from exc
