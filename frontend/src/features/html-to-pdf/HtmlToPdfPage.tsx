import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { Icon } from '../../shared/components/Icon'
import { PdfProgress } from '../../shared/components/PdfProgress'
import { UsageHint } from '../../shared/components/UsageHint'
import { PREVIEW_PAGES, previewPages, type Preview } from '../../shared/components/pdfPreview'
import { postPdfWithProgress } from '../../shared/components/postPdfWithProgress'
import { fileProblem, fileSize } from '../../shared/components/severalFiles'
import { usePdfProgress } from '../../shared/components/usePdfProgress'
import '../../shared/styles/file-tool.css'

const CHOICES = [
  { name: 'width', label: 'Show the page as on', values: [['1200', 'A laptop (1200 px)'], ['1440', 'A desktop (1440 px)'], ['1920', 'A large desktop (1920 px)'], ['768', 'A tablet (768 px)'], ['320', 'A phone (320 px)']] },
  { name: 'size', label: 'Paper size', values: [['a4', 'A4'], ['a3', 'A3'], ['a5', 'A5'], ['letter', 'US Letter']] },
  { name: 'direction', label: 'Direction', values: [['portrait', 'Portrait'], ['landscape', 'Landscape']] },
  { name: 'margin', label: 'Margin', values: [['none', 'No margin'], ['small', 'Small'], ['big', 'Big']] },
] as const
const START = { width: '1200', size: 'a4', direction: 'portrait', margin: 'small', long: 'no' }
const FAILED = 'The page could not be converted. Try again.'

type Result = { url: string; name: string; size: number }

