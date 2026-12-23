import { UsageHint } from '../../shared/components/UsageHint'
import { useState, type ChangeEvent, type FormEvent } from 'react'
import { Icon } from '../../shared/components/Icon'
import { PdfProgress } from '../../shared/components/PdfProgress'
import { usePdfProgress } from '../../shared/components/usePdfProgress'
import { fileProblem, fileSize, FileRows, MAX_FILES, SeveralReady, useFileResults } from '../../shared/components/severalFiles'
import { rotatePdf } from './api'
import { renderThumbnails } from './thumbnails'
import type { RotatePage } from './types'
import './rotate-pdf.css'

const unreadable = 'This PDF cannot be opened. It may be damaged or password protected.'

export function RotatePdfPage() {
  const [files, setFiles] = useState<File[]>([])
  const [pages, setPages] = useState<(RotatePage & { file: File })[]>([])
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

  async function chooseFiles(event: ChangeEvent<HTMLInputElement>) {
    const chosen = [...event.target.files ?? []]
    event.target.value = ''
    if (!chosen.length) return
    clearResult()
    setFiles([])
    setPages([])
    setError('')
    setNotice('')
    const problem = fileProblem(chosen)
    if (problem) { setError(problem); return }
    setBusy(true)
    setBusyMessage('Preparing page previews…')
    try {
      const previews: typeof pages = []
      let first: unknown
      for (const each of chosen) {
        try {
          previews.push(...(await renderThumbnails(each)).map(page => ({ ...page, file: each })))
        } catch (caught) { first ??= caught }
      }
      if (!previews.length) throw first
      setFiles(chosen)
      setPages(previews)
      setNotice(`${previews.length} ${previews.length === 1 ? 'page' : 'pages'} ready. Turn the pages that need rotating.`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not open this PDF.')
    } finally {
      setBusy(false)
      setBusyMessage('')
    }
  }

  function turnPage(turned: typeof pages[number], direction: -1 | 1) {
    clearResult()
    setPages(current => current.map(page => page.file === turned.file && page.number === turned.number ? { ...page, rotation: (page.rotation + direction * 90 + 360) % 360 } : page))
    setNotice(`Page ${turned.number}${files.length > 1 ? ` of ${turned.file.name}` : ''} turned ${direction === 1 ? 'clockwise' : 'counterclockwise'}. Review the preview below.`)
    setError('')
  }

  function turnAll(direction: -1 | 1) {
    clearResult()
    setPages(current => current.map(page => ({ ...page, rotation: (page.rotation + direction * 90 + 360) % 360 })))
    setNotice(`All pages turned ${direction === 1 ? 'clockwise' : 'counterclockwise'}. Review the previews below.`)
    setError('')
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    if (!files.length) { setError('Choose a PDF to rotate.'); return }
    clearResult()
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await run(files, 'The PDF could not be rotated. Try again.', async each => {
        const own = pages.filter(page => page.file === each)
        if (!own.length) throw new Error(unreadable)
        return { blob: await progress.run((callbacks, signal) => rotatePdf(each, own, callbacks, signal)), name: 'PageKit-rotated.pdf' }
      })
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The PDF could not be rotated. Try again.')
    } finally {
      setBusy(false)
      setBusyMessage('')
    }
  }

  const changedCount = pages.filter(page => page.rotation !== 0).length

  return <section className="rotate-page"><div className="container">
    <a className="rotate-back" href="#catalog">← All tools</a>
    <div className="rotate-intro"><span className="eyebrow">ORGANIZE YOUR DOCUMENTS</span><h1>Rotate PDF<span className="accent-dot">.</span></h1><p>Turn individual pages or the whole document in 90° steps.</p></div>
    <form onSubmit={handleSubmit}>
      <div className="usage-layout">
        <div className="rotate-panel"><div className="rotate-section-heading"><span className="rotate-step">01</span><div><h2>Choose your PDFs</h2><p>We’ll show every page so you can check which way it should face.</p></div></div>
          <label className="rotate-picker"><input type="file" accept=".pdf,application/pdf" multiple onChange={chooseFiles} disabled={busy} /><span className="rotate-picker__icon"><Icon name="rotate" /></span><strong>{files.length ? 'Choose different PDFs' : 'Choose PDF files'}</strong><span>PDF only · up to 25 MB each · up to {MAX_FILES} files</span></label>
          {file && <p className="rotate-file-label"><strong>{file.name}</strong> · {fileSize(file.size)} · {pages.length} {pages.length === 1 ? 'page' : 'pages'}</p>}
          {files.length > 1 && <FileRows files={files} results={results} current={current} busy={busy} icon="rotate" onRemove={gone => { clearResult(); setError(''); setNotice(''); setFiles(files.filter(each => each !== gone)); setPages(pages.filter(page => page.file !== gone)) }} />}
        </div>
        <UsageHint icon="rotate" title="Turn only what needs turning" steps={[{ title: 'Spot pages to turn', detail: 'Review the page thumbnails and their orientation.' }, { title: 'Turn pages', detail: 'Use left or right on one page or all pages.' }, { title: 'Review and save', detail: 'Check the preview before downloading the copy.' }]} />
      </div>

      {files.length > 0 && <div className="rotate-panel"><div className="rotate-section-heading"><span className="rotate-step">02</span><div><h2>Turn and preview pages</h2><p>Use each page’s controls, or turn every page together. Pages stay in their original order.</p></div></div>
        <div className="rotate-all"><span>All pages</span><div><button type="button" onClick={() => turnAll(-1)} disabled={busy} aria-label="Rotate all pages counterclockwise 90 degrees">↶ Turn left</button><button type="button" onClick={() => turnAll(1)} disabled={busy} aria-label="Rotate all pages clockwise 90 degrees">↷ Turn right</button></div></div>
        <p className="rotate-page-count">{changedCount} {changedCount === 1 ? 'page' : 'pages'} turned · {pages.length} total</p>
        {files.map((each, index) => <div key={index}>{files.length > 1 && <h3 className="rotate-file-label">{each.name}</h3>}{!pages.some(page => page.file === each) && <p className="rotate-file-label">{unreadable}</p>}<ol className="rotate-grid">{pages.filter(page => page.file === each).map(page => <li className="rotate-card" key={page.number}><div className="rotate-card__preview"><span className="rotate-card__number">{page.number}</span><img src={page.thumbnail} alt={`Preview of PDF page ${page.number}, rotated ${page.rotation} degrees clockwise`} style={{ transform: `rotate(${page.rotation}deg)` }} /></div><div className="rotate-card__info"><strong>Page {page.number}</strong><span>{page.rotation === 0 ? 'Original orientation' : `${page.rotation}° clockwise`}</span></div><div className="rotate-card__actions"><button type="button" disabled={busy} onClick={() => turnPage(page, -1)} aria-label={`Rotate page ${page.number}${files.length > 1 ? ` of ${each.name}` : ''} counterclockwise 90 degrees`}>↶ Left</button><button type="button" disabled={busy} onClick={() => turnPage(page, 1)} aria-label={`Rotate page ${page.number}${files.length > 1 ? ` of ${each.name}` : ''} clockwise 90 degrees`}>↷ Right</button></div></li>)}</ol></div>)}
      </div>}

      {busy && progress.state.stage === 'idle' && <p className="rotate-status" role="status">{busyMessage}</p>}
      <PdfProgress state={progress.state} onCancel={progress.cancel} />
      {notice && !busy && <p className="rotate-status" role="status">{notice}</p>}
      {error && <div className="rotate-error" role="alert"><strong>Couldn’t rotate this PDF</strong><p>{error}</p></div>}
      {files.length > 0 && <div className="rotate-action-panel"><div><strong>Ready to make your {files.length > 1 ? 'PDFs' : 'PDF'}?</strong><p>Your original {files.length > 1 ? 'files stay' : 'file stays'} unchanged. Pages without a selected turn keep their orientation.</p></div><button type="submit" disabled={busy || changedCount === 0}>{busy ? files.length > 1 ? `Working on file ${current + 1} of ${files.length}…` : 'Creating PDF…' : files.length > 1 ? 'Create rotated PDFs' : 'Create rotated PDF'}</button></div>}
      <SeveralReady files={files} results={results} busy={busy} />
      {result && <div className="rotate-success" role="status"><span className="rotate-success__icon">✓</span><div><h2>Your PDF is ready</h2><p>{result.name} · {fileSize(result.blob.size)}</p></div><a href={result.url} download={result.name}>Download rotated PDF</a></div>}
    </form>
    <p className="rotate-privacy">Uploads are removed from temporary server storage after processing. Abandoned files are cleared after 15 minutes at startup or on later requests.</p>
  </div></section>
}
