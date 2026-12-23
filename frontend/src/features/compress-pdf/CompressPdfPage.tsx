import { UsageHint } from '../../shared/components/UsageHint'
import { useState, type ChangeEvent, type FormEvent } from 'react'
import { Icon } from '../../shared/components/Icon'
import { PdfProgress } from '../../shared/components/PdfProgress'
import { usePdfProgress } from '../../shared/components/usePdfProgress'
import { fileProblem, FileRows, MAX_FILES, openFirst, SeveralReady, useFileResults } from '../../shared/components/severalFiles'
import { compressPdf } from './api'
import { renderPreview } from './preview'
import type { CompressionLevel, PdfPreview } from './types'
import './compress-pdf.css'

const levels: { value: CompressionLevel; label: string; description: string }[] = [
  { value: 'gentle', label: 'Gentle', description: 'Lossless stream compression. Best quality; often saves little on PDFs that are already optimized.' },
  { value: 'balanced', label: 'Balanced', description: 'Recompresses eligible images at moderate JPEG quality; downsamples those above 185 dpi at their displayed size.' },
  { value: 'strong', label: 'Strong', description: 'Uses stronger JPEG compression and downsamples eligible images above 120 dpi. Fine detail may noticeably soften.' },
]

function fileSize(bytes: number) {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${bytes} bytes`
}

function changeMessage(original: number, output: number) {
  const difference = original - output
  const percent = Math.abs(difference / original * 100)
  const amount = percent < 0.05 ? 'less than 0.1%' : `${percent.toFixed(1)}%`
  if (difference < 0) return `The output is ${amount} larger. This file did not benefit from the chosen compression level.`
  if (difference === 0) return 'The output is the same size. This file did not benefit from the chosen compression level.'
  if (percent < 1) return `The output is only ${amount} smaller. This PDF may already be optimized.`
  return `Saved ${amount} (${fileSize(difference)}). Check image quality before sharing.`
}

function shortChange(original: number, output: number) {
  const saved = (original - output) / original * 100
  return `${fileSize(original)} → ${fileSize(output)} · ${saved >= 0.05 ? `saved ${saved.toFixed(1)}%` : 'not smaller'}`
}

export function CompressPdfPage() {
  const [files, setFiles] = useState<File[]>([])
  const [preview, setPreview] = useState<PdfPreview | null>(null)
  const [level, setLevel] = useState<CompressionLevel>('balanced')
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
      setNotice(chosen.length > 1 ? `${chosen.length} files ready to compress.` : `${nextPreview.pageCount} ${nextPreview.pageCount === 1 ? 'page' : 'pages'} ready to compress.`)
    } catch (caught) {
      setError((chosen.length > 1 ? `${chosen[0].name}: ` : '') + (caught instanceof Error ? caught.message : 'Could not open this PDF.'))
    } finally {
      setBusy(false)
      setBusyMessage('')
    }
  }

  function chooseLevel(next: CompressionLevel) {
    clearResult()
    setLevel(next)
    setError('')
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    if (!files.length || !preview) { setError('Choose a PDF to compress.'); return }
    clearResult()
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await run(files, 'The PDF could not be compressed. Try again.', async each => ({ blob: await progress.run((callbacks, signal) => compressPdf(each, level, callbacks, signal)), name: 'PageKit-compressed.pdf' }))
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The PDF could not be compressed. Try again.')
    } finally {
      setBusy(false)
      setBusyMessage('')
    }
  }

  const savedPercent = file && result ? (file.size - result.blob.size) / file.size * 100 : 0

  return <section className="compress-page"><div className="container">
    <a className="compress-back" href="#catalog">← All tools</a>
    <div className="compress-intro"><span className="eyebrow">OPTIMIZE YOUR DOCUMENTS</span><h1>Compress PDF<span className="accent-dot">.</span></h1><p>Try a smaller copy for upload or sharing, with a quality level you control.</p></div>
    <form onSubmit={handleSubmit}>
      <div className="usage-layout">
        <div className="compress-panel"><div className="compress-section-heading"><span className="compress-step">01</span><div><h2>Choose your PDFs</h2><p>We’ll show the size and a preview of the first page.</p></div></div>
          <label className="compress-picker"><input type="file" accept=".pdf,application/pdf" multiple onChange={chooseFiles} disabled={busy} /><span className="compress-picker__icon"><Icon name="compress" /></span><strong>{files.length ? 'Choose different PDFs' : 'Choose PDF files'}</strong><span>PDF only · up to 25 MB each · up to {MAX_FILES} files</span></label>
          {file && preview && <p className="compress-file-label"><strong>{file.name}</strong> · {fileSize(file.size)} · {preview.pageCount} {preview.pageCount === 1 ? 'page' : 'pages'}</p>}
          {files.length > 1 && <FileRows files={files} results={results} current={current} busy={busy} icon="compress" onRemove={gone => void open(files.filter(each => each !== gone))} detail={(done, source) => shortChange(source.size, done.blob.size)} />}
        </div>
        <UsageHint icon="compress" title="Choose the right trade-off" steps={[{ title: 'Check the starting size', detail: 'Check its original size and source preview.' }, { title: 'Pick a level', detail: 'Gentle keeps images intact; stronger levels may soften detail.' }, { title: 'Compare the copy', detail: 'Check the size change and inspect downloaded images.' }]} />
      </div>

      {files.length > 0 && preview && <div className="compress-panel"><div className="compress-section-heading"><span className="compress-step">02</span><div><h2>Choose a compression level</h2><p>Stronger compression can reduce image quality. Text and page order stay in place.{files.length > 1 && ' The same level is used for every file.'}</p></div></div>
        <div className="compress-options"><fieldset><legend>Compression level</legend><div className="compress-levels">{levels.map(option => <label key={option.value} className={level === option.value ? 'compress-level selected' : 'compress-level'}><input type="radio" name="level" value={option.value} checked={level === option.value} onChange={() => chooseLevel(option.value)} disabled={busy} /><span><strong>{option.label}</strong><small>{option.description}</small></span></label>)}</div></fieldset><div className="compress-preview"><strong>Source PDF preview</strong><img src={preview.thumbnail} alt="Preview of the first page before compression" /><span>{files.length > 1 && `${files[0].name}. `}This shows the original first page, not the compressed result. Inspect the downloaded copy for image quality.</span></div></div>
      </div>}

      {busy && progress.state.stage === 'idle' && <p className="compress-status" role="status">{busyMessage}</p>}
      <PdfProgress state={progress.state} onCancel={progress.cancel} />
      {notice && !busy && <p className="compress-status" role="status">{notice}</p>}
      {error && <div className="compress-error" role="alert"><strong>Couldn’t compress this PDF</strong><p>{error}</p></div>}
      {files.length > 0 && preview && <div className="compress-action-panel"><div><strong>Ready to try compression?</strong><p>Your original files stay unchanged. Some PDFs are already optimized and may not get smaller.</p></div><button type="submit" disabled={busy}>{busy ? files.length > 1 ? `Compressing file ${current + 1} of ${files.length}…` : 'Compressing…' : files.length > 1 ? 'Compress PDFs' : 'Compress PDF'}</button></div>}
      <SeveralReady files={files} results={results} busy={busy}> Check image quality before sharing.</SeveralReady>
      {file && result && <div className="compress-result" role="status"><div className="compress-result__heading"><span className="compress-result__icon">✓</span><div><h2>Compression complete — your PDF copy is ready</h2><p>{changeMessage(file.size, result.blob.size)} Inspect the downloaded copy for image quality; the preview above shows the source PDF.</p></div></div><dl className="compress-stats"><div><dt>Original size</dt><dd>{fileSize(file.size)}</dd></div><div><dt>Output size</dt><dd>{fileSize(result.blob.size)}</dd></div><div><dt>Percentage saved</dt><dd>{savedPercent > -0.05 && savedPercent < 0.05 ? '≈0%' : `${savedPercent.toFixed(1)}%`}</dd></div></dl><a href={result.url} download={result.name}>Download PDF copy</a></div>}
    </form>
    <p className="compress-privacy">Uploads are removed from temporary server storage after processing. Abandoned folders are cleared after 15 minutes at startup or on later requests.</p>
  </div></section>
}
