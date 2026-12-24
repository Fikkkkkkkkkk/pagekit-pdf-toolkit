# PageKit to-do

Every planned change, fix, and new feature goes here. Move items to **Done** with the date once finished.

- Details of how each available tool works belong in [FEATURES.md](FEATURES.md).
- The long-term tool catalog and scope rules live in [DESIGN.md](DESIGN.md). A tool listed there is only scheduled once it is added here. Moving a tool into the active release still needs the user's explicit agreement.

## Up next

Nothing is scheduled. The remaining tools below wait for the user.

### Needs the user's permission
- [ ] Translate PDF: only with a free translation model on PageKit's own server, if at all. Its quality in Malay and Arabic is unknown.

## Backlog

### Features
- [ ] Edit PDF: try drawing and dragging with a finger on a real phone or tablet. Tested so far with a mouse, the keyboard, and a phone-sized window.
- [ ] Edit PDF: check edited files in Adobe Acrobat. Tested so far with Chrome's viewer engine (PDFium) and Firefox's (PDF.js).
- [ ] Re-enable Scan to PDF: map `#scan-to-pdf` in `frontend/src/app/App.tsx`, set `available: true` in the catalog, add it back to the catalog intro text, update the FEATURES.md and DESIGN.md availability notes, and test it on a real phone camera first.
- [ ] Scan to PDF version two: page-edge detection, perspective correction, and document cleanup (black-and-white or contrast).

### PDF to PDF/A
- [ ] Compare with a file made by iLovePDF (needs one made by the user there). It offers eight levels; PageKit makes 2b.
- [ ] Put fonts such as Liberation on the Linux server: missing fonts are taken from Windows' Arial, Times New Roman, and Courier New so far.
- [ ] Put in Chinese, Japanese, and Korean fonts that a PDF only names.

### HTML to PDF
- [ ] Before PageKit goes online: limit how many pages one visitor can convert, so nobody uses the server to flood a website.
- [ ] Try `chrome-headless-shell` on the Linux server. Tested so far with Chrome on Windows.
- [ ] iLovePDF also has ad blocking, removing pop-ups, ZIP uploads, and pasted HTML. Compare the output with a page converted by the user there.

### Word to PDF
- [ ] Compare with iLovePDF's Word to PDF (needs a PDF made by the user on iLovePDF).
- [ ] Try more real student files, above all with Arabic: text without a named Arabic font gets another font than in Word.
- [ ] Files with hundreds of floating text boxes take half a minute or more. Try ONLYOFFICE's converter if such files are common.

### Tools added on 2026-12-23
- [ ] Compare with iLovePDF's results for the same files (needs files converted by the user on iLovePDF).
- [ ] PDF to PowerPoint: small words on drawings can sit a little off.
- [ ] PDF forms: moving a field to another page, and typing into a form with a calculation in Adobe Acrobat. Calculations work in Edit PDF, Chrome, and Firefox's PDF engine.
- [ ] Open a new form and a redacted PDF in Adobe Acrobat. Their structure passed a strict check with pypdf.
- [ ] Redact PDF and PDF forms: try **Draw with finger** on a real phone. Tested with made-up touches in a phone-sized window.
- [ ] PDF to Word on the guide: 92.5% of the visible words within 8 points of their place, iLovePDF 94.1%. PDF to PowerPoint: 93.1%.
- [ ] Compare the new tools with iLovePDF's results, once the user has put them in `local-test-files/ilovepdf-test-output/`.
- [ ] Compare an Arabic watermark, page numbers, and a form with iLovePDF's own files (needs files made by the user on iLovePDF). Compared so far with their published options only.
- [ ] Try real student files. The PowerPoint and Excel samples so far were made for the test.
- [ ] OCR and scans in PDF to Word: labels next to braces, and accents on transliterated letters. In scanned Word files: arrows on long vertical lines, words mixed with formulas (kept as pictures), and bold for only part of a line.

### PDF to Word fidelity
- [ ] Test real papers, forms, invoices, and phone or scanner scans. Extra layouts and scans so far were made for the test.
- [ ] Scans: single Arabic letters and vowelled Arabic stay pictures, small notes crowded around a chart can be misread, and a short word read wrongly but confidently is not caught.

