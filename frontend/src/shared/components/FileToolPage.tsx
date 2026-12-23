import { useEffect, useRef, useState, type ChangeEvent, type FormEvent, type ReactNode } from 'react'
import { Icon } from './Icon'
import { PdfProgress } from './PdfProgress'
import { UsageHint } from './UsageHint'
import { postPdfWithProgress } from './postPdfWithProgress'
import { PREVIEW_PAGES, previewPages, type Preview } from './pdfPreview'
import { usePdfProgress } from './usePdfProgress'
import { fileProblem, fileSize, FileRows, MAX_FILES, SeveralReady, useFileResults } from './severalFiles'
import '../styles/file-tool.css'

const PREVIEW_CHARACTERS = 20000

type Props = {
  title: string
  intro: string
  eyebrow: string
  icon: string
  /** What the user chooses, such as "Word file", and what comes out, such as "PDF". */
  input: string
  output: string
  extension: string
  mime: string
  wrongType: string
  endpoint: string
  action: string
  every: string
  steps: { title: string; detail: string }[]
  hint: string
  side: { title: string; text: string; expect: string }
  /** The server can get ready while the visitor is still choosing a file. */
  prepare?: boolean
  /** What is sent with the file. A file among them is a second one that the tool needs. */
  fields?: Record<string, string | File>
  children?: ReactNode
  /** Work on the pages themselves before the file is sent. Such a tool takes one file at a time. */
  editor?: (file: File, disabled: boolean) => ReactNode
  single?: boolean
  /** Whether everything the tool needs has been given. */
  ready?: boolean
  onFile?: () => void
  /** For an answer that holds more than the file: takes the file out, and shows the rest. */
  unpack?: (answer: Blob) => Promise<{ file: Blob; notes: ReactNode }>
}

