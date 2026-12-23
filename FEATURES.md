# PageKit features

How each available tool works, what it accepts, and its limits. Start both servers first (see [README.md](README.md)). For the planned catalog and design decisions see [DESIGN.md](DESIGN.md); for pending work see [TODO.md](TODO.md).

Update the matching section whenever a tool's behavior changes, and add a section when a new tool becomes available.

## Shared behavior

- **Privacy:** everything is processed locally by PageKit's own Flask backend or in the browser. Uploads go to private per-request folders that are removed after processing or failure; abandoned folders are cleared at startup or on later requests once 15 minutes old. Results are returned directly and not stored on the server.
- **Originals are never changed.** Every tool produces a new file.

- **Several files at once:** the tools that turn one file into another (Word, PowerPoint, and Excel to PDF, PDF to PowerPoint, Excel, and Markdown, OCR, and Repair PDF), and Compress, Protect, Unlock, Rotate, Add page numbers, Watermark, PDF to JPG, and PDF to Word, take up to 20 files, 25 MB each. The same settings go to every file, and a page preview shows the first one; only Rotate shows the pages of all files. A file that cannot be opened moves behind the first readable one. They are processed one after another. Each result has its own download, and **Download all** puts them in one ZIP. One bad file does not stop the others. **Cancel** stops the whole row.

All twenty-eight available PDF tools show progress from completed work units, and tools that upload to Flask show real upload progress from bytes sent. PDF to JPG additionally counts pages rendered in the browser. Cancel stops the client request and signals the backend to stop at its next processing boundary. Processing percentages reflect completed units, not elapsed time, and reach 100% only when the output response is ready. Progress records are held in this Flask process, so a multiworker deployment would need worker affinity or a shared progress store.

## Organize

### Merge PDF

1. Start both servers, then open the frontend URL.
2. Choose **Open Merge PDF** from the Merge PDF card.
3. Select at least two PDFs. Use the up/down buttons to set their order, or remove a file.
4. Choose **Merge PDFs**, then **Download merged PDF**. The output follows the order shown on the page.

Merge PDF accepts 2–20 PDFs, up to 25 MB per file and 100 MB total. It rejects empty, unreadable, and password-protected PDFs.

### Split PDF

1. Start both servers and open the frontend URL.
2. Open **Split PDF** from its catalog card and choose one PDF, up to 25 MB.
3. Enter comma-separated page ranges, such as `1-3, 5, 8-10`.
4. Choose **Split PDF**, then **Download ZIP**. Each range becomes a separate PDF, in the entered order.

Ranges must use positive page numbers, stay within the document, and not overlap. Password-protected or unreadable PDFs are rejected. The original PDF is unchanged. Merge PDF and Split PDF use `pypdf`; Split PDF also uses Python's `zipfile`. Uploads are kept in private request folders and removed after processing or an error; abandoned folders are cleaned at startup and on later requests once 15 minutes old. Results are returned directly and are not stored on the server.

### Organize pages

1. Start both servers and open **Organize pages** from the catalog.
2. Choose one PDF, up to 25 MB. Numbered page thumbnails are rendered locally in your browser.
3. Drag thumbnails to reorder them, or use the up/down buttons. Use the delete button to remove individual pages; at least one page must remain.
4. Optionally select an insertion position and choose a second PDF, up to 25 MB. Its pages are inserted together, and you can then reorder or remove them individually.
5. Review the thumbnail order, choose **Create organized PDF**, then **Download organized PDF**.

The backend validates both PDFs, the page order, and the insertion position. Password-protected or unreadable PDFs are rejected. Original files remain unchanged. The frontend uses Mozilla's `pdfjs-dist` for local thumbnails; the backend uses `pypdf` for the resulting PDF. Temporary uploads are deleted after processing or failure, with abandoned directories cleaned at startup and on later requests once 15 minutes old.

### Rotate PDF

1. Start both servers and open **Rotate PDF** from the catalog.
2. Choose one or more PDFs, up to 25 MB each. Numbered page previews appear in your browser.
3. Use **Left** or **Right** on individual pages, or **Turn left** or **Turn right** for all pages. Each click turns 90 degrees; review the preview before creating the output.
4. Choose **Create rotated PDF**, then **Download rotated PDF**.

Page order and pages you do not turn are preserved. The original file is unchanged. Password-protected or unreadable PDFs are rejected. `pdfjs-dist` renders local previews, and Flask uses `pypdf` to write the result. Uploads are removed after processing or failure; abandoned request folders are cleaned at startup and on later requests once 15 minutes old.

### Add page numbers

1. Start both servers and open **Add page numbers** from the catalog.
2. Choose one or more PDFs, up to 25 MB each. PageKit shows a preview of its first page.
3. Choose top or bottom placement, then left, center, or right. Enter the starting number, and the first and last page to number if not all of them. Choose the text (only the number, “Page 1”, “Page 1 of 9”, or your own with `{n}` and `{p}`), the distance from the edge, font, size, and color. Numbers on the left or right can switch sides on every other page, as in a book.
4. Check the approximate placement preview, choose **Create numbered PDF**, then **Download numbered PDF**.