export function HtmlToPdfPage() {
  const [source, setSource] = useState<'address' | 'file'>('address')
  const [address, setAddress] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [options, setOptions] = useState(START)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState<Result | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [previewFailed, setPreviewFailed] = useState(false)
  const drawing = useRef<AbortController | null>(null)
  const progress = usePdfProgress()

  useEffect(() => () => drawing.current?.abort(), [])
  useEffect(() => () => { if (result) URL.revokeObjectURL(result.url) }, [result])

  function clearResult() {
    drawing.current?.abort()
    setResult(null); setPreview(null); setPreviewFailed(false); setError('')
    progress.reset()
  }

  function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    const chosen = event.target.files?.[0]
    event.target.value = ''
    if (!chosen) return
    clearResult()
    const problem = fileProblem([chosen], /\.htm$/i.test(chosen.name) ? '.htm' : '.html', 'HTML file', 'Choose an HTML file with a .html or .htm extension.')
    setError(problem)
    setFile(problem ? null : chosen)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (loading) return
    clearResult()
    const body = new FormData()
    if (source === 'file') { if (!file) return; body.append('file', file) } else body.append('url', address)
    for (const [name, value] of Object.entries(options)) body.append(name, value)
    setLoading(true)
    try {
      const { blob, disposition } = await progress.run((callbacks, signal) => postPdfWithProgress('/api/html-to-pdf', body, callbacks, signal))
      setResult({ url: URL.createObjectURL(blob), name: /filename="?([^";]+)"?/.exec(disposition)?.[1] || 'PageKit-webpage.pdf', size: blob.size })
      const work = new AbortController()
      drawing.current = work
      previewPages(blob, work.signal, setPreview).catch(() => { if (!work.signal.aborted) setPreviewFailed(true) })
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : FAILED)
    } finally {
      setLoading(false)
    }
  }

  return <section className="word-page"><div className="container">
    <a className="word-back" href="#catalog">← All tools</a>
    <div className="word-intro"><span className="eyebrow">CONVERT YOUR DOCUMENTS</span><h1>HTML to PDF<span className="accent-dot">.</span></h1><p>Keep a web page as a PDF to read, print, or cite later.</p></div>
    <div className="word-layout">
      <form className="word-panel" onSubmit={handleSubmit}>
        <div className="word-panel__heading"><span className="word-step">01</span><div><h2>Choose your web page</h2><p>Use its address, or an HTML file that you saved.</p></div></div>
        <fieldset className="word-choice" disabled={loading}><legend>Where is the page?</legend>
          <label><input type="radio" name="source" checked={source === 'address'} onChange={() => { clearResult(); setSource('address') }} /><span><strong>On the web</strong><small>Any public page that opens without signing in.</small></span></label>
          <label><input type="radio" name="source" checked={source === 'file'} onChange={() => { clearResult(); setSource('file') }} /><span><strong>In an HTML file</strong><small>Pictures and styles stored in other files on your computer will be missing.</small></span></label>
        </fieldset>
        {source === 'address' ? <div className="tool-row"><label>Web address<input type="text" inputMode="url" autoComplete="url" autoCapitalize="none" spellCheck={false} placeholder="https://example.com" maxLength={2000} required value={address} disabled={loading} onChange={event => { clearResult(); setAddress(event.target.value) }} /></label></div>
          : <><label className="word-picker" style={{ marginTop: 18 }}><input type="file" accept=".html,.htm,text/html" onChange={chooseFile} disabled={loading} /><span className="word-picker__icon"><Icon name="web" /></span><strong>{file ? 'Choose a different HTML file' : 'Choose an HTML file'}</strong><span>HTML only · up to 25 MB</span></label>
            {file && <div className="word-file"><span className="word-file__icon"><Icon name="web" /></span><span><strong>{file.name}</strong><small>{fileSize(file.size)}</small></span><button type="button" aria-label={`Remove ${file.name}`} disabled={loading} onClick={() => { clearResult(); setFile(null) }}>×</button></div>}</>}
        <div className="tool-row">
          {CHOICES.map(({ name, label, values }) => <label key={name}>{label}<select value={options[name]} disabled={loading} onChange={event => { clearResult(); setOptions({ ...options, [name]: event.target.value }) }}>{values.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>)}
          <label className="tool-check"><input type="checkbox" checked={options.long === 'yes'} disabled={loading} onChange={event => { clearResult(); setOptions({ ...options, long: event.target.checked ? 'yes' : 'no' }) }} />Make one long page</label>
        </div>
        {error && <div className="word-message word-message--error" role="alert"><strong>That did not work</strong><p>{error}</p></div>}
        <button className="word-submit" type="submit" disabled={loading || (source === 'file' ? !file : !address.trim())}>{loading ? 'Working on your page…' : 'Convert to PDF'}</button>
        <PdfProgress state={progress.state} onCancel={progress.cancel} />
        {result && <div className="word-success" role="status"><span className="word-success__icon">✓</span><div><h2>Your PDF is ready</h2><p>{result.name} · {fileSize(result.size)}{preview && ` · ${preview.count} ${preview.count === 1 ? 'page' : 'pages'}`}</p></div><a href={result.url} download={result.name}>Download PDF</a></div>}
        <p className="word-privacy">The PageKit server opens the page for you, so the website sees PageKit and not you. Nothing is kept afterwards.</p>
      </form>
      <aside className="word-side"><UsageHint icon="web" title="From a web page to a PDF" steps={[{ title: 'Give the page', detail: 'Paste its address, or choose an HTML file.' }, { title: 'Choose how it looks', detail: 'A wider screen makes smaller text and shows more side by side.' }, { title: 'Check, then download', detail: 'Look through the pages below before you save the PDF.' }]} />
        <div className="word-side__card"><span className="word-side__icon"><Icon name="pages" /></span><h2>What the PDF shows</h2><p>The page as a new visitor sees it, with working links. Cookie messages and ads can be in it too.</p><div className="word-side__limit"><strong>What to expect</strong><p>Pages behind a sign-in cannot be opened, and some websites refuse automatic visitors. Videos show as a still picture or an empty box. A very long page can still need more than one PDF page.</p></div></div></aside>
    </div>
    {result && <section className="word-pages" aria-labelledby="word-pages-title"><h2 id="word-pages-title">Check your pages</h2>
      {previewFailed ? <p>The pages could not be shown here. The PDF can still be downloaded.</p> : !preview ? <p role="status">Preparing the preview…</p> : <>
        {preview.count > PREVIEW_PAGES && <p>The first {PREVIEW_PAGES} of {preview.count} pages. The PDF has them all.</p>}
        <ol>{preview.pages.map((page, index) => <li key={index}><img src={page} alt={`Page ${index + 1} of the PDF`} /><span>{index + 1}</span></li>)}</ol></>}
    </section>}
  </div></section>
}
