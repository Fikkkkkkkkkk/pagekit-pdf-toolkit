"""Read the areas the visitor marked."""

import json
import math

from ..pdf_to_word.validation import WordConversionError

MAX_BOXES = 5000


def parse_boxes(raw: str, page_count: int) -> dict[int, list[tuple[float, float, float, float]]]:
    """The areas of each page (counted from 0) as left, top, right, bottom, in parts of the page as it is shown."""
    try:
        entries = json.loads(raw)
        if not isinstance(entries, list) or not entries:
            raise WordConversionError("Mark at least one area to remove.")
        if len(entries) > MAX_BOXES:
            raise WordConversionError(f"Mark up to {MAX_BOXES} areas at once.")
        boxes: dict[int, list] = {}
        for entry in entries:
            page, *edges = (entry[name] for name in ("page", "left", "top", "right", "bottom"))
            left, top, right, bottom = map(float, edges)
            if type(page) is not int or not 1 <= page <= page_count or not all(map(math.isfinite, (left, top, right, bottom))):
                raise ValueError
            left, top, right, bottom = max(left, 0), max(top, 0), min(right, 1), min(bottom, 1)
            if right <= left or bottom <= top:
                raise ValueError
            boxes.setdefault(page - 1, []).append((left, top, right, bottom))
        return boxes
    except WordConversionError:
        raise
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        raise WordConversionError("A marked area is not on a page of this PDF. Mark it again.") from exc