/** The page of a tool that turns one file into another: choose, convert, look at the result, download. */
export function FileToolPage(props: Props) {
  const { input, output, extension, endpoint, prepare, fields } = props
  const one = Boolean(props.editor || props.single)
  const [files, setFiles] = useState<File[]>([])
  const { results, current, run, clear } = useFileResults()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [notes, setNotes] = useState<ReactNode>(null)
  const [text, setText] = useState<string | null>(null)
  const [previewFailed, setPreviewFailed] = useState(false)
  const drawing = useRef<AbortController | null>(null)
  const progress = usePdfProgress()
  const file = files.length === 1 ? files[0] : null, result = files.length === 1 && results[0]?.url ? results[0] : null

  // Converting also works without this, only slower.
  function getReady() { if (prepare) void fetch(`${endpoint}/prepare`, { method: 'POST' }).catch(() => undefined) }

  useEffect(getReady, [])
  useEffect(() => () => { drawing.current?.abort() }, [])
  useEffect(clearResult, Object.values(fields ?? {}))

  function clearResult() {
    drawing.current?.abort()
    clear()
    setPreview(null); setText(null); setNotes(null); setPreviewFailed(false)
    progress.reset()
  }

  function chooseFiles(event: ChangeEvent<HTMLInputElement>) {
    const selected = [...event.target.files ?? []]
    event.target.value = ''
    if (!selected.length) return
    clearResult()
    setFiles([])
    props.onFile?.()
    const problem = fileProblem(selected, extension, input, props.wrongType)
    if (problem) { setError(problem); return }
    setError('')
    setFiles(selected)
    getReady()
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (loading || !files.length || props.ready === false) return
    clearResult()
    setError('')
    setLoading(true)
    try {
      const done = await run(files, `The ${input} could not be converted. Try again.`, async each => {
        const body = new FormData()
        body.append('file', each)
        for (const [name, value] of Object.entries(fields ?? {})) body.append(name, value)
        const { blob: answer, disposition } = await progress.run((callbacks, signal) => postPdfWithProgress(endpoint, body, callbacks, signal))
        const { file: blob, notes: found } = await props.unpack?.(answer) ?? { file: answer, notes: null }
        setNotes(found)
        return { blob, name: /filename="?([^";]+)"?/.exec(disposition)?.[1] || 'PageKit-result' }
      })
      if (files.length > 1) return
      const { blob } = done[0], work = new AbortController()
      drawing.current = work
      if (output === 'PDF') previewPages(blob, work.signal, setPreview).catch(() => { if (!work.signal.aborted) setPreviewFailed(true) })
      else if (blob.type.startsWith('text/')) void blob.text().then(words => { if (!work.signal.aborted) setText(words) })
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : `The ${input} could not be converted. Try again.`)
    } finally {
      setLoading(false)
    }
  }

  return <section className="word-page"><div className="container">
    <a className="word-back" href="#catalog">← All tools</a>
    <div className="word-intro"><span className="eyebrow">{props.eyebrow}</span><h1>{props.title}<span className="accent-dot">.</span></h1><p>{props.intro}</p></div>
    <div className="word-layout">
      <form className="word-panel" onSubmit={handleSubmit}>
        <div className="word-panel__heading"><span className="word-step">01</span><div><h2>Choose {one ? `one ${input}` : `your ${input}s`}</h2><p>{props.every}</p></div></div>
        <label className="word-picker"><input type="file" accept={`${extension},${props.mime}`} onChange={chooseFiles} disabled={loading} multiple={!one} /><span className="word-picker__icon"><Icon name={props.icon} /></span><strong>{files.length ? `Choose ${one ? `a different ${input}` : `different ${input}s`}` : one ? `Choose ${/^[AEIOU]/.test(input) ? 'an' : 'a'} ${input}` : `Choose ${input}s`}</strong><span>{extension.slice(1).toUpperCase()} only · up to 25 MB{!one && ` each · up to ${MAX_FILES} files`}</span></label>
        <FileRows files={files} results={results} current={current} busy={loading} icon={props.icon} onRemove={gone => { setFiles(files.filter(other => other !== gone)); clearResult(); setError(''); props.onFile?.() }} />
        {file && props.editor?.(file, loading)}
        {props.children && <fieldset className="word-choice" disabled={loading}>{props.children}</fieldset>}
        {error && <div className="word-message word-message--error" role="alert"><strong>That did not work</strong><p>{error}</p></div>}
        <button className="word-submit" type="submit" disabled={loading || !files.length || props.ready === false}>{loading ? files.length > 1 ? `Working on file ${current + 1} of ${files.length}…` : 'Working on your file…' : props.action}</button>
        <PdfProgress state={progress.state} onCancel={progress.cancel} />
        {result && <div className="word-success" role="status"><span className="word-success__icon">✓</span><div><h2>Your {output} is ready</h2><p>{result.name} · {fileSize(result.blob.size)}{preview && ` · ${preview.count} ${preview.count === 1 ? 'page' : 'pages'}`}</p></div><a href={result.url} download={result.name}>Download {output}</a></div>}
        {result && notes}
        <SeveralReady files={files} results={results} busy={loading} />
        <p className="word-privacy">Your files are processed by the PageKit backend and removed from temporary storage afterwards.</p>
      </form>
      <aside className="word-side"><UsageHint icon={props.icon} title={props.hint} steps={props.steps} /><div className="word-side__card"><span className="word-side__icon"><Icon name="pages" /></span><h2>{props.side.title}</h2><p>{props.side.text}</p><div className="word-side__limit"><strong>What to expect</strong><p>{props.side.expect}</p></div></div></aside>
    </div>
    {result && (output === 'PDF' || text !== null) && <section className="word-pages" aria-labelledby="word-pages-title"><h2 id="word-pages-title">Check your {output === 'PDF' ? 'pages' : 'text'}</h2>
      {previewFailed ? <p>The pages could not be shown here. The PDF can still be downloaded.</p> : text !== null ? <>
        {text.length > PREVIEW_CHARACTERS && <p>The beginning of the file. The download has all of it.</p>}
        <pre tabIndex={0} dir="auto">{text.slice(0, PREVIEW_CHARACTERS)}</pre></> : !preview ? <p role="status">Preparing the preview…</p> : <>
        {preview.count > PREVIEW_PAGES && <p>The first {PREVIEW_PAGES} of {preview.count} pages. The PDF has them all.</p>}
        <ol>{preview.pages.map((page, index) => <li key={index}><img src={page} alt={`Page ${index + 1} of the PDF`} /><span>{index + 1}</span></li>)}</ol></>}
    </section>}
  </div></section>
}
