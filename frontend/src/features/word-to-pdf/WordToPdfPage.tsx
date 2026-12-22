import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { Icon } from '../../shared/components/Icon'
import { PdfProgress } from '../../shared/components/PdfProgress'
import { UsageHint } from '../../shared/components/UsageHint'
import { usePdfProgress } from '../../shared/components/usePdfProgress'
import { convertWordToPdf, prepareWordToPdf } from './api'
import { PREVIEW_PAGES, previewPages } from './preview'
import type { PdfResult, Preview } from './types'
import '../pdf-to-word/pdf-to-word.css'
import './word-to-pdf.css'

const MAX_FILE_BYTES = 25 * 1024 * 1024

function fileSize(bytes: number) {
  return bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`
}

export function WordToPdfPage() {
  const [file, setFile] = useState<File | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState<PdfResult | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [previewFailed, setPreviewFailed] = useState(false)
  const resultUrl = useRef<string | null>(null)
  const drawing = useRef<AbortController | null>(null)
  const progress = usePdfProgress()

  useEffect(prepareWordToPdf, [])
  useEffect(() => () => { drawing.current?.abort(); if (resultUrl.current) URL.revokeObjectURL(resultUrl.current) }, [])

  function clearResult() {
    drawing.current?.abort()
    if (resultUrl.current) URL.revokeObjectURL(resultUrl.current)
    resultUrl.current = null
    setResult(null); setPreview(null); setPreviewFailed(false)
    progress.reset()
  }

  function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0]
    event.target.value = ''
    if (!selected) return
    clearResult()
    setFile(null)
    if (!selected.name.toLowerCase().endsWith('.docx')) { setError('Choose a Word file with a .docx extension. Save an older .doc file as .docx in Word first.'); return }
    if (!selected.size) { setError('This Word file is empty. Choose another file.'); return }
    if (selected.size > MAX_FILE_BYTES) { setError('This Word file is over the 25 MB file limit.'); return }
    setError('')
    setFile(selected)
    prepareWordToPdf()
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (loading || !file) return
    clearResult()
    setError('')
    setLoading(true)
    try {
      const { blob, name } = await progress.run((callbacks, signal) => convertWordToPdf(file, callbacks, signal))
      const url = URL.createObjectURL(blob), work = new AbortController()
      resultUrl.current = url
      drawing.current = work
      setResult({ url, name, size: blob.size })
      previewPages(blob, work.signal, setPreview).catch(() => { if (!work.signal.aborted) setPreviewFailed(true) })
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The Word file could not be converted. Try again.')
    } finally {
      setLoading(false)
    }
  }

  return <section className="word-page"><div className="container">
    <a className="word-back" href="#catalog">← All tools</a>
    <div className="word-intro"><span className="eyebrow">CONVERT YOUR DOCUMENTS</span><h1>Word to PDF<span className="accent-dot">.</span></h1><p>Turn a Word document into a PDF that is ready to hand in.</p></div>
    <div className="word-layout">
      <form className="word-panel" onSubmit={handleSubmit}>
        <div className="word-panel__heading"><span className="word-step">01</span><div><h2>Choose one Word file</h2><p>Every page will be in the PDF.</p></div></div>
        <label className="word-picker"><input type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" onChange={chooseFile} disabled={loading} /><span className="word-picker__icon"><Icon name="word" /></span><strong>{file ? 'Choose a different Word file' : 'Choose a Word file'}</strong><span>DOCX only · up to 25 MB</span></label>
        {file && <div className="word-file"><span className="word-file__icon"><Icon name="word" /></span><span><strong title={file.name}>{file.name}</strong><small>{fileSize(file.size)}</small></span><button type="button" onClick={() => { setFile(null); clearResult(); setError('') }} disabled={loading} aria-label={`Remove ${file.name}`}>×</button></div>}
        {error && <div className="word-message word-message--error" role="alert"><strong>Couldn’t convert this file</strong><p>{error}</p></div>}
        <button className="word-submit" type="submit" disabled={loading || !file}>{loading ? 'Converting your document…' : 'Convert to PDF'}</button>
        <PdfProgress state={progress.state} onCancel={progress.cancel} />
        {result && <div className="word-success" role="status"><span className="word-success__icon">✓</span><div><h2>Your PDF is ready</h2><p>{result.name} · {fileSize(result.size)}{preview && ` · ${preview.count} ${preview.count === 1 ? 'page' : 'pages'}`}</p></div><a href={result.url} download={result.name}>Download PDF</a></div>}
        <p className="word-privacy">Your document is converted by the PageKit backend and removed from temporary storage afterwards.</p>
      </form>
      <aside className="word-side"><UsageHint icon="word" title="From Word to a PDF you can hand in" steps={[{ title: 'Choose your Word file', detail: 'One .docx file, up to 25 MB.' }, { title: 'Convert it', detail: 'Most files take a few seconds. Very complex ones can take a minute or more.' }, { title: 'Check, then download', detail: 'Look through the pages before you submit them.' }]} /><div className="word-side__card"><span className="word-side__icon"><Icon name="pages" /></span><h2>Check it before you submit</h2><p>PageKit uses LibreOffice, not Microsoft Word, so a line or page can break in another place. Files with many floating text boxes can change the most.</p><div className="word-side__limit"><strong>What to expect</strong><p>A font that the PageKit server does not have is replaced by a similar one. Update the table of contents in Word first. Pictures and text that your file loads from the web or from other files are left out.</p></div></div></aside>
    </div>
    {result && <section className="word-pages" aria-labelledby="word-pages-title"><h2 id="word-pages-title">Check your pages</h2>
      {previewFailed ? <p>The pages could not be shown here. The PDF can still be downloaded.</p> : !preview ? <p role="status">Drawing the pages…</p> : <>
        {preview.count > PREVIEW_PAGES && <p>The first {PREVIEW_PAGES} of {preview.count} pages. The PDF has them all.</p>}
        <ol>{preview.pages.map((page, index) => <li key={index}><img src={page} alt={`Page ${index + 1} of the PDF`} /><span>{index + 1}</span></li>)}</ol></>}
    </section>}
  </div></section>
}
