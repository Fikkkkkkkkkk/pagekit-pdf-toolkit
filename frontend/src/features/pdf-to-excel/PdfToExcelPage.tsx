import { useState } from 'react'
import { FileToolPage } from '../../shared/components/FileToolPage'

const layouts = [
  { value: 'pages', label: 'One sheet for each page', detail: 'Easy to compare with the PDF.' },
  { value: 'one', label: 'Everything in one sheet', detail: 'For a table that goes on over several pages.' },
]

export function PdfToExcelPage() {
  const [layout, setLayout] = useState('pages')
  return <FileToolPage title="PDF to Excel" intro="Bring the tables in a PDF into a spreadsheet you can calculate with." eyebrow="CONVERT YOUR DOCUMENTS" icon="sheet"
    input="PDF" output="Excel file" extension=".pdf" mime="application/pdf" endpoint="/api/pdf-to-excel" fields={{ layout }}
    wrongType="Choose a file with a .pdf extension." action="Convert to Excel" every="Tables and text from every page will be in one .xlsx file."
    hint="From a PDF table to a spreadsheet" steps={[{ title: 'Choose your PDF', detail: 'Up to 20 files, 25 MB each. Scans work too.' }, { title: 'Choose the sheets', detail: 'One for each page, or one for all.' }, { title: 'Check and calculate', detail: 'Compare a few figures with the PDF first.' }]}
    side={{ title: 'Figures you can add up', text: 'Tables keep their columns, joined cells, colours, and borders. Figures, amounts, and percentages become real numbers. Matric numbers and phone numbers that start with 0 stay as they are.', expect: 'Pictures and charts are left out, and formulas are not in a PDF, so only their results come over. Dates stay as text. A table without lines is found from how its text lines up, which can go wrong. Check scanned figures one by one.' }}>
    <legend>Sheets</legend>
    {layouts.map(item => <label key={item.value}><input type="radio" name="layout" checked={layout === item.value} onChange={() => setLayout(item.value)} /><span><strong>{item.label}</strong><small>{item.detail}</small></span></label>)}
  </FileToolPage>
}
