import { FileToolPage } from '../../shared/components/FileToolPage'

export function PdfToWordPage() {
  return <FileToolPage title="PDF to Word" intro="Turn a PDF or a scan into a Word document you can edit." eyebrow="CONVERT YOUR DOCUMENTS" icon="word"
    input="PDF" output="Word file" extension=".pdf" mime="application/pdf" endpoint="/api/pdf-to-word"
    wrongType="Choose a file with a .pdf extension." action="Convert to Word" every="All pages will be included in the DOCX."
    hint="From fixed pages to editable text" steps={[{ title: 'Choose your PDFs', detail: 'Up to 20 files, 25 MB each.' }, { title: 'Convert', detail: 'Scanned pages take a few seconds each.' }, { title: 'Review the DOCX', detail: 'Compare it with the PDF before you hand it in.' }]}
    side={{ title: 'Made for editable notes', text: 'PageKit keeps text in page order, reads scanned pages, and includes images it can read. Paragraphs, page breaks, and basic page size are carried into the Word file.', expect: 'PDF and Word lay out content differently. Columns, tables, fonts, and exact image positions may change. Scanned pages are read in English, Malay, and Arabic: check names, numbers, and Arabic text carefully. Lines that cannot be read clearly stay as pictures.' }} />
}
