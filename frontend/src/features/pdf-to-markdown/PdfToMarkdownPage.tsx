import { FileToolPage } from '../../shared/components/FileToolPage'

export function PdfToMarkdownPage() {
  return <FileToolPage title="PDF to Markdown" intro="Turn a PDF into plain text that keeps its headings, lists, and tables." eyebrow="CONVERT YOUR DOCUMENTS" icon="markdown"
    input="PDF" output="Markdown file" extension=".pdf" mime="application/pdf" endpoint="/api/pdf-to-markdown"
    wrongType="Choose a file with a .pdf extension." action="Convert to Markdown" every="The text of every page will be in one .md file."
    hint="From a PDF to notes you can edit" steps={[{ title: 'Choose your PDF', detail: 'Up to 20 files, 25 MB each. Scans work too.' }, { title: 'Convert it', detail: 'Long PDFs and scans can take a minute.' }, { title: 'Use it in your notes', detail: 'Open the .md file in Obsidian, Notion, or any text editor.' }]}
    side={{ title: 'Text and structure, not looks', text: 'Headings, lists, tables, bold, italics, and web links are kept. Fonts, colours, and the page layout are not part of Markdown.', expect: 'Pictures and charts are left out. Headings are found by their numbers and looks, so a few can be missed or have the wrong level. Joined table cells are split up. Check scanned text for reading mistakes.' }} />
}
