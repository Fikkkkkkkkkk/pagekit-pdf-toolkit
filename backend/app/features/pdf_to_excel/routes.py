"""PDF to Excel HTTP endpoint."""

from ...shared.pdf_tool import pdf_tool_blueprint
from .processing import convert_to_excel

pdf_to_excel_blueprint = pdf_tool_blueprint("pdf-to-excel", convert_to_excel, "PageKit-converted-{}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
