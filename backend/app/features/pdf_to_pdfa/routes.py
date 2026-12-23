"""PDF to PDF/A HTTP endpoint."""

from ...shared.pdf_tool import pdf_tool_blueprint
from .processing import convert

pdf_to_pdfa_blueprint = pdf_tool_blueprint("pdf-to-pdfa", lambda source, _form, progress: convert(source, progress), "PageKit-pdfa-{}.pdf", "application/pdf")
