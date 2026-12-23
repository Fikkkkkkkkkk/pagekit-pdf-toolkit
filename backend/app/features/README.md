# Tool features

Each implemented PDF tool has its own package here. Twenty-six packages serve the twenty-six available tools. The hidden Scan to PDF tool reuses `jpg_to_pdf`. The packages are `add_page_numbers`, `compare_pdf`, `compress_pdf`, `crop_pdf`, `edit_pdf`, `excel_to_pdf`, `jpg_to_pdf`, `merge_pdf`, `ocr_pdf`, `organize_pages`, `pdf_forms`, `pdf_to_excel`, `pdf_to_jpg`, `pdf_to_markdown`, `pdf_to_powerpoint`, `pdf_to_word`, `powerpoint_to_pdf`, `protect_pdf`, `redact_pdf`, `repair_pdf`, `rotate_pdf`, `sign_pdf`, `split_pdf`, `unlock_pdf`, `watermark_pdf`, and `word_to_pdf`. The three Office tools have only `routes.py` (Excel also `fit.py`); the rest is in `backend/app/shared/office/`.

A package usually contains:

- `routes.py`: the Flask blueprint and request handling.
- `validation.py`: upload and option checks.
- `processing.py`: the PDF or image work. PDF to Word uses `conversion.py` and `layout.py` instead.
- `storage.py`: the private per-request temporary folder and the 15-minute cleanup of abandoned folders. PDF to JPG has none because it works from request streams in memory. Newer tools use `backend/app/shared/storage.py`.

Compress PDF also keeps its older job endpoints in `jobs.py`.

To add a tool, create its package, register its blueprint and cleanup function in `backend/app/__init__.py`, and add its 413 message there if it has its own size limit. See the definition of done in `DESIGN.md`.
