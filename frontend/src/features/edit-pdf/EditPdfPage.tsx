import { useEffect, useLayoutEffect, useRef, useState, type ChangeEvent, type FormEvent, type KeyboardEvent, type UIEvent } from 'react'
import { flushSync } from 'react-dom'
import { PdfProgress } from '../../shared/components/PdfProgress'
import { UsageHint } from '../../shared/components/UsageHint'
import { usePdfProgress } from '../../shared/components/usePdfProgress'
import { editPdf, type Flow } from './api'
import { totals } from './calculate'
import { bodyOf, counts, FAR, fitText, isBox, moved, normalAngle, isDeleted, overfull, pushed, restOf, restyled, unsupported, usesOwn, wordsOf } from './geometry'
import { renumbered, repeats } from './numbers'
import { describe, PageEditor, type Pick } from './PageEditor'
import { PageStrip } from './PageStrip'
import { openPdf, readImage, samePlace, type Note, type OpenPdf } from './preview'
import type { Align, Area, Field, FieldItem, Font, ImageAsset, Item, Style, TextItem, Tool } from './types'
import '../sign-pdf/sign-pdf.css'
import './edit-pdf.css'

const TOOLS: [Tool, string][] = [['select', 'Select'], ['change', 'Change text or pictures'], ['text', 'Add text'], ['rectangle', 'Rectangle'], ['ellipse', 'Ellipse'], ['line', 'Line'], ['arrow', 'Arrow'], ['pen', 'Pen'], ['highlight', 'Highlighter'], ['note', 'Comment'], ['fill', 'Fill in form']]
const HINTS: Record<Tool, string> = {
  select: 'Select an item to move, resize, turn, or restyle it. Double-click a text to change its words. When zoomed in, drag an empty part of the page to move around.',
  change: 'Click a paragraph of the PDF to change its words. The lines are broken again to fit, and what is below moves along, down to the end of the page. Select some words first to change only their style. Clear the paragraph to delete it. Click a picture, a drawing, or a comment to change or delete it.',
  text: 'Click the page where the text should start, then type. Press Escape when you are done.',
  note: 'Click the page where the comment belongs, then type its words beside or below the page. Readers see a small sign that opens the comment.',
  fill: 'Type in the fields of the form, or choose from them. The filled in PDF is still a form that can be changed.',
  rectangle: 'Drag on the page to draw a rectangle.', ellipse: 'Drag on the page to draw an ellipse.', line: 'Drag on the page to draw a line.', arrow: 'Drag from the start of the arrow to its point.',
  pen: 'Draw on the page. The pen stays on until you choose Select.', highlight: 'Drag over the words to highlight. The highlighter stays on until you choose Select.',
}
/** A state to go back to. The PDF itself changes when what does not fit on a page goes to the next one. */
type Step = { items: Item[]; file: File | null; source: OpenPdf | null; continued?: boolean }
const EMPTY: Step = { items: [], file: null, source: null }
const START: Style = { color: '#1f2a44', fill: null, line: 2, marker: '#ffe45c', font: 'helvetica', size: 14, bold: false, italic: false, underline: false, align: 'left', background: null, opacity: 1 }
const message = (caught: unknown, fallback: string) => caught instanceof Error ? caught.message : fallback

