"""PowerPoint to PDF HTTP endpoints."""

from ...shared.office.routes import office_blueprint
from ...shared.office.validation import Kind

POWERPOINT = Kind("PowerPoint", ".pptx", ".ppt", b"application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml", "impress_pdf_Export")
powerpoint_to_pdf_blueprint = office_blueprint("powerpoint-to-pdf", POWERPOINT)
