"""Vector drawings: frames, arrows and bands as native Word shapes; charts and drawn covers as pictures, rendered locally with PDFium."""

import ctypes
from io import BytesIO

import pypdfium2.raw as pdfium_c
from PIL import Image

SCALE = 2  # 144 dpi
DENSE_DRAWING_SHAPES = 20  # A chart or a drawn cover, not a few arrows or a frame.
MAX_SHAPE_SEGMENTS = 4000  # More path segments than this on a page: keep its art as one picture.

Picture = tuple[BytesIO, float, float, float, float]  # PNG, left, top, width, height in points from the page's top-left.
Box = tuple[float, float, float, float]  # left, top, right, bottom in points from the page's top-left.
# left, top, width, height in points from the page's top-left; path commands ("M"/"L"/"C"/"Z", points relative to
# the shape's top-left); fill (RRGGBB, opacity) or None; line (RRGGBB, opacity, width) or None.
Shape = tuple[float, float, float, float, list, tuple | None, tuple | None]


def _colours(obj) -> list[tuple[int, int, int]]:
    fill, stroke = ctypes.c_int(), ctypes.c_int()
    if not pdfium_c.FPDFPath_GetDrawMode(obj.raw, ctypes.byref(fill), ctypes.byref(stroke)):
        return []
    colours = []
    for drawn, getter in ((fill.value, pdfium_c.FPDFPageObj_GetFillColor), (stroke.value, pdfium_c.FPDFPageObj_GetStrokeColor)):
        rgba = [ctypes.c_uint() for _ in range(4)]
        if drawn and getter(obj.raw, *(ctypes.byref(value) for value in rgba)):
            colours.append(tuple(value.value for value in rgba[:3]))
    return colours


def _rgba(obj, getter) -> tuple[str, float] | None:
    rgba = [ctypes.c_uint() for _ in range(4)]
    if not getter(obj.raw, *(ctypes.byref(value) for value in rgba)):
        return None
    return "%02X%02X%02X" % tuple(value.value for value in rgba[:3]), rgba[3].value / 255


def _opacity(obj) -> float:
    """Opacity of the forms an object sits in (a watermark is often one faint group)."""
    alpha, form = 1.0, obj.container
    while form is not None:
        colour = _rgba(form, pdfium_c.FPDFPageObj_GetFillColor)
        alpha *= colour[1] if colour else 1.0
        form = form.container
    return alpha


def _shape(obj, matrix, crop_left: float, crop_top: float) -> Shape | None:
    """One path as a shape: its segments in page points, with its fill and line."""
    fill_mode, stroke = ctypes.c_int(), ctypes.c_int()
    if not pdfium_c.FPDFPath_GetDrawMode(obj.raw, ctypes.byref(fill_mode), ctypes.byref(stroke)):
        return None
    points, commands = [], []
    x, y = ctypes.c_float(), ctypes.c_float()
    for index in range(pdfium_c.FPDFPath_CountSegments(obj.raw)):
        segment = pdfium_c.FPDFPath_GetPathSegment(obj.raw, index)
        kind = pdfium_c.FPDFPathSegment_GetType(segment)
        pdfium_c.FPDFPathSegment_GetPoint(segment, ctypes.byref(x), ctypes.byref(y))
        page_x, page_y = matrix.on_point(x.value, y.value)
        point = (page_x - crop_left, crop_top - page_y)
        points.append(point)
        if kind == pdfium_c.FPDF_SEGMENT_BEZIERTO:
            if commands and commands[-1][0] == "C" and len(commands[-1][1]) < 3:
                commands[-1][1].append(point)  # Three Bezier points make one curve: two controls, then its end.
            else:
                commands.append(("C", [point]))
        else:
            commands.append(("M" if kind == pdfium_c.FPDF_SEGMENT_MOVETO else "L", [point]))
        if pdfium_c.FPDFPathSegment_GetClose(segment):
            commands.append(("Z", []))
    if not points or any(command == "C" and len(pts) != 3 for command, pts in commands):
        return None
    left, top = min(point[0] for point in points), min(point[1] for point in points)
    width, height = max(point[0] for point in points) - left, max(point[1] for point in points) - top
    relative = [(command, [(px - left, py - top) for px, py in pts]) for command, pts in commands]
    fill = _rgba(obj, pdfium_c.FPDFPageObj_GetFillColor) if fill_mode.value else None
    line = _rgba(obj, pdfium_c.FPDFPageObj_GetStrokeColor) if stroke.value else None
    if line is not None:
        stroke_width = ctypes.c_float()
        pdfium_c.FPDFPageObj_GetStrokeWidth(obj.raw, ctypes.byref(stroke_width))
        scale = abs(matrix.a * matrix.d - matrix.b * matrix.c) ** 0.5
        line = (*line, max(stroke_width.value * scale, 0.25))  # A zero width is the thinnest line the device can draw.
    if fill is None and line is None:
        return None
    alpha = _opacity(obj)
    fill = fill and (fill[0], fill[1] * alpha)
    line = line and (line[0], line[1] * alpha, line[2])
    return left, top, width, height, relative, fill, line