The first numbered page gets the starting number, and `{p}` is the last number given. The text takes Western letters, and gets smaller when it would run off the page. The original PDF, its page order, and existing page content stay unchanged. Review the downloaded result for overlap with existing headers, footers, or content near the margin. Password-protected or unreadable PDFs are rejected. `pdfjs-dist` renders the local preview, and Flask uses `pypdf` for the numbered copy. Uploads are removed after processing or failure; abandoned request folders are cleaned at startup and on later requests once 15 minutes old.

### Crop PDF

1. Start both servers and open **Crop PDF** from the catalog.
2. Choose one PDF, up to 25 MB. Select a page to preview if the document has multiple pages.
3. Drag on the preview to select a rectangle, or adjust its left edge, top edge, width, and height using the percentage fields. Review the cropped preview.
4. Choose **Create cropped PDF**, then **Download cropped PDF**.

The same relative crop is applied to every page, including pages with different dimensions. Page order and underlying content are preserved. **Cropping hides content outside the selected area; it does not securely erase or redact it.** Check the downloaded PDF before sharing. The frontend renders previews locally with `pdfjs-dist`; the Flask backend uses `pypdf`. Password-protected, unreadable, and oversized PDFs are rejected. Uploads are removed after processing or failure, and abandoned request folders are cleaned at startup and on later requests once 15 minutes old.

### Repair PDF

1. Open **Repair PDF** and choose one or more damaged PDFs, up to 25 MB each.
2. Choose **Repair PDF**, look at the pages, and download the result.

The file is read in three ways: by two different PDF programs, and by collecting every intact piece from the file when its index is lost. The version with the most readable pages is kept. A file that was cut off keeps the pages before the cut. Content that is missing from the file cannot be brought back, and a PDF that is only a renamed other file is refused. Passwords are not removed.

### Scan to PDF

**Currently unavailable.** Built but hidden from the catalog since 2026-12-22 until it is re-enabled. The notes below describe how it works once turned back on.

1. Start both servers and open **Scan to PDF** from the catalog. On a phone, open the app's network address in the browser.
2. Choose **Take a photo** to open the camera, photograph one page, and repeat for each page, up to 20. On a computer, or to use photos you already took, choose **Or choose existing photos**.
3. Review the pages: drag or use the move buttons to reorder, and remove blurry shots and retake them.
4. Keep A4 portrait for most paper pages, or pick Letter or **Fit to image**. Choose **Create PDF**, then download `PageKit-scan.pdf`.

Scan to PDF uses the same processing as JPG to PDF: JPG or PNG photos, 25 MB each and 100 MB total, one page per photo, camera orientation applied, and JPEG quality 90 in the PDF. Photos go in as taken: PageKit does not yet detect page edges, straighten tilted shots, or clean up shadows and contrast, so lay pages flat in good light and fill the frame. Uploads are removed after processing or failure, and abandoned request folders are cleared at startup or on later requests once 15 minutes old.

## Optimize

### Compress PDF

1. Start both servers and open **Compress PDF** from the catalog.
2. Choose one or more PDFs, up to 25 MB each. PageKit shows its original size, page count, and a source-page preview.
3. Choose **Gentle** for lossless stream compression, **Balanced** for JPEG quality 75 and a 185 dpi target at displayed size, or **Strong** for JPEG quality 55 and a 120 dpi target. Stronger levels can soften fine image detail.
4. Choose **Compress PDF**. Upload progress shows bytes sent; compression progress shows completed page and image work units. You can cancel while processing. Once the output is ready, compare the original size, output size, and percentage saved, then download the PDF copy. The page preview shows the source PDF; inspect the downloaded copy for image quality.

Text and vector content stay as PDF content, and page order is preserved. Balanced and Strong recompress eligible RGB or grayscale images only when the new encoded image is smaller. Downsampling depends on each image's largest displayed size. Transparent, masked, unsupported, inline, and images with unknown placement remain unchanged. The backend clones the source document before compression; tests verify bookmarks, URL link annotations, a basic form field, metadata, and page labels. Complex interactive behavior and digital signatures are not guaranteed; rewriting a signed PDF can invalidate its signature. An already optimized PDF may save very little or become larger, which the result panel reports plainly. Processing uses the existing `pypdf` and Pillow libraries locally. Password-protected, unreadable, and oversized PDFs are rejected. The request directory is removed after processing or failure. Progress records are cleared after success, error, or cancellation, or expire after 15 minutes on a later request.

## Convert

### PDF to Word

1. Start both servers and open **PDF to Word** from the catalog.
2. Choose one or more PDFs, up to 25 MB each. Scanned pages work too when Tesseract is installed (see README.md).
3. Choose **Convert to Word**, then **Download DOCX**.

Each conversion gets a uniquely named download. When comparing versions, open the newest file and restart the Flask server after changing backend code.

