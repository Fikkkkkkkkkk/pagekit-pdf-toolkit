import { UsageHint } from '../../shared/components/UsageHint'
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { Icon } from '../../shared/components/Icon'
import { usePdfProgress } from '../../shared/components/usePdfProgress'
import { fileProblem, fileSize, FileRows, MAX_FILES, openFirst, SeveralReady, useFileResults } from '../../shared/components/severalFiles'
import { extractPictures, packageJpgs } from './api'
import { convertPages, previewPages } from './render'
import type { JpgQuality, PageProgress, PageThumbnail } from './types'
import './pdf-to-jpg.css'

const qualities: { value: JpgQuality; label: string; detail: string }[] = [
  { value: 'compact', label: 'Compact', detail: 'Smaller JPGs; more visible compression' },
  { value: 'balanced', label: 'Balanced', detail: 'Good reading quality and moderate size' },
  { value: 'high', label: 'High', detail: 'More detail; larger ZIP' },
]

export function PdfToJpgPage() {
  const [files, setFiles] = useState<File[]>([])
  const [thumbnails, setThumbnails] = useState<PageThumbnail[]>([])
  const [quality, setQuality] = useState<JpgQuality>('balanced')
  const [pictures, setPictures] = useState(false)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [busy, setBusy] = useState(false)
  const [stage, setStage] = useState<'idle' | 'rendering' | 'packaging' | 'complete'>('idle')
  const [pageProgress, setPageProgress] = useState<PageProgress | null>(null)
  const [previewProgress, setPreviewProgress] = useState<PageProgress | null>(null)
  const [error, setError] = useState('')
  const { results, current, run, clear } = useFileResults()
  const previewController = useRef<AbortController | null>(null)
  const conversionController = useRef<AbortController | null>(null)
  const upload = usePdfProgress()
  const file = files.length === 1 ? files[0] : null, result = file && results[0]?.url ? results[0] : null

  useEffect(() => () => {
    previewController.current?.abort()
    conversionController.current?.abort()
  }, [])

  function clearResult() {
    clear()
    setStage('idle')
    setPageProgress(null)
    upload.reset()
  }

  function chooseFiles(event: ChangeEvent<HTMLInputElement>) {
    const chosen = [...event.target.files ?? []]
    event.target.value = ''
    if (chosen.length) void open(chosen)
  }

  async function open(chosen: File[]) {
    clearResult()
    setFiles([])
    setThumbnails([])
    const problem = fileProblem(chosen)
    setError(problem)
    if (problem || !chosen.length) return
    setPreviewProgress(null)
    setPreviewBusy(true)
    const controller = new AbortController()
    previewController.current = controller
    try {
      const { files: ready, preview: pages } = await openFirst(chosen, each => previewPages(each, setPreviewProgress, controller.signal))
      setFiles(ready)
      setThumbnails(pages)
    } catch (caught) {
      setError((chosen.length > 1 ? `${chosen[0].name}: ` : '') + (caught instanceof Error ? caught.message : 'This PDF could not be previewed. Try another file.'))
    } finally {
      previewController.current = null
      setPreviewBusy(false)
      setPreviewProgress(null)
    }
  }

  function cancel() {
    previewController.current?.abort()
    conversionController.current?.abort()
    upload.cancel()
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !files.length) return
    clearResult()
    setError('')
    setBusy(true)
    try {
      await run(files, 'The PDF could not be converted. Try another file.', async each => {
        setPageProgress(null)
        if (pictures) {
          setStage('packaging')
          return { blob: await upload.run((callbacks, signal) => extractPictures(each, callbacks, signal)), name: 'PageKit-images.zip' }
        }
        setStage('rendering')
        const controller = new AbortController()
        conversionController.current = controller
        const pages = await convertPages(each, quality, setPageProgress, controller.signal)
        conversionController.current = null
        setStage('packaging')
        return { blob: await upload.run((callbacks, signal) => packageJpgs(pages, callbacks, signal)), name: 'PageKit-jpg-pages.zip' }
      })
      setStage('complete')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The PDF could not be converted. Try another file.')
      setStage('idle')
      setPageProgress(null)
    } finally {
      conversionController.current = null
      setBusy(false)
    }
  }

  const work = upload.state.work
  const percent = result ? 100 : stage === 'rendering' && pageProgress?.total
    ? Math.min(99, Math.floor(pageProgress.completed / pageProgress.total * 100))
    : stage === 'packaging' && upload.state.stage === 'uploading'
      ? upload.state.uploadPercent === 100 ? 99 : upload.state.uploadPercent
      : stage === 'packaging' && work?.total
        ? Math.min(99, Math.floor(work.completed / work.total * 100)) : null
  const phase = result ? 'ZIP ready' : stage === 'rendering' ? 'Converting PDF pages to JPG'
    : stage === 'packaging' && upload.state.stage === 'uploading' ? pictures ? 'Uploading your PDF' : 'Uploading JPG pages'
      : stage === 'packaging' ? work?.phase || (pictures ? 'Collecting pictures' : 'Packaging JPG pages') : ''

  return <section className="pdfjpg-page"><div className="container">
    <a className="pdfjpg-back" href="#catalog">← All tools</a>
    <div className="pdfjpg-intro"><span className="eyebrow">CONVERT YOUR FILES</span><h1>PDF to JPG<span className="accent-dot">.</span></h1><p>Save every PDF page as a JPG, or take out the pictures inside, together in one ZIP.</p></div>
    <form onSubmit={handleSubmit}>
      <div className="usage-layout">
        <div className="pdfjpg-panel"><div className="pdfjpg-heading"><span className="pdfjpg-step">01</span><div><h2>Choose your PDFs</h2><p>Unlocked PDFs. Your originals stay unchanged.</p></div></div>
          <label className="pdfjpg-picker"><input type="file" accept=".pdf,application/pdf" multiple onChange={chooseFiles} disabled={previewBusy || busy} /><span className="pdfjpg-picker__icon"><Icon name="image" /></span><strong>{files.length ? 'Choose different PDFs' : 'Choose PDF files'}</strong><span>PDF only · up to 25 MB each · up to {MAX_FILES} files</span></label>
          {file && <p className="pdfjpg-file"><strong>{file.name}</strong> · {fileSize(file.size)} · {thumbnails.length} {thumbnails.length === 1 ? 'page' : 'pages'}</p>}
          {files.length > 1 && <FileRows files={files} results={results} current={current} busy={busy} icon="image" onRemove={gone => void open(files.filter(each => each !== gone))} />}
          {previewBusy && <div className="pdfjpg-progress" role="status"><strong>Preparing page previews</strong><span>{previewProgress ? `${previewProgress.completed} of ${previewProgress.total} pages` : 'Opening PDF…'}</span><progress max={previewProgress?.total || 1} value={previewProgress?.completed || 0} /><button type="button" onClick={cancel}>Cancel</button></div>}
        </div>
        <UsageHint icon="image" title="Export every page" steps={[{ title: 'Preview each page', detail: 'PageKit prepares a thumbnail for each page.' }, { title: 'Review the pages', detail: 'Each page becomes a JPG in its existing order.' }, { title: 'Pick quality', detail: 'Download one ZIP with page-numbered images.' }]} />
      </div>

      {thumbnails.length > 0 && <div className="pdfjpg-panel"><div className="pdfjpg-heading"><span className="pdfjpg-step">02</span><div><h2>Review the pages</h2><p>{files.length > 1 ? `These are the pages of ${files[0].name}. The other files are converted the same way.` : 'Every page shown here will become one JPG in the same order.'}</p></div></div><ol className="pdfjpg-thumbnails">{thumbnails.map(page => <li key={page.number}><img src={page.image} alt={`Preview of PDF page ${page.number}`} /><span>Page {page.number}</span></li>)}</ol></div>}

      {files.length > 0 && <div className="pdfjpg-panel"><div className="pdfjpg-heading"><span className="pdfjpg-step">03</span><div><h2>Choose what to save</h2><p>Whole pages, or only the photos and drawings placed in the PDF.</p></div></div><fieldset className="pdfjpg-qualities pdfjpg-qualities--two"><legend>What to save</legend>{[{ value: false, label: 'Pages', detail: 'Every page becomes one JPG' }, { value: true, label: 'Pictures inside', detail: 'Each picture in its original size; repeated ones once' }].map(item => <label key={item.label} className={pictures === item.value ? 'selected' : ''}><input type="radio" name="what" checked={pictures === item.value} onChange={() => { clearResult(); setError(''); setPictures(item.value) }} disabled={busy} /><strong>{item.label}</strong><span>{item.detail}</span></label>)}</fieldset>{pictures ? <p className="pdfjpg-note">Pictures are saved as JPG, or as PNG when a JPG would lose detail. Charts and shapes drawn with lines are not pictures, so they are not included. Pictures under 16 pixels are left out. Your PDF is sent to the PageKit server for this and removed afterwards.</p> : <><fieldset className="pdfjpg-qualities"><legend>Image quality</legend>{qualities.map(item => <label key={item.value} className={quality === item.value ? 'selected' : ''}><input type="radio" name="quality" value={item.value} checked={quality === item.value} onChange={() => { clearResult(); setQuality(item.value) }} disabled={busy} /><strong>{item.label}</strong><span>{item.detail}</span></label>)}</fieldset><p className="pdfjpg-note">Pages are rendered in your browser at up to 144 dpi and 2400 pixels per side. Only the JPGs are sent to the PageKit server, to make the ZIP.</p></>}</div>}

      {(busy || result) && <div className="pdfjpg-progress" role="status" aria-live="polite"><div><strong>{phase}</strong><span>{percent === null ? 'Preparing…' : `${percent}%`}</span></div><progress max={100} value={percent ?? undefined} aria-label={`${phase} progress`} /><p>{stage === 'rendering' && pageProgress ? `${pageProgress.completed} of ${pageProgress.total} pages converted` : stage === 'packaging' && work?.total ? `${work.completed} of ${work.total} ${pictures ? 'pages checked' : 'ZIP work units complete'}` : result ? 'The ZIP is ready to download.' : 'Processing locally…'}</p>{busy && <button type="button" onClick={cancel}>Cancel</button>}</div>}
      {error && <div className="pdfjpg-error" role="alert"><strong>Could not convert this PDF</strong><p>{error}</p></div>}
      <SeveralReady files={files} results={results} busy={busy} folders> The ZIP of all has a folder for each file.</SeveralReady>
      {files.length > 0 && <div className="pdfjpg-action"><div><strong>{files.length > 1 ? `${files.length} files` : `${thumbnails.length} ${thumbnails.length === 1 ? 'page' : 'pages'}`} ready</strong><p>{pictures ? 'Each picture is named after its page, such as page-001-image-01.jpg.' : 'Each ZIP will contain page-001.jpg, page-002.jpg, and so on.'}</p></div><button type="submit" disabled={busy || previewBusy || !thumbnails.length}>{busy ? files.length > 1 ? `Working on file ${current + 1} of ${files.length}…` : 'Working on your PDF…' : pictures ? 'Extract pictures' : 'Convert to JPG'}</button></div>}
      {result && <div className="pdfjpg-result" role="status"><span aria-hidden="true">✓</span><div><h2>Your {pictures ? 'pictures' : 'JPG pages'} are ready</h2><p>{result.name} · {fileSize(result.blob.size)}</p></div><a href={result.url} download={result.name}>Download ZIP</a></div>}
    </form><p className="pdfjpg-privacy">{pictures ? 'Your PDF is processed by the PageKit backend and removed from temporary storage afterwards.' : 'The PDF stays in your browser. Converted JPGs are sent to the PageKit server only to create the ZIP and are not saved there.'}</p>
  </div></section>
}