def _clipped(obj, width: float, height: float) -> bool:
    """True if the path's clip cuts into it on the page (a clip that only trims what falls off the page does not)."""
    clip = pdfium_c.FPDFPageObj_GetClipPath(obj.raw)
    if not clip:
        return False
    left, bottom, right, top = obj.get_bounds()
    left, bottom, right, top = max(left, 0), max(bottom, 0), min(right, width), min(top, height)
    x, y = ctypes.c_float(), ctypes.c_float()
    for path in range(pdfium_c.FPDFClipPath_CountPaths(clip)):
        points = []
        for index in range(pdfium_c.FPDFClipPath_CountPathSegments(clip, path)):
            pdfium_c.FPDFPathSegment_GetPoint(pdfium_c.FPDFClipPath_GetPathSegment(clip, path, index), ctypes.byref(x), ctypes.byref(y))
            points.append((x.value, y.value))
        if points and (min(p[0] for p in points) > left + 1 or min(p[1] for p in points) > bottom + 1 or max(p[0] for p in points) < right - 1 or max(p[1] for p in points) < top - 1):
            return True
    return False


def _render(page) -> Image.Image:
    return page.render(scale=SCALE, fill_color=(255, 255, 255, 0), draw_annots=False).to_pil().convert("RGBA")


def _png(image: Image.Image, box: tuple[int, int, int, int]) -> Picture:
    stream = BytesIO()
    image.crop(box).save(stream, format="PNG")
    stream.seek(0)
    return stream, box[0] / SCALE, box[1] / SCALE, (box[2] - box[0]) / SCALE, (box[3] - box[1]) / SCALE


