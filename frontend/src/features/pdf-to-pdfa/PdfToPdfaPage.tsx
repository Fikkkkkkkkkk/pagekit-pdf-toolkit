import { FileToolPage } from '../../shared/components/FileToolPage'

export function PdfToPdfaPage() {
  return <FileToolPage title="PDF to PDF/A" intro="Make a copy that will still open and look the same years from now." eyebrow="KEEP IT FOR LATER" icon="archive"
    input="PDF" output="PDF" extension=".pdf" mime="application/pdf" endpoint="/api/pdf-to-pdfa"
    wrongType="Choose a file with a .pdf extension." action="Convert to PDF/A" every="You get a PDF/A-2b copy, a common choice for archiving."
    hint="Ready for the archive" steps={[{ title: 'Choose your PDF', detail: 'Up to 20 files, 25 MB each.' }, { title: 'Let PageKit check it', detail: 'Every copy must pass veraPDF, a checker made for PDF/A.' }, { title: 'Check, then download', detail: 'If a file cannot pass, you see why, and no copy is made.' }]}
    side={{ title: 'What changes in the copy', text: 'Fonts and colour information that were missing are put in, so the pages no longer depend on the computer that opens them. A missing font is replaced by a similar one, and every line stays where it was.', expect: 'PDF/A does not allow scripts, attached files, videos, or sound, so these are left out. Forms no longer calculate, and digital signatures are removed. Some PDFs cannot be converted, such as those with Chinese fonts that are not in the file. Ask whoever will receive the file which PDF/A level they want: this tool makes 2b only.' }} />
}