The converter includes all pages and produces editable text. It uses PDF text positions and available font information to approximate alignment, bold, italic, underline, font size, line and paragraph spacing, and columns. Text set in two or three columns, or beside a sidebar, becomes a Word section with real columns; short blocks side by side, such as an address beside invoice details, become a table without borders. Word margins match the PDF's text area on each side, line heights and paragraph gaps follow the PDF's baselines, and paragraphs whose lines all reach the same right margin become justified Word paragraphs whose lines break where the PDF's do (small character spacing makes each line fit); edited text rewraps normally. Section numbers such as `1.2` or `1.1.1` keep a tab gap before their heading, and Symbol or Wingdings bullets keep their size and shape. Bullets and numbers (`1.`, `a.`, `i.`, `(a)`, `[1]`, `1.1.1`) become real Word lists, so they renumber when you add or remove an item. A number that does not follow a sequence stays typed text, so Word never shows a different number from the PDF; contents rows stay typed too. Tables drawn with ruled borders become bordered Word tables with the same column widths, including grids drawn one row at a time, joined cells, and cell shading. Tables drawn with horizontal rules only (top, header, and bottom rules, as in academic papers) become Word tables with just those rules; their columns come from the joints in the rules or, between three unbroken rules, from the gaps in the text. Other lines, such as the lines to write on in a form, are drawn as Word shapes. Notes beside a table are placed next to it in text boxes. Contents-page rows keep their far-right page numbers on a right tab, and lists of tables or figures keep one row per line. Text lined up in columns (a number then its title, or an abbreviation and its meaning) is reached with tabs at the PDF position when the column repeats on nearby lines. Images are placed behind the text at their PDF position, size, crop, and opacity, so they no longer push text onto extra pages; images listed in the PDF but never drawn are skipped. Text keeps its colour; white text stays white only where a picture or drawn art lies behind it. Arabic lines come out in reading order as right-to-left text with their vowel marks, in right-to-left paragraphs, and quotes and brackets that a PDF draws right to left after an Arabic letter inside Malay or English text are put back in order. Text the PDF hides is left out: text cropped away by a placed page or clip, and text covered by white annotation boxes. Text-box annotations, such as added appendix titles, are included. Word gaps are measured from the font's glyph widths, so letters that a PDF spaces with kerning, or draws in separate pieces that touch (as in justified text), stay one word. A consistent repeated top-right reference is placed in the Word header while body text stays below it. It also keeps page breaks and each page's size, so a PDF that mixes Letter, A4, and A5 pages gives Word sections of the same sizes. A page number printed alone at the bottom of a page is pinned at its PDF position in a Word frame. Sideways text such as a book spine, and coloured side notes in a different font from the body, become text boxes at their PDF position, so they do not move the body text. Other notes on the same row as text stay on that line, reached with a tab. First-line and hanging indents are kept, and small raised numbers such as footnote marks become superscripts, and lowered ones, as in H₂SO₄, subscripts. Indented lines centred on each other, such as a signature block, stay centred at the same place. When every source page has a consistent sequence of centered footer numbers, it places a Word page-number field in the footer so numbers do not flow as body paragraphs. Review the DOCX against the original: complex columns, tables, fonts, image positions, and pagination can still change. Drawn frames, arrows, bands and watermarks become native Word shapes behind the text at their PDF position, so they can be moved or recoloured in Word. Designed covers whose art is clipped or drawn around photos stay one picture behind the text, so they keep their look. Charts drawn as vectors become one picture, with their axis labels and legend in text boxes over it. Short bold or large lines get Word heading styles (they appear in the navigation pane and a table of contents) without changing their look; numbered headings get the level of their number, so `1.1` is Heading 2. Fonts that are not installed are replaced by the closest Office font. Transliteration letters with accents (ā, ṭ, ḍ) are kept even when the PDF's text map leaves the accents out. Because the text reflows in Word, it can sit slightly off the drawn art. Pictures and shapes can be clicked, moved and resized in Word, unless text lies over them or a small mark sits right beside words: those stay behind the text and are picked with Home > Select > Selection Pane. Tables with no rules become Word tables without borders when short texts line up in three columns over three rows, or two columns over four; some cells may be empty, but not in the first column. A few words can still join at font changes, and Arabic stored only as symbol codes has no real letters in the PDF, so each such word is placed as a small picture of how the PDF draws it (not editable text). Web links and links between pages stay clickable, highlights, underlines and strike-outs keep their look, and comments become Word comments. Filled form fields and tick boxes are converted as they look, not as fields to fill in. Pages turned in the PDF come out upright. Scanned pages, also those with an invisible text layer, are straightened, turned upright, and read by Tesseract in English, Malay and Arabic; text, sizes, bold, tables and columns are rebuilt, and photos, signatures and stamps stay pictures. Italics are found too, and only a serif (Times New Roman) or sans-serif (Arial) font is chosen. Table cells, single letters and doubtful words are read a second time on their own; what is still unsure, such as Arabic with all its vowel marks, stays a picture instead of becoming wrong text, and so do words mixed with formulas, whose raised figures would be lost. Ticks and bullets start lists, and a line is made bold only as a whole. On eight hard pages scanned from a sample PDF, about 98% of the visible words were in the Word file, and about 99% of its words were right. Reading can still make mistakes, most of all in Arabic and single letters, so check the result. It takes about four to eight seconds a page. Without Tesseract, a PDF with scanned pages is rejected with a message. The backend uses `pypdf`, `python-docx`, Pillow, `pypdfium2`, and Tesseract locally. No document is sent to an external service. Uploaded files are removed after processing or failure; abandoned temporary folders are cleaned at startup and on later requests once 15 minutes old.

