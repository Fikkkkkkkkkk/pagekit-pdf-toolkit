"""PDF forms HTTP endpoints."""

from ...shared.pdf_tool import pdf_tool_blueprint
from .processing import change_form, read_form

pdf_forms_blueprint = pdf_tool_blueprint("pdf-forms", lambda source, form, progress: change_form(source.read_bytes(), form.get("fields", ""), progress), "PageKit-form-{}.pdf", "application/pdf")
pdf_forms_read_blueprint = pdf_tool_blueprint("pdf-forms/read", lambda source, form, progress: read_form(source.read_bytes()), "fields-{}.json", "application/json")
