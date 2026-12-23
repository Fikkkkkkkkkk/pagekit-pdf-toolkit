import { UsageHint } from '../../shared/components/UsageHint'
import { useState, type ChangeEvent, type FormEvent } from 'react'
import { Icon } from '../../shared/components/Icon'
import { PdfProgress } from '../../shared/components/PdfProgress'
import { usePdfProgress } from '../../shared/components/usePdfProgress'
import { fileProblem, fileSize, FileRows, MAX_FILES, SeveralReady, useFileResults } from '../../shared/components/severalFiles'
import { unlockPdf } from './api'
import './unlock-pdf.css'

export function UnlockPdfPage() {
  const [files, setFiles] = useState<File[]>([])
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)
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
    if (!chosen.length) return
    clearResult()
    setFiles([])
    setPassword('')
    setError('')
    const problem = fileProblem(chosen)
    if (problem) { setError(problem); return }
    setFiles(chosen)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    if (!files.length) { setError('Choose a password-protected PDF.'); return }
    if (!password.trim()) { setError('Enter the known password for this PDF.'); return }
    clearResult()
    setError('')
    setBusy(true)
    try {
      await run(files, 'The PDF could not be unlocked. Try again.', async each => ({ blob: await progress.run((callbacks, signal) => unlockPdf(each, password, callbacks, signal)), name: 'PageKit-unlocked.pdf' }))
      setPassword('')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The PDF could not be unlocked. Check the password and try again.')
    } finally {
      setBusy(false)
    }
  }

  return <section className="unlock-page"><div className="container">
    <a className="unlock-back" href="#catalog">← All tools</a>
    <div className="unlock-intro"><span className="eyebrow">SECURITY & REVIEW</span><h1>Unlock PDF<span className="accent-dot">.</span></h1><p>Use the password you know to make a copy that opens without it.</p></div>
    <form onSubmit={handleSubmit}>
      <div className="usage-layout">
        <div className="unlock-panel"><div className="unlock-heading"><span className="unlock-step">01</span><div><h2>Choose your locked PDFs</h2><p>Upload password-protected PDFs. Your originals stay unchanged.</p></div></div>
          <label className="unlock-picker"><input type="file" accept=".pdf,application/pdf" multiple onChange={chooseFiles} disabled={busy} /><span className="unlock-picker__icon"><Icon name="unlock" /></span><strong>{files.length ? 'Choose different PDFs' : 'Choose PDF files'}</strong><span>PDF only · up to 25 MB each · up to {MAX_FILES} files</span></label>
          {file && <p className="unlock-file"><strong>{file.name}</strong> · {fileSize(file.size)}</p>}
          {files.length > 1 && <FileRows files={files} results={results} current={current} busy={busy} icon="unlock" onRemove={gone => { setFiles(files.filter(each => each !== gone)); clearResult(); setError('') }} />}
        </div>
        <UsageHint icon="unlock" title="Use the known password" steps={[{ title: 'Start with a locked PDF', detail: 'Use a file that asks for an opening password.' }, { title: 'Enter that password', detail: 'PageKit cannot recover or guess a password.' }, { title: 'Check the copy', detail: 'Download and open it without the password prompt.' }]} />
      </div>
      {files.length > 0 && <div className="unlock-panel"><div className="unlock-heading"><span className="unlock-step">02</span><div><h2>Enter its opening password</h2><p>PageKit uses only the password you provide. It cannot guess or recover one.{files.length > 1 && ' The password is tried on every file; unlock files with another password separately.'}</p></div></div>
        <label className="unlock-password">Known password<input type={showPassword ? 'text' : 'password'} value={password} onChange={event => { setPassword(event.target.value); clearResult(); setError('') }} autoComplete="off" disabled={busy} required /></label>
        <label className="unlock-show"><input type="checkbox" checked={showPassword} onChange={event => setShowPassword(event.target.checked)} disabled={busy} /> Show password</label>
        <p className="unlock-note">The unlocked copy can be opened by anyone who receives it. Keep it somewhere appropriate for its contents. PageKit does not log or save your password.</p>
      </div>}
      <PdfProgress state={progress.state} onCancel={progress.cancel} />
      {error && <div className="unlock-error" role="alert"><strong>Could not unlock this PDF</strong><p>{error}</p></div>}
      {files.length > 0 && <div className="unlock-action"><div><strong>Ready to unlock your {files.length > 1 ? 'PDFs' : 'PDF'}?</strong><p>{files.length > 1 ? 'PageKit makes separate copies' : 'PageKit will create a separate copy'} without an opening password.</p></div><button type="submit" disabled={busy}>{busy ? files.length > 1 ? `Unlocking file ${current + 1} of ${files.length}…` : 'Unlocking PDF…' : files.length > 1 ? 'Unlock PDFs' : 'Unlock PDF'}</button></div>}
      <SeveralReady files={files} results={results} busy={busy}>{results.some(each => each.error) && ' Download the finished ones before you try another password.'}</SeveralReady>
      {result && <div className="unlock-result" role="status"><span aria-hidden="true">✓</span><div><h2>Your unlocked PDF is ready</h2><p>{result.name} · {fileSize(result.blob.size)}</p></div><a href={result.url} download={result.name}>Download unlocked PDF</a></div>}
    </form><p className="unlock-privacy">Your upload is removed from temporary server storage after processing. Abandoned files are cleared after 15 minutes at startup or on later requests.</p>
  </div></section>
}