### Word to PDF

1. Install LibreOffice where the backend runs (see README.md), start both servers, and open **Word to PDF** from the catalog.
2. Choose one `.docx` file, up to 25 MB.
3. Choose **Convert to PDF**. **Cancel** stops LibreOffice at once.
4. Look through the pages (the first 20 are shown), then choose **Download PDF**.

LibreOffice makes the PDF on the server, so visitors need nothing installed. Microsoft Word is not used. Text stays text, clickable links keep working, and the PDF is tagged for screen readers.

What to expect: LibreOffice is not Word, so lines and pages can break in other places. Compared with Word's own PDFs, a 55-page report, an 8-page judgment, and a 2-page sample had the same number of pages, with the words on the same pages. A 68-page file with 250 floating text boxes, itself made from a PDF, became 75 pages: some floating labels moved, two lines on the cover overlapped, and some pages were nearly empty. Fonts missing on the server are replaced by similar ones, and Arabic text for which the file names no Arabic font can come out in a different font than in Word. The table of contents is not updated. Opening LibreOffice takes about 10 seconds on a Windows computer, so it is opened when someone visits the page. With that done, an 8-page and a 55-page file took under 5 seconds each; without it, about 12. The 68-page file took about 30 seconds, down from a minute.

The waiting LibreOffice uses about 250 MB of memory. It converts one document and is then closed, and a new one opens for the next. It closes after five minutes in which nobody opens the page, chooses a file, or converts one, and also when the server stops.

Older `.doc` files, files with a password, damaged files, and files that unpack to more than 300 MB are refused with a message. Macros never run. Pictures, templates, and text that a file loads from the web or from other files are left out, so a document cannot make the server open addresses or read its own files. Each document gets its own folder and LibreOffice settings, both deleted afterwards. Two documents are converted at a time and others wait their turn; a conversion stops after three minutes. Progress counts three steps: checking the file, making the PDF, and checking the PDF. LibreOffice does not report how far it is within the second.

### PowerPoint to PDF

1. Install LibreOffice where the backend runs (see README.md), start both servers, and open **PowerPoint to PDF** from the catalog.
2. Choose one `.pptx` file, up to 25 MB, then **Convert to PDF**.
3. Look through the pages (the first 20 are shown), then choose **Download PDF**.

Each slide becomes one page. Hidden slides and speaker notes are left out. Animations, sound, and video cannot play in a PDF, so each slide shows everything on it at once. It works like Word to PDF and has the same limits, safety rules, and font replacement. One test presentation with text, a table, shapes, and a picture looked practically the same as PowerPoint's own PDF.

### Excel to PDF

1. Install LibreOffice where the backend runs (see README.md), start both servers, and open **Excel to PDF** from the catalog.
2. Choose one `.xlsx` file, up to 25 MB.
3. Choose the page layout. **As set up in Excel** follows the page setup and print area saved in the file, so a wide sheet can go on over several pages. **Fit all columns on the page** makes each sheet one page wide, turned sideways and smaller when it is wide.
4. Choose **Convert to PDF**, look through the pages, then choose **Download PDF**.

Sheets that are not hidden are converted, with their charts. The PDF shows the results of formulas. Formulas that fetch from the web, another program, or another workbook are not run: the value Excel last saved is shown. A page can hold a row or two more or less than in Excel; one test workbook gave 5 pages where Excel gave 6. It otherwise works like Word to PDF, with the same limits and safety rules.

### PDF to PDF/A

1. Install Java and veraPDF where the backend runs (see README.md), start both servers, and open **PDF to PDF/A** from the catalog.
2. Choose up to 20 unlocked PDFs, 25 MB each, then **Convert to PDF/A**.
3. Look through the pages, then choose **Download PDF**.

The copy follows PDF/A-2b, the level that promises the pages look the same later on. PageKit puts in fonts that the PDF only names, adds colour information, and describes the file. A missing font is replaced by a similar one that keeps every letter's width, so no line moves. CMYK colours keep the look they had on the screen. veraPDF then checks every rule, and a file that fails is never handed out. Checking takes about 5 to 20 seconds.

Left out, because PDF/A does not allow it: scripts, attached files, video, sound, links that start programs, and calculations in forms. Digital signatures are removed, because they belong to the original file.

Limits: only level 2b is made. The stricter levels (a and u) and PDF/A-1 and 3 are not offered. Refused with a reason: password-protected PDFs, Chinese, Japanese, and Korean fonts that are not in the file, damaged fonts, and forms whose answers are not drawn on the page. All but two of about 20 test PDFs passed: one had such a Chinese font, and one had a page over the size limit.

### HTML to PDF

1. Install Google Chrome where the backend runs (see README.md), start both servers, and open **HTML to PDF** from the catalog.
2. Type the address of a public web page, or choose one `.html` or `.htm` file, up to 25 MB.
3. Choose the screen width (320 to 1920 px), paper size (A4, A3, A5, US Letter), direction, and margin. **Make one long page** avoids page breaks.
4. Choose **Convert to PDF**, look through the pages, then choose **Download PDF**.

The PDF looks like the page on that screen, with text that can be selected and links that work. PageKit scrolls through the page first, so that pictures further down load. Menus that stay in place on the screen appear once instead of on every page. Most pages took 3 to 20 seconds.

