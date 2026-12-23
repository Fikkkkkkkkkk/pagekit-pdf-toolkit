import { FileToolPage } from '../../shared/components/FileToolPage'

export function PdfToPowerPointPage() {
  return <FileToolPage title="PDF to PowerPoint" intro="Turn every page of a PDF into a slide you can change." eyebrow="CONVERT YOUR DOCUMENTS" icon="slides"
    input="PDF" output="PowerPoint file" extension=".pdf" mime="application/pdf" endpoint="/api/pdf-to-powerpoint"
    wrongType="Choose a file with a .pdf extension." action="Convert to PowerPoint" every="Each page becomes one slide, in the same order."
    hint="From pages to slides" steps={[{ title: 'Choose your PDF', detail: 'Up to 20 files, 25 MB each. Scans work too.' }, { title: 'Convert it', detail: 'Long PDFs and scans can take a minute.' }, { title: 'Change the slides', detail: 'Click any text, table, shape, or picture.' }]}
    side={{ title: 'Text, not a picture of it', text: 'Text comes in text boxes, tables as PowerPoint tables, and simple shapes as shapes, each at its place on the page. Pictures and charts are pictures.', expect: 'Slides have the size of your PDF pages, so an A4 PDF gives tall slides. Pages of another size are scaled to fit. Fonts that are not on your computer are replaced, so lines can break in other places. Animations and notes are not part of a PDF. Check scanned text for reading mistakes.' }} />
}
