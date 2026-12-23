import { UsageHint } from '../../shared/components/UsageHint'
import { useState, type ChangeEvent, type CSSProperties, type FormEvent } from 'react'
import { Icon } from '../../shared/components/Icon'
import { PdfProgress } from '../../shared/components/PdfProgress'
import { usePdfProgress } from '../../shared/components/usePdfProgress'
import { fileProblem, fileSize, FileRows, MAX_FILES, openFirst, SeveralReady, useFileResults } from '../../shared/components/severalFiles'
import { watermarkPdf } from './api'
import { renderPage } from './preview'
import type { PagePreview, WatermarkOptions, WatermarkPosition } from './types'
import './watermark-pdf.css'

const positions: { value: WatermarkPosition; label: string }[] = [
  { value: 'top-left', label: 'Top left' }, { value: 'top-center', label: 'Top center' }, { value: 'top-right', label: 'Top right' },
  { value: 'middle-left', label: 'Middle left' }, { value: 'middle-center', label: 'Center' }, { value: 'middle-right', label: 'Middle right' },
  { value: 'bottom-left', label: 'Bottom left' }, { value: 'bottom-center', label: 'Bottom center' }, { value: 'bottom-right', label: 'Bottom right' },
]
const initialOptions: WatermarkOptions = {
  kind: 'text', image: null, imageSize: 40,
  text: '', position: 'middle-center', rotation: -30, color: '#5964a8', opacity: 30,
  fontFamily: 'helvetica', fontSize: 36, bold: false, italic: false, underline: false,
  mosaic: false, layer: 'over', firstPage: '', lastPage: '',
}
const fontStyles = { helvetica: 'Arial, sans-serif', times: '"Times New Roman", serif', courier: '"Courier New", monospace' }
const widthFactors = { helvetica: 0.52, times: 0.49, courier: 0.6 }
const mosaicPoints = [13, 38, 63, 88].flatMap(top => [16, 50, 84].map(left => ({ left, top, anchor: '-50%' })))

/** Letters of the PDF's built-in fonts. The server measures other text too. */
const western = /^[\x20-\xff\u2010-\u2122]*$/
const canvas = document.createElement('canvas').getContext('2d')

function measure(text: string, options: WatermarkOptions) {
  if (!canvas) return text.length
  canvas.font = `${options.italic ? 'italic ' : ''}${options.bold ? 'bold ' : ''}100px ${fontStyles[options.fontFamily]}`
  return canvas.measureText(text).width / 100
}

function ApproximateOverlay({ options, preview }: { options: WatermarkOptions; preview: PagePreview }) {
  const [vertical, horizontal] = options.position.split('-') as ['top' | 'middle' | 'bottom', 'left' | 'center' | 'right']
  const points = options.mosaic ? mosaicPoints : [{
    left: { left: 16, center: 50, right: 84 }[horizontal],
    top: { top: 16, middle: 50, bottom: 84 }[vertical],
    anchor: { left: '0%', center: '-50%', right: '-100%' }[horizontal],
  }]
  if (options.kind === 'image') {
    if (!options.image) return null
    const { url, shape } = options.image, page = preview.height / preview.width
    const wide = Math.min(options.imageSize / 100, options.mosaic ? 0.3 : 1, page * (options.mosaic ? 0.24 : 1) / shape), tall = wide * shape / page
    const middle = (point: { left: number; top: number }) => options.mosaic ? point : {
      left: { left: 4 + wide * 50, center: 50, right: 96 - wide * 50 }[horizontal],
      top: tall < 0.92 ? Math.min(Math.max(point.top, tall * 50 + 4), 96 - tall * 50) : 50,
    }
    return <>{points.map((point, index) => { const at = middle(point); return <img key={index} className="watermark-preview__overlay" aria-hidden="true" alt="" src={url} style={{ left: `${at.left}%`, top: `${at.top}%`, width: `${wide * 100}%`, height: 'auto', maxWidth: 'none', opacity: options.opacity / 100, transformOrigin: 'center', transform: `translate(-50%, -50%) rotate(${-options.rotation}deg)`, mixBlendMode: options.layer === 'behind' ? 'multiply' : 'normal' }} /> })}</>
  }
  const label = options.text || 'Your watermark'
  const maxWidth = options.mosaic ? 0.27 : 0.82
  const effectiveSize = Math.min(options.fontSize, preview.width * maxWidth / Math.max(western.test(label) ? label.length * widthFactors[options.fontFamily] : measure(label, options), 1))
  const common: CSSProperties = {
    color: options.color, opacity: options.opacity / 100,
    fontFamily: fontStyles[options.fontFamily], fontSize: `${effectiveSize / preview.width * 100}cqw`,
    fontWeight: options.bold ? 700 : 400, fontStyle: options.italic ? 'italic' : 'normal',
    textDecoration: options.underline ? 'underline' : 'none',
    mixBlendMode: options.layer === 'behind' ? 'multiply' : 'normal',
  }
  return <>{points.map((point, index) => <span key={index} className="watermark-preview__overlay" aria-hidden="true" style={{ ...common, left: `${point.left}%`, top: `${point.top}%`, transform: `rotate(${-options.rotation}deg) translate(${point.anchor}, -50%)` }}>{label}</span>)}</>
}