Limits: pages behind a sign-in do not work, some websites refuse automatic visitors, and cookie messages and ads can be in the PDF. An uploaded file cannot use pictures or styles stored beside it on the computer. A page gets 90 seconds and 150 MB of downloads. One long page ends at about 5 meters of paper, and the rest goes on another page. The website sees the server's address, not the visitor's.

Safety: the page can reach only public web servers on ports 80 and 443. The server's own files, programs, and network are out of reach for it. Each conversion gets a new, empty Chrome profile that is deleted afterwards. Addresses are never logged.

### PDF to Markdown

1. Start both servers and open **PDF to Markdown** from the catalog.
2. Choose one unlocked PDF, up to 25 MB, then **Convert to Markdown**.
3. Check the text (the beginning is shown), then choose **Download Markdown file**.

The `.md` file keeps headings, bulleted and numbered lists, tables, bold, italics, and web links. It uses PDF to Word's converter, so columns are put in reading order and scanned pages are read when Tesseract is installed. A line at the top or bottom of page after page is kept once, and page numbers are left out.

What to expect: pictures and charts are left out. Headings are found by their section numbers and by how they look, so a few can still be missed or get the wrong level. Joined table cells are split up, and the first row of every table becomes its header, because Markdown has no tables without one. Arabic letters that a PDF stores with a private code are read from their picture; one that is not certain is left out. A 68-page guide took about 40 seconds and an 8-page judgment about 2.

### PDF to PowerPoint

1. Open **PDF to PowerPoint** and choose one or more PDFs, up to 25 MB each.
2. Choose **Convert to PowerPoint**, then download the `.pptx` file.

Each page becomes one slide of the same shape. Text comes in text boxes whose lines end where the PDF's lines end, with its fonts, colours, bullets, and links. Tables become PowerPoint tables, simple shapes become shapes, and pictures and charts are pictures. Scanned pages are read with Tesseract. Slides cannot differ in size, so pages of another size are scaled to fit. In the two sample PDFs, opened in PowerPoint and compared word by word, 97% and 93% of the visible words were within 8 points of their place; the second has Arabic and many small drawings. Because the line ends are fixed, a paragraph you change a lot needs its line breaks adjusted by hand. Vowel marks in Arabic go to the letter they belong to, and joined shapes for which the PDF gives no letters, such as لله, are read from their drawing when that is certain; check quoted verses against the source all the same. Notes and animations are not part of a PDF.

### PDF to Excel

1. Open **PDF to Excel** and choose one or more PDFs, up to 25 MB each.
2. Choose one sheet for each page, or everything in one sheet. Choose **Convert to Excel**, then download the `.xlsx` file.

Tables keep their columns, joined cells, colours, and borders; other text goes in rows between them. Figures, amounts, and percentages become real numbers. Numbers that start with 0, long numbers, and dates stay as text. Pictures and charts are left out, and only the results of formulas come over, because a PDF has no formulas. Tables without lines are found from how their text lines up, which can go wrong. Check scanned figures one by one.

### PDF to JPG

1. Start both servers and open **PDF to JPG** from the catalog.
2. Choose one or more unlocked PDFs, up to 25 MB each, and review its page thumbnails.
3. Choose **Compact**, **Balanced**, or **High** JPG quality. Select **Convert to JPG**, watch the completed-page progress, and download the ZIP when it is ready.
4. Open the ZIP to check that it contains `page-001.jpg`, `page-002.jpg`, and so on in source-page order.

PDF.js, already included in the frontend, renders the pages locally in your browser at up to 144 dpi and 2400 pixels per side. The original PDF stays in the browser and is unchanged. The converted JPGs are sent to the local Flask backend, validated with the existing Pillow dependency, and packaged with Python's standard `zipfile` module. No ZIP or PDF rendering dependency was added. Each generated JPG must fit within 25 MB and the group within 100 MB; choose a lower quality if the limit is exceeded. To save the pictures inside the PDF instead of the pages, choose the pictures inside it under **Choose what to save**: the backend takes each picture out once, in its own size, as JPG or PNG in a ZIP. Drawings made of lines are not pictures and are left out. Page conversion progress counts completed pages, while subsequent upload and ZIP progress reflect actual bytes and backend work. The backend keeps the JPGs and ZIP only for the request and does not save them as feature files.

### JPG to PDF

1. Start both servers and open **JPG to PDF** from the catalog.
2. Choose one or more JPG or PNG images, up to 20 files, 25 MB each, and 100 MB total. Review their thumbnails. Drag to reorder, use the up/down buttons, or remove an image.
3. Choose A4, Letter, or **Fit to image**, then portrait or landscape. Choose **Create PDF** and download the result.

Each selected image becomes one PDF page in the displayed order. A4 and Letter keep images upright inside white margins. Fit to image follows each image's shape at 96 pixels per inch, caps the longest page side at 2000 points, and rotates an image if needed to match the chosen orientation. Camera EXIF orientation is applied first; transparent PNG areas become white. Images are embedded as JPEG at quality 90, so review the downloaded PDF for any quality change. Processing uses the existing Pillow and `pypdf` dependencies locally; originals are unchanged. Invalid, unreadable, oversized, or unusually large images are rejected. Uploads are removed after processing or failure, and abandoned request folders are cleared at startup or on later requests once 15 minutes old.

