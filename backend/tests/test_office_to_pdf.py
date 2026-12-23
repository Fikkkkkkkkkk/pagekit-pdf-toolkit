"""PowerPoint to PDF and Excel to PDF. What they share with Word to PDF is tested in test_word_to_pdf."""

import re
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader

from app import create_app
from app.features.excel_to_pdf.fit import fit_width
from app.shared import storage
from app.shared.office import office, processing, validation
from app.shared.office.office import find_office

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
TYPE = "application/vnd.openxmlformats-officedocument."


def package(main: str, main_type: str, parts: dict[str, str], types: dict[str, str]) -> bytes:
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        overrides = "".join(f'<Override PartName="/{name}" ContentType="{TYPE}{kind}+xml"/>' for name, kind in {main: main_type, **types}.items())
        target.writestr("[Content_Types].xml", f'<Types xmlns="{PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>{overrides}</Types>')
        target.writestr("_rels/.rels", relations(f"officeDocument|{main}"))
        for name, content in parts.items():
            target.writestr(name, content)
    return output.getvalue()


def relations(*entries: str) -> str:
    return f'<Relationships xmlns="{PACKAGE}/relationships">' + "".join(
        '<Relationship Id="r{}" Type="{}/{}" Target="{}"/>'.format(number, OFFICE, *entry.split("|")) for number, entry in enumerate(entries, 1)) + "</Relationships>"


def excel_file(columns: int = 3, extra: str = "") -> bytes:
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[:columns]
    cells = "".join(f'<c r="{letter}1" t="inlineStr"><is><t>Column {letter}</t></is></c>' for letter in letters)
    sheet = f'<worksheet xmlns="{MAIN}"><sheetFormatPr defaultRowHeight="15" defaultColWidth="12"/><sheetData><row r="1">{cells}</row><row r="2">{extra}</row></sheetData></worksheet>'
    book = f'<workbook xmlns="{MAIN}" xmlns:r="{OFFICE}"><sheets><sheet name="One" sheetId="1" r:id="r1"/></sheets></workbook>'
    return package("xl/workbook.xml", "spreadsheetml.sheet.main", {"xl/workbook.xml": book, "xl/_rels/workbook.xml.rels": relations("worksheet|worksheets/sheet1.xml"), "xl/worksheets/sheet1.xml": sheet},
                   {"xl/worksheets/sheet1.xml": "spreadsheetml.worksheet"})


def powerpoint_file(*slides: str) -> bytes:
    space = f'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="{OFFICE}" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
    group = '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
    parts = {
        "ppt/presentation.xml": f'<p:presentation {space}><p:sldIdLst>' + "".join(f'<p:sldId id="{256 + number}" r:id="r{number}"/>' for number in range(1, len(slides) + 1)) + '</p:sldIdLst><p:sldSz cx="9144000" cy="5143500"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>',
        "ppt/_rels/presentation.xml.rels": relations(*(f"slide|slides/slide{number}.xml" for number in range(1, len(slides) + 1))),
    }
    for number, words in enumerate(slides, 1):
        parts[f"ppt/slides/slide{number}.xml"] = (
            f'<p:sld {space}><p:cSld><p:spTree>{group}<p:sp><p:nvSpPr><p:cNvPr id="2" name="Text"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="500000" y="500000"/><a:ext cx="6000000" cy="900000"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:p><a:r><a:rPr sz="2400"/><a:t>{words}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>')
    return package("ppt/presentation.xml", "presentationml.presentation.main", parts, {f"ppt/slides/slide{number}.xml": "presentationml.slide" for number in range(1, len(slides) + 1)})


