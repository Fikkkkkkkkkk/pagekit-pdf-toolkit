"""Word to PDF HTTP endpoint."""

from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, send_file

from ...shared.progress import progress_for_request

from .office import prepare
from .processing import convert_document
from .storage import request_directory
from .validation import WordToPdfError, save_upload

word_to_pdf_blueprint = Blueprint("word_to_pdf", __name__)


@word_to_pdf_blueprint.post("/api/word-to-pdf/prepare")
def prepare_word_to_pdf():
    """The page is open, so a document may follow: open LibreOffice now to save the visitor that wait."""
    prepare()
    return "", 204


@word_to_pdf_blueprint.post("/api/word-to-pdf")
def word_to_pdf():
    progress = progress_for_request()
    files = request.files.getlist("file")
    if len(files) != 1:
        return jsonify(error="Choose exactly one Word file to convert."), 400
    try:
        with request_directory() as directory:
            upload = directory / "upload.docx"
            save_upload(files[0], upload)
            result = convert_document(upload, directory, progress)
        response = send_file(result, mimetype="application/pdf", as_attachment=True, download_name=f"PageKit-converted-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.pdf")
        response.headers["Cache-Control"] = "no-store"
        return response
    except WordToPdfError as exc:
        return jsonify(error=str(exc)), 400