### OCR for scanned PDFs

1. Install Tesseract where the backend runs (see README.md), start both servers, and open **OCR for scanned PDFs** from the catalog.
2. Choose one unlocked PDF, up to 25 MB, then **Make it searchable**. **Cancel** stops after the pages being read.
3. Download the PDF, then search, select, and copy its text in any PDF viewer.

The pages look exactly as before: the words are placed over the scan, unseen. Pages that already have text are not changed, and a PDF with text on every page is refused with a message. Turned and slightly tilted pages work. English, Malay, and Arabic are read.

What to expect: on clear scans made from two sample PDFs, about 99% of the words on ordinary Latin pages were right, and about 90% to 96% on pages of tables with Arabic and transliteration. Table cells, single letters, pale text, and words standing on their side are read again by themselves, and so are the letters before the lines of a list (a., b., c.). Plain Arabic without vowel marks is read almost completely. Labels next to braces or crossed by lines can be missed, small words close together can still be read as one, and in coarse scans small figures in formulas can be wrong or missing. Formulas such as H₂SO₄ and cm³g⁻¹ are read as H2SO4 and cm3g-1. A single Arabic letter in quotes is recognised only when the page has an Arabic word, and similar letters (ت and ن) can be mixed up. Tick marks and bullets are left out of the searchable text. Handwriting, faint copies, vowelled Arabic, and accents on transliterated letters can be wrong or missing. A page takes about five to ten seconds, and a page with tables, formulas, and Arabic up to twenty when it is the only one. Changing a digitally signed PDF makes its signature invalid.

## Edit

### Edit PDF

1. Start both servers and open **Edit PDF** from the catalog.
2. Choose one unlocked PDF, up to 25 MB. Scroll to a page, then pick a tool: **Change text or pictures**, **Add text**, **Rectangle**, **Ellipse**, **Line**, **Arrow**, **Pen**, **Highlighter**, **Comment**, **Fill in form** (only when the PDF has form fields), or **Image** (PNG or JPG, up to 10 MB each, 20 different images). Click or drag on the page to add the item.
   With **Change text or pictures**, every paragraph of the PDF gets a frame: click one, type, and press Escape. The lines are broken again to fit, and what is below moves down or up to make room. To change the style of only some words, select them while typing and then use the controls. Clear a paragraph to delete it; the page stays as it is unless you choose **Close the gap they left**. Leaving a paragraph as it was brings the original back; so does **Undo** or, for deleted words, **Put the words back**.
   - **Pictures and drawings** already in the PDF, such as a chart or a table made of lines, get a dashed frame: click one to move, resize, turn, copy, or delete it. Choose **Behind the page's own words** to put a picture under them.
   - **Comments** already in the PDF get a frame too: click one to change its words, delete it, or put it back.
   - **Scans:** choose **Read its words** on a scanned page. After some seconds its paragraphs can be changed like any others. This needs Tesseract (see README.md).
   - **A full page:** when a longer paragraph pushes words past the bottom, choose to move what does not fit to the top of the next page, if that has room, or to a new page. **Undo** brings the page back.
   - **Comment** puts a small sign on the page that opens your words in a PDF reader. **Fill in form** lets you type, tick, and choose in the form's own fields, and the result is still a form.
3. With **Select**, drag an item to move it, drag its corners to resize it, and drag the round handle above it to turn it. The controls change its font, size, bold, italic, underline, alignment, color, background, line, fill, opacity, and angle, and bring it to the front or send it to the back. Double-click a text to change its words. **Undo** and **Redo** (Ctrl+Z, Ctrl+Y) cover the last 100 changes. Leaving the page with edits that were not downloaded asks first.
4. Choose **Create edited PDF**, check the finished pages, then choose **Download edited PDF** or **Keep editing**.

All pages are in one scrolling view. To jump, use the small page pictures (a dot marks edited pages), the arrows, a typed page number, or one of the edited pages. Zoom from 50% to 400% (100% shows the whole page) with the buttons, the slider, **Whole page**, **Full width**, or Ctrl + mouse wheel. When zoomed in, drag an empty part of the page with **Select** to move around.

With the keyboard: choose a tool, move to the page, and press Enter to add the item in the middle. With **Change text or pictures**, Tab goes from paragraph to paragraph and Enter opens one. Arrow keys move it (Shift moves it further), Delete removes it, and its corner and turn handles can be reached with Tab.

Edit PDF uses the existing `pypdf` and Pillow libraries. Added text stays real, selectable text, and nothing else changes except its place below a paragraph that got longer or shorter. Changed or deleted words are taken off the page, not just covered. Limits:

