# PageKit design and delivery plan

## Goal and users

PageKit is a responsive PDF toolkit for students handling lecture notes, assignments, readings, forms, and applications. It should make common document tasks easy to find and understand on a phone or laptop. The first release focuses on local, single-task document work with no account requirement.

## Product principles

- Make the next step obvious, with plain language and useful previews.
- Respect students' time, devices, and privacy. Keep controls lightweight and usable on small screens.
- Show the real availability of every tool. A planned tool must never appear to work before it does.
- Give PageKit its own identity, layout, typography, color, and interaction patterns. Tool categories can reflect familiar PDF tasks, but do not copy iLovePDF branding, page designs, assets, or copy.
- Prefer focused feature modules over a shared abstraction that anticipates requirements we have not built.

## Complete long-term tool catalog

### Organize
- Merge PDF
- Split PDF
- Organize pages: reorder, add, and delete pages
- Rotate PDF
- Add page numbers
- Crop PDF
- Repair PDF
- Scan to PDF

### Optimize
- Compress PDF

### Convert
- PDF to Word
- PDF to PowerPoint
- PDF to Excel
- PDF to JPG and extract images
- PDF to PDF/A
- PDF to Markdown
- Word to PDF
- PowerPoint to PDF
- Excel to PDF
- JPG to PDF (JPG and PNG images; the original Images to PDF scope)
- HTML/webpage to PDF

### Edit
- Edit PDF with text, images, shapes, and annotations
- Add a text or image watermark
- Create, fill, and edit PDF forms

### Security and review
- Protect PDF with a password
- Unlock PDF
- Sign PDF
- Redact PDF
- Compare two PDFs

### PDF intelligence
- OCR for scanned PDFs
- AI PDF summarizer
- Translate PDF

Batch processing and reusable workflows that chain multiple tools are long-term capabilities. Accounts, cloud storage connections, mobile apps, desktop apps, team features, and a public API are future possibilities outside the first release.

## Milestones

### Active release scope (agreed expansion of the original first-release scope)
- Merge PDF
- Split PDF
- Organize pages
- Rotate PDF
- Images to PDF
- Compress PDF
- Add page numbers
- Crop PDF
- PDF to Word
- PDF to JPG (page images; embedded-image extraction remains later)
- Protect PDF
- Unlock PDF
- Watermark PDF (text only in version one)
- Sign PDF (visual signature only)
- Scan to PDF (camera capture only in version one)

The foundation milestone built the app shell, catalog, documentation, and backend health check. Merge PDF, Split PDF, Organize pages, Rotate PDF, Add page numbers, Crop PDF, Compress PDF, PDF to Word, PDF to JPG, Protect PDF, Unlock PDF, text-only Watermark PDF, JPG to PDF, and visual Sign PDF are now available. Camera-based Scan to PDF is built but hidden and unavailable until the user re-enables it. JPG to PDF implements the original Images to PDF release item for JPG and PNG input. PDF to Word was moved into the active release at the user's request on 2026-11-25; Crop PDF, Protect PDF, Watermark PDF, and Unlock PDF on 2026-11-26; PDF to JPG and visual Sign PDF on 2026-11-27; and Scan to PDF on 2026-12-19. The original seven-tool scope is otherwise unchanged.

### Later milestones
- Document preparation: Repair PDF; Scan to PDF page-edge detection, perspective correction, and document cleanup.
- Conversion: PDF to PowerPoint, PDF to Excel, extract embedded images from PDF, PDF to PDF/A, PDF to Markdown, Word to PDF, PowerPoint to PDF, Excel to PDF, HTML/webpage to PDF.
- Editing and review: Edit PDF with text, images, shapes, and annotations; Add an image watermark; Create, fill, and edit PDF forms; Redact PDF; Compare two PDFs.
- Intelligence: OCR for scanned PDFs, AI PDF summarizer, Translate PDF.
- Productivity: Batch processing and reusable workflows that chain multiple tools.

The milestone ordering after the active release is provisional. Moving another tool into or out of the active-release scope requires an explicit agreed change recorded below.

## Main user flow

Choose tool → select files → preview/options → process → download. Each implemented tool should explain accepted file types, size limits, and what processing will do before the user starts. The user can remove or replace files before processing and can retry recoverable errors.

## Architecture and technology

