"""Write a PowerPoint file: the few parts of the format this tool needs, with Python's own ZIP and XML help."""

from hashlib import sha256
from io import BytesIO
from xml.sax.saxutils import quoteattr
from zipfile import ZIP_DEFLATED, ZipFile

DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/main"
SLIDES = "http://schemas.openxmlformats.org/presentationml/2006/main"
RELATIONS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
SPACES = f'xmlns:a="{DRAWING}" xmlns:r="{RELATIONS}" xmlns:p="{SLIDES}"'
EMPTY_TREE = '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
COLOURS = (("dk1", "000000"), ("lt1", "FFFFFF"), ("dk2", "44546A"), ("lt2", "E7E6E6"), ("accent1", "4472C4"), ("accent2", "ED7D31"), ("accent3", "A5A5A5"), ("accent4", "FFC000"), ("accent5", "5B9BD5"), ("accent6", "70AD47"), ("hlink", "0563C1"), ("folHlink", "954F72"))


def _theme() -> str:
    fonts = "".join(f'<a:{kind}Font><a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/></a:{kind}Font>' for kind in ("major", "minor"))
    fill = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    return (f'{HEAD}<a:theme xmlns:a="{DRAWING}" name="PageKit"><a:themeElements><a:clrScheme name="PageKit">' + "".join(f'<a:{name}><a:srgbClr val="{value}"/></a:{name}>' for name, value in COLOURS)
            + f'</a:clrScheme><a:fontScheme name="PageKit">{fonts}</a:fontScheme><a:fmtScheme name="PageKit"><a:fillStyleLst>{fill * 3}</a:fillStyleLst><a:lnStyleLst>' + f'<a:ln w="6350">{fill}</a:ln>' * 3
            + "</a:lnStyleLst><a:effectStyleLst>" + "<a:effectStyle><a:effectLst/></a:effectStyle>" * 3 + f"</a:effectStyleLst><a:bgFillStyleLst>{fill * 3}</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>")


class Slide:
    """What one slide holds: its shapes as XML, and the pictures and links they point to."""

    def __init__(self, presentation: "Presentation"):
        self.presentation = presentation
        self.shapes: list[str] = []
        self.relations: dict[tuple[str, str, bool], str] = {}

    def relation(self, kind: str, target: str, outside: bool = False) -> str:
        return self.relations.setdefault((kind, target, outside), f"rId{len(self.relations) + 2}")

    def picture(self, png: bytes) -> str:
        return self.relation("image", f"../media/{self.presentation.picture(png)}")

    def next_id(self) -> int:
        return len(self.shapes) + 2


class Presentation:
    def __init__(self, width: int, height: int):  # In the units Office measures with, 12,700 to a point.
        self.width, self.height = width, height
        self.slides: list[Slide] = []
        self.pictures: dict[bytes, tuple[str, bytes]] = {}

    def add_slide(self) -> Slide:
        self.slides.append(Slide(self))
        return self.slides[-1]

    def picture(self, png: bytes) -> str:
        return self.pictures.setdefault(sha256(png).digest(), (f"image{len(self.pictures) + 1}.png", png))[0]

    def save(self) -> BytesIO:
        office = "application/vnd.openxmlformats-officedocument"
        numbers = range(1, len(self.slides) + 1)
        parts = {"presentation.xml": "presentation.main", "slideMasters/slideMaster1.xml": "slideMaster", "slideLayouts/slideLayout1.xml": "slideLayout"} | {f"slides/slide{number}.xml": "slide" for number in numbers}
        levels = "".join(f'<a:lvl{level}pPr><a:defRPr sz="1800"/></a:lvl{level}pPr>' for level in range(1, 10))
        output = BytesIO()

        def relations(*items: tuple[str, str, str, bool]) -> str:
            return f'{HEAD}<Relationships xmlns="{PACKAGE}/relationships">' + "".join(f'<Relationship Id="{name}" Type="{RELATIONS}/{kind}" Target={quoteattr(target)}{" TargetMode=" + quoteattr("External") if outside else ""}/>' for name, kind, target, outside in items) + "</Relationships>"

        with ZipFile(output, "w", ZIP_DEFLATED) as package:
            package.writestr("[Content_Types].xml", f'{HEAD}<Types xmlns="{PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
                             + "".join(f'<Override PartName="/ppt/{part}" ContentType="{office}.presentationml.{kind}+xml"/>' for part, kind in parts.items()) + f'<Override PartName="/ppt/theme/theme1.xml" ContentType="{office}.theme+xml"/></Types>')
            package.writestr("_rels/.rels", relations(("rId1", "officeDocument", "ppt/presentation.xml", False)))
            package.writestr("ppt/presentation.xml", f'{HEAD}<p:presentation {SPACES}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst>' + "".join(f'<p:sldId id="{255 + number}" r:id="rId{number + 1}"/>' for number in numbers)
                             + f'</p:sldIdLst><p:sldSz cx="{self.width}" cy="{self.height}"/><p:notesSz cx="6858000" cy="9144000"/><p:defaultTextStyle>{levels}</p:defaultTextStyle></p:presentation>')
            package.writestr("ppt/_rels/presentation.xml.rels", relations(("rId1", "slideMaster", "slideMasters/slideMaster1.xml", False), *((f"rId{number + 1}", "slide", f"slides/slide{number}.xml", False) for number in numbers), (f"rId{len(self.slides) + 2}", "theme", "theme/theme1.xml", False)))
            package.writestr("ppt/theme/theme1.xml", _theme())
            package.writestr("ppt/slideMasters/slideMaster1.xml", f'{HEAD}<p:sldMaster {SPACES}><p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:effectLst/></p:bgPr></p:bg><p:spTree>{EMPTY_TREE}</p:spTree></p:cSld>'
                             '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
                             f'<p:txStyles><p:titleStyle>{levels}</p:titleStyle><p:bodyStyle>{levels}</p:bodyStyle><p:otherStyle>{levels}</p:otherStyle></p:txStyles></p:sldMaster>')
            package.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", relations(("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml", False), ("rId2", "theme", "../theme/theme1.xml", False)))
            package.writestr("ppt/slideLayouts/slideLayout1.xml", f'{HEAD}<p:sldLayout {SPACES} type="blank" preserve="1"><p:cSld name="Blank"><p:spTree>{EMPTY_TREE}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>')
            package.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", relations(("rId1", "slideMaster", "../slideMasters/slideMaster1.xml", False)))
            for number, slide in zip(numbers, self.slides):
                package.writestr(f"ppt/slides/slide{number}.xml", f'{HEAD}<p:sld {SPACES}><p:cSld><p:spTree>{EMPTY_TREE}{"".join(slide.shapes)}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')
                package.writestr(f"ppt/slides/_rels/slide{number}.xml.rels", relations(("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml", False), *((name, kind, target, outside) for (kind, target, outside), name in slide.relations.items())))
            for name, png in self.pictures.values():
                package.writestr(f"ppt/media/{name}", png)
        output.seek(0)
        return output