- Moving words to the next page is a choice, not automatic, and goes one page at a time. It also works in columns, tables, and scans: a table's frame is closed on the first page and opened again on the next, and a watermark stays whole. It is refused when almost the whole page would have to move. A new page gets the page's header and footer when a page near it has them too (not in scans). Printed page numbers such as “7” or “Page 7 of 20” go up by one, and so do the numbers in a table of contents whose titles are found on their pages. Roman numbers, indexes, and “see page 7” in the text are not updated, so check them. The edits on that page then become part of the PDF.
- PageKit works out the paragraphs from where the lines are, so an unusual layout may be grouped differently than expected. In a page with columns, only the changed column moves, down to the first thing wider than it. Links and form fields move along; bookmarks to a place on the page do not. Underlines, strike-throughs, marker colors, and links go with the changed words. A line or box that reaches past the words is taken for part of the page and stays. An edited paragraph can take a line less than before when its words fit more closely. A bullet or number in front of a paragraph is changed together with it. When a paragraph beside a column gets shorter, what is below moves up only as far as the column allows.
- A moved picture lies on top of the words unless it is put behind them. Three or more copies of the same picture in a row cannot be picked. PageKit works out what belongs to one drawing from what touches, so two drawings close together can count as one.
- Changed words keep the PDF's own font when it holds every letter typed. PDFs often hold only the letters they use, so a new letter needs another font. PageKit then uses the same font from the computer it runs on, if it is there (for example Calibri, Cambria, or Georgia), and otherwise the closest of Helvetica (like Arial), Times, and Courier. Only the word with that letter changes. Making words bold or italic does the same for those words. Arabic always uses the closest font.
- In a scan, the old words are painted over in the picture itself. In a few kinds of scans that is not possible, and they are only covered. The new words use the closest of the three fonts. Reading a page takes 5 to 10 seconds; it starts by itself once you stay on a scanned page with **Change text or pictures**, so the words are often ready when you ask for them. Words can be misread, and words that could not be read cannot be changed. A page that lies on its side must first be turned with Rotate PDF.
- Fields that a form counts with a ready-made sum, average, product, smallest, or largest value are worked out while you type, and numbers show as the form asks. PageKit never runs a PDF's scripts, so fields counted in another way are named for you to work out, and what you type is not checked. Password fields are not offered, because the password would be readable in the file. Signature fields are not either: signing one needs a digital certificate. Sign PDF can add a picture of a signature.
- A few PDFs store words in a way PageKit cannot follow; it then says so and creates nothing. Arabic with vowel marks is read in the right order, but fonts that store it under private codes still need it typed again.
- **It is not redaction.** A shape over some words hides them, but they stay in the file and can still be copied. Changed or deleted words can remain in other parts of the file, such as bookmarks.
- Arabic (including Jawi letters), Hebrew, Greek, and Cyrillic use the Arial, Times New Roman, and Courier New files of the computer that runs PageKit, and put the letters used in the PDF. Without those fonts only Western letters work. Arabic has no italic. Arabic with vowel marks copies correctly in Chrome's PDF viewer; Firefox can put a word's last mark after a space. Chinese and Japanese (Microsoft YaHei), Korean (Malgun Gothic), and signs such as ✓ (Segoe UI Symbol) use the computer's own font files too. Emoji are added as small pictures, so they cannot be searched or copied. Hindi, Thai, Tamil, Bengali, Burmese, and Khmer words are drawn by the browser and added as pictures, with unseen text for searching and copying; they can look slightly soft when zoomed in far.
- Photos are saved again as high-quality JPEG without their hidden details, such as location. The original PDF stays unchanged, but saving a digitally signed PDF as a new copy may invalidate its digital signature.

Uploads are removed after processing or failure, and abandoned request folders are cleared at startup or on later requests once 15 minutes old.

### PDF forms

1. Open **PDF forms** and choose one PDF, up to 25 MB. Fields it already has are shown.
2. Choose a kind of field: text, long text, number, calculation, check box, one of several, drop-down list, date, or signature. Draw it on the page, or use the **Add** button and move it with the arrow keys. On a touch screen, switch on **Draw with finger** first.
3. Give each field a name, and set whether it must be filled in. Buttons for one question share its name; each stands for its own answer. For a calculation, choose what it does (add up, average, multiply, smallest, or largest) and which fields it uses.
4. Choose **Create the form**, check the pages, and download it. To fill it in, open it in **Edit PDF** or any PDF reader.

Fields that were there can be moved, resized, renamed, and removed, and their lists changed. The fields are standard PDF fields. Dates are written as dd/mm/yyyy, which simple readers do not check. A signature field is a place to sign with a PDF reader that supports it. Calculations fill themselves in while someone types, in readers that support them, such as Adobe Acrobat, Chrome, Firefox, and Edit PDF; in simple readers, as on many phones, they stay empty. They follow a field that is renamed, and can use other calculations but not themselves. Subtraction, division, and your own formulas are not possible. The number format of a field that is already there cannot be changed, and a field cannot be moved to another page. Changing a digitally signed PDF breaks its signature.

### Watermark PDF

1. Start both servers and open **Watermark PDF** from the catalog.
2. Choose one or more unlocked PDFs, up to 25 MB each. In the editor, choose **Text** or **Image**. For an image, choose a PNG or JPG up to 10 MB and its size, from 5% to 100% of the page width. For text, enter a single line, choose Helvetica, Times, or Courier, set a font size from 8 to 72 points, and toggle bold, italic, or underline. Choose one position on the 3×3 grid or enable **Mosaic** to repeat the mark across the page. Set rotation, color, opacity, the first and last page to mark, and whether the mark goes over or behind page content. The large source-page preview updates as you change settings and is labeled approximate.
3. Choose **Create watermarked PDF**. Review the rendered result, including other pages using the page selector, before choosing **Download watermarked PDF**.