export function EditPdfPage() {
  const [finished, setFinished] = useState<OpenPdf | null>(null)  // The finished copy, while the pages below show it.
  const [page, setPage] = useState(1)
  const [pageText, setPageText] = useState('1')
  const [history, setHistory] = useState<{ past: Step[]; now: Step; future: Step[] }>({ past: [], now: EMPTY, future: [] })
  const [assets, setAssets] = useState<ImageAsset[]>([])
  const [tool, setTool] = useState<Tool>('select')
  const [style, setStyle] = useState(START)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [pick, setPick] = useState<Pick | null>(null)
  const [zoom, setZoom] = useState(1)
  const [result, setResult] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [movedNote, setMovedNote] = useState('')
  const [previewError, setPreviewError] = useState('')
  const opened = useRef<OpenPdf[]>([])  // Every version stays open, for undoing.
  const output = useRef<OpenPdf | null>(null)
  const resultUrl = useRef<string | null>(null)
  const lastId = useRef(0)
  const lastChange = useRef('')
  const jumped = useRef(false)
  const preview = useRef<HTMLDivElement>(null)
  const { items, file, source } = history.now, doc = finished ?? source
  const kept = useRef<Step>(EMPTY)  // The edits as they were in the last download.
  const anchor = useRef<{ x: number; y: number; across: number; down: number; page: Element } | null>(null)
  const progress = usePdfProgress()

  useEffect(() => () => { opened.current.forEach(version => version.close()); output.current?.close(); if (resultUrl.current) URL.revokeObjectURL(resultUrl.current) }, [])
  const pageBox = (number: number) => preview.current?.querySelector(`.edit-stage [data-page="${number}"]`)
  function turnTo(number: number) { setPage(number); setPageText(String(number)) }
  /** Zoom around a point of the screen, or around the middle of what is showing. */
  function zoomTo(change: (zoom: number) => number, at?: { x: number; y: number }) {
    const stage = preview.current?.querySelector('.edit-stage')?.getBoundingClientRect()
    const sheet = (at && document.elementFromPoint(at.x, at.y)?.closest('.edit-stage [data-page]')) || pageBox(page)
    if (stage && sheet) {
      const { x, y } = at ?? { x: stage.x + stage.width / 2, y: stage.y + stage.height / 2 }, box = sheet.getBoundingClientRect()
      anchor.current = { x, y, across: (x - box.x) / box.width, down: (y - box.y) / box.height, page: sheet }
    }
    setZoom(current => Math.max(.5, Math.min(4, change(current))))
  }
  useLayoutEffect(() => {
    const stage = preview.current?.querySelector('.edit-stage'), point = anchor.current
    anchor.current = null
    if (!stage || !point) return
    const box = point.page.getBoundingClientRect()
    stage.scrollBy({ left: box.x + point.across * box.width - point.x, top: box.y + point.down * box.height - point.y, behavior: 'instant' })
  }, [zoom])
  useEffect(() => {
    const area = preview.current
    // Added by hand because React's own wheel events cannot stop the browser from zooming the whole site.
    const onWheel = (event: WheelEvent) => {
      if (!event.ctrlKey || !(event.target as Element).closest('.edit-stage')) return
      event.preventDefault()
      zoomTo(current => current * Math.exp(-Math.max(-100, Math.min(100, event.deltaY)) / 400), event)
    }
    area?.addEventListener('wheel', onWheel, { passive: false })
    return () => area?.removeEventListener('wheel', onWheel)
  }, [file])
  function fitWidth() {
    const stage = preview.current?.querySelector('.edit-stage'), sheet = pageBox(page)
    if (!stage || !sheet) return
    const { paddingLeft, paddingRight } = getComputedStyle(stage)
    const room = stage.clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight), width = sheet.getBoundingClientRect().width
    zoomTo(current => current * room / width)
  }
  function goTo(number: number) {
    const next = Math.max(1, Math.min(pageCount, Math.round(number) || page))
    const stage = preview.current?.querySelector('.edit-stage'), box = pageBox(next)?.getBoundingClientRect()
    turnTo(next)
    if (!stage || !box) return
    const { y, height } = stage.getBoundingClientRect(), before = stage.scrollTop
    stage.scrollBy({ top: box.y - y - Math.max(12, (height - box.height) / 2), behavior: 'instant' })
    jumped.current = stage.scrollTop !== before
  }
  /** The current page is the one in the middle of what is showing. */
  function onScroll(event: UIEvent<HTMLDivElement>) {
    if (jumped.current) { jumped.current = false; return }  // Short pages at either end never reach the middle.
    const stage = event.currentTarget.getBoundingClientRect(), middle = stage.y + stage.height / 2
    const next = [...event.currentTarget.querySelectorAll('[data-page]')].findIndex(sheet => sheet.getBoundingClientRect().bottom >= middle) + 1
    if (next && next !== page) turnTo(next)
  }

  const unsaved = items.length > 0 || history.now.continued === true
  useEffect(() => {
    if (!unsaved) return
    const lost = () => kept.current !== history.now, here = window.location.href
    const onLeave = (event: BeforeUnloadEvent) => { if (lost()) event.preventDefault() }
    // Links and the back button. Comes before the event by which the app turns to another page, which then finds the address unchanged.
    const onTurn = () => { if (window.location.href !== here && lost() && !window.confirm('Leave this page? Your edits will be lost.')) window.history.pushState(null, '', here) }
    window.addEventListener('beforeunload', onLeave); window.addEventListener('popstate', onTurn)
    return () => { window.removeEventListener('beforeunload', onLeave); window.removeEventListener('popstate', onTurn) }
  }, [history.now, unsaved])
  const pageCount = doc?.sizes.length ?? 0
  const selected = items.find(item => item.id === selectedId)
  const kind = selected?.type ?? (tool === 'change' ? 'select' : tool)
  const picked = selected?.type === 'text' && pick?.id === selected.id && pick.words === wordsOf(selected) ? pick : null  // The words that a style is for; otherwise all.
  const deleted = isDeleted(selected), changes = items.filter(counts), ready = changes.length > 0 || history.now.continued === true
  const badText = items.find((item): item is TextItem => item.type === 'text' && unsupported(item) !== undefined)
  const full = result ? undefined : overfull(items)
  const newId = () => ++lastId.current

  /** Changes with the same name in a row (dragging a slider) are undone together. */
  function commit(change: (items: Item[]) => Item[], name = '') {
    const together = name !== '' && name === lastChange.current
    lastChange.current = name
    setHistory(({ past, now }) => ({ past: together ? past : [...past.slice(-99), now], now: { ...now, items: change(now.items) }, future: [] }))
    setError(''); setMovedNote('')
  }
  function save(item: Item, name = '') {
    commit(before => {
      const old = before.find(other => other.id === item.id), others = pushed(before, old, item)
      return old ? others.map(other => other.id === item.id ? item : other) : [...others, item]
    }, name)
  }
  function remove(id: number, name = '') {
    const item = items.find(other => other.id === id)
    // Deleting changed words deletes them from the PDF. Deleting that brings the original back.
    if (item?.type === 'text' && item.replaces && wordsOf(item)) { save({ ...item, runs: [] }, name); setSelectedId(id); return }  // Selected, to offer closing the gap.
    if (item?.type === 'image' && item.source && !item.gone && !item.copy) { save({ ...item, gone: true, x: item.source.x, y: item.home!, width: item.source.width, height: item.source.height, angle: 0 }); setSelectedId(id); return }
    if (item?.type === 'note' && item.source && !item.gone) { save({ ...item, gone: true }); setSelectedId(id); return }
    commit(before => pushed(before, item).filter(other => other.id !== id), name)
    setSelectedId(null)
  }
  function reorder(item: Item, front: boolean) {
    commit(before => { const others = before.filter(other => other.id !== item.id); return front ? [...others, item] : [item, ...others] })
  }
  function step(back: boolean) {
    const { past, future } = history, from = back ? past : future
    if (!from.length || busy || result) return
    lastChange.current = ''; setMovedNote('')
    const next = back ? past[past.length - 1] : future[0]
    setHistory(back ? { past: past.slice(0, -1), now: next, future: [history.now, ...future] } : { past: [...past, history.now], now: next, future: future.slice(1) })
    setSelectedId(null)
  }
  function restyle(patch: Partial<Style>) {
    setStyle(current => ({ ...current, ...patch }))
    if (!selected) return
    const { marker, ...rest } = patch
    const changes = (selected.type === 'highlight' || selected.type === 'note') && marker ? { color: marker } : rest
    let next = { ...selected, ...changes } as Item
    if (selected.type === 'text') {
      const { font, bold, italic, color, underline, size, ...whole } = rest, words = Object.fromEntries(Object.entries({ font, bold, italic, color, underline, size: size && picked ? size / selected.size : undefined }).filter(([, value]) => value !== undefined))
      // The PDF's own font comes in one style only. A bullet keeps it, because other fonts may not have that symbol.
      const own = !('font' in words || 'bold' in words || 'italic' in words)
      next = { ...selected, ...whole, ...(size && !picked && { size }), runs: restyled(selected.runs, picked?.from ?? 0, picked?.to ?? Infinity, run => ({ ...run, ...words, own: own || /^[^\p{L}\p{N}]$/u.test(run.text) ? run.own : undefined, face: 'font' in words ? undefined : run.face })) } as TextItem
    }
    save(next.type === 'text' ? fitText(next) : next, `${selected.id} ${Object.keys(patch).join()} ${picked?.from}`)
  }

  /** Fields with one name always hold the same value, but only one radio button of a name is on. */
  function fill(field: Field, value: string | boolean) {
    commit(before => {
      const same = (other: Field) => other.id === field.id || other.name === field.name && other.kind === field.kind
      const filled = source!.fields.filter(same).map((other): FieldItem => ({ id: before.find(item => item.type === 'field' && item.field.id === other.id)?.id ?? newId(), page: other.page, opacity: 1, x: other.x, y: other.y, width: other.width, height: other.height, angle: 0, type: 'field', field: other, value: field.kind === 'radio' ? value === true && other.id === field.id : value }))
      const next = [...before.filter(item => item.type !== 'field' || !same(item.field)), ...filled], valueOf = (other: Field) => next.find((item): item is FieldItem => item.type === 'field' && item.field.id === other.id)?.value ?? other.value
      for (const [name, total] of totals(source!.fields, valueOf)) for (const other of source!.fields.filter(field => field.name === name)) {
        const at = next.findIndex(item => item.type === 'field' && item.field.id === other.id), item: FieldItem = { id: next[at]?.id ?? newId(), page: other.page, opacity: 1, x: other.x, y: other.y, width: other.width, height: other.height, angle: 0, type: 'field', field: other, value: total }
        if (at < 0) next.push(item); else next[at] = item
      }
      return next.filter(item => item.type !== 'field' || item.value !== item.field.value)
    }, `field ${field.id}`)
  }
  function dropResult() {
    output.current?.close(); output.current = null; setFinished(null)
    if (resultUrl.current) URL.revokeObjectURL(resultUrl.current)
    resultUrl.current = null
    setResult(null); setPreviewError(''); progress.reset()
  }
  async function choosePdf(event: ChangeEvent<HTMLInputElement>) {
    const next = event.target.files?.[0]
    event.target.value = ''
    if (!next || unsaved && !window.confirm('Open another PDF? Your edits to this one will be lost.')) return
    setError(''); setBusy(true)
    try {
      const version = await openPdf(next)
      dropResult(); opened.current.forEach(old => old.close()); opened.current = [version]
      setSelectedId(null); turnTo(1); setHistory({ past: [], now: { items: [], file: next, source: version }, future: [] }); setAssets([]); setTool('select'); setZoom(1)
      preview.current?.querySelector('.edit-stage')?.scrollTo({ top: 0, behavior: 'instant' })
    } catch (caught) { setError(message(caught, 'This PDF could not be opened.')) }
    finally { setBusy(false) }
  }
  async function addImage(event: ChangeEvent<HTMLInputElement>) {
    const next = event.target.files?.[0]
    event.target.value = ''
    if (!next || !doc) return
    const view = doc.sizes[page - 1]
    try {
      if (new Set(items.flatMap(item => item.type === 'image' && !item.source ? [item.image] : [])).size >= 20) throw new Error('Add no more than 20 images.')
      const asset = await readImage(next)
      const scale = Math.min(view.width * .4 / asset.width, view.height * .4 / asset.height)
      const width = asset.width * scale, height = asset.height * scale, id = newId()
      setAssets([...assets, asset])
      save({ id, page, type: 'image', image: assets.length, opacity: 1, x: (view.width - width) / 2, y: (view.height - height) / 2, width, height, angle: 0 })
      setTool('select'); setSelectedId(id)
    } catch (caught) { setError(message(caught, 'This image could not be opened.')) }
  }
  /** A picture of the PDF becomes an item, which the page keeps showing until it is changed. */
  async function takePicture(number: number, source: Area, y: number) {
    try {
      const url = await doc!.imageAt(number, source), id = newId()
      save({ id, page: number, type: 'image', image: -1, url, opacity: 1, ...source, y, source, home: y })
      flushSync(() => setSelectedId(id))
      preview.current?.querySelector<SVGElement>(`[data-item="${id}"]`)?.focus({ preventScroll: true })  // For the arrow keys and Delete.
    } catch { setError('This picture could not be read.') }
  }
  function onKeyDown(event: KeyboardEvent) {
    if (!(event.ctrlKey || event.metaKey) || (event.target as Element).matches('textarea,input[type=number]')) return
    const key = event.key.toLowerCase()
    if (key !== 'z' && key !== 'y') return
    event.preventDefault(); step(key === 'z' && !event.shiftKey)
  }
  /** Move what does not fit on a page to the next one, or to a new one. The edits of these pages become part of the PDF that is worked on from then on. */
  async function continueOn(number: number, insert: boolean) {
    if (busy || !file || !source) return
    setError(''); setBusy(true); setSelectedId(null); setTool('select')
    try {
      const here = items.filter(item => item.page === number), view = source.sizes[number - 1]
      const [blocks, pictures] = [await source.blocks(number), await source.pictures(number)], rest = restOf(here, blocks, pictures, view)
      if (typeof rest === 'string') throw new Error(rest)
      const { start, footer } = bodyOf(blocks, pictures, view), flow: Flow = { ...rest, page: number, insert, at: start }
      if (insert && !rest.paper) flow.keep = {
        top: await repeats(source, number, ({ area }) => area.y + area.height <= start + 1) ? start : 0,
        bottom: footer < view.height && await repeats(source, number, ({ area }) => area.y >= footer) ? footer : FAR,
      }
      if (!insert) {
        const next = bodyOf(await source.blocks(number + 1), await source.pictures(number + 1), source.sizes[number]), by = rest.height + 6
        if (await source.isScan(number + 1) || items.some(item => item.page === number + 1) || next.limit - next.filled < by) throw new Error(`Page ${number + 1} has no room for it, or has edits of its own. Move it to a new page instead.`)
        Object.assign(flow, { at: next.start, room: { left: -FAR, right: FAR, top: next.start - 1, bottom: next.footer, by } })
      }
      const sent = here.filter(counts)
      let blob = await progress.run((callbacks, signal) => editPdf(file, sent, assets, callbacks, signal, flow)), version = await openPdf(blob)
      const shifted = (page: number) => insert && page > number ? page - 1 : page
      const numbers = await renumbered(source, version, number, insert, newId, (page, block) => page !== number && !(insert && page === number + 1) && items.some(item => item.type === 'text' && item.page === shifted(page) && item.replaces && samePlace(item.replaces.boxes[0], block.replaces.boxes[0])))
      for (let at = 0; at < numbers.length; at += 400) {
        progress.reset()
        const plain = new File([blob], file.name, { type: 'application/pdf' }), part = numbers.slice(at, at + 400)
        blob = await progress.run((callbacks, signal) => editPdf(plain, part, [], callbacks, signal))
        version.close(); version = await openPdf(blob)
      }
      opened.current.push(version); progress.reset(); lastChange.current = ''
      const later = (page: number) => insert && page > number ? page + 1 : page
      // Form fields are known by the names they have in the new file.
      const names = new Map<number, Note[]>()
      for (const { page } of items.filter(item => item.type === 'note' && item.source)) names.set(page, await version.notes(later(page)))
      const others = items.filter(item => item.page !== number).flatMap((item): Item[] => {
        if (item.type === 'note' && item.source) return (names.get(item.page) ?? []).filter(note => samePlace(note.source, item.source!)).slice(0, 1).map(({ name }) => ({ ...item, page: later(item.page), name }))
        if (item.type !== 'field') return [{ ...item, page: later(item.page) }]
        const field = version.fields.find(field => field.page === later(item.page) && samePlace(field, item.field))
        return field ? [{ ...item, page: field.page, field }] : []
      })
      setHistory(({ past, now }) => ({ past: [...past.slice(-99), now], now: { items: others, file: new File([blob], file.name, { type: 'application/pdf' }), source: version, continued: true }, future: [] }))
      setMovedNote((insert ? `A new page ${number + 1} was added, with what did not fit on page ${number}.` : `What did not fit on page ${number} is now at the top of page ${number + 1}.`) + (numbers.length ? ' The printed page numbers were updated too, so check them.' : ''))
      requestAnimationFrame(() => goTo(number))
    } catch (caught) { progress.reset(); setError(message(caught, 'The rest of this page could not be moved.')) }
    finally { setBusy(false) }
  }
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy || result || !file || !ready || badText) return
    setError(''); setBusy(true); setSelectedId(null); setTool('select')
    try {
      const blob = changes.length ? await progress.run((callbacks, signal) => editPdf(file, changes, assets, callbacks, signal)) : file
      resultUrl.current = URL.createObjectURL(blob); setResult(resultUrl.current)
      try { output.current = await openPdf(blob); setFinished(output.current) }
      catch { setPreviewError('The PDF is ready, but its preview could not be shown. Download it to check the result.') }
    } catch (caught) { setError(message(caught, 'The edits could not be added.')) }
    finally { setBusy(false) }
  }

  let start = 0
  const chosen = picked && selected?.type === 'text' ? selected.runs.find(run => (start += run.text.length) > picked.from) : undefined
  const main = chosen ?? (selected?.type === 'text' ? selected.runs.reduce((most, run) => run.text.length > most.text.length ? run : most, selected.runs[0]) : undefined)  // The style of the chosen words, or of most of them.
  const own = main && (usesOwn(main) || main.face)
  const now = { ...style, ...(selected && selected.type !== 'highlight' && selected.type !== 'note' ? selected : {}), ...(main && { font: main.font, bold: main.bold, italic: main.italic, color: main.color, underline: main.underline === true, size: (selected as TextItem).size * (picked ? main.size : 1) }) } as Style
  const marker = selected?.type === 'highlight' || selected?.type === 'note' ? selected.color : style.marker
  const opacity = selected?.opacity ?? style.opacity
  const closed = kind === 'rectangle' || kind === 'ellipse'
  const locked = busy || result !== null
  const editedPages = [...new Set(changes.map(item => item.page))].sort((a, b) => a - b)
  return <section className="sign-page"><div className="container" onKeyDown={onKeyDown}>
    <a className="sign-back" href="#catalog">← All tools</a>
    <div className="sign-intro"><span className="eyebrow">EDIT</span><h1>Edit PDF<span className="accent-dot">.</span></h1><p>Change words and pictures, and add text, images, shapes, pen marks, and highlights, in a new copy of your PDF.</p>
      <div className="sign-notice"><strong>This is not for hiding secrets.</strong> Changed or deleted words are taken off the page, but copies can remain in other parts of the file, such as bookmarks. Covering something with a shape does not remove it. In a scan, the old words are painted over in the picture itself; in a few kinds of scans they can only be covered.</div></div>
    <form onSubmit={submit}>
      <div className="usage-layout">
        <div className="sign-panel"><div className="sign-heading"><span>01</span><div><h2>Choose your PDF</h2><p>One unlocked PDF, up to 25 MB. The original stays unchanged.</p></div></div>
          <label className="sign-picker"><input type="file" accept=".pdf,application/pdf" onChange={choosePdf} disabled={busy} /><strong>{file ? 'Choose a different PDF' : 'Choose a PDF file'}</strong><small>PDF only · up to 25 MB</small></label>
          {file && <p className="sign-file">{file.name} · {pageCount} {pageCount === 1 ? 'page' : 'pages'}</p>}</div>
        <UsageHint icon="edit" title="Mark up your pages" steps={[{ title: 'Pick a tool', detail: 'Change words or pictures, fill in a form, or add text, a picture, a shape, or a comment.' }, { title: 'Put it on the page', detail: 'Click or drag, then move and restyle it. Scroll for more pages.' }, { title: 'Create and check', detail: 'Look over the finished pages before downloading.' }]} />
      </div>
      {file && <div className="sign-panel"><div className="sign-heading"><span>02</span><div><h2>{result ? 'Check the finished pages' : 'Edit the pages'}</h2><p>{result ? 'This is the new PDF itself. Go back if something should change.' : 'With the keyboard: choose a tool, move to the page and press Enter. Arrow keys move an item, Delete removes it.'}</p></div></div>
        {!result && <div className="edit-tools" role="toolbar" aria-label="Editing tools">
          {TOOLS.filter(([name]) => name !== 'fill' || doc?.fields.length).map(([name, label]) => <button key={name} type="button" className={tool === name ? 'active' : ''} aria-pressed={tool === name} onClick={() => { setTool(name); if (name !== 'select' && name !== 'change') setSelectedId(null) }} disabled={locked}>{label}</button>)}
          <label className={locked ? 'disabled' : ''}>Image<input type="file" accept="image/png,image/jpeg" onChange={addImage} disabled={locked} /></label>
          <span /><button type="button" onClick={() => step(true)} disabled={locked || !history.past.length}>Undo</button><button type="button" onClick={() => step(false)} disabled={locked || !history.future.length}>Redo</button>
        </div>}
        <div className="sign-editor"><div className="sign-controls">
          {!result && <>
            {/* One line in both cases: if the controls moved when the typing ends, a click on one of them would miss. */}
            <p>{picked ? <strong role="status">Only: “{picked.words.slice(picked.from, picked.to).trim().slice(0, 24)}”</strong> : selected ? <strong>{describe(selected)}</strong> : HINTS[tool]}</p>
            {kind === 'text' && !deleted && <>
              <label>Font<select value={own ? 'own' : now.font} onChange={event => restyle({ font: event.target.value as Font })} disabled={locked}>{own && <option value="own">The PDF’s own font</option>}<option value="helvetica">Helvetica (like Arial)</option><option value="times">Times</option><option value="courier">Courier</option></select></label>
              <label>Text size<input type="number" min={1} max={300} step="any" value={Math.round(now.size * 10) / 10} onChange={event => { const size = event.target.valueAsNumber; if (size >= 1 && size <= 300) restyle({ size }) }} disabled={locked} /></label>
              <div className="edit-checks"><label><input type="checkbox" checked={now.bold} onChange={event => restyle({ bold: event.target.checked })} disabled={locked} /> Bold</label><label><input type="checkbox" checked={now.italic} onChange={event => restyle({ italic: event.target.checked })} disabled={locked} /> Italic</label><label><input type="checkbox" checked={now.underline} onChange={event => restyle({ underline: event.target.checked })} disabled={locked} /> Underline</label></div>
              <label>Align lines<select value={now.align} onChange={event => restyle({ align: event.target.value as Align })} disabled={locked}><option value="left">Left</option><option value="center">Center</option><option value="right">Right</option>{now.align === 'justify' && <option value="justify">Both sides</option>}</select></label>
              <div className="edit-checks"><label><input type="checkbox" checked={now.background !== null} onChange={event => restyle({ background: event.target.checked ? '#fff3b0' : null })} disabled={locked} /> Background</label></div>
              {now.background !== null && <label className="edit-color">Background color<input type="color" value={now.background} onChange={event => restyle({ background: event.target.value })} disabled={locked} /></label>}</>}
            {selected?.type === 'note' && !deleted && <label>Comment<textarea data-note maxLength={10_000} value={selected.text} onChange={event => save({ ...selected, text: event.target.value }, `${selected.id} words`)} disabled={locked} /></label>}
            {(kind === 'highlight' || kind === 'note' && !(selected?.type === 'note' && selected.source)) && <label className="edit-color">Color<input type="color" value={marker} onChange={event => restyle({ marker: event.target.value })} disabled={locked} /></label>}
            {kind !== 'select' && kind !== 'fill' && kind !== 'note' && kind !== 'image' && kind !== 'highlight' && !closed && !deleted && <label className="edit-color">Color<input type="color" value={now.color} onChange={event => restyle({ color: event.target.value })} disabled={locked} /></label>}
            {closed && <>
              <label className="edit-color">Line color<input type="color" value={now.color} onChange={event => restyle({ color: event.target.value })} disabled={locked} /></label>
              <div className="edit-checks"><label><input type="checkbox" checked={now.fill !== null} onChange={event => restyle({ fill: event.target.checked ? '#dcd9ff' : null })} disabled={locked} /> Fill the shape</label></div>
              {now.fill !== null && <label className="edit-color">Fill color<input type="color" value={now.fill} onChange={event => restyle({ fill: event.target.value })} disabled={locked} /></label>}</>}
            {(closed || kind === 'line' || kind === 'arrow' || kind === 'pen') && <label>Line width <span>{now.line} pt</span><input type="range" min={.5} max={20} step={.5} value={now.line} onChange={event => restyle({ line: Number(event.target.value) })} disabled={locked} /></label>}
            {kind !== 'select' && kind !== 'fill' && kind !== 'note' && !deleted && <label>Opacity <span>{Math.round(opacity * 100)}%</span><input type="range" min={5} max={100} value={Math.round(opacity * 100)} onChange={event => restyle({ opacity: Number(event.target.value) / 100 })} disabled={locked} /></label>}
            {selected && isBox(selected) && selected.type !== 'note' && !deleted && <label>Angle <span>{Math.round(selected.angle)}&deg;</span><input type="range" min={-180} max={180} value={Math.round(selected.angle)} onChange={event => save({ ...selected, angle: normalAngle(Number(event.target.value)) }, `${selected.id} angle`)} disabled={locked} /></label>}
            {selected?.type === 'image' && !deleted && <div className="edit-checks"><label><input type="checkbox" checked={selected.behind === true} onChange={event => save({ ...selected, behind: event.target.checked || undefined })} disabled={locked} /> Behind the page’s own words</label></div>}
            {selected && doc && selected.type !== 'note' && !deleted && <div className="edit-buttons"><button type="button" onClick={() => reorder(selected, true)} disabled={locked}>Bring to front</button><button type="button" onClick={() => reorder(selected, false)} disabled={locked}>Send to back</button></div>}
            {selected?.type === 'text' && deleted && selected.replaces!.below.length > 0 && <div className="edit-checks"><label><input type="checkbox" checked={selected.closed === true} onChange={event => save({ ...selected, closed: event.target.checked })} disabled={locked} /> Close the gap they left</label></div>}
            {selected && doc && <div className="edit-buttons">{!deleted && <button type="button" onClick={() => { const id = newId(); save(moved({ ...selected, id, replaces: undefined, ...(selected.type === 'image' && selected.source && { copy: true }), ...(selected.type === 'note' && { source: undefined, name: undefined, was: undefined, width: 20, height: 20 }) } as Item, 12, 12, doc.sizes[selected.page - 1])); setSelectedId(id) }} disabled={locked}>Duplicate</button>}<button type="button" className={deleted ? '' : 'sign-remove'} onClick={() => remove(selected.id)} disabled={locked}>{deleted ? `Put the ${kind === 'text' ? 'words' : kind === 'note' ? 'comment' : 'picture'} back` : 'Delete'}</button></div>}
          </>}
          <p>{changes.length} {changes.length === 1 ? 'edit' : 'edits'} so far.</p></div>
          <div className="sign-preview" ref={preview}><strong>{result ? 'Finished PDF' : 'Your pages'}</strong>
            <div className="edit-tools edit-view" role="group" aria-label="Page and zoom">
              <div><button type="button" aria-label="Previous page" title="Previous page" onClick={() => goTo(page - 1)} disabled={busy || page === 1}>‹</button>
                <input type="number" aria-label={`Page number, 1 to ${pageCount}`} min={1} max={pageCount} value={pageText} onChange={event => setPageText(event.target.value)} onFocus={event => event.target.select()} onBlur={() => goTo(Number(pageText))} onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); goTo(Number(pageText)) } }} disabled={busy} /> of {pageCount}
                <button type="button" aria-label="Next page" title="Next page" onClick={() => goTo(page + 1)} disabled={busy || page === pageCount}>›</button></div>
              <div><button type="button" aria-label="Zoom out" title="Zoom out" onClick={() => zoomTo(current => current / 1.25)} disabled={zoom <= .5}>−</button>
                <input type="range" aria-label="Zoom" aria-valuetext={`${Math.round(zoom * 100)}%`} min={50} max={400} step={5} value={Math.round(zoom * 100)} onChange={event => { const next = Number(event.target.value) / 100; zoomTo(() => next) }} />
                <button type="button" aria-label="Zoom in" title="Zoom in" onClick={() => zoomTo(current => current * 1.25)} disabled={zoom >= 4}>+</button><output>{Math.round(zoom * 100)}%</output></div>
              <div><button type="button" onClick={() => { flushSync(() => setZoom(1)); goTo(page) }}>Whole page</button><button type="button" onClick={fitWidth}>Full width</button></div>
              <div className="edit-pages">Edited pages: {!editedPages.length && 'none yet'}{editedPages.map(number => <button key={number} type="button" aria-label={`Go to page ${number}`} aria-current={number === page ? 'page' : undefined} className={number === page ? 'active' : ''} onClick={() => goTo(number)} disabled={busy}>{number}</button>)}</div>
            </div>
            {doc && !previewError && <><PageStrip key={doc.id} doc={doc} page={page} edited={editedPages} disabled={busy} onGo={goTo} />
              <div className="edit-stage" data-scroller onScroll={onScroll}>{doc.sizes.map((_, index) => { const number = index + 1; return <PageEditor key={`${doc.id} ${number}`} doc={doc} page={number} current={number === page} items={result ? [] : items.filter(item => item.page === number)} assets={assets} tool={tool} style={style} zoom={zoom} selectedId={selectedId} disabled={locked} label={result ? `Finished page ${number}` : `Page ${number}. ${HINTS[tool]}`}
                newId={newId} onSelect={setSelectedId} onSave={save} onUndo={() => step(true)} onRemove={remove} onToolDone={() => { setTool('select'); if (tool === 'note') setTimeout(() => preview.current?.parentElement?.querySelector<HTMLElement>('textarea[data-note]')?.focus()) }} onPick={setPick} onFill={fill} onPicture={(...picture) => void takePicture(...picture)} /> })}</div></>}
            {previewError && <p role="alert">{previewError}</p>}</div></div>
      </div>}
      {busy && !file && <p role="status">Opening the PDF…</p>}
      {full && <div className="sign-error" role="alert"><strong>Page {full.page} is full</strong><p>The longer paragraph pushes words past the room at the bottom of the page. Shorten some words, make the text smaller, or move what does not fit. Page numbers and a table of contents are updated where PageKit can recognize them. The edits on this page can then only be changed as part of the PDF.</p>
        <div className="edit-buttons">{full.page < pageCount && <button type="button" onClick={() => void continueOn(full.page, false)} disabled={busy}>Move it to the top of page {full.page + 1}</button>}<button type="button" onClick={() => void continueOn(full.page, true)} disabled={busy}>Move it to a new page</button></div></div>}
      {tool === 'fill' && source?.fields.some(field => field.scripted) && <p className="sign-file" role="status">This form counts some fields with a script that PageKit does not run: {[...new Set(source.fields.filter(field => field.scripted).map(field => field.label))].slice(0, 5).join(', ')}. Work those out yourself.</p>}
      {movedNote && <p className="sign-file" role="status">{movedNote} Undo brings it back.</p>}
      {badText && <div className="sign-error" role="alert"><strong>One text cannot be added yet</strong><p>“{unsupported(badText)}” on page {badText.page} is not in the fonts PageKit uses. Use Western, Greek, Cyrillic, Hebrew, Arabic, Chinese, Japanese, Korean, Hindi, Thai, or similar letters, common signs, or emoji, or add the words as an image.</p></div>}
      <PdfProgress state={progress.state} onCancel={progress.cancel} />
      {error && <div className="sign-error" role="alert"><strong>Something needs attention</strong><p>{error}</p></div>}
      {file && <div className="sign-action"><div><strong>{result ? 'Your edited PDF is ready' : 'Ready to create your copy?'}</strong><p>{result ? 'Check the pages above before downloading.' : ready ? 'The original PDF stays unchanged.' : 'Change or add something first.'}</p></div>
        {result ? <div className="edit-done"><button type="button" onClick={dropResult}>Keep editing</button><a href={result} download="PageKit-edited.pdf" onClick={() => { kept.current = history.now }}>Download edited PDF</a></div> : <button type="submit" disabled={busy || !ready || Boolean(badText)}>{progress.state.stage === 'idle' ? 'Create edited PDF' : 'Creating PDF…'}</button>}</div>}
    </form><p className="sign-privacy">Files are removed from temporary server storage after processing. Abandoned files are cleared at startup or on later requests once they are 15 minutes old.</p>
  </div></section>
}
