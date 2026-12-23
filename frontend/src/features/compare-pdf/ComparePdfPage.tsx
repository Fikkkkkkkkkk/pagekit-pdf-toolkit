import { useState, type ChangeEvent, type ReactNode } from 'react'
import { FileToolPage } from '../../shared/components/FileToolPage'

type Answer = {
  report: string
  count?: number
  changes?: { old: string; new: string; oldPage: number; newPage: number; sheet: number }[]
  silent?: [number[], number[]]
  pages?: number[]
  total?: number
}

const modes = [
  { value: 'words', label: 'Compare the words', detail: 'Both PDFs side by side, with words that went in red and new words in green.' },
  { value: 'looks', label: 'Compare the looks', detail: 'The pages on top of each other. Good for drawings, scans, and layout.' },
]

const list = (pages: number[]) => pages.length > 30 ? `${pages.slice(0, 30).join(', ')}, and ${pages.length - 30} more` : pages.join(', ')

function notesFor(answer: Answer): ReactNode {
  if (answer.pages) return <p className="tool-note"><strong>{answer.pages.length ? `${answer.pages.length} of ${answer.total} pages look different: ${list(answer.pages)}.` : 'All pages look the same.'}</strong> Red is only in the old PDF, green is only in the new one, and black is in both.</p>
  const { changes = [], count = 0, silent = [[], []] } = answer
  return <>
    <p className="tool-note"><strong>{count ? `${count} ${count === 1 ? 'change' : 'changes'} found.` : 'All the words are the same.'}</strong>{count > changes.length && ` The first ${changes.length} are listed here; the report marks them all.`}</p>
    {silent.map((pages, side) => pages.length > 0 && <p className="tool-note" key={side}>Without words to compare in the {side ? 'new' : 'old'} PDF: page {list(pages)}.</p>)}
    {changes.length > 0 && <ol className="change-list" tabIndex={0} aria-label="Changes">{changes.map((change, index) => <li key={index}>
      {change.old && <del dir="auto"><span className="sr-only">Removed: </span>{change.old}</del>} {change.new && <ins dir="auto"><span className="sr-only">Added: </span>{change.new}</ins>}
      <small>Report page {change.sheet} · {change.old && `old page ${change.oldPage}`}{change.old && change.new && ', '}{change.new && `new page ${change.newPage}`}</small></li>)}</ol>}
  </>
}

async function unpack(blob: Blob) {
  const answer = JSON.parse(await blob.text()) as Answer
  return { file: new Blob([Uint8Array.from(atob(answer.report), letter => letter.charCodeAt(0))], { type: 'application/pdf' }), notes: notesFor(answer) }
}

export function ComparePdfPage() {
  const [other, setOther] = useState<File | null>(null)
  const [mode, setMode] = useState('words')
  const [error, setError] = useState('')

  function choose(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    const problem = !file.name.toLowerCase().endsWith('.pdf') ? 'Choose a file with a .pdf extension.' : !file.size ? 'This PDF is empty. Choose another file.' : file.size > 25 * 1024 * 1024 ? 'This PDF is over the 25 MB file limit.' : ''
    setError(problem)
    setOther(problem ? null : file)
  }

  return <FileToolPage title="Compare two PDFs" intro="See what changed between two versions of a document." eyebrow="CHECK YOUR DOCUMENTS" icon="compare"
    input="old PDF" output="PDF" extension=".pdf" mime="application/pdf" endpoint="/api/compare-pdf" single fields={{ mode, other: other ?? '' }} ready={Boolean(other)} unpack={unpack}
    wrongType="Choose a file with a .pdf extension." action="Compare the PDFs" every="Start with the older version. Then choose the newer one below."
    hint="Two versions, one report" steps={[{ title: 'Choose the old PDF', detail: 'The version you start from, up to 25 MB.' }, { title: 'Choose the new PDF', detail: 'The version you want to check.' }, { title: 'Read the changes', detail: 'As a list here, and marked in a report.' }]}
    side={{ title: 'Every changed word', text: 'Words are compared in reading order, so text that only moved to the next line or page does not count as a change. Pages that were added or taken out stand alone in the report.', expect: 'A paragraph that moved to another place shows as removed and added. Changes of font, colour, or pictures show only when you compare the looks. For scans, use OCR for scanned PDFs first.' }}>
    <legend>The new PDF</legend>
    <label><input type="file" className="sr-only" accept=".pdf,application/pdf" onChange={choose} /><span><strong>{other ? other.name : 'Choose the new PDF'}</strong><small>{other ? 'Click to choose a different one.' : 'PDF only · up to 25 MB'}</small></span></label>
    {error && <p className="tool-note word-file__error" role="alert">{error}</p>}
    <p className="tool-note"><strong>What to compare</strong></p>
    {modes.map(item => <label key={item.value}><input type="radio" name="mode" checked={mode === item.value} onChange={() => setMode(item.value)} /><span><strong>{item.label}</strong><small>{item.detail}</small></span></label>)}
  </FileToolPage>
}