Watermark PDF uses the existing `pypdf` library locally to add the mark to every chosen page; the generated PDF is previewed with the existing browser PDF renderer. The original file stays unchanged. Western text uses the PDF's built-in Helvetica, Times, and Courier. Arabic (including Jawi letters), Hebrew, Greek, and Cyrillic use the server's Arial, Times New Roman, or Courier New, as in Edit PDF, and can be searched. Letters those fonts lack, such as Chinese or Hindi, get a clear message; an image of them works. See-through parts of a PNG stay see-through, and hidden details of a photo are not copied. Long text may be reduced to fit the page or a Mosaic tile. The approximate preview uses browser fonts, so compare it with the actual generated preview and inspect the downloaded copy. A mark behind content may be covered by opaque page backgrounds. A watermark does not securely redact content, and rewriting a signed PDF can invalidate its signature. Password-protected, unreadable, and oversized PDFs are rejected. Temporary uploads are removed after processing or failure; abandoned request folders are cleared at startup or on later requests once 15 minutes old.

## Security

### Protect PDF

1. Start both servers and open **Protect PDF** from the catalog.
2. Choose one or more unlocked PDFs, up to 25 MB each. Enter an opening password and confirm it.
3. Choose **Protect PDF**, then download the protected copy. Open it in a PDF reader to confirm it asks for the password.

PageKit uses pypdf's explicit AES-256 encryption locally. Its optional `crypto` extra installs `cryptography`, which is required for AES. The original PDF is unchanged. Already-encrypted, unreadable, and oversized PDFs are rejected with an error. PageKit does not log or save the password; keep it somewhere safe because PageKit cannot recover it. The temporary upload is deleted after processing or failure, and abandoned request folders are cleared at startup or on later requests once 15 minutes old.

### Unlock PDF

1. Start both servers and open **Unlock PDF** from the catalog.
2. Choose one or more password-protected PDFs, up to 25 MB each. Enter the password you use to open it.
3. Choose **Unlock PDF**, then download the unlocked copy. Open the new file to confirm it no longer asks for a password.

Unlock PDF uses the existing `pypdf[crypto]` dependency locally. It does not guess or recover passwords. An incorrect password, an unencrypted PDF, or a file that cannot be decrypted gets a clear error. The original stays encrypted and unchanged. Tests verify that page order, bookmarks, and metadata survive the copy; complex PDF features may vary. PageKit does not log or save the supplied password. The temporary upload is removed after processing or failure, and abandoned request folders are cleared at startup or on later requests once 15 minutes old.

### Sign PDF

1. Start both servers and open **Sign PDF** from the catalog.
2. Choose one unlocked PDF, up to 25 MB. Draw a signature, type one, or upload a PNG/JPG image up to 10 MB.
3. Choose a page, add the signature, then drag it or use the width, position, and angle controls. Reset the angle to 0° when needed. Repeat on other pages; each page keeps its own angle.
4. Choose **Create signed PDF**, inspect the actual generated page preview, switch pages to review all placements, then download the new copy.

This adds a **visual signature only**. It does not create a cryptographic digital signature or verify identity. The original PDF stays unchanged. Existing PDF.js, Pillow, and pypdf dependencies handle previews and processing locally. Invalid or encrypted PDFs, unreadable images, and out-of-bounds placements are rejected. Temporary uploads are removed after processing or error; abandoned folders are cleared after 15 minutes on startup or later requests.

### Redact PDF

1. Open **Redact PDF** and choose one PDF, up to 25 MB.
2. Search for words and choose **Mark all**, draw black boxes on the pages, or black out a whole page. On a touch screen, switch on **Draw with finger** first. Remove marks that should not be there.
3. Choose the remove button, read the new pages, and download the PDF.

What is under a box is taken out of the file, not only covered: words, that part of a picture, small drawings, notes, links, and form fields with their values. The title, author, attached files, scripts, page thumbnails, tags, and hidden copies of the text are removed from the whole file, and bookmarks that repeat removed words are renamed. The exact widths of removed letters are not left behind. The result is then checked with a second PDF program. A page where something cannot be taken out by itself, or where the check still finds a letter, becomes a picture with the boxes black; its other words stay searchable.

Limits: the size of a box can hint at what was there, and removing the tags makes the file less accessible to screen readers. The search finds exact words only, not other spellings, and not words in pictures. The original file still has everything, so do not share that one.

### Compare two PDFs

1. Open **Compare two PDFs**. Choose the old PDF, then the new one, up to 25 MB each.
2. Choose what to compare, then **Compare the PDFs**. Read the changes here, or download the report.

**The words** shows both PDFs side by side, with removed words in red and new words in green, and lists every change with its pages. Words are compared in reading order, so text that only moved to the next line or page does not count. Pages that were added or removed stand alone. A paragraph that moved elsewhere shows as removed and added. Pages without text are named; use OCR for scanned PDFs first. **The looks** lays the pages over each other: red is only in the old PDF, green only in the new one, black in both. There, one added page shifts all the pages after it.