export function WatermarkPdfPage() {
  const [files, setFiles] = useState<File[]>([])
  const [source, setSource] = useState<PagePreview | null>(null)
  const [options, setOptions] = useState<WatermarkOptions>(initialOptions)
  const [resultPreview, setResultPreview] = useState<PagePreview | null>(null)
  const [previewPage, setPreviewPage] = useState(1)
  const [busy, setBusy] = useState(false)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [error, setError] = useState('')
  const [previewError, setPreviewError] = useState('')
  const { results, current, run, clear } = useFileResults()
  const progress = usePdfProgress()
  const file = files.length === 1 ? files[0] : null, result = file && results[0]?.url ? results[0] : null

  function clearResult() {
    clear()
    setResultPreview(null)
    setPreviewPage(1)
    setPreviewError('')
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
    setSource(null)
    const problem = fileProblem(chosen)
    setError(problem)
    if (problem || !chosen.length) return
    setBusy(true)
    try {
      const { files: ready, preview } = await openFirst(chosen, each => renderPage(each, 1))
      setFiles(ready)
      setSource(preview)
    } catch (caught) {
      setError((chosen.length > 1 ? `${chosen[0].name}: ` : '') + (caught instanceof Error ? caught.message : 'This PDF could not be opened.'))
    } finally {
      setBusy(false)
    }
  }

  function updateOptions(patch: Partial<WatermarkOptions>) {
    clearResult()
    setOptions(current => ({ ...current, ...patch }))
    setError('')
  }

  async function chooseImage(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    if (!['image/png', 'image/jpeg'].includes(file.type) || file.size > 10 * 1024 * 1024) { setError('Choose a PNG or JPG image up to 10 MB.'); return }
    const url = URL.createObjectURL(file), picture = new Image()
    picture.src = url
    try { await picture.decode() } catch { URL.revokeObjectURL(url); setError('This image could not be read. Choose another one.'); return }
    if (options.image) URL.revokeObjectURL(options.image.url)
    updateOptions({ image: { file, url, shape: picture.naturalHeight / picture.naturalWidth } })
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !files.length) return
    if (options.kind === 'image' && !options.image) { setError('Choose an image for the watermark.'); return }
    if (options.kind === 'text' && !options.text.trim()) { setError('Enter text for the watermark.'); return }
    if (options.text.length > 80) { setError('Use up to 80 characters of watermark text.'); return }
    if (options.kind === 'text' && (!Number.isInteger(options.fontSize) || options.fontSize < 8 || options.fontSize > 72)) { setError('Choose a font size from 8 to 72 points.'); return }
    clearResult()
    setError('')
    setBusy(true)
    try {
      const [{ blob }] = await run(files, 'The watermark could not be added. Try again.', async each => ({ blob: await progress.run((callbacks, signal) => watermarkPdf(each, options, callbacks, signal)), name: 'PageKit-watermarked.pdf' }))
      if (files.length > 1) return
      setPreviewBusy(true)
      try {
        setResultPreview(await renderPage(blob, 1))
      } catch {
        setPreviewError('The PDF is ready, but its preview could not be shown here. Open the downloaded copy to inspect it.')
      } finally {
        setPreviewBusy(false)
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The watermark could not be added. Try again.')
    } finally {
      setBusy(false)
    }
  }

  async function showPage(pageNumber: number) {
    if (!result || previewBusy) return
    setPreviewPage(pageNumber)
    setResultPreview(null)
    setPreviewError('')
    setPreviewBusy(true)
    try {
      setResultPreview(await renderPage(result.blob, pageNumber))
    } catch {
      setPreviewError('This page could not be previewed. You can still download the PDF.')
    } finally {
      setPreviewBusy(false)
    }
  }

  return <section className="watermark-page"><div className="container">
    <a className="watermark-back" href="#catalog">← All tools</a>
    <div className="watermark-intro"><span className="eyebrow">EDIT YOUR DOCUMENTS</span><h1>Watermark PDF<span className="accent-dot">.</span></h1><p>Place your own text or logo on the pages of a new PDF copy.</p></div>
    <form onSubmit={handleSubmit}>
      <div className="usage-layout">
        <div className="watermark-panel"><div className="watermark-heading"><span className="watermark-step">01</span><div><h2>Choose your PDFs</h2><p>Upload unlocked PDFs. Your originals stay unchanged.</p></div></div>
          <label className="watermark-picker"><input type="file" accept=".pdf,application/pdf" multiple onChange={chooseFiles} disabled={busy} /><span className="watermark-picker__icon"><Icon name="watermark" /></span><strong>{files.length ? 'Choose different PDFs' : 'Choose PDF files'}</strong><span>PDF only · up to 25 MB each · up to {MAX_FILES} files</span></label>
          {file && source && <p className="watermark-file"><strong>{file.name}</strong> · {fileSize(file.size)} · {source.pageCount} {source.pageCount === 1 ? 'page' : 'pages'}</p>}
          {files.length > 1 && <FileRows files={files} results={results} current={current} busy={busy} icon="watermark" onRemove={gone => void open(files.filter(each => each !== gone))} />}
        </div>
        <UsageHint icon="watermark" title="Make the mark fit" steps={[{ title: 'Preview the source page', detail: 'Preview the first page of your document.' }, { title: 'Design the mark', detail: 'Use text or an image, and set its place and opacity.' }, { title: 'Inspect the result', detail: 'The live view is approximate; review the generated PDF.' }]} />
      </div>

      {files.length > 0 && source && <div className="watermark-panel"><div className="watermark-heading"><span className="watermark-step">02</span><div><h2>Design your watermark</h2><p>The same settings apply to every chosen page{files.length > 1 && ' of every file'}. Changes appear in the approximate preview.</p></div></div>
        <div className="watermark-editor">
          <div className="watermark-controls">
            <fieldset className="watermark-layer"><legend>Watermark with</legend><div><label><input type="radio" name="kind" checked={options.kind === 'text'} onChange={() => updateOptions({ kind: 'text', rotation: -30 })} disabled={busy} /> Text</label><label><input type="radio" name="kind" checked={options.kind === 'image'} onChange={() => updateOptions({ kind: 'image', rotation: 0 })} disabled={busy} /> Image</label></div></fieldset>
            {options.kind === 'image' ? <>
            <label key="image" className="watermark-text">Watermark image<input type="file" accept=".png,.jpg,.jpeg,image/png,image/jpeg" onChange={event => void chooseImage(event)} disabled={busy} /><small>{options.image ? options.image.file.name : 'PNG or JPG, up to 10 MB. A PNG keeps its see-through parts.'}</small></label>
            <div className="watermark-tuning"><label>Size <span>{options.imageSize}% of the page width</span><input type="range" min="5" max="100" step="5" value={options.imageSize} onChange={event => updateOptions({ imageSize: Number(event.target.value) })} disabled={busy} /></label></div></> : <>
            <label key="text" className="watermark-text">Watermark text<input type="text" dir="auto" value={options.text} onChange={event => updateOptions({ text: event.target.value })} maxLength={80} placeholder="Type your watermark, e.g. DRAFT" disabled={busy} required /><small>One line, up to 80 characters. Arabic works too.</small></label>
            <div className="watermark-font-row"><label>Font family<select value={options.fontFamily} onChange={event => updateOptions({ fontFamily: event.target.value as WatermarkOptions['fontFamily'] })} disabled={busy}><option value="helvetica">Helvetica</option><option value="times">Times</option><option value="courier">Courier</option></select></label><label>Size (pt)<input type="number" min="8" max="72" step="1" value={options.fontSize} onChange={event => updateOptions({ fontSize: Number(event.target.value) })} disabled={busy} required /></label></div>
            <div className="watermark-style" role="group" aria-label="Text style"><button type="button" aria-label="Bold" aria-pressed={options.bold} className={options.bold ? 'selected' : ''} onClick={() => updateOptions({ bold: !options.bold })} disabled={busy}><strong>B</strong></button><button type="button" aria-label="Italic" aria-pressed={options.italic} className={options.italic ? 'selected' : ''} onClick={() => updateOptions({ italic: !options.italic })} disabled={busy}><em>I</em></button><button type="button" aria-label="Underline" aria-pressed={options.underline} className={options.underline ? 'selected' : ''} onClick={() => updateOptions({ underline: !options.underline })} disabled={busy}><u>U</u></button></div></>}
            <fieldset className="watermark-position-field"><legend>Position</legend><div className="watermark-position-grid" role="group" aria-label="Watermark position">{positions.map(item => <button key={item.value} type="button" aria-label={item.label} aria-pressed={options.position === item.value && !options.mosaic} className={options.position === item.value && !options.mosaic ? 'selected' : ''} onClick={() => updateOptions({ position: item.value })} disabled={busy || options.mosaic}><span aria-hidden="true" /></button>)}</div></fieldset>
            <label className="watermark-check"><input type="checkbox" checked={options.mosaic} onChange={event => updateOptions({ mosaic: event.target.checked })} disabled={busy} /><span><strong>Mosaic</strong><small>Repeat the watermark across the page. The single-position grid is not used.</small></span></label>
            <div className="watermark-tuning"><label>Rotation <span>{options.rotation}°</span><input type="range" min="-180" max="180" step="5" value={options.rotation} onChange={event => updateOptions({ rotation: Number(event.target.value) })} disabled={busy} /></label>{options.kind === 'text' && <label>Color<input type="color" value={options.color} onChange={event => updateOptions({ color: event.target.value })} disabled={busy} /></label>}<label>Opacity <span>{options.opacity}%</span><input type="range" min="1" max="100" value={options.opacity} onChange={event => updateOptions({ opacity: Number(event.target.value) })} disabled={busy} /></label></div>
            <div className="watermark-font-row watermark-pages"><label>First page<input type="number" min="1" max="999999" step="1" placeholder="First" value={options.firstPage} onChange={event => updateOptions({ firstPage: event.target.value })} disabled={busy} /></label><label>Last page<input type="number" min="1" max="999999" step="1" placeholder="Last" value={options.lastPage} onChange={event => updateOptions({ lastPage: event.target.value })} disabled={busy} /></label></div>
            <fieldset className="watermark-layer"><legend>Layer</legend><div><label><input type="radio" name="layer" checked={options.layer === 'over'} onChange={() => updateOptions({ layer: 'over' })} disabled={busy} /> Over content</label><label><input type="radio" name="layer" checked={options.layer === 'behind'} onChange={() => updateOptions({ layer: 'behind' })} disabled={busy} /> Behind content</label></div><p>Behind may be hidden by opaque page backgrounds. The live preview approximates layering; check the generated PDF.</p></fieldset>
          </div>
          <div className="watermark-preview"><div className="watermark-preview__heading"><strong>{result ? 'Actual generated PDF preview' : 'Approximate live preview'}</strong>{result ? <label>Page <select value={previewPage} onChange={event => void showPage(Number(event.target.value))} disabled={previewBusy}>{Array.from({ length: resultPreview?.pageCount ?? source.pageCount }, (_, index) => <option value={index + 1} key={index}>{index + 1}</option>)}</select> of {resultPreview?.pageCount ?? source.pageCount}</label> : <p>First {files.length > 1 ? `page of ${files[0].name}` : 'source page'}. Placement and layering are approximate; create the PDF to inspect the real result.</p>}</div><div className="watermark-preview__stage">{result ? resultPreview ? <div className="watermark-preview__page"><img src={resultPreview.image} alt={`Actual watermarked PDF, page ${previewPage}`} /></div> : <p role="status">{previewBusy ? 'Rendering the generated page…' : 'Preview unavailable. You can still download the PDF.'}</p> : <div className="watermark-preview__page"><img src={source.image} alt="First page of the original PDF" /><ApproximateOverlay options={options} preview={source} /></div>}</div>{previewError && <p className="watermark-preview__error" role="alert">{previewError}</p>}</div>
        </div>
      </div>}

      {busy && progress.state.stage === 'idle' && <p className="watermark-status" role="status">Preparing a page preview…</p>}
      <PdfProgress state={progress.state} onCancel={progress.cancel} />
      {error && <div className="watermark-error" role="alert"><strong>Could not watermark this PDF</strong><p>{error}</p></div>}
      <SeveralReady files={files} results={results} busy={busy}> Open them to check the watermark.</SeveralReady>
      {files.length > 0 && source && <div className="watermark-action"><div><strong>{result ? 'Your watermarked PDF is ready' : 'Ready to add the watermark?'}</strong><p>{result ? `${result.name} · ${fileSize(result.blob.size)}. Review the actual page above.` : files.length > 1 ? 'The original PDFs stay unchanged.' : 'The original PDF stays unchanged.'}</p></div>{result ? <a href={result.url} download={result.name}>Download watermarked PDF</a> : <button type="submit" disabled={busy}>{busy ? files.length > 1 ? `Working on file ${current + 1} of ${files.length}…` : 'Creating PDF…' : files.length > 1 ? 'Create watermarked PDFs' : 'Create watermarked PDF'}</button>}</div>}
    </form><p className="watermark-privacy">Uploads are removed from temporary server storage after processing. Abandoned files are cleared after 15 minutes at startup or on later requests.</p>
  </div></section>
}
