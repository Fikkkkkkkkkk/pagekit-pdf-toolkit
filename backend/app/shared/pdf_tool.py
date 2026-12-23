"""The endpoint of a tool that turns one PDF into one download."""

from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, send_file

from ..features.pdf_to_word.validation import WordConversionError, save_validated_pdf
from .progress import progress_for_request
from .storage import request_directory


def pdf_tool_blueprint(tool: str, work, name: str, mimetype: str, save=save_validated_pdf) -> Blueprint:
    """`work` gets the saved PDF, the form, and the progress, and returns the result. `name` holds {} where the time goes."""
    blueprint = Blueprint(tool.replace("-", "_").replace("/", "_"), __name__)

    @blueprint.post(f"/api/{tool}")
    def run():
        progress = progress_for_request()
        files = request.files.getlist("file")
        if len(files) != 1:
            return jsonify(error="Choose exactly one PDF."), 400
        try:
            with request_directory() as directory:
                source = directory / "input.pdf"
                save(files[0], source)
                result = work(source, request.form, progress)
            response = send_file(result, mimetype=mimetype, as_attachment=True, download_name=name.format(f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}"))
            response.headers["Cache-Control"] = "no-store"
            return response
        except WordConversionError as exc:
            return jsonify(error=str(exc)), 400

    return blueprint
