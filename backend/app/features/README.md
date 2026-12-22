# Tool features

Each implemented PDF tool has its own package here. Fifteen packages serve the fifteen available tools. The hidden Scan to PDF tool reuses `jpg_to_pdf`. The packages are `add_page_numbers`, `compress_pdf`, `crop_pdf`, `edit_pdf`, `jpg_to_pdf`, `merge_pdf`, `organize_pages`, `pdf_to_jpg`, `pdf_to_word`, `protect_pdf`, `rotate_pdf`, `sign_pdf`, `split_pdf`, `unlock_pdf`, and `watermark_pdf`.

A package usually contains:

- `routes.py`: the Flask blueprint and request handling.
- `validation.py`: upload and option checks.
- `processing.py`: the PDF or image work. PDF to Word uses `conversion.py` and `layout.py` instead.
- `storage.py`: the private per-request temporary folder and the 15-minute cleanup of abandoned folders. PDF to JPG has none because it works from request streams in memory.

Compress PDF also keeps its older job endpoints in `jobs.py`.

To add a tool, create its package, register its blueprint and cleanup function in `backend/app/__init__.py`, and add its 413 message there if it has its own size limit. See the definition of done in `DESIGN.md`.
