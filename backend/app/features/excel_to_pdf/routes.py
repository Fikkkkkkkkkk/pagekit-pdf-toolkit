"""Excel to PDF HTTP endpoints."""

from ...shared.office.routes import office_blueprint
from ...shared.office.validation import Kind, OfficeFileError
from .fit import fit_width

EXCEL = Kind("Excel", ".xlsx", ".xls", b"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml", "calc_pdf_Export")


def _change(form):
    layout = form.get("layout", "file")
    if layout not in ("fit", "file"):
        raise OfficeFileError("Choose how the sheets should be placed on the pages.")
    return fit_width if layout == "fit" else None


excel_to_pdf_blueprint = office_blueprint("excel-to-pdf", EXCEL, _change)
