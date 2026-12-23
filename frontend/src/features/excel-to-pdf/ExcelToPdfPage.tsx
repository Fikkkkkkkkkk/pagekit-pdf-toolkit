import { useState } from 'react'
import { FileToolPage } from '../../shared/components/FileToolPage'

const LAYOUTS = [
  { value: 'file', title: 'As set up in Excel', detail: 'Uses the page size, direction, and print area saved in the file. Wide sheets can go on over several pages.' },
  { value: 'fit', title: 'Fit all columns on the page', detail: 'Makes each sheet as wide as one page. Wide sheets are turned sideways and get smaller.' },
]

export function ExcelToPdfPage() {
  const [layout, setLayout] = useState('file')
  return <FileToolPage title="Excel to PDF" intro="Turn a spreadsheet into a PDF that is easy to read and print." eyebrow="CONVERT YOUR DOCUMENTS" icon="sheet"
    input="Excel file" output="PDF" extension=".xlsx" mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" endpoint="/api/excel-to-pdf" prepare fields={{ layout }}
    wrongType="Choose an Excel file with a .xlsx extension. Save an older .xls file as .xlsx in Excel first." action="Convert to PDF" every="Every sheet that is not hidden will be in the PDF."
    hint="From a spreadsheet to a PDF" steps={[{ title: 'Choose your Excel file', detail: 'Up to 20 files, 25 MB each.' }, { title: 'Choose the page layout', detail: 'Keep the setup of the file, or fit all columns on the page.' }, { title: 'Check, then download', detail: 'If columns are cut apart, try the other layout.' }]}
    side={{ title: 'Check it before you share', text: 'PageKit uses LibreOffice, not Microsoft Excel, so a page can hold a row more or less, and charts can look a little different.', expect: 'The PDF shows the results of your formulas, not the formulas. Values from other workbooks or the web stay as Excel last saved them. Very long sheets make very long PDFs: set a print area in Excel first.' }}>
    <legend>Page layout</legend>
    {LAYOUTS.map(({ value, title, detail }) => <label key={value}><input type="radio" name="layout" value={value} checked={layout === value} onChange={() => setLayout(value)} /><span><strong>{title}</strong><small>{detail}</small></span></label>)}
  </FileToolPage>
}
