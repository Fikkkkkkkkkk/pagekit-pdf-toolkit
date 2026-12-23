import { FileToolPage } from '../../shared/components/FileToolPage'

export function WordToPdfPage() {
  return <FileToolPage title="Word to PDF" intro="Turn a Word document into a PDF that is ready to hand in." eyebrow="CONVERT YOUR DOCUMENTS" icon="word"
    input="Word file" output="PDF" extension=".docx" mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document" endpoint="/api/word-to-pdf" prepare
    wrongType="Choose a Word file with a .docx extension. Save an older .doc file as .docx in Word first." action="Convert to PDF" every="Every page will be in the PDF."
    hint="From Word to a PDF you can hand in" steps={[{ title: 'Choose your Word file', detail: 'Up to 20 files, 25 MB each.' }, { title: 'Convert it', detail: 'Most files take a few seconds. Very complex ones can take a minute or more.' }, { title: 'Check, then download', detail: 'Look through the pages before you submit them.' }]}
    side={{ title: 'Check it before you submit', text: 'PageKit uses LibreOffice, not Microsoft Word, so a line or page can break in another place. Files with many floating text boxes can change the most.', expect: 'A font that the PageKit server does not have is replaced by a similar one. Update the table of contents in Word first. Pictures and text that your file loads from the web or from other files are left out.' }} />
}
