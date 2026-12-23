"""Compare two PDFs HTTP endpoint."""

import json
from base64 import b64encode
from datetime import datetime, timezone
from io import BytesIO

from flask import Blueprint, jsonify, request, send_file

from ...shared.progress import progress_for_request
from ...shared.storage import request_directory
from ..pdf_to_word.validation import WordConversionError, save_validated_pdf
from .processing import compare_looks, compare_words

compare_pdf_blueprint = Blueprint("compare_pdf", __name__)


@compare_pdf_blueprint.post("/api/compare-pdf")
def compare_pdf():
    progress = progress_for_request()
    files = [request.files.getlist(name) for name in ("file", "other")]
    if any(len(each) != 1 for each in files):
        return jsonify(error="Choose two PDFs: the old one and the new one."), 400
    compare = {"words": compare_words, "looks": compare_looks}.get(request.form.get("mode", "words"))
    if compare is None:
        return jsonify(error="Choose what to compare: the words or the looks."), 400
    try:
        with request_directory() as directory:
            data = []
            for number, (upload,) in enumerate(files):
                path = directory / f"{number}.pdf"
                save_validated_pdf(upload, path)
                data.append(path.read_bytes())
            report, summary = compare(*data, progress)
        result = BytesIO(json.dumps({**summary, "report": b64encode(report).decode("ascii")}).encode())
        response = send_file(result, mimetype="application/json", as_attachment=True, download_name=f"PageKit-comparison-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.pdf")
        response.headers["Cache-Control"] = "no-store"
        return response
    except WordConversionError as exc:
        return jsonify(error=str(exc)), 400
