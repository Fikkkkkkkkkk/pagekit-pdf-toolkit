"""OCR for scanned PDFs HTTP endpoint."""

from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, send_file

from ...shared.progress import progress_for_request
from ..pdf_to_word.validation import WordConversionError, save_validated_pdf
from .processing import make_searchable
from .storage import request_directory

ocr_pdf_blueprint = Blueprint("ocr_pdf", __name__)


@ocr_pdf_blueprint.post("/api/ocr-pdf")
def ocr_pdf():
    progress = progress_for_request()
    files = request.files.getlist("file")
    if len(files) != 1:
        return jsonify(error="Choose exactly one PDF."), 400
    try:
        with request_directory() as directory:
            source = directory / "input.pdf"
            save_validated_pdf(files[0], source)
            result = make_searchable(source.read_bytes(), progress)
        response = send_file(result, mimetype="application/pdf", as_attachment=True, download_name=f"PageKit-searchable-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.pdf")
        response.headers["Cache-Control"] = "no-store"
        return response
    except WordConversionError as exc:
        return jsonify(error=str(exc)), 400
