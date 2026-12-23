import { useEffect, useState } from 'react'
import { FileToolPage } from '../../shared/components/FileToolPage'
import { PageBoxes, type Box } from '../../shared/components/PageBoxes'
import { postPdfWithProgress } from '../../shared/components/postPdfWithProgress'

type Kind = 'text' | 'lines' | 'check' | 'radio' | 'choice' | 'date' | 'sign' | 'other'
type Field = Box & {
  kind: Kind; name: string; required: boolean; options: string[]; value: string
  /** The number of a field the PDF already had, and of the field it shares its name with. */
  id?: number; group?: number
}

const kinds: { kind: Kind; label: string; size: [number, number] }[] = [
  { kind: 'text', label: 'Text', size: [180, 22] }, { kind: 'lines', label: 'Long text', size: [260, 80] }, { kind: 'check', label: 'Check box', size: [16, 16] },
  { kind: 'radio', label: 'One of several', size: [16, 16] }, { kind: 'choice', label: 'Drop-down list', size: [160, 22] }, { kind: 'date', label: 'Date', size: [110, 22] }, { kind: 'sign', label: 'Signature', size: [180, 50] },
]
const labelOf = (kind: Kind) => kinds.find(each => each.kind === kind)?.label ?? 'Button'

function Editor({ file, disabled, fields, setFields, onLoaded }: { file: File; disabled: boolean; fields: Field[]; setFields: (fields: Field[]) => void; onLoaded: (loaded: boolean, had: number) => void }) {
  const [selected, setSelected] = useState<number | null>(null)
  const [page, setPage] = useState(1)
  const [kind, setKind] = useState<Kind>('text')
  const [note, setNote] = useState('Looking for fields in this PDF…')

  useEffect(() => {
    const work = new AbortController(), body = new FormData()
    body.append('file', file)
    onLoaded(false, 0)
    postPdfWithProgress('/api/pdf-forms/read', body, { onUploadProgress() {}, onUploadComplete() {}, onWorkProgress() {} }, work.signal).then(async ({ blob }) => {
      const { fields: found } = JSON.parse(await blob.text()) as { fields: Field[] }
      if (work.signal.aborted) return
      setFields(found)
      onLoaded(true, found.length)
      setNote(found.length ? `This PDF already has ${found.length} ${found.length === 1 ? 'field' : 'fields'}. You can move, rename, or remove them, and add new ones.` : '')
    }).catch(caught => { if (!work.signal.aborted) setNote(caught instanceof Error ? caught.message : 'The form in this PDF could not be read.') })
    return () => work.abort()
  }, [file])

  function create(box: Box): Field {
    const last = fields.filter(each => each.kind === 'radio' && each.id === undefined).at(-1)
    const names = new Set(fields.map(each => each.name))
    let number = 1
    while (names.has(`${labelOf(kind)} ${number}`)) number++
    const answers = fields.filter(each => each.kind === 'radio' && each.name === last?.name).length
    return { ...box, kind, name: kind === 'radio' && last ? last.name : kind === 'radio' ? 'Question 1' : `${labelOf(kind)} ${number}`, required: false, options: kind === 'choice' ? ['First choice', 'Second choice'] : [], value: kind === 'radio' ? `Answer ${answers + 1}` : '' }
  }

  const field = selected === null ? null : fields[selected]
  function update(patch: Partial<Field>) {
    setFields(fields.map((each, index) => index === selected || field?.group !== undefined && each.group === field.group && field.id !== undefined && !('options' in patch) ? { ...each, ...patch } : each))
  }

  return <>
    {note && <p className="tool-note" role="status">{note}</p>}
    <div className="tool-row"><label>New fields are<select value={kind} onChange={event => setKind(event.target.value as Kind)} disabled={disabled}>{kinds.map(each => <option key={each.kind} value={each.kind}>{each.label}</option>)}</select></label></div>
    <PageBoxes file={file} boxes={fields} onChange={setFields} create={create} selected={selected} onSelect={setSelected} name={each => `${labelOf(each.kind)} field: ${each.name}`} look={each => ['check', 'radio'].includes(each.kind) ? null : each.name} addLabel={`Add: ${labelOf(kind).toLowerCase()}`} size={kinds.find(each => each.kind === kind)!.size} page={page} onPage={setPage} disabled={disabled} />
    {field ? <fieldset className="tool-row" disabled={disabled} style={{ border: 0, padding: 0, margin: '16px 0 0' }}><legend className="tool-note"><strong>{labelOf(field.kind)} on page {field.page}</strong></legend>
      <label>{field.kind === 'radio' ? 'Question (shared by its buttons)' : 'Name'}<input value={field.name} maxLength={200} onChange={event => update({ name: event.target.value })} /></label>
      {field.kind === 'radio' && field.id === undefined && <label>This button stands for<input value={field.value} maxLength={200} onChange={event => update({ value: event.target.value })} /></label>}
      {field.kind === 'choice' && <label>Choices, one on each line<textarea rows={4} value={field.options.join('\n')} onChange={event => update({ options: event.target.value.split('\n') })} /></label>}
      {field.kind !== 'other' && <label className="tool-check"><input type="checkbox" checked={field.required} onChange={event => update({ required: event.target.checked })} /> Must be filled in</label>}
    </fieldset> : <p className="tool-note">Select a field to change its name and settings.</p>}
  </>
}

export function PdfFormsPage() {
  const [fields, setFields] = useState<Field[]>([])
  const [{ loaded, had }, setState] = useState({ loaded: false, had: 0 })
  return <FileToolPage title="PDF forms" intro="Turn a PDF into a form that others can fill in, or change the form it has." eyebrow="EDIT YOUR DOCUMENTS" icon="form"
    input="PDF" output="PDF" extension=".pdf" mime="application/pdf" endpoint="/api/pdf-forms" fields={{ fields: JSON.stringify(fields) }} ready={loaded && (fields.length > 0 || had > 0)}
    onFile={() => { setFields([]); setState({ loaded: false, had: 0 }) }}
    wrongType="Choose a file with a .pdf extension." action="Create the form" every="Place fields where answers belong. The page itself stays as it is."
    hint="From paper form to fill-in form" steps={[{ title: 'Choose your PDF', detail: 'One PDF, up to 25 MB.' }, { title: 'Place the fields', detail: 'Choose a kind, then draw it on the page.' }, { title: 'Name each field', detail: 'Screen readers read the names out loud.' }]}
    side={{ title: 'Works in common PDF readers', text: 'The fields are standard PDF form fields: text, check boxes, buttons for one of several answers, lists, dates, and places to sign. To fill in a form here, open it in Edit PDF.', expect: 'Dates are written as dd/mm/yyyy, and simple readers do not check them. The letters of an answer fit themselves to the height of the field. Calculations cannot be added. Changing a PDF that was signed with a certificate breaks that signature.' }}
    editor={(file, disabled) => <Editor file={file} disabled={disabled} fields={fields} setFields={setFields} onLoaded={(loaded, had) => setState({ loaded, had })} />} />
}
