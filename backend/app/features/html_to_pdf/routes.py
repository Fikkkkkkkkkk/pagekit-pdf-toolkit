"""HTML to PDF HTTP endpoint."""

from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, send_file

from ...shared.progress import progress_for_request
from ...shared.storage import request_directory
from .processing import convert_page
from .validation import HtmlConversionError, read_address, read_html, read_options

html_to_pdf_blueprint = Blueprint("html_to_pdf", __name__)


@html_to_pdf_blueprint.post("/api/html-to-pdf")
def convert():
    progress = progress_for_request()
    files, address = request.files.getlist("file"), request.form.get("url", "")
    if len(files) + bool(address.strip()) != 1:
        return jsonify(error="Enter one web address, or choose one HTML file."), 400
    try:
        options = read_options(request.form)
        page = None if files else read_address(address)
        upload = read_html(files[0]) if files else None
        with request_directory() as directory:
            result = convert_page(page, upload, directory, options, progress)
        response = send_file(result, mimetype="application/pdf", as_attachment=True, download_name=f"PageKit-webpage-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.pdf")
        response.headers["Cache-Control"] = "no-store"
        return response
    except HtmlConversionError as exc:
        return jsonify(error=str(exc)), 400
