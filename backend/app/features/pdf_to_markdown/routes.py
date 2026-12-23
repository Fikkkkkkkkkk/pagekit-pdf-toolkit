"""PDF to Markdown HTTP endpoint."""

from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, send_file

from ...shared.progress import progress_for_request
from ..pdf_to_word.validation import WordConversionError, save_validated_pdf
from .processing import convert_to_markdown
from .storage import request_directory

pdf_to_markdown_blueprint = Blueprint("pdf_to_markdown", __name__)


@pdf_to_markdown_blueprint.post("/api/pdf-to-markdown")
def pdf_to_markdown():
    progress = progress_for_request()
    files = request.files.getlist("file")
    if len(files) != 1:
        return jsonify(error="Choose exactly one PDF."), 400
    try:
        with request_directory() as directory:
            source = directory / "input.pdf"
            save_validated_pdf(files[0], source)
            result = convert_to_markdown(source, progress)
        response = send_file(result, mimetype="text/markdown; charset=utf-8", as_attachment=True, download_name=f"PageKit-converted-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.md")
        response.headers["Cache-Control"] = "no-store"
        return response
    except WordConversionError as exc:
        return jsonify(error=str(exc)), 400
