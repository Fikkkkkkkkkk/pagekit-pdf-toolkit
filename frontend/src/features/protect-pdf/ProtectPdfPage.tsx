import { UsageHint } from '../../shared/components/UsageHint'
import { useState, type ChangeEvent, type FormEvent } from 'react'
import { Icon } from '../../shared/components/Icon'
import { PdfProgress } from '../../shared/components/PdfProgress'
import { usePdfProgress } from '../../shared/components/usePdfProgress'
import { fileProblem, fileSize, FileRows, MAX_FILES, SeveralReady, useFileResults } from '../../shared/components/severalFiles'
import { protectPdf } from './api'
import './protect-pdf.css'

export function ProtectPdfPage() {
  const [files, setFiles] = useState<File[]>([])
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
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
    setError('')
    setFiles([])
    const problem = fileProblem(chosen)
    if (problem) { setError(problem); return }
    setFiles(chosen)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    if (!files.length) { setError('Choose a PDF to protect.'); return }
    if (!password.trim()) { setError('Enter a password to open the protected PDF.'); return }
    if (password !== confirmation) { setError('The passwords do not match. Enter the same password twice.'); return }
    clearResult()
    setError('')
    setBusy(true)
    try {
      await run(files, 'The PDF could not be protected. Try again.', async each => ({ blob: await progress.run((callbacks, signal) => protectPdf(each, password, confirmation, callbacks, signal)), name: 'PageKit-protected.pdf' }))
      setPassword('')
      setConfirmation('')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The PDF could not be protected. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return <section className="protect-page"><div className="container">
    <a className="protect-back" href="#catalog">← All tools</a>
    <div className="protect-intro"><span className="eyebrow">SECURITY & REVIEW</span><h1>Protect PDF<span className="accent-dot">.</span></h1><p>Create a copy that asks for your password before opening.</p></div>
    <form onSubmit={handleSubmit}>
      <div className="usage-layout">
        <div className="protect-panel"><div className="protect-heading"><span className="protect-step">01</span><div><h2>Choose your PDFs</h2><p>Your originals stay unchanged. Choose unlocked PDFs.</p></div></div>
          <label className="protect-picker"><input type="file" accept=".pdf,application/pdf" multiple onChange={chooseFiles} disabled={busy} /><span className="protect-picker__icon"><Icon name="lock" /></span><strong>{files.length ? 'Choose different PDFs' : 'Choose PDF files'}</strong><span>PDF only · up to 25 MB each · up to {MAX_FILES} files</span></label>
          {file && <p className="protect-file"><strong>{file.name}</strong> · {fileSize(file.size)}</p>}
          {files.length > 1 && <FileRows files={files} results={results} current={current} busy={busy} icon="lock" onRemove={gone => { setFiles(files.filter(each => each !== gone)); clearResult(); setError('') }} />}
        </div>
        <UsageHint icon="lock" title="Keep the password safe" steps={[{ title: 'Start with an unlocked PDF', detail: 'The original file stays as it is.' }, { title: 'Set a password', detail: 'Enter it twice and keep it somewhere safe.' }, { title: 'Check the copy', detail: 'Open the download to confirm it asks for the password.' }]} />
      </div>
      {files.length > 0 && <div className="protect-panel"><div className="protect-heading"><span className="protect-step">02</span><div><h2>Set an opening password</h2><p>Anyone opening the new PDF will need this password. Keep a copy somewhere safe.{files.length > 1 && ' All the files get the same password.'}</p></div></div>
        <div className="protect-fields"><label>Password<input type={showPassword ? 'text' : 'password'} value={password} onChange={event => { setPassword(event.target.value); clearResult(); setError('') }} autoComplete="new-password" disabled={busy} required /></label><label>Confirm password<input type={showPassword ? 'text' : 'password'} value={confirmation} onChange={event => { setConfirmation(event.target.value); clearResult(); setError('') }} autoComplete="new-password" disabled={busy} required /></label></div>
        <label className="protect-show"><input type="checkbox" checked={showPassword} onChange={event => setShowPassword(event.target.checked)} disabled={busy} /> Show passwords</label>
        <p className="protect-note">PageKit uses AES-256 encryption locally. It does not save your password. A lost password cannot be recovered by PageKit.</p>
      </div>}
      <PdfProgress state={progress.state} onCancel={progress.cancel} />
      {error && <div className="protect-error" role="alert"><strong>Could not protect this PDF</strong><p>{error}</p></div>}
      {files.length > 0 && <div className="protect-action"><div><strong>Ready to protect your {files.length > 1 ? 'PDFs' : 'PDF'}?</strong><p>Each protected copy is a separate download.</p></div><button type="submit" disabled={busy}>{busy ? files.length > 1 ? `Protecting file ${current + 1} of ${files.length}…` : 'Protecting PDF…' : files.length > 1 ? 'Protect PDFs' : 'Protect PDF'}</button></div>}
      <SeveralReady files={files} results={results} busy={busy} />
      {result && <div className="protect-result" role="status"><span aria-hidden="true">✓</span><div><h2>Your protected PDF is ready</h2><p>{result.name} · {fileSize(result.blob.size)}</p></div><a href={result.url} download={result.name}>Download protected PDF</a></div>}
    </form>
    <p className="protect-privacy">Your upload is removed from temporary server storage after processing. Abandoned files are cleared after 15 minutes at startup or on later requests.</p>
  </div></section>
}
