"""Redact PDF HTTP endpoints."""

from ...shared.pdf_tool import pdf_tool_blueprint
from .processing import find_words, redact_document

redact_pdf_blueprint = pdf_tool_blueprint("redact-pdf", lambda source, form, progress: redact_document(source.read_bytes(), form.get("boxes", ""), progress), "PageKit-redacted-{}.pdf", "application/pdf")
redact_find_blueprint = pdf_tool_blueprint("redact-pdf/find", lambda source, form, progress: find_words(source.read_bytes(), form.get("words", "")), "found-{}.json", "application/json")
