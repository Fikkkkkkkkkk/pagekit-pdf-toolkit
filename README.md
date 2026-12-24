# PageKit

**A free PDF toolkit for students.** Merge lecture notes, edit a handout, turn a scan into searchable text, or convert a Word file, all in one place, with no account and no watermarks added to your work.

![PageKit's home page](docs/screenshots/home.png)

## What makes it interesting

- **28 working tools, all free.** There is no paid plan, and no sign-up.
- **It runs on your own computer or server.** Files are not sent to a cloud service. They are processed in a private temporary folder that is deleted when the work is done or fails.
- **It edits the real PDF.** Edit PDF changes the words and pictures already on a page, instead of only drawing on top of them.
- **Redaction that removes.** Redact PDF takes the hidden words and pictures out of the file, rather than covering them with a black box.
- **Arabic is treated as a first-class script.** Arabic text works in Edit PDF, watermarks, PDF to Word, and OCR, which also reads English and Malay.
- **Many files at once.** Most converters take up to 20 files and give back one ZIP.
- **Honest progress.** The progress bar counts finished work, never a guess based on time, and every job can be cancelled.
- **Made for everyone.** It has a dark mode, fits a phone screen, and works with a keyboard.

## Screenshots

| Find a tool | Edit a PDF, in dark mode |
|---|---|
| ![The tool library with search and categories](docs/screenshots/tools.png) | ![Edit PDF with a page of notes open](docs/screenshots/edit-pdf-dark.png) |

![Designing a watermark with a live preview](docs/screenshots/watermark-pdf.png)

## The tools

| Group | Tools |
|---|---|
| **Organize** | Merge, Split, Organize pages, Rotate, Add page numbers, Crop, Repair |
| **Optimize** | Compress |
| **Convert from PDF** | PDF to Word, PowerPoint, Excel, JPG, Markdown, and PDF/A for archiving |
| **Convert to PDF** | Word, PowerPoint, Excel, JPG and PNG, HTML and web pages |
| **Edit** | Edit PDF, Watermark, PDF forms with calculations |
| **Security and review** | Protect, Unlock, Sign (a visual signature), Redact, Compare two PDFs |
| **Scans** | OCR for scanned PDFs |

[FEATURES.md](FEATURES.md) explains how each tool works and what its limits are.

## Get started

You need **Node.js** 20.19+ or 22.12+ with npm, and **Python** 3.10+. The commands below are for Windows PowerShell.

**1. Get the code**

```powershell
git clone https://github.com/Fikkkkkkkkkk/pagekit-pdf-toolkit.git
cd pagekit-pdf-toolkit
```

**2. Start the backend**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m flask --app app run --debug
```

**3. Start the frontend** in a second terminal, from the project folder

```powershell
cd frontend
npm install
npm run dev
```

Open the address that Vite prints, usually `http://localhost:5173`. No environment variables or database are needed. If PowerShell blocks `npm`, use `npm.cmd`.

**Next time**, one command from the project folder starts both and opens the browser. Close its window to stop PageKit.

```powershell
powershell -ExecutionPolicy Bypass -File .\start-pagekit.ps1
```

### Extra programs for some tools

Most tools work without these. Install them on the computer that runs the backend; visitors need only a browser.

| Program | Needed for | Install on Windows |
|---|---|---|
| [LibreOffice](https://www.libreoffice.org/) | Word, PowerPoint, and Excel to PDF | `winget install TheDocumentFoundation.LibreOffice` |
| [Google Chrome](https://www.google.com/chrome/) or Chromium | HTML to PDF | `winget install Google.Chrome` |
| Java (tested with 21) and [veraPDF](https://verapdf.org/software/) | PDF to PDF/A | See below |
| [Tesseract 5](https://github.com/tesseract-ocr/tesseract) | OCR, and scanned pages in PDF to Word, PDF to Markdown, and Edit PDF | `winget install UB-Mannheim.TesseractOCR` |

For PDF to PDF/A, install Java (`winget install Microsoft.OpenJDK.21`), run the veraPDF installer with the `veraPDF CLI` part, and copy `cli-<version>.jar` from its `bin` folder into `backend/verapdf/`. Git ignores that folder.

The language data for Tesseract is already in `backend/tessdata/`. On Linux, `chrome-headless-shell` also works for HTML to PDF, and the backend should run as a normal user, because Chrome's safety sandbox does not start as root.

## Built with

React, TypeScript, and Vite with PDF.js in the browser; Python and Flask with pypdf, PDFium, Pillow, and python-docx on the server.

```text
frontend/src/features/   one folder for each tool's page
backend/app/features/    one folder for each tool's processing
backend/tests/           backend tests
```

## Run the checks

```powershell
# From backend/: all tests
.\.venv\Scripts\python -m unittest discover -s tests

# From frontend/: type-check and build
npm run build
```

## Good to know

- PageKit is still being developed, and it has not been set up for public hosting yet.
- Conversions are not perfect. Check the result before you hand it in, above all for scans and complex layouts.
- Sign PDF places a picture of a signature. It is not a certified digital signature.
- HTML to PDF is the one tool that goes online: it opens the web page you ask for.

## More documentation

- [FEATURES.md](FEATURES.md): how to use each tool, and its limits
- [DESIGN.md](DESIGN.md): goals, technical decisions, privacy rules, and the change log
- [TODO.md](TODO.md): what is planned and what is done
- [CLAUDE.md](CLAUDE.md): working rules for AI coding assistants
