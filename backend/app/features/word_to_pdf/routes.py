"""Word to PDF HTTP endpoints."""

from ...shared.office.routes import office_blueprint
from ...shared.office.validation import Kind

WORD = Kind("Word", ".docx", ".doc", b"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml", "writer_pdf_Export")
word_to_pdf_blueprint = office_blueprint("word-to-pdf", WORD)