### Cleanup
- [ ] Decide whether to share the near-identical per-tool `storage.py` cleanup code and the long 413 error chain in `backend/app/__init__.py`.
- [ ] Decide whether to keep or remove Compress PDF's older job endpoints (`jobs.py`).

### Quality
- [ ] Consider a frontend test runner or linter. Today the only frontend check is the type-check.

### Deployment (when needed)
- [ ] Choose a hosting target. HTTPS is required, and progress state needs a single worker or a shared store.
- [ ] Install LibreOffice, Tesseract, and fonts on the server: Carlito and Caladea (same widths as Calibri and Cambria), Liberation, and an Arabic font. Choose a plan with enough memory for two LibreOffice conversions at once and one waiting (about 250 MB or more each), and run LibreOffice without access to the internal network.

## Done

- [x] 2026-12-24: Added `start-pagekit.ps1`, which starts PageKit and opens it in the browser, and a Desktop shortcut to it (at the user's request).
- [x] 2026-12-24: Added PDF to PDF/A (level 2b), with every result checked by veraPDF (at the user's request).
- [x] 2026-12-24: Rewrote README.md for visitors on GitHub, with screenshots (at the user's request).

- [x] 2026-12-24: Added HTML to PDF for public web pages and HTML files, with Chrome on the server (at the user's request).
- [x] 2026-12-24: Fixed what a review of the day's work found: forms with an old broken calculation could not be changed, the calculation order of a form was mixed up, long page numbers ran off the page, one unreadable first file stopped all files, and removing a failed file lost the finished ones (at the user's request).
- [x] 2026-12-24: Page range, text, margin, font, size, color, and switching sides in Add page numbers, and a page range in Watermark PDF, after comparing with iLovePDF's options (at the user's request).
- [x] 2026-12-24: Several files at once in Compress, Protect, Unlock, Rotate, Add page numbers, Watermark, PDF to JPG, and PDF to Word; Arabic text in Watermark PDF; numbers and calculations in PDF forms (at the user's request).
- [x] 2026-12-24: A renamed form field also changes the name that screen readers say, and colors look right in dark mode in Watermark PDF and Add page numbers (found while testing).
- [x] 2026-12-24: Dropped the AI PDF summarizer from the plan and the catalog. Every PageKit tool stays free, so no paid services (at the user's request).
- [x] 2026-12-23: Scans in PDF to Word: bold headings, ticks, running titles, page numbers, small labels, and Arabic table columns come out right (words found on eight hard pages: 93.1% to 97.8%); OCR reads words that touch an arrow and turns fewer quoted Latin letters into Arabic (at the user's request).
- [x] 2026-12-23: OCR leaves out tick marks and stray Arabic guesses, corrects nearly certain words (Academie), and reads m²g⁻¹ under a table line (at the user's request).
- [x] 2026-12-23: OCR reads tiny labels ("5 cm"), formulas with a raised minus, and single Arabic letters in quotes, and keeps short, tall Arabic words (at the user's request).
- [x] 2026-12-23: Arabic with vowel marks in PDF to Word and PDF to PowerPoint (a word was missing and marks sat on the wrong letter), and OCR of joined small words and simple formulas (at the user's request).
- [x] 2026-12-23: PDF to PowerPoint puts text closer to its place, and OCR reads list letters and no longer takes bullets for letters (at the user's request). Word to PDF adding pages was looked into: it happens only with an unusual file made by iLovePDF; PageKit's own Word files keep their page count.
- [x] 2026-12-23: A temporary folder that is still in use no longer breaks a request (found while measuring the new tools).
- [x] 2026-12-23: Draw boxes with a finger in Redact PDF and PDF forms.
- [x] 2026-12-23: PDF to PowerPoint, PDF to Excel, Repair PDF, Redact PDF, Compare two PDFs, PDF forms, taking pictures out of a PDF, image watermarks, and several files at once (at the user's request).
- [x] 2026-12-23: OCR for tables, single letters, pale and sideways text, and Arabic; PDF to Markdown headings, tables, and Arabic letters (at the user's request).
- [x] 2026-12-23: PowerPoint to PDF, Excel to PDF, PDF to Markdown, and OCR for scanned PDFs (at the user's request).
- [x] 2026-12-23: Word to PDF keeps charts. They came out as an "OLE" sign.
- [x] 2026-12-23: Word to PDF: LibreOffice opens when the page is visited and closes when idle (at the user's request).
- [x] 2026-12-23: Word to PDF with LibreOffice on the server (at the user's request).
- [x] 2026-12-23: Edit PDF: header and footer on new pages, page numbers and table of contents, form totals, and scans read ahead (at the user's request).
- [x] 2026-12-23: Edit PDF: comments and drawings of the PDF, pictures behind the words, next page for columns, tables, and scans, words painted out of scans, missing letters in the same font, and Hindi, Thai, and similar scripts (at the user's request).
- [x] 2026-12-23: Edit PDF: pictures of the PDF, words in scans, moving words to the next page, form filling, comments, and Chinese, Japanese, Korean, signs, and emoji (at the user's request).
- [x] 2026-12-23: Edit PDF: page numbers stay visible, the next column stays whole, PDFs with a permission password are refused at the start, and bullets and list numbers belong to their paragraph (at the user's request).
- [x] 2026-12-23: Edit PDF: fixed the problems found by testing 21 PDFs. Underlines, markers, and links follow their words, paragraphs are grouped better, spacing is kept, Arabic can be edited twice, selected words can be styled, gaps can be closed, and leaving asks first (at the user's request).
- [x] 2026-12-22: Edit PDF changes whole paragraphs and moves what is below, keeps the PDF's own font where it can, and reads and writes Arabic with vowel marks in the right order (at the user's request).
- [x] 2026-12-22: Edit PDF changes and deletes words already in the PDF, adds Arabic, Hebrew, Greek, and Cyrillic text, and has one scrolling view of all pages, small page pictures, front and back order, and underline, alignment, and background color for text (at the user's request, after comparing with iLovePDF).
- [x] 2026-12-22: Edit PDF version one (moved into the active release at the user's request): text, images, rectangle, ellipse, line, arrow, pen, and highlighter on any page, with move, resize, turn, undo and redo, by mouse or keyboard. A bar above the page changes page and zoom (50% to 400%).
- [x] 2026-12-22: PDF to Word converts long PDFs in roughly 40% less time, with the same output (at the user's request). Scans are not faster: their time goes to Tesseract.
- [x] 2026-12-22: PDF to Word pictures can be clicked, moved and resized in Word (at the user's request). Pictures with text over them stay behind it.
- [x] 2026-12-22: PDF to Word reads scanned pages with Tesseract (added at the user's request), sets turned pages upright, and keeps form values, links, highlights and comments. Tables without rules become Word tables, table rules keep their colour, chart labels are editable, and the guide's cover matches. Words within 4 pt: guide 87.5% (iLovePDF 87.7%), court sample 99.2% (iLovePDF 99.3%).
- [x] 2026-12-22: PDF to Word handles more kinds of PDF and closes the listed gaps: text columns (two, three, or a CV sidebar) as real Word columns, shaded and joined table cells, tables with three unbroken rules, lines to write on in forms, subscripts, right-to-left Arabic paragraphs, heading levels from the section numbers, faded and multiplied pictures, and note spacing and italics. Words within 4 pt of the original: guide 85% → 87.3% (iLovePDF 87.7%), court sample 97% → 98.8% (iLovePDF 99.3%). Nine more layouts checked side by side in Word.
- [x] 2026-12-22: PDF to Word writes numbering and bullets as real Word lists that renumber when edited (guide 0 → 271 items, iLovePDF 288; court sample 2 → 21, the same as iLovePDF), with bullets in their PDF size and shape. Every number shown and every position score is unchanged.
- [x] 2026-12-22: PDF to Word puts text closer to its PDF position: words within 4 pt of the original rose from 62% to 85% in the guide (iLovePDF 88%) and from 90% to 97% in the court sample (iLovePDF 99%). Side notes and sideways text are text boxes that no longer push the body, joined columns are split, first-line and hanging indents and small raised numbers are kept, and drawings stack in the PDF's order (the back cover's triangles and the cover photo were hidden). Pages still 68 and 8.
- [x] 2026-12-22: PDF to Word closes the remaining gaps with iLovePDF: similar fonts for missing ones, recovered transliteration accents, private-code Arabic as word pictures, the shadda kept, Word heading styles, each margin as in the PDF, justified indented quotes, page 44-45 spine words in place, page 57 symbol columns, and frames and arrows as native Word shapes (guide still 68 pages).
- [x] 2026-12-22: PDF to Word matches iLovePDF's layout fidelity: margins from the PDF text area, exact baseline spacing, PDF line breaks kept in justified paragraphs, half-point sizes, list numbers in the text's font, "...Responden" labels in place, and table rows that fit (guide page 21's table now ends above its page number).
- [x] 2026-12-22: PDF to Word: contents rows keep their title column (guide p7), list-of-figures page numbers are right-aligned (p55), the abbreviation list keeps its two columns at the right size (p58), the court sample's "...Responden" lines use tabs, and table rows keep closer to their PDF height.
- [x] 2026-12-22: PDF to Word keeps vector drawings (added `pypdfium2` at the user's request): the cover artwork and logo, the page 60 chart with its labels, appendix frames, arrows, the SAMPLE watermark, and the back cover. White cover text stays white (sample guide still 68 pages; court sample 8).
- [x] 2026-12-22: PDF to Word: lines no longer join (guide pages 3-4, list rows), split words fixed in the judgment ("Huk uman", "undang -undang"), Arabic quotes inside Malay headings in order, signature block centred, tables drawn with horizontal rules only or in pieces rebuilt, the page 65 frame stays text, side notes and notes beside tables stay in place, and captions stay below pictures (sample guide 70 → 68 pages, same as the original; court sample 8 → 8).
- [x] 2026-12-22: PDF to Word: each page size gets its own Word section (the guide's A5 appendix pages are A5 again), lone bottom page numbers and sideways text (book spines) are pinned in Word frames at their PDF position, and side notes around a centred body are no longer mistaken for two columns (sample guide 68 pages → 70 Word pages at true size).
- [x] 2026-12-22: Light/dark mode toggle in the site header, remembered per browser.
- [x] 2026-12-22: PDF to Word: text keeps its colour (white only over a picture); Arabic lines come out in reading order as right-to-left runs with their vowel marks, so the guide's page 12 no longer overflows (sample guide 70 → 69 pages; original 68).
- [x] 2026-12-22: PDF to Word: text the PDF hides (cropped by a placed page, or covered by white annotation boxes) is left out; annotation text boxes such as appendix titles are added; split words like "G aris" are joined using measured glyph widths.
- [x] 2026-12-22: PDF to Word: ruled tables become Word tables, contents pages keep their page numbers, and images are placed at their PDF position without adding pages (sample guide 79 → 70 pages; original 68).
- [x] 2026-12-22: PDF to Word: justified paragraphs, section-number tab gaps, and real bullets for Symbol-font bullets. Compared before and after on two sample PDFs.
- [x] 2026-12-19: Added Scan to PDF (camera capture), reusing the JPG to PDF page and endpoint.
- [x] 2026-12-19: Moved the Sign PDF tests into `backend/tests/`. One command now runs all backend tests.
- [x] 2026-12-19: Deleted all merged branches except `main`, locally and on GitHub, including the stale `feature/organize-pdf`. Git actions now run only when the user asks (see CLAUDE.md).
- [x] 2026-12-19: Reviewed usage hints for Merge PDF, Split PDF, and PDF to Word. They already have their own instruction sidebars, so they keep those instead of the shared `UsageHint` card. No code change.
- [x] 2026-12-19: Brought the docs up to date. Added CLAUDE.md, TODO.md, and FEATURES.md, installed the Ponytail skill, and slimmed README.md down to setup and checks.
