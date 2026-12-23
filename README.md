# PageKit

PageKit is a student-focused PDF toolkit with a React frontend and a local Flask backend. No accounts, database, or environment variables are needed.

## Documentation

- [FEATURES.md](FEATURES.md): how each available tool works, its limits, and how to try it.
- [TODO.md](TODO.md): planned changes, fixes, and features, plus completed work.
- [DESIGN.md](DESIGN.md): product goals, the full planned catalog, scope, architecture decisions, and the change log.
- [CLAUDE.md](CLAUDE.md): working rules for AI coding assistants.

## Requirements

- Node.js 20.19+ or 22.12+ and npm
- Python 3.10+
- Optional, for OCR for scanned PDFs, and for scanned pages in PDF to Word, PDF to Markdown, and Edit PDF: Tesseract 5 (`winget install UB-Mannheim.TesseractOCR`). Its language data is already in `backend/tessdata/`.
- For Word, PowerPoint, and Excel to PDF: LibreOffice (`winget install TheDocumentFoundation.LibreOffice`). It must be installed on the computer or server that runs the backend; visitors need only a browser.
- For HTML to PDF: Google Chrome (`winget install Google.Chrome`) or Chromium, on the computer or server that runs the backend. The smaller `chrome-headless-shell` also works. On Linux, run the backend as a normal user: Chrome refuses to start its safety sandbox as root.

## Start the frontend

```powershell
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite (usually `http://localhost:5173`). On Windows PowerShell systems that block `npm.ps1`, use `npm.cmd` in the commands above. Vite proxies `/api` requests to the Flask server at `127.0.0.1:5000`.

## Start the backend

In a second terminal:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m flask --app app run --debug
```

The health check is at `http://127.0.0.1:5000/api/health` and returns `{"status":"ok"}`.

## Checks

Run `npm run build` in `frontend/` to type-check and build the frontend. After installing the backend requirements, run all backend tests from `backend/`:

```powershell
.\.venv\Scripts\python -m unittest discover -s tests
```