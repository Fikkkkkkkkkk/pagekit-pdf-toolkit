import { useState } from 'react'
import { FileToolPage } from '../../shared/components/FileToolPage'
import { PageBoxes, type Box } from '../../shared/components/PageBoxes'
import { postPdfWithProgress } from '../../shared/components/postPdfWithProgress'
import { usePdfProgress } from '../../shared/components/usePdfProgress'

export function RedactPdfPage() {
  const [boxes, setBoxes] = useState<Box[]>([])
  const [selected, setSelected] = useState<number | null>(null)
  const [page, setPage] = useState(1)
  const [words, setWords] = useState('')
  const [found, setFound] = useState('')
  const [searching, setSearching] = useState(false)
  const search = usePdfProgress()

  async function find(file: File) {
    if (!words.trim() || searching) return
    setSearching(true)
    setFound('')
    try {
      const body = new FormData()
      body.append('file', file)
      body.append('words', words)
      const { blob } = await search.run((callbacks, signal) => postPdfWithProgress('/api/redact-pdf/find', body, callbacks, signal))
      const { boxes: places, text } = JSON.parse(await blob.text()) as { boxes: Box[]; text: boolean }
      const pages = new Set(places.map(place => place.page)).size
      setFound(places.length ? `${places.length} ${places.length === 1 ? 'place' : 'places'} marked on ${pages} ${pages === 1 ? 'page' : 'pages'}. Look through them before you go on.` : text ? 'These words were not found. Words in pictures and scans cannot be found: draw boxes over those.' : 'This PDF has no text to search, so it is probably a scan. Draw boxes on the pages, or use OCR for scanned PDFs first.')
      if (places.length) { setBoxes(current => [...current, ...places]); setSelected(null); setPage(places[0].page) }
    } catch (caught) {
      setFound(caught instanceof Error ? caught.message : 'The search did not work. Try again.')
    } finally { setSearching(false) }
  }

  return <FileToolPage title="Redact PDF" intro="Take private words and pictures out of a PDF before you share it." eyebrow="PROTECT YOUR DOCUMENTS" icon="redact"
    input="PDF" output="PDF" extension=".pdf" mime="application/pdf" endpoint="/api/redact-pdf" fields={{ boxes: JSON.stringify(boxes) }} ready={boxes.length > 0 && !searching}
    onFile={() => { setBoxes([]); setSelected(null); setPage(1); setFound('') }}
    wrongType="Choose a file with a .pdf extension." action={boxes.length ? `Remove ${boxes.length} marked ${boxes.length === 1 ? 'area' : 'areas'}` : 'Mark something to remove first'} every="Mark what must go. It is removed from the file, not only covered."
    hint="Gone, not covered" steps={[{ title: 'Choose your PDF', detail: 'One PDF, up to 25 MB.' }, { title: 'Mark what must go', detail: 'Search for words, or draw boxes.' }, { title: 'Check the result', detail: 'Read the new PDF before you share it.' }]}
    side={{ title: 'What is removed', text: 'Words, parts of pictures, notes, links, and form fields under a black box are taken out of the file. The title, author, attached files, scripts, and hidden copies of the text go as well.', expect: 'This cannot be undone in the new PDF, so keep your original. The size of a black box can still hint at what was there. The tags for screen readers are removed too. A page where something cannot be taken out by itself becomes a picture. The search finds exact words only, so check for other spellings.' }}
    editor={(file, disabled) => <>
      <div className="tool-row"><label>Find words to remove<input type="search" value={words} maxLength={200} disabled={disabled} onChange={event => setWords(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); void find(file) } }} placeholder="A name, number, or address" /></label><button type="button" onClick={() => void find(file)} disabled={disabled || searching || !words.trim()}>{searching ? 'Searching…' : 'Mark all'}</button>{boxes.length > 0 && <button type="button" disabled={disabled} onClick={() => { setBoxes([]); setSelected(null); setFound('') }}>Clear all marks</button>}</div>
      {found && <p className="tool-note" role="status">{found}</p>}
      <PageBoxes file={file} boxes={boxes} onChange={setBoxes} create={box => box} selected={selected} onSelect={setSelected} name={(_, index) => `Area ${index + 1} to remove`} black addLabel="Add a black box" page={page} onPage={setPage} disabled={disabled} />
      <div className="page-boxes__bar tool-row"><button type="button" disabled={disabled} onClick={() => { setBoxes([...boxes, { page, left: 0, top: 0, right: 1, bottom: 1 }]); setSelected(null) }}>Black out all of page {page}</button></div>
    </>} />
}
