# Project-level tests

This folder is for cross-cutting tests. Per-feature backend tests live in `backend/tests/`.

It currently also holds `test_sign_pdf.py`, the Sign PDF endpoint tests. The backend test command does not discover this folder, so run it separately from the repository root:

```powershell
backend\.venv\Scripts\python -m unittest discover -s tests
```