- Frontend: React, TypeScript, and Vite in `frontend/`.
- Backend: Python and Flask in `backend/`.
- Merge PDF uses `pypdf` to combine pages in upload order. It rejects password-protected, invalid, and unreadable files with useful errors.
- Split PDF uses `pypdf` to create one PDF per entered range and Python's standard `zipfile` module to package them in range order. Neither feature uses an external document service or native binary dependency.
- Organize pages uses `pypdf` to validate uploaded PDFs and write a new document in the submitted page order. The frontend uses Mozilla's [`pdfjs-dist`](https://www.npmjs.com/package/pdfjs-dist) to render numbered thumbnails locally in the browser; its worker is bundled with Vite. The backend validates the final page references and insertion position independently of the preview. The original PDFs are not modified.
- Rotate PDF uses the existing `pypdf` to rotate selected pages in 90-degree steps while preserving page order and unselected pages. The frontend uses the existing `pdfjs-dist` dependency to preview every page locally and show chosen orientations. The Flask endpoint validates the uploaded PDF and one rotation value per page before producing a new PDF in memory. The original PDF is not modified.
- Crop PDF uses `pypdf` to set a new crop box on every page from the same relative rectangle. The browser uses `pdfjs-dist` to preview a chosen page and show the selected visible area before processing. The backend maps that area through each page's existing crop box and rotation, preserving page content and order. Cropping hides content outside the box; it is not secure redaction and does not remove that content from the file.
- Compress PDF uses the existing `pypdf` and Pillow dependencies locally. Gentle applies lossless content-stream compression and removes duplicate or unused PDF objects. Balanced recompresses eligible RGB or grayscale images at JPEG quality 75 and downsamples images whose effective resolution at their largest displayed size exceeds 185 dpi. Strong uses JPEG quality 55 and a 120 dpi target, so fine image detail can soften more. Recompressed image streams replace originals only when their encoded bytes are smaller. Images with unknown placement, masks, transparency, unsupported color modes, or inline storage are left unchanged. Text and vector content are not rasterized. The writer clones the whole source document before compression; regression tests check that bookmarks, URL link annotations, a basic form field, document metadata, and page labels survive this path. More complex PDF features, appearance behavior, and digital signatures are not guaranteed; rewriting a signed PDF can invalidate its signature. Results can be larger or nearly unchanged, especially when already optimized; the UI reports actual input and output sizes and percentage saved, including negative savings. Its preview shows the source PDF, so users should inspect the downloaded copy for image quality.
- Add page numbers uses `pypdf` to append a numbered text overlay to every page. Users choose top or bottom and left, center, or right placement, plus a positive starting number. The frontend uses `pdfjs-dist` to preview the first page and approximate number placement. The backend maps positions through each page's existing rotation and crop box, preserves source page order and content, and returns a new PDF in memory. Tight page margins or existing headers and footers may overlap the added number.
- PDF to Word uses the existing `pypdf` for text and image extraction, plus [`python-docx`](https://pypi.org/project/python-docx/) to write editable DOCX files and the `pypdf[image]` Pillow dependency to decode embedded images. `python-docx` 1.2 is MIT licensed and supports Python 3.9+; [Pillow 12.3](https://pypi.org/project/pillow/12.3.0/) is MIT-CMU licensed and supports Python 3.10+. Both were checked for this project's Python 3.10 runtime. This approach keeps conversion local and avoids a paid service. Line right edges are measured from each font's `/Widths` (or Type0 Identity `/W`) plus text-state spacing, so justified paragraphs can be detected without another dependency. Ruled tables are found by joining touching horizontal and vertical rules into grids, and image placement walks the page's drawing instructions (including nested forms) with pypdf's `ContentStream`. Text extraction follows each form's `/Matrix`, `/BBox`, resources, and rectangular clips, reads the page's Square and FreeText annotations, and spaces words by measured glyph gaps (space glyphs in two-byte fonts are found through the font's ToUnicode map). Fill colour is read from the `g`/`rg`/`k`/`sc`/`scn` operators, and Arabic presentation forms are normalized with Python's `unicodedata` (NFKC). Mixed page sizes become separate Word sections, and a lone bottom page number uses a Word paragraph frame (`w:framePr`). Side notes and sideways text are text boxes (`wps:wsp` with `wp:wrapNone`), because Word frames push body text aside. Drawing stack heights (`relativeHeight`) start above 0 and are 1024 apart, because Word does not keep the order of closer values. Vector drawings are rendered with [`pypdfium2`](https://pypi.org/project/pypdfium2/) 5.16 (PDFium, the PDF engine in Chrome; BSD-3-Clause and Apache-2.0, prebuilt Windows wheels, no system tools), opened from memory so no file handle blocks temp-folder cleanup. Text, images, thin grey rules, table areas, and art under filled annotation boxes are switched off before rendering at 144 dpi; what remains is cropped and placed behind the text. A group of 20 or more small coloured shapes that touch (chart data, drawn lettering) is rendered with its own text and the smallest frame around it, and that text leaves the Word flow. Vector art that is neither dense nor clipped inside the page nor overlapping an image becomes native Word shapes (DrawingML `wps:wsp` with custom geometry from PDFium's path segments, page-anchored behind the text); the rest stays a picture. Sideways text is rebuilt from PDFium's character boxes (angle, origin, size, colour, weight), because pypdf can merge sideways words drawn far apart. Text in private-use codes is cropped from a PDFium render and placed as inline pictures. Accents that a font draws but its ToUnicode map omits are found from TrueType `glyf` bounding boxes (read with `struct`). Heading styles are assigned in one pass over the finished document. Layout fidelity follows the approach seen in iLovePDF output: each page size gets left and right margins from where its text and tables sit; line heights are exact and each paragraph's space before is computed so its first baseline lands on the PDF baseline, with any overshoot from tight gaps absorbed by the next gaps (Word puts the baseline of an exact-height line at 80% of its height); and lines of a justified paragraph get Word character spacing (`w:spacing`, whole twips) so Word breaks them where the PDF does. Natural widths come from the font's glyph widths at Word's half-point size; two-byte fonts are mapped to Unicode with pypdf's ToUnicode parser. Text columns are Word sections with their own column widths, separated by continuous section breaks and column breaks. Scanned pages are read by the Tesseract program, called with `subprocess`, and rewritten as ordinary PDF pages before conversion.
- Protect PDF uses `pypdf` with `algorithm="AES-256"` explicitly to create a new PDF that requires an opening password. The installed backend lacked the optional AES dependency, so the existing requirement now includes `pypdf[crypto]`, which installs `cryptography`; no separate PDF library or service was added. The backend rejects already-encrypted and unreadable PDFs, checks both password fields, clones the source document, and writes the protected copy in memory. Passwords are used only during the request and are not logged or stored in files or progress state. The user must retain the password; PageKit cannot recover it. The original remains unchanged.
- Unlock PDF uses the same local `pypdf[crypto]` dependency to decrypt a PDF only with a password supplied by the user. It rejects unencrypted and unreadable files, distinguishes an incorrect password from a file that cannot be decrypted, and clones the decrypted document into an unencrypted copy in memory. The source remains unchanged. Tests verify page order, bookmarks, and metadata in the copied PDF; other complex document features are not guaranteed. Passwords are used only during the request and are not logged or saved in files or progress state. PageKit does not guess, recover, or bypass passwords.
- Watermark PDF version one uses the existing `pypdf` and browser `pdfjs-dist` dependencies; no new package or external service is needed. The editor places controls beside a large page preview on desktop and above it on narrow screens. Users set one line of text; built-in Helvetica, Times, or Courier at 8–72 points; bold, italic, and underline; one of nine positions or a repeated Mosaic; rotation from -180 to 180 degrees; a six-digit RGB color; opacity from 1% to 100%; and over or behind layering. The backend writes a text stream with a PDF transparency graphics state on every page, mapped through each page's crop box and rotation, and keeps the source PDF unchanged. It appends the stream for over-content marks and prepends it for behind-content marks; opaque backgrounds can cover the latter. The built-in fonts use WinAnsi encoding and support Western European characters; unsupported symbols are rejected with a clear message. Long text is reduced to fit the page or a Mosaic tile. A live browser preview approximates font metrics and layering over the source page; the browser then renders the actual generated PDF at the same scale for review before download, with a page selector. Image watermarks remain a later milestone. A watermark is not secure redaction, and rewriting signed PDFs can invalidate their signatures.
- JPG to PDF uses the existing Pillow and `pypdf` dependencies locally. The browser previews JPG and PNG images and submits them in the chosen order; the backend independently validates file count, extension, signature, size, and image decoding. EXIF orientation is applied before embedding. Transparent PNG pixels are composited onto white, and images are encoded as JPEG at quality 90 in the output PDF; this can change image appearance slightly, but source files remain unchanged. A4 and Letter pages keep each image upright within 36-point white margins. Fit to image uses 96 pixels per inch, caps the longest page side at 2000 points, and rotates images when necessary to match the selected portrait or landscape orientation. The PDF contains one page per image. Each file is limited to 25 MB, with 20 files and 100 MB total; images above 50 million pixels are rejected to limit memory use. No new dependency or external service is added.
- PDF to JPG renders every page with the already-installed browser PDF.js at up to 144 dpi and 2400 pixels per side. Users choose compact, balanced, or high browser JPEG quality. The source PDF remains in the browser and is unchanged. Rendered JPG pages, limited to 25 MB each and 100 MB total, are uploaded to the local Flask backend, which validates them with existing Pillow and packages them in order using Python's standard-library `zipfile` as `page-001.jpg`, etc. JPGs and the ZIP are held only for the request, with no feature-specific server temporary files. Page conversion progress counts completed rendered pages; upload progress uses actual bytes sent; ZIP progress counts validated pages and finalization. The UI shows 100% only after the ZIP response is ready. This feature exports page images only; extraction of embedded images remains planned. No new dependency or external processing service is added.
- Sign PDF uses existing browser PDF.js for source and generated page previews, browser canvas for drawing and typed signatures, Pillow for image validation and orientation, and pypdf to add a transparent image object to chosen pages. Users can place one signature per page on multiple pages, resize it, move it, and set a separate rotation angle for each page. Browser placement controls keep the full rotated mark inside the visible page; Flask validates that bound as well as the PDF, image, and page numbers. The output is a new PDF; the original remains unchanged. This is a visual signature only, with no cryptographic signing or signer verification. Rewriting an already digitally signed PDF may invalidate its existing digital signature. No new dependency or external service is added.
- Scan to PDF reuses the JPG to PDF page in a `scan` mode and its `/api/jpg-to-pdf` endpoint, so validation, limits, EXIF orientation, page layout, progress, and temporary-file cleanup are identical. The scan mode adds a camera-first picker (`capture="environment"`, one photo per tap) with a secondary picker for existing photos, gives each camera capture a distinct name because phone cameras often name every photo `image.jpg`, and names the output `PageKit-scan.pdf`. On computers the camera picker opens a normal file chooser. Photos are embedded as taken: there is no edge detection, perspective correction, or contrast cleanup yet. No new dependency, backend code, or external service.
- Conversion reconstructs editable text from positioned PDF fragments. It uses available font names, sizes, and drawing information to approximate bold, italic, underlined text, centered and right-aligned paragraphs, line and paragraph spacing, page breaks, and simple two-column regions (as Word tables). A consistent repeated top-right line is placed in the Word header at its source position; body offsets are measured below that header. It preserves basic page size and extracts embedded images after the text on their source page. Complex columns, tables, exact font metrics, and image placement can still differ because PDF content does not carry Word paragraph or table structure. PDF text extraction order can vary with the source document. A page with too little selectable text and images is treated as likely scanned/image-only, and conversion stops with an OCR-unavailable message. No OCR is performed.
- [`pdf2docx`](https://github.com/ArtifexSoftware/pdf2docx/discussions/374) was considered but not selected: Artifex says it is no longer actively maintained. Its PyMuPDF dependency offers [AGPLv3 or commercial licensing](https://pymupdf.io/licensing), which would require a separate deployment decision. No exact layout preservation is promised.
- Frontend and backend live in separate folders. No database or user accounts in the first release.
- `frontend/src/app/` owns application composition and routing when needed. `frontend/src/features/tool-catalog/` owns the catalog. Future PDF tools each get their own folder under `frontend/src/features/` and `backend/app/features/`.
- Each PDF tool owns its UI, API interaction, validation, and processing logic. Put code in `shared/` only when multiple features genuinely need it. Shared modules may hold common UI primitives, styles, and backend file utilities once they are needed.
- `backend/app/` owns Flask setup and health check. `backend/app/shared/` owns the progress reporter used by all available tools. `frontend/src/app/` also owns the shared site header, footer, and About section (`SiteChrome.tsx`). `frontend/src/shared/` holds the icon set, progress UI and upload helper, the usage-hint card, and global styles.
- All backend tests live in `backend/tests/`. The root `tests/` folder is reserved for future cross-cutting tests.
- All available tools use a shared progress ID for each request. The browser measures upload bytes with XMLHttpRequest and polls a short-lived Flask progress record during processing. Each feature reports completed files, page ranges, pages, or source pages at its own processing boundaries, plus final output writing. The UI keeps processing below 100% until the completed output response arrives. Polling is limited to roughly three requests per second; no elapsed-time estimate is presented. Cancellation signals the processing loop and each tool's request directory is removed as the request exits. Progress records expire after 15 minutes or are deleted by the client after success, error, or cancellation. Progress state is process-local and a multiworker deployment would need worker affinity or a shared store.
- Do not silently change these technology or first-release scope decisions. Explain a blocker and propose the smallest adjustment before changing either.

## File privacy and temporary files

- Temporary uploaded files have a 15-minute maximum retention threshold. The main request flow for every available tool with a private request directory, including Protect PDF, Unlock PDF, Watermark PDF, Sign PDF, and JPG to PDF, deletes it immediately after processing or an error. Abandoned directories are cleaned at startup and during later requests once they reach 15 minutes. Outputs are returned from memory and are not stored as server files. PDF to JPG keeps the PDF in the browser and packages uploaded JPGs from request streams in memory, without a feature-specific temporary directory; the request closes its streams on completion or failure. The older Compress PDF job endpoints also remain available; they delete uploaded files after validation and hold results in memory until download, cancellation, or expiry. Organize pages and Rotate PDF render thumbnails locally before upload; Add page numbers, Crop PDF, Compress PDF, Watermark PDF, JPG to PDF, PDF to JPG, and Sign PDF render previews locally.
- Use private, per-request temporary storage outside public web assets, with unpredictable names and strict file-size and type checks. Never trust a client-supplied path or filename for storage.
- Delete temporary inputs and outputs after completion, failure, cancellation, and expiration. Account for interrupted requests and process restarts with a cleanup mechanism.
- Do not log document contents, passwords, or sensitive filenames. Use HTTPS in deployment and return only the files the request produced.
- Document any third-party processing before introducing it. No cloud storage or external document processing is part of the first release.

## Experience requirements

- Support keyboard use, visible focus, semantic headings, accessible names, adequate contrast, and screen-reader announcements for meaningful status changes.
- Adapt layouts, navigation, file controls, and previews to narrow screens without horizontal scrolling.
- Every tool must provide clear empty, loading/progress, success, and error states. Errors should explain a useful next action; success should identify the output and provide download.
- Confirm potentially destructive page edits before processing and show the resulting order or page selection in the preview.

## Definition of done for a future PDF tool

- The tool implements the choose → select → preview/options → process → download flow and accurately communicates its limits.
- Its frontend and backend logic live in dedicated feature modules; only proven reusable code is shared.
- Input validation, safe temporary-file handling, cleanup, failure handling, and output naming are implemented.
- Keyboard, screen-reader, responsive, loading, empty, success, and error states are verified.
- Meaningful automated tests cover successful processing and important invalid or failure cases; FEATURES.md, TODO.md, and catalog availability are updated.
- A user can complete the task end to end on supported file examples without an account.

## Change log
- 2026-12-22: PDF to Word, at the user's request to fix all remaining problems, now reads scanned pages and keeps more of the PDF. This adds the Tesseract program (Apache-2.0) as an optional install, with its English, Malay, Arabic and page-direction data in `backend/tessdata/`; the separate "OCR for scanned PDFs" tool stays planned.
  - `prepare.py` readies the PDF first: scans are read, turned pages set upright, and filled form fields drawn into the page.
  - `ocr.py` straightens each scan, reads it, and rebuilds it as a page of text, rules and pictures, so columns, tables and lists need no code of their own. Page images go to Tesseract through pipes and never touch the disk. Four pages are read at a time, and progress counts pages read. Doubtful words and table cells are read again on their own, all in one run per language; what stays unsure is shown as a picture.
  - `marks.py` carries links, highlights, underlines, strike-outs and comments onto Word text. Only http, https, mailto and tel links are kept, also on turned pages.
  - Tables without rules become borderless Word tables, also with two columns or some empty cells; table rules keep their colour; chart labels are editable text boxes; pictures blended over colours are placed as the PDF shows them.
  - Pictures and shapes with no text over them now lie in front of the text, so that a click in Word selects them.
  - Each page's drawing instructions are parsed once and its text extracted once, font tables are kept, and drawing numbers are counted instead of searched for: long PDFs convert in roughly 40% less time with the same output. Pages are not split over processes, which would need much more memory.
  - Words within 4 pt of the original: guide 87.5% (iLovePDF 87.7%), court sample 99.2% (iLovePDF 99.3%). Pages unchanged (68 and 8).
- 2026-12-22: PDF to Word, at the user's request to fix every gap found against iLovePDF and to try other kinds of PDF:
  - Columns are found before lines are joined, from a gutter no text crosses with either prose on both sides or lines at different heights. Each stretch is a Word section with real columns; labels beside values stay lines with tabs.
  - Tables keep joined cells, cell shading, right-aligned figures and each row's text height; tables with three unbroken rules are rebuilt from their text gaps.
  - Rules that are neither a table's nor an underline's are drawn as shapes (form lines, dividers); before, they were lost.
  - Subscripts, raised numbers inside formulas, right-to-left paragraphs, and heading levels from section numbers.
  - Images with a soft mask are rendered with PDFium so they fade; multiplied images become see-through.
  - The PDF standard fonts, often written without widths, are measured from pypdf's published metrics. Lines that Word does not justify get their PDF width through their spaces.
  - Added notes keep their own lines, bold and italics; a white box hides a line only if it covers most of it.
  - Words within 4 pt of the original: guide 87.3% (iLovePDF 87.7%), court sample 98.8% (iLovePDF 99.3%). Pages unchanged (68 and 8). OCR is still not included. No dependency or scope change.
- 2026-12-22: PDF to Word, at the user's request, writes numbers and bullets as real Word lists. `lists.py` runs over the finished document, follows each sequence the way Word counts it, gives it its own multi-level list starting at the PDF's number, and removes the typed marker. Indents and tab stops stay on the paragraphs, so positions do not move. It replaces the earlier handling of a single `1.`, `2.` list. No dependency or scope change.
- 2026-12-22: PDF to Word, continuing the user's request to match iLovePDF, now measured by where words land as well as by line breaks:
  - Side notes and sideways text moved from Word frames to text boxes, so they no longer push body text.
  - Baselines, paragraph pitch, table offsets, first-line and hanging indents, and ragged-line widths follow the PDF more closely.
  - Text that pypdf joins across pen jumps is split into its columns; small raised numbers become superscripts; `a.`, `ii.` and `(a)` count as list markers when their text follows closely.
  - Drawings keep the PDF's stacking order in Word, shapes keep their group's opacity, and word pictures have a transparent background so they do not hide table borders.
  - Words within 4 pt of the original: guide 62% → 85% (iLovePDF 88%), court sample 90% → 97% (iLovePDF 99%). Page counts unchanged (68 and 8). No dependency or scope change.
- 2026-12-22: PDF to Word, at the user's request to fix the remaining gaps with iLovePDF:
  - Fonts that are not installed (Gotham Pro, Bebas Neue and similar) get the closest Office font by name and PDF flags.
  - Transliteration letters drawn with accents their text map leaves out (ā, ī, ū, ṭ, ḍ, ṣ) are recovered from the font's glyph outlines.
  - Arabic held only as private symbol codes is placed as a small picture of the word.
  - A shadda quoted in prose is kept, and Arabic in table cells reads in order.
  - Short bold or large lines get Word heading styles (Heading 1–6, ranked by size and numbering depth), stripped to their outline level so the look is unchanged.
  - Left and right margins follow the PDF's own sides, with centred lines shifted to their PDF centre.
  - Indented justified quotes stay justified, and a short line ends its paragraph before a full one.
  - Sideways spine text is rebuilt from PDFium's character boxes, so each word keeps its place and size.
  - Text drawn after a jump keeps its real column.
  - Frames, arrows and bands become native Word shapes (DrawingML); charts, drawn covers, and art clipped or interleaved with images stay pictures.
  - Guide: 68 pages (original 68), body pages 79% of lines identical and on the same page (iLovePDF 80%). Court sample: 100%.
  - No new dependency or scope change.
- 2026-12-22: PDF to Word, at the user's request to match iLovePDF: Word margins come from the PDF's text area per page size; line heights are exact with baseline-accurate gaps; justified lines keep the PDF's line breaks via character spacing; text sizes round to Word's half points instead of truncating; a short line starting at the body edge is no longer mistaken for centred text; labels pushed right with space runs ("...Responden") sit at their real position; list numbers use the text's font and clear the list style's own tab; table cells keep the PDF row height and cap indents so text does not wrap. Lines identical to the original and on the same page: court sample 43% → 100% (iLovePDF 100%); guide body pages 48% → 81% (iLovePDF 80%). Page counts unchanged (8 and 68). No dependency or scope change.
- 2026-12-22: PDF to Word: text lined up in columns (contents rows, lists of abbreviations and symbols, "...Responden" gaps) is reached with tabs at the PDF position when the column repeats on nearby lines or the gap is very wide; runs of 3+ spaces split text into column pieces; list page numbers a little closer to their titles are right-aligned; text-box notes use their rich-text font size and line height; table cells use 2pt side padding and a fixed line height so rows keep their PDF height. Compared against iLovePDF at the user's request: it keeps every line break (real page margins, per-space letter spacing) and draws vector art as native Word shapes; see TODO.md for the plan. No dependency or scope change.
- 2026-12-22: At the user's request, added the `pypdfium2` dependency so PDF to Word keeps vector drawings: cover artwork and logos, charts (as pictures with their labels), appendix frames, arrows, and watermarks are placed as pictures behind the text, and white text stays white over drawn backgrounds. No scope change.
- 2026-12-22: PDF to Word: fixed lines joining (a split line kept its whole row's end; short lines that end together no longer count as a justified margin; list-of-tables rows ending in page numbers are not justified), invented spaces inside words ("Huk uman": pypdf's spaces between text pieces whose measured glyphs touch are removed), quotes drawn right to left after Arabic letters, off-centre signature blocks, and the edges of filled boxes and white fills counting as table rules. New: tables drawn with horizontal rules only, ruled grids drawn in pieces, frames with a touching note box rejected as tables, notes beside a table and same-row side notes kept in place (frames and tabs), and blank gaps above pictures kept so captions stay below them. Sample guide 70 → 68 Word pages (original 68); court sample unchanged at 8. No new dependency or scope change.
- 2026-12-22: PDF to Word: a page whose size differs from the one before starts a new Word section of that size, with side margins scaled for small pages (A5 gets about 38 pt instead of 54 pt). A lone page number at the bottom of a page, and sideways text such as a book spine, are placed in Word frames at their PDF position (sideways text with Word's vertical text direction), so they never push the page onto another. Two-column detection now rejects pages where text crosses the middle between the paired lines. No new dependency or scope change.
- 2026-12-22: At the user's request, added a light/dark mode toggle to the site header. Dark mode inverts the page's colours with a CSS filter and inverts pictures and PDF previews back, so no per-tool stylesheet changed; the choice is saved in the browser and starts from the system setting. No new dependency.
- 2026-12-22: PDF to Word: text keeps its fill colour; near-white text turns black unless a picture lies fully behind it, because drawn backgrounds are not converted. Arabic vowel marks are joined to their letters, Arabic lines are rebuilt right to left in reading order with plain (not presentation-form) letters, and written as right-to-left runs. No new dependency or scope change.
- 2026-12-22: PDF to Word: text outside a placed page's crop box or clip, and text under opaque white Square annotations, is no longer converted; FreeText annotation text is added; forms are placed with their own matrix, fonts, and size; word gaps come from measured glyph widths, so kerned words such as "G aris" are joined and words that follow on the same line start at the right place. No new dependency or scope change.
- 2026-12-22: PDF to Word: ruled tables become bordered Word tables; contents-page numbers stay on their row behind a right tab instead of splitting the page into columns; images float behind the text at their drawn position, crop, and opacity, CMYK images convert, and undrawn resource images are skipped. The 68-page sample guide now converts to 70 Word pages instead of 79. No new dependency or scope change.
- 2026-12-22: Improved PDF to Word fidelity: justified source paragraphs become justified, rewrapping Word paragraphs (line ends are measured from the PDF's own glyph widths); multi-part section numbers keep their tab gap before headings; Symbol-font bullets become real bullets with hanging indents; list paragraphs keep their PDF spacing. No new dependency or scope change.
- 2026-12-22: At the user's request, made Scan to PDF unavailable for now: its catalog entry is planned again and its page is unrouted. The scan-mode code in the JPG to PDF page is kept for re-enabling. Other tools are unchanged.
- 2026-12-19: At the user's request, moved Scan to PDF into the active release. Version one captures pages with the device camera and reuses the JPG to PDF page and endpoint; edge detection and cleanup remain later work. Also moved the Sign PDF tests into `backend/tests/`. Other tools are unchanged.
- 2026-12-19: Brought documentation up to date: recorded the usage-hint and site UI changes below, described current shared frontend modules and test locations, and refreshed the folder READMEs. Moved per-tool instructions from README.md to FEATURES.md and started TODO.md as the single to-do list; README.md now covers only setup and checks. No code or scope change.
- 2026-11-27: Refreshed the site shell. A shared `SiteChrome` module now provides a header with a keyboard-dismissable mobile menu, an About section explaining file handling and tool limits, and a footer that lists available tools by category from the catalog. The hero's tool count is derived from the catalog instead of hard-coded. Tool behavior is unchanged.
- 2026-11-27: Added a shared `UsageHint` instruction card showing short numbered steps on eleven tool pages (Merge PDF, Split PDF, and PDF to Word keep their own instruction sidebars, which already cover these steps). Processing behavior is unchanged.
- 2026-11-27: Added a per-page Sign PDF rotation angle and matching preview/PDF placement, with rotated-bound validation and a reset-to-zero control. Other tools are unchanged.
- 2026-11-27: At the user's request, moved Sign PDF into the active release and implemented visual signatures using existing PDF.js, Pillow, and pypdf dependencies. This does not provide a cryptographic digital signature.
- 2026-11-27: At the user's request, moved PDF to JPG page export into the active release while leaving embedded-image extraction for later. Reused browser PDF.js, Pillow, and Python `zipfile` for local rendering and ZIP packaging, with page-based conversion progress, shared upload and ZIP progress, validation, and no new dependency. Other tools are unchanged.
- 2026-11-26: At the user's request, moved Unlock PDF into the active release. Added local known-password decryption with `pypdf`, validation, shared progress, and 15-minute temporary-file cleanup. No new dependency or other-tool behavior change.
- 2026-11-26: Implemented the original Images to PDF release item as JPG to PDF, accepting ordered JPG and PNG uploads with A4, Letter, or fit-to-image pages and portrait or landscape orientation. Added local EXIF handling, white compositing for transparent PNGs, shared progress, validation, and 15-minute temporary cleanup. No dependency or other-tool behavior change.
- 2026-11-26: Expanded the Watermark PDF editor with a responsive controls-and-preview layout, three built-in font families, size and style controls, a 3×3 position grid, Mosaic, and over/behind layering. Wired the options through validation, local PDF generation, and approximate and generated previews. No new dependency or other-tool change.
- 2026-11-26: Enlarged and centered Watermark PDF previews for desktop and narrow screens. Added a live approximate source-page overlay for text, position, rotation, color, and opacity; the generated-page preview remains the actual output. Backend processing and other tools are unchanged.
- 2026-11-26: At the user's request, moved text-only Watermark PDF into the active release. Added local pypdf text overlays with position, rotation, color, and opacity controls, a rendered preview of the generated PDF, validation, shared progress, and 15-minute temporary-file cleanup. Image watermarks remain planned; no new dependency or other-tool behavior change.
- 2026-11-26: At the user's request, moved Protect PDF into the active release and implemented local AES-256 password protection. Added pypdf's optional crypto dependency after confirming it was missing, along with validation, shared progress, and temporary-file cleanup. Other tools remain unchanged.
- 2026-11-26: Added shared real upload and processing progress to Merge PDF, Split PDF, Organize pages, Rotate PDF, Crop PDF, Add page numbers, Compress PDF, and PDF to Word. Feature processing loops report completed work units; the UI reaches 100% only when the response is ready. Added cancellation and 15-minute progress expiry without changing PDF processing behavior.
- 2026-11-26: Added Compress PDF processing progress based on completed page and image units, with separate upload progress and cancellation. The output is marked 100% only after the PDF is written and ready. Jobs are held in process memory for up to 15 minutes; a multiworker deployment would need a shared job store or worker affinity. Compression settings and other tools are unchanged.
- 2026-11-26: Added Compress PDF upload progress from browser transfer events, an indeterminate state while Flask processes the file, and a completion state. Compression settings and other tools are unchanged.
- 2026-11-26: Lowered only Balanced Compress PDF's displayed-size target from 200 to 185 dpi; Gentle, Strong, JPEG quality, and image-retention behavior are unchanged.
- 2026-11-26: Improved Compress PDF image handling with displayed-size DPI targets and a smaller-encoded-stream check. Cloned the full document and added preservation tests for bookmarks, links, annotations, a basic form, metadata, and page labels. Clarified quality trade-offs and the source-only preview; no dependency or release-scope change.

- 2026-11-26: Implemented Compress PDF with three local compression levels, actual size and savings reporting, image-quality trade-offs, validation, and the 15-minute temporary-file policy. It uses existing dependencies and leaves other PDF tool behavior unchanged.
- 2026-11-26: At the user's request, moved Crop PDF from later milestones into the active release and implemented it with a browser crop preview, relative crop boxes on every page, local validation and processing, and 15-minute temporary-file cleanup. It hides content without securely erasing it. Other tool behavior and technology choices remain unchanged.
- 2026-11-26: Implemented Add page numbers with six placements, a selectable starting number, browser preview, local `pypdf` overlay, validation, and the existing 15-minute temporary-file policy. Marked it available without changing the release scope or other tools.
- 2026-11-26: Implemented Rotate PDF with per-page and whole-document 90-degree turns, browser page previews, backend validation, and the existing 15-minute temporary-file policy. Marked it available without changing the active-release scope or other tools.
- 2026-11-25: Preserved spaces at mixed-font run boundaries, detected underlines drawn as thin filled rectangles, and applied the source's list-paragraph styling to literal bracketed legal markers without automatic numbering. Kept party numbering, header, footer, and page placement rules unchanged.
- 2026-11-25: Changed consecutive, consistently positioned `1.`, `2.`, ... party entries from literal marker text to a real Word numbered list, matching the source list behavior. Bracketed legal markers remain literal text; header, footer, and page placement rules are unchanged.
- 2026-11-25: Reconstructed separately positioned party-list numbers and bracketed legal paragraph markers as literal editable text with PDF-derived tab stops. Kept party continuations aligned to the text column without using automatic Word numbering.
- 2026-11-25: Place consistent repeated top-right PDF text in the Word header and measure the first body paragraph from Word's effective body origin below the header. Kept footer numbering and page-break rules unchanged.
- 2026-11-25: Give each PDF-to-Word download a unique name and disable response caching so a new conversion can be distinguished from older DOCX files during pagination review.
- 2026-11-25: Corrected PDF-to-Word page assembly so each source page starts with a break on its first Word paragraph instead of a standalone break that could create an empty page after overflow. Text outside a PDF page's visible crop area is omitted from Word layout. A consistent sequence of centered page numbers near the page bottom is placed in an editable Word footer field instead of body paragraphs, and near-edge body spacing is adjusted to fit. Added regression coverage for full and blank source pages.
- 2026-11-25: Improved PDF to Word layout reconstruction using positioned text and available font/style information. Added editable alignment, spacing, underlines, and simple column tables without changing dependencies or other PDF tools.
- 2026-11-25: At the user's request, added PDF to Word to the active release scope and implemented local conversion with `pypdf`, `python-docx`, and Pillow. Recorded the converter's layout limits and OCR boundary. Other scope and technology decisions remain unchanged.
- 2026-11-25: Implemented Organize pages with local PDF.js thumbnails and backend `pypdf` processing. Kept the first-release scope, frameworks, and 15-minute temporary-file policy unchanged.
- 2026-11-25: Combined the Merge PDF and Split PDF implementations. Merge PDF uses `pypdf`; Split PDF uses `pypdf` and standard-library ZIP creation. Both use a 15-minute temporary-file retention threshold. No scope or framework change.
- 2026-11-24: Initial product plan, locked first-release scope, technology choices, and foundation milestone recorded.
