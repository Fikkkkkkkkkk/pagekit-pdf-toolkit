"""HTTP endpoint for Edit PDF."""

from flask import Blueprint, jsonify, request, send_file

from ...shared.progress import progress_for_request
from .processing import edit_document, read_scan
from .storage import request_directory
from .validation import MAX_EDITS_BYTES, MAX_EMOJI, MAX_IMAGES, EditValidationError, save_image, save_pdf

edit_pdf_blueprint = Blueprint("edit_pdf", __name__)


@edit_pdf_blueprint.post("/api/edit-pdf/scan")
def scan_words():
    """The words of one scanned page, so that the page editor can offer them for changing."""
    pdfs, page = request.files.getlist("file"), request.form.get("page", "", str)
    if len(pdfs) != 1:
        return jsonify(error="Choose one PDF to edit."), 400
    try:
        with request_directory() as directory:
            save_pdf(pdfs[0], directory / "source.pdf")
            found = read_scan((directory / "source.pdf").read_bytes(), page)
        response = jsonify(found)
        response.headers["Cache-Control"] = "no-store"
        return response
    except EditValidationError as exc:
        return jsonify(error=str(exc)), 400


@edit_pdf_blueprint.post("/api/edit-pdf")
def edit_pdf():
    request.max_form_memory_size = MAX_EDITS_BYTES  # Pen strokes can outgrow Flask's 500 kB default.
    pdfs = request.files.getlist("file")
    images, emoji = request.files.getlist("images"), request.files.getlist("emoji")
    if len(pdfs) != 1:
        return jsonify(error="Choose one PDF to edit."), 400
    if len(images) > MAX_IMAGES:
        return jsonify(error=f"Add no more than {MAX_IMAGES} different images."), 400
    if len(emoji) > MAX_EMOJI:
        return jsonify(error=f"Add no more than {MAX_EMOJI} different emoji and words in scripts such as Hindi or Thai."), 400
    try:
        with request_directory() as directory:
            pdf_path = directory / "source.pdf"
            save_pdf(pdfs[0], pdf_path)
            paths = [directory / f"image-{index}" for index in range(len(images) + len(emoji))]
            for upload, path in zip(images + emoji, paths):
                save_image(upload, path)
            output = edit_document(pdf_path, paths[:len(images)], paths[len(images):], request.form.get("edits", ""), progress_for_request(), request.form.get("flow", ""))
        response = send_file(output, mimetype="application/pdf", as_attachment=True, download_name="PageKit-edited.pdf")
        response.headers["Cache-Control"] = "no-store"
        return response
    except EditValidationError as exc:
        return jsonify(error=str(exc)), 400
