import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Icon } from './Icon'
import { unzip, zip } from './zip'
import '../styles/file-tool.css'

export const MAX_FILES = 20
const MAX_FILE_BYTES = 25 * 1024 * 1024

const stopped = /^(Processing|Conversion) was cancelled/

export type Result = { source: string; url: string; name: string; blob: Blob; error?: string }

export function fileSize(bytes: number) {
  return bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`
}

/** What is wrong with the chosen files, or nothing. */
export function fileProblem(files: File[], extension = '.pdf', input = 'PDF', wrongType = 'Choose a file with a .pdf extension.'): string {
  if (files.length > MAX_FILES) return `Choose up to ${MAX_FILES} files at once.`
  for (const file of files) {
    const which = files.length > 1 ? `${file.name}: ` : ''
    if (!file.name.toLowerCase().endsWith(extension)) return which + wrongType
    if (!file.size) return `${which}This ${input} is empty. Choose another file.`
    if (file.size > MAX_FILE_BYTES) return `${which}This ${input} is over the 25 MB file limit.`
  }
  return ''
}

/** The preview of the first file that can be opened, which moves to the front. A bad file among several gets its error in its own row later. */
export async function openFirst<Preview>(files: File[], render: (file: File) => Promise<Preview>): Promise<{ files: File[]; preview: Preview }> {
  let first: unknown
  for (const file of files) {
    try {
      const preview = await render(file)
      return { files: [file, ...files.filter(each => each !== file)], preview }
    } catch (caught) {
      if (caught instanceof Error && stopped.test(caught.message)) throw caught
      first ??= caught
    }
  }
  throw first
}

/** Works on files one after another, so the server is not flooded, and keeps a result or an error for each. */
export function useFileResults() {
  const [results, setResults] = useState<Result[]>([])
  const [current, setCurrent] = useState(0)
  const urls = useRef<string[]>([])

  function release() { urls.current.forEach(url => URL.revokeObjectURL(url)); urls.current = [] }
  useEffect(() => release, [])

  /** One file that fails, and a cancelled row, throw. */
  async function run(files: File[], failed: string, work: (file: File) => Promise<{ blob: Blob; name: string }>): Promise<Result[]> {
    const done: Result[] = [], names = new Set<string>()
    for (const [index, file] of files.entries()) {
      setCurrent(index)
      try {
        let { blob, name } = await work(file)
        if (files.length > 1) {  // Results of several files are told apart by the names of the files.
          const base = file.name.slice(0, file.name.lastIndexOf('.')), end = name.slice(name.lastIndexOf('.'))
          name = base + end
          for (let copy = 2; names.has(name.toLowerCase()); copy++) name = `${base} (${copy})${end}`
          names.add(name.toLowerCase())
        }
        const url = URL.createObjectURL(blob)
        urls.current.push(url)
        done.push({ source: file.name, url, name, blob })
      } catch (caught) {
        const message = caught instanceof Error ? caught.message : failed
        if (files.length === 1 || stopped.test(message)) throw new Error(message)
        done.push({ source: file.name, url: '', name: '', blob: new Blob(), error: message })
      }
      setResults([...done])
    }
    return done
  }

  return { results, current, run, clear() { release(); setResults([]) } }
}

type RowsProps = { files: File[]; results: Result[]; current: number; busy: boolean; icon: string; onRemove: (file: File) => void; detail?: (result: Result, file: File) => string }

export function FileRows({ files, results, current, busy, icon, onRemove, detail }: RowsProps) {
  const kept = !busy && results.length === files.length && results.some(each => each.url)  // Removing a file would take the finished ones along.
  return <>{files.map((file, index) => { const state = results[index]; return <div className="word-file" key={index}><span className="word-file__icon"><Icon name={icon} /></span><span><strong title={file.name}>{file.name}</strong><small className={state?.error && 'word-file__error'}>{state?.error ?? (files.length > 1 && state ? detail?.(state, file) ?? `Ready · ${fileSize(state.blob.size)}` : files.length > 1 && busy && index === current ? 'Working on it…' : fileSize(file.size))}</small></span>{files.length > 1 && state?.url ? <a href={state.url} download={state.name} aria-label={`Download ${state.name}`}>Download</a> : !(files.length > 1 && kept) && <button type="button" onClick={() => onRemove(file)} disabled={busy} aria-label={`Remove ${file.name}`}>×</button>}</div> })}</>
}

/** Shown once every file of several is done. `folders`: each result is a ZIP itself, and becomes a folder in the ZIP of all. */
export function SeveralReady({ files, results, busy, folders, children }: { files: File[]; results: Result[]; busy: boolean; folders?: boolean; children?: ReactNode }) {
  const finished = results.filter(each => each.url)
  if (files.length < 2 || busy || results.length !== files.length || !finished.length) return null

  async function downloadAll() {
    const all = folders ? (await Promise.all(finished.map(async each => (await unzip(each.blob)).map(inner => ({ ...inner, name: `${each.name.slice(0, -4)}/${inner.name}` }))))).flat() : finished
    const url = URL.createObjectURL(await zip(all)), link = document.createElement('a')
    link.href = url
    link.download = 'PageKit-files.zip'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
  }

  return <div className="word-success" role="status"><span className="word-success__icon">✓</span><div><h2>{finished.length} of {files.length} files are ready</h2><p>{finished.length === files.length ? 'Download them one by one, or all together.' : 'The list above says what went wrong with the others.'}{children}</p></div>{finished.length > 1 && <button type="button" onClick={() => void downloadAll()}>Download all (ZIP)</button>}</div>
}