class OfficeCase(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()  # Not the folder of a PageKit that is running.
        self.addCleanup(root.cleanup)
        own = patch.object(storage, "TEMP_ROOT", Path(root.name) / "office")
        own.start()
        self.addCleanup(own.stop)
        self.client = create_app().test_client()

    def post(self, tool, data, name, **fields):
        return self.client.post(f"/api/{tool}-to-pdf", data={"file": (BytesIO(data), name), **fields})

    def assert_refused(self, words, *args, **fields):
        response = self.post(*args, **fields)
        self.assertEqual(response.status_code, 400)
        self.assertIn(words, response.get_json()["error"])


class ChecksTests(OfficeCase):
    def test_refuses_wrong_files(self):
        with patch.object(processing, "find_office", return_value="soffice"):
            for tool, name, other in (("powerpoint", "a.pptx", excel_file()), ("excel", "a.xlsx", powerpoint_file("Hi"))):
                self.assert_refused("extension", tool, other, "a.pdf")
                self.assert_refused("empty", tool, b"", name)
                self.assert_refused("password", tool, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"x" * 600, name)
                self.assert_refused("damaged", tool, b"not a zip", name)
                self.assertEqual(self.post(tool, other, name).status_code, 400)  # The other program's file under this name.
        self.assert_refused("placed on the pages", "excel", excel_file(), "a.xlsx", layout="odd")

    def test_too_large_request(self):
        self.client.application.config["MAX_CONTENT_LENGTH"] = 100
        for tool, name in (("powerpoint", "PowerPoint"), ("excel", "Excel")):
            response = self.post(tool, excel_file(), "a.xlsx")
            self.assertEqual(response.status_code, 413)
            self.assertIn(name, response.get_json()["error"])

    def test_formulas_that_reach_outside_are_taken_out_and_their_values_kept(self):
        def cleaned(formula):
            return validation._without_links("xl/worksheets/sheet1.xml", f'<worksheet><c r="A1"><f>{formula}</f><v>7</v></c></worksheet>'.encode())
        for formula in ('WEBSERVICE("http://10.0.0.1/")', 'webservice ("http://10.0.0.1/")', "cmd|'/c calc'!A1", 'DDE("a","b","c")', "'file:///C:/secret/[a.xlsx]S'!A1"):
            self.assertNotIn(b"<f>", cleaned(formula), formula)
            self.assertIn(b"<v>7</v>", cleaned(formula))
        self.assertIn(b"<f>SUM(A1:A3)</f>", cleaned("SUM(A1:A3)"))
        self.assertNotIn(b"ddeLink", validation._without_links("xl/externallinks/externallink1.xml", b'<externalLink><ddeLink ddeService="cmd" ddeTopic="/c calc"/></externalLink>'))


class FitWidthTests(unittest.TestCase):
    def fit(self, sheet):
        return fit_width("xl/worksheets/sheet1.xml", sheet.encode()).decode()

    def test_narrow_sheet_stays_upright_and_wide_one_is_turned(self):
        cells = '<sheetData><row><c r="{}1"/></row></sheetData>'
        narrow = self.fit(f'<worksheet xmlns="m">{cells.format("C")}</worksheet>')
        self.assertIn('<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>', narrow)
        self.assertIn('</sheetData><pageSetup fitToWidth="1" fitToHeight="0"/>', narrow)
        self.assertIn('orientation="landscape"', self.fit(f'<worksheet xmlns="m">{cells.format("Z")}</worksheet>'))
        hidden = self.fit(f'<worksheet xmlns="m"><cols><col min="4" max="26" width="9" hidden="1"/></cols>{cells.format("Z")}</worksheet>')
        self.assertNotIn("landscape", hidden)

    def test_keeps_what_the_file_already_sets(self):
        sheet = self.fit('<x:worksheet xmlns:x="m"><x:sheetPr codeName="S"><x:tabColor rgb="FF"/></x:sheetPr><x:sheetData/><x:pageMargins left="1"/><x:pageSetup paperSize="8" scale="50" orientation="portrait"/><x:drawing/></x:worksheet>')
        self.assertIn('<x:sheetPr codeName="S"><x:tabColor rgb="FF"/><x:pageSetUpPr fitToPage="1"/></x:sheetPr>', sheet)
        self.assertIn('<x:pageSetup paperSize="8" orientation="portrait" fitToWidth="1" fitToHeight="0"/><x:drawing/>', sheet)

    def test_other_parts_are_left_alone(self):
        self.assertEqual(fit_width("xl/workbook.xml", b"<workbook/>"), b"<workbook/>")


@unittest.skipUnless(find_office(), "LibreOffice is not installed")
class ConversionTests(OfficeCase):
    def tearDown(self):
        office.close_spare()
        self.assertEqual(list(storage.TEMP_ROOT.glob("request-*")), [])

    def test_powerpoint_gives_a_page_for_each_slide(self):
        response = self.post("powerpoint", powerpoint_file("First slide", "Second slide"), "a.pptx")
        self.assertEqual(response.status_code, 200)
        self.assertRegex(response.headers["Content-Disposition"], r"PageKit-converted-\w+\.pdf")
        pages = PdfReader(BytesIO(response.data)).pages
        self.assertEqual([page.extract_text().strip() for page in pages], ["First slide", "Second slide"])
        self.assertAlmostEqual(float(pages[0].mediabox.width) / float(pages[0].mediabox.height), 16 / 9, places=2)

    def test_charts_are_drawn(self):
        points = "".join(f'<c:pt idx="{number}"><c:v>{number + 1}</c:v></c:pt>' for number in range(3))
        chart = f'<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><c:chart><c:title><c:tx><c:rich><a:bodyPr/><a:p><a:r><a:t>Costs so far</a:t></a:r></a:p></c:rich></c:tx></c:title><c:plotArea><c:barChart><c:barDir val="col"/><c:ser><c:idx val="0"/><c:order val="0"/><c:val><c:numRef><c:f>One!$A$1:$A$3</c:f><c:numCache><c:ptCount val="3"/>{points}</c:numCache></c:numRef></c:val></c:ser><c:axId val="1"/><c:axId val="2"/></c:barChart><c:catAx><c:axId val="1"/><c:axPos val="b"/><c:crossAx val="2"/></c:catAx><c:valAx><c:axId val="2"/><c:axPos val="l"/><c:crossAx val="1"/></c:valAx></c:plotArea></c:chart></c:chartSpace>'
        drawing = f'<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><xdr:twoCellAnchor><xdr:from><xdr:col>1</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>4</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from><xdr:to><xdr:col>6</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>20</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to><xdr:graphicFrame macro=""><xdr:nvGraphicFramePr><xdr:cNvPr id="2" name="Chart"/><xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr><xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" xmlns:r="{OFFICE}" r:id="r1"/></a:graphicData></a:graphic></xdr:graphicFrame><xdr:clientData/></xdr:twoCellAnchor></xdr:wsDr>'
        with zipfile.ZipFile(BytesIO(excel_file())) as source:
            parts = {name: source.read(name).decode() for name in source.namelist()}
        types = "".join(f'<Override PartName="/xl/{name}" ContentType="{TYPE}{kind}+xml"/>' for name, kind in (("drawings/drawing1.xml", "drawing"), ("charts/chart1.xml", "drawingml.chart")))
        parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace("</Types>", types + "</Types>")
        parts["xl/worksheets/sheet1.xml"] = parts["xl/worksheets/sheet1.xml"].replace("</worksheet>", f'<drawing xmlns:r="{OFFICE}" r:id="r1"/></worksheet>')
        parts |= {"xl/worksheets/_rels/sheet1.xml.rels": relations("drawing|../drawings/drawing1.xml"), "xl/drawings/drawing1.xml": drawing, "xl/drawings/_rels/drawing1.xml.rels": relations("chart|../charts/chart1.xml"), "xl/charts/chart1.xml": chart}
        output = BytesIO()
        with zipfile.ZipFile(output, "w") as target:
            for name, content in parts.items():
                target.writestr(name, content)
        response = self.post("excel", output.getvalue(), "a.xlsx")
        self.assertIn("Costs so far", PdfReader(BytesIO(response.data)).pages[0].extract_text())

    def test_excel_follows_the_file_or_fits_the_columns(self):
        saved = '<c r="A2"><f>WEBSERVICE("http://127.0.0.1:9/")</f><v>4321</v></c>'
        pages = {layout: PdfReader(BytesIO(self.post("excel", excel_file(16, saved), "a.xlsx", **fields).data)).pages for layout, fields in (("file", {}), ("fit", {"layout": "fit"}))}
        self.assertGreater(len(pages["file"]), 1)
        self.assertEqual(len(pages["fit"]), 1)
        self.assertGreater(pages["fit"][0].mediabox.width, pages["fit"][0].mediabox.height)
        text = pages["fit"][0].extract_text()
        self.assertTrue(all(re.search(rf"Column {letter}\b", text) for letter in "ABCDEFGHIJKLMNOP"))
        self.assertIn("4321", text)


if __name__ == "__main__":
    unittest.main()
