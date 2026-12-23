"""Repair PDF HTTP endpoint."""

from ...shared.pdf_tool import pdf_tool_blueprint
from .processing import repair
from .validation import save_damaged_pdf

repair_pdf_blueprint = pdf_tool_blueprint("repair-pdf", lambda source, _form, progress: repair(source.read_bytes(), progress), "PageKit-repaired-{}.pdf", "application/pdf", save_damaged_pdf)
