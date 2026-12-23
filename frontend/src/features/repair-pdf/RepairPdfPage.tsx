import { FileToolPage } from '../../shared/components/FileToolPage'

export function RepairPdfPage() {
  return <FileToolPage title="Repair PDF" intro="Try to get back a PDF that is damaged or will not open." eyebrow="RECOVER YOUR FILE" icon="repair"
    input="PDF" output="PDF" extension=".pdf" mime="application/pdf" endpoint="/api/repair-pdf"
    wrongType="Choose a file with a .pdf extension." action="Repair PDF" every="PageKit saves every page it can still find."
    hint="Get your pages back" steps={[{ title: 'Choose the damaged PDF', detail: 'Up to 20 files, 25 MB each.' }, { title: 'Repair it', detail: 'PageKit tries several ways and keeps the best result.' }, { title: 'Check every page', detail: 'Compare the pages below with what you remember.' }]}
    side={{ title: 'Rebuilt from what is left', text: 'A download that stopped early or a faulty USB drive can break the index that tells programs where the pages are. PageKit finds the pages without it and writes a new one.', expect: 'Only what is still in the file can come back. Pages that were cut off are gone, and a page can miss text, fonts, or pictures. Bookmarks and form fields may be lost. Keep the damaged file until you have checked the result.' }} />
}
