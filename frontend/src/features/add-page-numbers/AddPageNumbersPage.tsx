import { UsageHint } from '../../shared/components/UsageHint'
import { useState, type ChangeEvent, type FormEvent } from 'react'
import { Icon } from '../../shared/components/Icon'
import { PdfProgress } from '../../shared/components/PdfProgress'
import { usePdfProgress } from '../../shared/components/usePdfProgress'
import { fileProblem, fileSize, FileRows, MAX_FILES, openFirst, SeveralReady, useFileResults } from '../../shared/components/severalFiles'
import { addPageNumbers } from './api'
import { renderPreview } from './preview'
import type { NumberOptions, NumberPosition, PdfPreview } from './types'
import './add-page-numbers.css'

const positions: { value: NumberPosition; label: string }[] = [
  { value: 'top-left', label: 'Top left' },
  { value: 'top-center', label: 'Top center' },
  { value: 'top-right', label: 'Top right' },
  { value: 'bottom-left', label: 'Bottom left' },
  { value: 'bottom-center', label: 'Bottom center' },
  { value: 'bottom-right', label: 'Bottom right' },
]

const texts: Record<string, string> = { '{n}': 'Only the number', 'Page {n}': 'Page 1', 'Page {n} of {p}': 'Page 1 of 9' }
const fonts = { helvetica: 'Arial, sans-serif', times: '"Times New Roman", serif', courier: '"Courier New", monospace' }

