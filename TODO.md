# PageKit to-do

Every planned change, fix, and new feature goes here. Move items to **Done** with the date once finished.

- Details of how each available tool works belong in [FEATURES.md](FEATURES.md).
- The long-term tool catalog and scope rules live in [DESIGN.md](DESIGN.md). A tool listed there is only scheduled once it is added here. Moving a tool into the active release still needs the user's explicit agreement.

## Up next

- [ ] Agree on the next goal: a later-milestone tool, cleanup, or deployment preparation.

## Backlog

### Features
- [ ] Re-enable Scan to PDF: map `#scan-to-pdf` in `frontend/src/app/App.tsx`, set `available: true` in the catalog, add it back to the catalog intro text, update the FEATURES.md and DESIGN.md availability notes, and test it on a real phone camera first.
- [ ] Scan to PDF version two: page-edge detection, perspective correction, and document cleanup (black-and-white or contrast).

### PDF to Word fidelity
- [ ] Arabic paragraphs are right-to-left runs inside left-to-right paragraphs.
- [ ] Text that pypdf joins across a jump into one piece ("c Speed of light" in one flush) is not split into columns; only text whose jump starts a new piece is.
- [ ] Red annotation notes on appendix pages 44-45 and 60 sit a little lower than in the PDF, because they flow as text.
- [ ] Party-list numbers in the court sample come out smaller than the names.
- [ ] A few words still join at font or style changes ("SitiKhursiah", "MadyaDr.") and the word "point" in some appendix notes.
- [ ] Fix paragraph indents on some guide sections (1.4, 1.5, 1.7) and odd continuation indents in bullet items.

### Cleanup
- [ ] Decide whether to share the near-identical per-tool `storage.py` cleanup code and the long 413 error chain in `backend/app/__init__.py`.
- [ ] Decide whether to keep or remove Compress PDF's older job endpoints (`jobs.py`).

### Quality
- [ ] Consider a frontend test runner or linter. Today the only frontend check is the type-check.

### Deployment (when needed)
- [ ] Choose a hosting target. HTTPS is required, and progress state needs a single worker or a shared store.

## Done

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