def page_drawings(page, crop_left: float, crop_top: float, skip: list[Box], underlined: list[tuple[float, float, float]] = ()) -> tuple[list[Picture], list[Box], list[Shape], list[Picture]]:
    """A PDFium page's vector art: pictures to place, the boxes of dense drawings (charts, covers), whose text goes
    over their picture in text boxes, native shapes for the rest of the art (frames, arrows, bands), and pictures of all the art for checking
    what lies behind light text.

    Rules under underlined text (start, baseline, end) and anything inside a skip box are left out: Word rebuilds those itself,
    and a filled annotation box covers what lies under it (annotations are not drawn here).
    Text and images are left out of the background art; the converter adds them itself.
    """
    width, height = page.get_size()
    hidden, art, shapes = [], [], []  # art: (object, box, is white or a thin rule); shapes: every path's box
    matrices, forms = {}, {}  # Each path's matrix to page space, through the forms it sits in.
    for obj in page.get_objects(max_depth=8):
        level = getattr(obj, "level", 0)
        matrix = obj.get_matrix()
        if level and forms.get(level - 1) is not None:
            matrix = matrix.multiply(forms[level - 1])
        if obj.type == pdfium_c.FPDF_PAGEOBJ_FORM:
            forms[level] = matrix
            continue
        matrices[id(obj)] = matrix
        if obj.type in (pdfium_c.FPDF_PAGEOBJ_TEXT, pdfium_c.FPDF_PAGEOBJ_IMAGE):
            hidden.append(obj)
            continue
        if obj.type not in (pdfium_c.FPDF_PAGEOBJ_PATH, pdfium_c.FPDF_PAGEOBJ_SHADING):
            continue
        left, bottom, right, top = obj.get_bounds()
        box = (left - crop_left, crop_top - top, right - crop_left, crop_top - bottom)
        colours = _colours(obj) if obj.type == pdfium_c.FPDF_PAGEOBJ_PATH else []
        rule = min(right - left, top - bottom) < 2 and colours and all(max(c) - min(c) <= 30 and max(c) < 200 for c in colours)
        shapes.append(box)
        area = max(box[2] - box[0], 0.1) * max(box[3] - box[1], 0.1)
        skipped = any(  # Mostly inside: a cover box may stop just short of a line's stroke or the page edge.
            max(0, min(box[2], s[2]) - max(box[0], s[0])) * max(0, min(box[3], s[3]) - max(box[1], s[1])) >= area * 0.8 for s in skip
        )
        underline = min(right - left, top - bottom) < 2 and sum(max(0, min(box[2], end) - max(box[0], start)) for start, y, end in underlined if -0.5 <= box[3] - y <= 6) >= (box[2] - box[0]) * 0.4
        if underline or skipped:
            hidden.append(obj)
        else:
            art.append((obj, box, bool(rule) or bool(colours) and all(min(c) >= 235 for c in colours)))
    if not art:
        return [], [], [], []

    # Group touching small coloured shapes; a big group is a chart's data or drawn lettering.
    # Light shapes (watermarks), white boxes, and long ones (frames, braces) would chain unrelated things together.
    members = [
        (obj, box, white) for obj, box, white in art
        if not white and box[2] - box[0] <= width * 0.15 and box[3] - box[1] <= height * 0.15
        and not all(min(c) >= 200 for c in _colours(obj))
    ]
    parent = list(range(len(members)))

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for first in range(len(members)):
        a = members[first][1]
        for second in range(first + 1, len(members)):
            b = members[second][1]
            if a[0] - 3 <= b[2] and b[0] - 3 <= a[2] and a[1] - 3 <= b[3] and b[1] - 3 <= a[3]:
                parent[root(first)] = root(second)
    groups: dict[int, list] = {}
    for index, item in enumerate(members):
        groups.setdefault(root(index), []).append(item)
    dense = [group for group in groups.values() if len(group) >= DENSE_DRAWING_SHAPES]
    boxes = []
    for group in dense:
        box = (min(b[0] for _, b, _ in group), min(b[1] for _, b, _ in group), max(b[2] for _, b, _ in group), max(b[3] for _, b, _ in group))
        area = (box[2] - box[0]) * (box[3] - box[1])
        # A chart's frame also holds its axis labels and legend: take the smallest shape around the data, if it is close.
        around = [s for s in shapes if s[0] <= box[0] + 1 and s[1] <= box[1] + 1 and s[2] >= box[2] - 1 and s[3] >= box[3] - 1 and (s[2] - s[0]) * (s[3] - s[1]) <= area * 4]
        if around:
            box = min(around, key=lambda s: (s[2] - s[0]) * (s[3] - s[1]))
        boxes.append((max(0, box[0] - 2), max(0, box[1] - 2), min(width, box[2] + 2), min(height, box[3] + 2)))
    in_dense = {id(obj) for group in dense for obj, _, _ in group}

    # Art inside a dense drawing's box (a chart's frame) is already in that picture.
    background_items = [(obj, box) for obj, box, _ in art if id(obj) not in in_dense and not any(b[0] <= box[0] and b[1] <= box[1] and box[2] <= b[2] and box[3] <= b[3] for b in boxes)]
    background_art = [obj for obj, _ in background_items]
    pictures_under = [  # Shapes stack above the page's pictures: art drawn around a picture stays one picture itself.
        (left - crop_left, crop_top - top, right - crop_left, crop_top - bottom)
        for left, bottom, right, top in (obj.get_bounds() for obj in hidden if obj.type == pdfium_c.FPDF_PAGEOBJ_IMAGE)
    ]
    native: list[Shape] | None = None
    if (
        all(obj.type == pdfium_c.FPDF_PAGEOBJ_PATH for obj in background_art)
        and sum(pdfium_c.FPDFPath_CountSegments(obj.raw) for obj in background_art) <= MAX_SHAPE_SEGMENTS
        and not any(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] for a in pictures_under for _, b in background_items)
        and not any(_clipped(obj, width, height) for obj in background_art)
    ):
        built = [_shape(obj, matrices[id(obj)], crop_left, crop_top) for obj in background_art]
        native = [shape for shape in built if shape is not None]
    pictures = []
    for obj in hidden:
        pdfium_c.FPDFPageObj_SetIsActive(obj.raw, False)
    for obj, _, _ in art:
        if id(obj) in in_dense:
            pdfium_c.FPDFPageObj_SetIsActive(obj.raw, False)
    background = _render(page)
    # Only marks that show on a white page: white boxes behind text add nothing.
    visible = Image.alpha_composite(Image.new("RGBA", background.size, "white"), background).convert("L").point(lambda value: 255 if value < 245 else 0).getbbox()
    samples = [_png(background, visible)] if visible else []
    if visible and native is None:
        pictures.append(samples[0])
    if boxes:
        # Dense drawings keep their lines; text and images stay out.
        for obj in hidden:
            if obj.type not in (pdfium_c.FPDF_PAGEOBJ_IMAGE, pdfium_c.FPDF_PAGEOBJ_TEXT):
                pdfium_c.FPDFPageObj_SetIsActive(obj.raw, True)
        for obj, _, _ in art:
            pdfium_c.FPDFPageObj_SetIsActive(obj.raw, True)
        drawing = _render(page)
        for left, top, right, bottom in boxes:
            pictures.append(_png(drawing, (round(left * SCALE), round(top * SCALE), round(right * SCALE), round(bottom * SCALE))))
    return pictures, boxes, native or [], samples + pictures[len(pictures) - len(boxes):]


