"""The two endpoints each Office tool has: convert a file, and open LibreOffice ahead of it."""

from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, send_file

from ..progress import progress_for_request
from .office import prepare
from .processing import convert_document
from ..storage import request_directory
from .validation import Kind, OfficeFileError, save_upload


def office_blueprint(tool: str, kind: Kind, change=None) -> Blueprint:
    """`change` gives a function that alters the file's parts, chosen from the form, or None."""
    blueprint = Blueprint(tool.replace("-", "_"), __name__)

    @blueprint.post(f"/api/{tool}/prepare")
    def open_ahead():
        """The page is open, so a file may follow: open LibreOffice now to save the visitor that wait."""
        prepare()
        return "", 204

    @blueprint.post(f"/api/{tool}")
    def convert():
        progress = progress_for_request()
        files = request.files.getlist("file")
        if len(files) != 1:
            return jsonify(error=f"Choose exactly one {kind.name} file to convert."), 400
        try:
            edit = change(request.form) if change else None
            with request_directory() as directory:
                upload = directory / "upload"
                save_upload(files[0], upload, kind)
                result = convert_document(upload, directory, kind, progress, edit)
            response = send_file(result, mimetype="application/pdf", as_attachment=True, download_name=f"PageKit-converted-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.pdf")
            response.headers["Cache-Control"] = "no-store"
            return response
        except OfficeFileError as exc:
            return jsonify(error=str(exc)), 400

    return blueprint