export function AddPageNumbersPage() {
  const [files, setFiles] = useState<File[]>([])
  const [preview, setPreview] = useState<PdfPreview | null>(null)
  const [options, setOptions] = useState<NumberOptions>({ position: 'bottom-center', start: '1', text: '{n}', firstPage: '', lastPage: '', facing: false, margin: 'medium', font: 'helvetica', size: '10', color: '#000000' })
  const [ownText, setOwnText] = useState(false)
  const [busy, setBusy] = useState(false)
  const [busyMessage, setBusyMessage] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const { results, current, run, clear } = useFileResults()
  const progress = usePdfProgress()
  const file = files.length === 1 ? files[0] : null, result = file && results[0]?.url ? results[0] : null

  function clearResult() {
    clear()
    progress.reset()
  }

  function chooseFiles(event: ChangeEvent<HTMLInputElement>) {
    const chosen = [...event.target.files ?? []]
    event.target.value = ''
    if (chosen.length) void open(chosen)
  }

  async function open(chosen: File[]) {
    clearResult()
    setFiles([])
    setPreview(null)
    setError('')
    setNotice('')
    const problem = fileProblem(chosen)
    if (problem || !chosen.length) { setError(problem); return }
    setBusy(true)
    setBusyMessage('Preparing a page preview…')
    try {
      const { files: ready, preview: nextPreview } = await openFirst(chosen, renderPreview)
      setFiles(ready)
      setPreview(nextPreview)
      setNotice(chosen.length > 1 ? `${chosen.length} files ready to number.` : `${nextPreview.pageCount} ${nextPreview.pageCount === 1 ? 'page' : 'pages'} ready to number.`)
    } catch (caught) {
      setError((chosen.length > 1 ? `${chosen[0].name}: ` : '') + (caught instanceof Error ? caught.message : 'Could not open this PDF.'))
    } finally {
      setBusy(false)
      setBusyMessage('')
    }
  }

  function change(patch: Partial<NumberOptions>) {
    clearResult()
    setOptions(current => ({ ...current, ...patch }))
    setError('')
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    if (!files.length || !preview) { setError('Choose a PDF to number.'); return }
    if (!options.text.includes('{n}')) { setError('Put {n} in the text, where the number goes.'); return }
    clearResult()
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await run(files, 'Page numbers could not be added. Try again.', async each => ({ blob: await progress.run((callbacks, signal) => addPageNumbers(each, options, callbacks, signal)), name: 'PageKit-numbered.pdf' }))
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Page numbers could not be added. Try again.')
    } finally {
      setBusy(false)
      setBusyMessage('')
    }
  }

  const total = preview ? Math.min(Number(options.lastPage) || preview.pageCount, preview.pageCount) - (Number(options.firstPage) || 1) + 1 : 1
  const label = options.text.replaceAll('{n}', options.start || '1').replaceAll('{p}', String((Number(options.start) || 1) + total - 1))

  return <section className="number-page"><div className="container">
    <a className="number-back" href="#catalog">← All tools</a>
    <div className="number-intro"><span className="eyebrow">ORGANIZE YOUR DOCUMENTS</span><h1>Add page numbers<span className="accent-dot">.</span></h1><p>Make your notes and citations easier to follow.</p></div>
    <form onSubmit={handleSubmit}>
      <div className="usage-layout">
        <div className="number-panel"><div className="number-section-heading"><span className="number-step">01</span><div><h2>Choose your PDFs</h2><p>We’ll show the first page so you can choose where numbers go.</p></div></div>
          <label className="number-picker"><input type="file" accept=".pdf,application/pdf" multiple onChange={chooseFiles} disabled={busy} /><span className="number-picker__icon"><Icon name="numbers" /></span><strong>{files.length ? 'Choose different PDFs' : 'Choose PDF files'}</strong><span>PDF only · up to 25 MB each · up to {MAX_FILES} files</span></label>
          {file && preview && <p className="number-file-label"><strong>{file.name}</strong> · {fileSize(file.size)} · {preview.pageCount} {preview.pageCount === 1 ? 'page' : 'pages'}</p>}
          {files.length > 1 && <FileRows files={files} results={results} current={current} busy={busy} icon="numbers" onRemove={gone => void open(files.filter(each => each !== gone))} />}
        </div>
        <UsageHint icon="numbers" title="Number your pages" steps={[{ title: 'Load the pages to number', detail: 'Use the document whose pages need labels.' }, { title: 'Set the sequence', detail: 'Pick a position, the first number, and the pages that get one.' }, { title: 'Check the margins', detail: 'Preview the placement, then inspect the copy for overlap.' }]} />
      </div>

      {files.length > 0 && preview && <div className="number-panel"><div className="number-section-heading"><span className="number-step">02</span><div><h2>Set the numbering</h2><p>The first numbered page {files.length > 1 && 'of every file '}gets your starting number.</p></div></div>
        <div className="number-options"><fieldset><legend>Number position</legend><div className="number-position-grid">{positions.map(option => <label key={option.value} className={options.position === option.value ? 'number-position selected' : 'number-position'}><input type="radio" name="position" value={option.value} checked={options.position === option.value} onChange={() => change({ position: option.value })} disabled={busy} />{option.label}</label>)}</div></fieldset><div className="number-more">
          <label className="number-start">Starting number<input type="number" min="1" max="999999" step="1" value={options.start} onChange={event => change({ start: event.target.value })} disabled={busy} required /></label>
          <label className="number-start">First page to number<input type="number" min="1" max="999999" step="1" placeholder="First" value={options.firstPage} onChange={event => change({ firstPage: event.target.value })} disabled={busy} /></label>
          <label className="number-start">Last page to number<input type="number" min="1" max="999999" step="1" placeholder="Last" value={options.lastPage} onChange={event => change({ lastPage: event.target.value })} disabled={busy} /></label>
          <label className="number-start">Text<select value={ownText ? 'own' : options.text} onChange={event => { const own = event.target.value === 'own'; setOwnText(own); if (!own) change({ text: event.target.value }) }} disabled={busy}>{Object.entries(texts).map(([text, name]) => <option key={text} value={text}>{name}</option>)}<option value="own">Your own text</option></select></label>
          {ownText && <label className="number-start">Your own text<input type="text" maxLength={60} value={options.text} onChange={event => change({ text: event.target.value })} aria-describedby="number-text-help" disabled={busy} required /><small id="number-text-help">{'{n} is the number, {p} the last number.'}</small></label>}
          <label className="number-start">Distance from the edge<select value={options.margin} onChange={event => change({ margin: event.target.value as NumberOptions['margin'] })} disabled={busy}><option value="small">Small</option><option value="medium">Medium</option><option value="large">Large</option></select></label>
          <label className="number-start">Font<select value={options.font} onChange={event => change({ font: event.target.value as NumberOptions['font'] })} disabled={busy}><option value="helvetica">Helvetica</option><option value="times">Times</option><option value="courier">Courier</option></select></label>
          <label className="number-start">Size (pt)<input type="number" min="6" max="36" step="1" value={options.size} onChange={event => change({ size: event.target.value })} disabled={busy} required /></label>
          <label className="number-start">Color<input type="color" value={options.color} onChange={event => change({ color: event.target.value })} disabled={busy} /></label>
          {!options.position.endsWith('center') && <label className="number-facing"><input type="checkbox" checked={options.facing} onChange={event => change({ facing: event.target.checked })} disabled={busy} /> Switch sides on every other page, as in a book</label>}
        </div></div>
        <div className="number-preview"><div><strong>Placement preview</strong><p>First page {files.length > 1 && `of ${files[0].name} `}shown{Number(options.firstPage || 1) > 1 && ', which gets no number'}. The number position is approximate; review the downloaded PDF for overlap with existing content.</p></div><div className="number-preview__sheet"><img src={preview.thumbnail} alt="Preview of the first PDF page" />{Number(options.firstPage || 1) <= 1 && <span className={`number-preview__marker number-preview__marker--${options.position}`} style={{ color: options.color, fontFamily: fonts[options.font] }} aria-label={`${label} at ${options.position.replace('-', ' ')}`}>{label}</span>}</div></div>
      </div>}

      {busy && progress.state.stage === 'idle' && <p className="number-status" role="status">{busyMessage}</p>}
      <PdfProgress state={progress.state} onCancel={progress.cancel} />
      {notice && !busy && <p className="number-status" role="status">{notice}</p>}
      {error && <div className="number-error" role="alert"><strong>Couldn’t add page numbers</strong><p>{error}</p></div>}
      {files.length > 0 && preview && <div className="number-action-panel"><div><strong>Ready to number your {files.length > 1 ? 'PDFs' : 'PDF'}?</strong><p>All source pages and their order stay unchanged. {files.length > 1 ? 'Each file gets a new numbered copy.' : 'A new numbered copy will be created.'}</p></div><button type="submit" disabled={busy}>{busy ? files.length > 1 ? `Numbering file ${current + 1} of ${files.length}…` : 'Creating PDF…' : files.length > 1 ? 'Create numbered PDFs' : 'Create numbered PDF'}</button></div>}
      <SeveralReady files={files} results={results} busy={busy} />
      {result && <div className="number-success" role="status"><span className="number-success__icon">✓</span><div><h2>Your PDF is ready</h2><p>{result.name} · {fileSize(result.blob.size)}</p></div><a href={result.url} download={result.name}>Download numbered PDF</a></div>}
    </form>
    <p className="number-privacy">Uploads are removed from temporary server storage after processing. Abandoned files are cleared after 15 minutes at startup or on later requests.</p>
  </div></section>
}
