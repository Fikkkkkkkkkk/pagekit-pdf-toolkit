import { FileToolPage } from '../../shared/components/FileToolPage'

export function OcrPdfPage() {
  return <FileToolPage title="OCR for scanned PDFs" intro="Make the text in a scan searchable, so you can find, select, and copy it." eyebrow="READ YOUR SCANS" icon="scan"
    input="PDF" output="PDF" extension=".pdf" mime="application/pdf" endpoint="/api/ocr-pdf"
    wrongType="Choose a file with a .pdf extension." action="Make it searchable" every="Pages that already have text stay as they are."
    hint="From a scan to searchable text" steps={[{ title: 'Choose your scanned PDF', detail: 'Up to 20 files, 25 MB each.' }, { title: 'Let PageKit read it', detail: 'This takes a few seconds for each page.' }, { title: 'Search it', detail: 'Open the download and press Ctrl+F.' }]}
    side={{ title: 'Same pages, now with text', text: 'The scan looks exactly as before. The words PageKit reads are placed over it, unseen, so your PDF viewer can find and copy them.', expect: 'PageKit reads English, Malay, and Arabic. Clear print works best. Handwriting, faint copies, labels in drawings, and Arabic with vowel marks can be read wrongly or missed, so check names and numbers before you quote them.' }} />
}