def blended_picture(page, left: float, top: float, width: float, height: float) -> Picture:
    """This place on the page as PDFium shows it without text: Word cannot blend a picture into the colours around it."""
    page_width, page_height = page.get_size()
    for obj in page.get_objects(max_depth=8):
        pdfium_c.FPDFPageObj_SetIsActive(obj.raw, obj.type != pdfium_c.FPDF_PAGEOBJ_TEXT)
    drawn = _render(page)
    box = (max(0, left), max(0, top), min(page_width, left + width), min(page_height, top + height))
    return _png(Image.alpha_composite(Image.new("RGBA", drawn.size, "white"), drawn).convert("RGB"), tuple(round(value * SCALE) for value in box))


def masked_picture(page, left: float, top: float, width: float, height: float) -> Picture | None:
    """The image drawn at this place as PDFium shows it, faded by its soft mask; None if it has no drawing group of its own."""
    page_width, page_height = page.get_size()
    active, match = False, False
    for obj in page.get_objects(max_depth=8):
        if not getattr(obj, "level", 0):
            x0, y0, x1, y1 = obj.get_bounds()
            x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, page_width), min(y1, page_height)
            active = not match and obj.type == pdfium_c.FPDF_PAGEOBJ_FORM and all(
                abs(ours - theirs) <= 2 for ours, theirs in ((x0, left), (page_height - y1, top), (x1, min(left + width, page_width)), (page_height - y0, min(top + height, page_height)))
            )
            match = match or active
        pdfium_c.FPDFPageObj_SetIsActive(obj.raw, active)
    if not match:
        return None
    return _png(_render(page), (
        max(0, round(left * SCALE)), max(0, round(top * SCALE)), round(min(page_width, left + width) * SCALE), round(min(page_height, top + height) * SCALE),
    ))
