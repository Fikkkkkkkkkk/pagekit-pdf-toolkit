import { useEffect, useRef, useState, type FocusEvent, type KeyboardEvent, type PointerEvent } from 'react'
import { shownNumber } from './calculate'
import { arrow, bounds, dragHandle, fieldText, fitText, handles, isBox, isDeleted, layout, type Piece, LINE_HEIGHT, look, MARKER, moved, normalAngle, overfull, holds, pageParts, pushed, pushOf, retyped, shiftAt, STRIKE, UNDERLINE, UNDERLINE_WIDTH, untouched, wordsOf, type Handle } from './geometry'
import { lineColors, samePlace, usePageImage, type Note, type OpenPdf } from './preview'
import { isTab } from './reading'
import type { Area, Field, FieldItem, ImageAsset, Item, PageBlock, Point, Style, TextItem, Tool } from './types'

type Props = {
  doc: OpenPdf; page: number; current: boolean; items: Item[]; assets: ImageAsset[]; tool: Tool; style: Style; zoom: number; selectedId: number | null; disabled: boolean; label: string
  newId: () => number; onSelect: (id: number | null) => void; onSave: (item: Item, name?: string) => void; onUndo: () => void; onRemove: (id: number, name?: string) => void; onToolDone: () => void; onPick: (pick: Pick | null) => void; onPicture: (page: number, source: Area, y: number) => void; onFill: (field: Field, value: string | boolean) => void
}
/** Words chosen while typing, by their place in the text, to be styled on their own. */
export type Pick = { id: number; words: string; from: number; to: number }
type Pan = { x: number; y: number; left: number; top: number }
type Drag = { kind: 'move' | 'create' | Handle; start: Point; item: Item }

const HANDLE_NAMES: Record<Handle, string> = { nw: 'Top left corner', ne: 'Top right corner', se: 'Bottom right corner', sw: 'Bottom left corner', turn: 'Turn', start: 'Start of line', end: 'End of line' }
const NOTE = 'M1 1h18v13h-9l-5 5v-5h-4z M5 5.5h10 M5 9.5h7'  // As in the backend's processing.py.
const ARROWS: Record<string, Point> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
const list = (points: Point[]) => points.map(point => point.join(',')).join(' ')

/** Words to be read out or shown in a list, without symbols that only the PDF's own font can show. */
const readable = (text: string) => text.replace(/[\ue000-\uf8ff]\s*/g, '')
export function describe(item: Item): string {
  if (item.type === 'text') return wordsOf(item) ? `Text: ${readable(wordsOf(item)).slice(0, 40)}` : `Deleted words: ${readable(item.replaces?.text ?? '').slice(0, 40)}`
  if (item.type === 'image' && item.source) return `${item.gone ? 'Deleted ' : ''}${item.source.all ? 'drawing' : 'picture'}${item.gone ? '' : ' of the PDF'}`.replace(/^./, letter => letter.toUpperCase())
  if (item.type === 'note' && item.gone) return 'Deleted comment'
  if (item.type === 'note') return item.text ? `Comment: ${item.text.slice(0, 40)}` : 'Comment without words'
  if (item.type === 'field') return `Field: ${item.field.label}`
  return { image: 'Image', rectangle: 'Rectangle', ellipse: 'Ellipse', highlight: 'Highlight', line: 'Line', arrow: 'Arrow', pen: 'Pen drawing' }[item.type]
}

/** The words and marks of a text, from the top left of the item that has them. */
function Words({ item: { x, y, size }, pieces }: { item: TextItem; pieces: Piece[] }) {
  return pieces.map((piece, index) => <g key={index} fill={piece.run.color}>{piece.run.marker && <rect x={x + piece.x} y={y + piece.y + MARKER[0] * piece.run.size * size} width={piece.width} height={MARKER[1] * piece.run.size * size} fill={piece.run.marker} />}<text x={x + piece.x} y={y + piece.y} direction={piece.rightToLeft ? 'rtl' : 'ltr'} textAnchor={piece.rightToLeft ? 'end' : 'start'} {...look(piece.run)} fontSize={piece.run.size * size} style={{ whiteSpace: 'pre', fontKerning: 'none', wordSpacing: `${piece.space * size}px`, letterSpacing: piece.run.spacing ? `${piece.run.spacing}em` : undefined }}>{piece.text}</text>
    {piece.text.trim() && [piece.run.underline && UNDERLINE, piece.run.strike && STRIKE].map(place => place && <rect key={place} x={x + piece.x} y={y + piece.y + (place - UNDERLINE_WIDTH / 2) * size} width={piece.width} height={UNDERLINE_WIDTH * size} />)}</g>)
}
function Filled({ item }: { item: FieldItem }) {
  const { x, y, width, height, fill, border, line, kind } = item.field, text = fieldText(item)
  const frame = { fill: fill ?? 'none', stroke: border ?? 'none', strokeWidth: line }
  return <svg x={x} y={y} width={width} height={height} viewBox={`${x} ${y} ${width} ${height}`}>
    {kind === 'radio' ? <circle cx={x + width / 2} cy={y + height / 2} r={Math.min(width, height) / 2 - line / 2} {...frame} /> : <rect x={x + line / 2} y={y + line / 2} width={width - line} height={height - line} {...frame} />}<Words item={text.item} pieces={text.pieces} /></svg>
}

function Shape({ item, assets }: { item: Item; assets: ImageAsset[] }) {
  if (!isBox(item)) {
    const { shaft, head } = item.type === 'arrow' ? arrow(item.points, item.line) : { shaft: item.points.length > 1 ? item.points : [item.points[0], item.points[0]], head: [] }
    return <g opacity={item.opacity}><polyline points={list(shaft)} fill="none" stroke={item.color} strokeWidth={item.line} strokeLinecap="round" strokeLinejoin="round" />{head.length > 0 && <polygon points={list(head)} fill={item.color} />}</g>
  }
  const { x, y, width, height, opacity } = item
  switch (item.type) {
    case 'image': return untouched(item) || item.gone ? null : <image href={item.url ?? assets[item.image].url} x={x} y={y} width={width} height={height} opacity={opacity} preserveAspectRatio="none" />
    case 'text': return <g opacity={opacity}>
      {item.background && wordsOf(item) && <rect x={x} y={y} width={width} height={height} fill={item.background} />}
      <Words item={item} pieces={layout(item).pieces} /></g>
    case 'field': return <Filled item={item} />
    case 'note': return item.source ? null : <path d={NOTE} transform={`translate(${x} ${y})`} fill={item.color} stroke="#333333" strokeLinejoin="round" />
    case 'highlight': return <rect x={x} y={y} width={width} height={height} fill={item.color} opacity={opacity} style={{ mixBlendMode: 'multiply' }} />
    case 'ellipse': return <ellipse cx={x + width / 2} cy={y + height / 2} rx={width / 2} ry={height / 2} fill={item.fill ?? 'none'} stroke={item.color ?? 'none'} strokeWidth={item.line} opacity={opacity} />
    default: return <rect x={x} y={y} width={width} height={height} fill={item.fill ?? 'none'} stroke={item.color ?? 'none'} strokeWidth={item.line} opacity={opacity} />
  }
}

const turned = ({ x, y, width, height, angle }: Area) => `rotate(${angle} ${x + width / 2} ${y + height / 2})`

export function PageEditor({ doc, page, current: inView, items, assets, tool, style, zoom, selectedId, disabled, label, newId, onSelect, onSave, onUndo, onRemove, onToolDone, onPick, onPicture, onFill }: Props) {
  const svg = useRef<SVGSVGElement>(null)
  const drag = useRef<Drag | null>(null)
  const pan = useRef<Pan | null>(null)
  const holder = useRef<HTMLDivElement>(null)
  const [blocks, setBlocks] = useState<PageBlock[] | null>(null)  // The PDF's own paragraphs, while they can be changed.
  const view = doc.sizes[page - 1]
  const [scan, setScan] = useState<'' | 'unread' | 'reading' | 'empty' | { error: string }>('')
  const [images, setImages] = useState<Area[]>([])  // Where the PDF's own pictures are.
  const [notes, setNotes] = useState<Note[]>([])
  const changing = tool === 'change' && !disabled, picking = tool === 'select' || tool === 'change'
  const [live, setLive] = useState<Item | null>(null)  // The item being drawn, moved, or resized; saved once the pointer is lifted.
  const hidden = [...items.filter(item => item.id !== live?.id), ...(live ? [live] : [])].flatMap(item => item.type === 'image' && item.source && !item.copy && !untouched(item) ? [item.source] : []).sort((a, b) => a.y - b.y || a.x - b.x)
  const behind = [...items.filter(item => item.id !== live?.id), ...(live ? [live] : [])].filter(item => item.type === 'image' && item.behind && !item.gone)
  const filled = items.filter(item => item.type === 'field'), filling = tool === 'fill' && !disabled
  const { image, near, failed } = usePageImage(holder, doc, page, 1800, false, disabled ? undefined : { images: hidden, fields: [...filled.map(item => item.field.id), ...items.flatMap(item => item.type === 'note' && item.gone && item.name ? [item.name] : [])], clear: behind.length > 0 || undefined })
  useEffect(() => {
    if (!changing || !near) return
    let current = true
    doc.blocks(page).then(found => { if (current) setBlocks(found) }, () => { if (current) setBlocks([]) })
    doc.isScan(page).then(is => { if (current && is) setScan(before => before || 'unread') }, () => {})
    doc.images(page).then(found => { if (current) setImages(found) }, () => {})
    doc.notes(page).then(found => { if (current) setNotes(found) }, () => {})
    return () => { current = false }
  }, [changing, near, doc, page])
  // The words of a scan take seconds to read, so that starts once someone stays on its page.
  useEffect(() => {
    if (!changing || !inView || scan !== 'unread') return
    const wait = setTimeout(() => doc.readAhead(page), 600)
    return () => clearTimeout(wait)
  }, [changing, inView, scan, doc, page])
  const [draft, setDraft] = useState<TextItem | null>(null)  // The text being typed.
  const fresh = useRef(false)  // Whether the text being typed was a line of the PDF a moment ago.
  const clicked = useRef<Point | null>(null)  // Where the cursor goes in a paragraph that was clicked.
  const typing = useRef<HTMLDivElement>(null)
  const draftId = draft?.id
  useEffect(() => {
    const area = typing.current
    if (!area || !draft) return
    // Filled by hand: from here on the browser changes these words, not React.
    area.replaceChildren(...draft.runs.map(run => {
      const words = document.createElement('span')
      words.textContent = run.text
      if (isTab(run)) words.contentEditable = 'false'  // Or what is typed after a bullet would get its wide spacing.
      Object.assign(words.style, look(run), { fontSize: `${run.size}em`, color: run.color, top: `${-run.rise / run.size}em`, letterSpacing: `${run.spacing ?? 0}em`, backgroundColor: run.marker ?? '', textDecoration: [run.underline && 'underline', run.strike && 'line-through'].filter(Boolean).join(' ') })
      return words
    }))
    area.focus()
    document.getSelection()?.selectAllChildren(area)
    document.getSelection()?.collapseToEnd()
    const spot = clicked.current && document.caretPositionFromPoint?.(...clicked.current)
    if (spot && area.contains(spot.offsetNode)) document.getSelection()?.collapse(spot.offsetNode, spot.offset)
    clicked.current = null
  }, [draftId])  // eslint-disable-line react-hooks/exhaustive-deps
  function onTyping() {
    const area = typing.current!, runs = draft!.runs, next = retyped(runs, area.textContent ?? '')
    // A letter that the PDF's own font lacks changes the font of the words around it.
    for (const words of area.querySelectorAll('span')) { const run = next.find(({ text }) => text === words.textContent); if (run) Object.assign(words.style, look(run)) }
    setDraft(fitText({ ...draft!, runs: next }))
  }

  const reach = view.width / 45
  const saved = draft && items.find(item => item.id === draft.id)
  const placed = draft ? pushed(items, saved ?? undefined, draft).map(item => item.id === draft.id ? draft : item) : live ? pushed(items, items.find(item => item.id === live.id), live).map(item => item.id === live.id ? live : item) : items
  const pushes = placed.flatMap(pushOf)
  const replaced = placed.flatMap(item => item.type === 'text' && item.replaces ? [item.replaces] : [])
  // What a moved or deleted drawing holds went with it.
  const drawnAway = placed.flatMap(item => item.type === 'image' && item.source?.all && !item.copy && !untouched(item) ? [item.source] : []), away = (area: Area) => drawnAway.some(source => holds(source, area))
  const free = changing && blocks ? blocks.filter(block => !away(block.area) && !replaced.some(({ boxes: [box] }) => box.x === block.replaces.boxes[0].x && box.y === block.replaces.boxes[0].y)) : []
  const freeImages = changing ? images.filter(area => !away(area) && !items.some(item => item.type === 'image' && item.source && !item.copy && (samePlace(item.source, area) || area.all && !untouched(item) && holds(area, item.source))) && !(area.all && replaced.some(({ boxes }) => boxes.some(box => holds(area, box))))) : []
  const freeNotes = changing ? notes.filter(note => !items.some(item => item.type === 'note' && item.name === note.name)) : []
  const shiftOf = ({ x, y, width, height }: Area) => shiftAt(pushes, x + width / 2, y + height / 2)
  const shown = placed.filter(item => item.id !== draftId)
  if (live && !items.some(item => item.id === live.id)) shown.push(live)
  const selected = draft ? undefined : shown.find(item => item.id === selectedId)

  function pointAt(event: PointerEvent): Point {
    const box = svg.current!.getBoundingClientRect()
    const round = (value: number) => Math.round(value * 100) / 100
    return [round((event.clientX - box.left) / box.width * view.width), round((event.clientY - box.top) / box.height * view.height)]
  }
  function create(at: Point): Item {
    const base = { id: newId(), page, opacity: style.opacity }
    const box = { ...base, x: at[0], y: at[1], width: 0, height: 0, angle: 0 }
    if (tool === 'text') return { ...box, type: 'text', runs: [{ text: '', font: style.font, bold: style.bold, italic: style.italic, color: style.color, size: 1, rise: 0, underline: style.underline }], size: style.size, leading: LINE_HEIGHT, indent: 0, wrap: false, align: style.align, background: style.background }
    if (tool === 'note') return { ...box, width: 20, height: 20, opacity: 1, type: 'note', text: '', color: style.marker }
    if (tool === 'highlight') return { ...box, type: 'highlight', color: style.marker }
    if (tool === 'rectangle' || tool === 'ellipse') return { ...box, type: tool, color: style.color, fill: style.fill, line: style.line }
    return { ...base, type: tool as 'line' | 'arrow' | 'pen', points: tool === 'pen' ? [at] : [at, at], color: style.color, line: style.line }
  }
  /** A tap instead of a drag still leaves something of a useful size. */
  function finished(item: Item, at: Point): Item {
    const width = view.width / 4, height = item.type === 'highlight' ? view.width / 30 : view.width / 6
    if (isBox(item)) return item.width < 3 && item.height < 3 ? moved({ ...item, x: at[0] - width / 2, y: at[1] - height / 2, width, height }, 0, 0, view) : { ...item, width: Math.max(1, item.width), height: Math.max(1, item.height) }
    if (item.type === 'pen' || Math.hypot(item.points[1][0] - item.points[0][0], item.points[1][1] - item.points[0][1]) >= 3) return item
    return { ...item, points: [[at[0] - width / 2, at[1]], [at[0] + width / 2, at[1]]] }
  }
  function add(item: Item) {
    onSave(item)
    if (tool !== 'pen' && tool !== 'highlight') { onSelect(item.id); onToolDone() }
  }
  async function readScan() {
    setScan('reading')
    try {
      await doc.readScan(page)
      const found = await doc.blocks(page)
      setBlocks(found); setScan(found.length ? '' : 'empty')
    } catch (caught) { setScan({ error: caught instanceof Error ? caught.message : '' }) }
  }
  async function change({ item, replaces }: PageBlock) {
    if (!image) return
    typing.current?.blur()  // Keeps what was typed in another paragraph.
    const first = replaces.boxes[0], { paper: behind, color } = await lineColors(image.blob, view, first)
    // Behind marked words, the page itself shows just before them.
    const paper = replaces.paper ? replaces.paper : item.runs.some(run => run.marker) ? (await lineColors(image.blob, view, { ...first, x: first.x - first.height * .7, width: first.height * .4 })).paper : behind
    const next = fitText({ ...item, id: newId(), page, y: item.y + shiftOf(first), runs: item.runs.map(run => run.color ? run : { ...run, color }), replaces: { ...replaces, paper } })
    fresh.current = true
    onSave(next, `change ${next.id}`)  // Already in the list, so that its style can be changed as well as its words.
    type(next)
  }
  /** A picture moves with what is below a paragraph when all of it is. */
  const pictureShift = ({ x, y, width }: Area) => shiftAt(pushes, x + width / 2, y + 1)
  function takePicture(area: Area) { typing.current?.blur(); onPicture(page, area, area.y + pictureShift(area)) }
  function takeNote({ source, name, was, color }: Note) { typing.current?.blur(); const id = newId(); onSave({ id, page, type: 'note', opacity: 1, ...source, y: source.y + pictureShift(source), text: was, color, source, name, was }); onSelect(id) }
  function type(item: TextItem) { onPick(null); onSelect(item.id); setDraft(fitText(item)) }
  function doneTyping(event: FocusEvent) {
    if (!draft) return
    const before = items.find(item => item.id === draft.id) as TextItem | undefined, picked = fresh.current, same = before && wordsOf(before) === wordsOf(draft)
    const restyling = event.relatedTarget?.closest('.sign-controls') || document.querySelector('.sign-controls:active')
    fresh.current = false
    setDraft(null)
    const chosen = document.getSelection(), range = restyling && chosen?.rangeCount && !chosen.isCollapsed ? chosen.getRangeAt(0) : null
    if (range && typing.current?.contains(range.commonAncestorContainer)) {
      const before = document.createRange()
      before.selectNodeContents(typing.current); before.setEnd(range.startContainer, range.startOffset)
      const from = before.toString().length
      onPick({ id: draft.id, words: wordsOf(draft), from, to: from + range.toString().length })
    }
    if (picked && same) { if (!restyling) onUndo() }
    else if (!wordsOf(draft).trim()) { if (before) onRemove(draft.id, picked ? `change ${draft.id}` : ''); else onSelect(null) }
    else if (!same) onSave(draft, picked ? `change ${draft.id}` : '')
  }

  function onPointerDown(event: PointerEvent<SVGSVGElement>) {
    if (event.button !== 0 || drag.current || pan.current) return
    // A finger already scrolls the page by itself.
    const startPan = () => {
      const stage = holder.current!.closest('.edit-stage')!
      if (event.pointerType !== 'mouse') return
      pan.current = { x: event.clientX, y: event.clientY, left: stage.scrollLeft, top: stage.scrollTop }
      event.currentTarget.setPointerCapture(event.pointerId)
    }
    if (disabled) { startPan(); return }
    const at = pointAt(event)
    if (tool === 'text') { event.preventDefault(); const item = create(at) as TextItem; onToolDone(); type({ ...item, y: at[1] - item.size / 2 }); return }
    if (filling) { startPan(); return }
    if (tool === 'note') { add(create([at[0] - 10, at[1] - 10])); return }
    if (!picking) {
      const item = create(at)
      drag.current = { kind: 'create', start: at, item }
      setLive(item)
    } else {
      const target = event.target as Element
      const line = target.closest('[data-line]')?.getAttribute('data-line')
      if (line) { event.preventDefault(); clicked.current = [event.clientX, event.clientY]; void change(free[Number(line)]); return }
      const picture = target.closest('[data-picture]')?.getAttribute('data-picture')
      if (picture) { event.preventDefault(); takePicture(freeImages[Number(picture)]); return }
      const note = target.closest('[data-comment]')?.getAttribute('data-comment')
      if (note) { event.preventDefault(); takeNote(freeNotes[Number(note)]); return }
      const handle = target.closest('[data-handle]')?.getAttribute('data-handle') as Handle | undefined
      const id = Number(target.closest('[data-item]')?.getAttribute('data-item') ?? 0)
      const item = handle ? selected : items.find(candidate => candidate.id === id)
      if (!item) { onSelect(null); startPan(); return }
      onSelect(item.id)
      if (item.type === 'note' && item.source) return
      drag.current = { kind: handle ?? 'move', start: at, item }
    }
    event.currentTarget.setPointerCapture(event.pointerId)
  }
  function onPointerMove(event: PointerEvent<SVGSVGElement>) {
    if (pan.current) holder.current!.closest('.edit-stage')!.scrollTo({ left: pan.current.left + pan.current.x - event.clientX, top: pan.current.top + pan.current.y - event.clientY, behavior: 'instant' })
    const current = drag.current
    if (!current) return
    const at = pointAt(event), { kind, start, item } = current
    if (kind === 'move') setLive(moved(item, at[0] - start[0], at[1] - start[1], view))
    else if (kind !== 'create') setLive(dragHandle(item, kind, at))
    else if (isBox(item)) setLive(current.item = { ...item, x: Math.min(start[0], at[0]), y: Math.min(start[1], at[1]), width: Math.abs(at[0] - start[0]), height: Math.abs(at[1] - start[1]) })
    else if (item.type !== 'pen') setLive(current.item = { ...item, points: [start, at] })
    else {
      const last = item.points[item.points.length - 1]
      if (Math.hypot(at[0] - last[0], at[1] - last[1]) >= 0.7) setLive(current.item = { ...item, points: [...item.points, at] })
    }
  }
  function onPointerUp() {
    pan.current = null
    const current = drag.current
    drag.current = null
    if (current?.kind === 'create') add(finished(current.item, current.start))
    else if (current && live) onSave(live)
    setLive(null)
  }

  function onItemKey(event: KeyboardEvent, item: Item) {
    if (disabled) return
    const step = ARROWS[event.key], far = event.shiftKey ? 10 : 1
    if (step && (isDeleted(item) || item.type === 'note' && item.source)) return
    if (step) onSave(moved(item, step[0] * far, step[1] * far, view))
    else if (event.key === 'Delete' || event.key === 'Backspace') { onRemove(item.id); holder.current?.focus() }
    else if (event.key === 'Escape') onSelect(null)
    else if (event.key === 'Enter' && item.type === 'text') type(item)
    else return
    event.preventDefault(); event.stopPropagation()
  }
  function onHandleKey(event: KeyboardEvent, item: Item, handle: Handle, point: Point) {
    const step = ARROWS[event.key], far = event.shiftKey ? 10 : 1
    if (!step || disabled) return
    event.preventDefault(); event.stopPropagation()
    onSave(handle === 'turn' && isBox(item) ? { ...item, angle: normalAngle(item.angle + (step[0] + step[1]) * far) } : dragHandle(item, handle, [point[0] + step[0] * far, point[1] + step[1] * far]))
  }
  function onPageKey(event: KeyboardEvent<HTMLDivElement>) {
    if (event.target !== event.currentTarget || event.key !== 'Enter' || picking || filling || disabled) return
    event.preventDefault()
    const center: Point = [view.width / 2, view.height / 2], item = create(center)
    if (item.type === 'text') { onToolDone(); type(item) } else add(finished(item, center))
  }

  /** A drawing that is only selected stays below the paragraphs within it. */
  const under = (item: Item) => item.type === 'image' && item.source?.all === true && untouched(item)
  const show = (item: Item) => {
    if (item.type === 'field') return !filling && <g key={item.id} transform={`translate(0 ${shiftOf(item.field)})`}><Filled item={item} /></g>
    const [x, y, w, h] = bounds(item)
    return <g key={item.id} data-item={item.id} className="edit-item" tabIndex={disabled ? -1 : 0} role="button" aria-label={describe(item)} aria-pressed={item.id === selectedId} transform={isBox(item) ? `rotate(${item.angle} ${x + w / 2} ${y + h / 2})` : undefined}
      onFocus={() => { if (picking && !disabled) onSelect(item.id) }} onKeyDown={event => onItemKey(event, item)}>
      {!behind.includes(item) && <Shape item={item} assets={assets} />}
      {/* A larger, unseen target, so that thin lines, small text, and unfilled shapes can be grabbed. */}
      {isBox(item) ? <rect x={x} y={y} width={w} height={h} fill="transparent" /> : <polyline points={list(item.points.length > 1 ? item.points : [item.points[0], item.points[0]])} fill="none" stroke="transparent" strokeWidth={Math.max(item.line, reach)} strokeLinecap="round" />}
    </g>
  }
  const [left, top, width, height] = selected ? bounds(selected) : [0, 0, 0, 0]
  const pad = selected && !isBox(selected) ? selected.line / 2 + 2 : 0
  const cq = (points: number) => `${points / view.width * 100}cqw`
  // As in the layout, a line may be a hair too long.
  const room = !draft ? 0 : draft.wrap ? draft.width * 1.01 : Math.max(draft.width + draft.size, draft.size * 3), before = draft ? { left: 0, center: .5, right: 1, justify: 0 }[draft.align] * (room - draft.width) : 0
  return <div ref={holder} data-page={page} className="edit-canvas" role="group" aria-label={label} tabIndex={disabled || !inView ? -1 : 0} onKeyDown={onPageKey} style={{ width: `calc(min(100%, 82vh * ${view.width / view.height}) * ${zoom})`, aspectRatio: `${view.width} / ${view.height}` }}>
    <svg ref={svg} viewBox={`0 0 ${view.width} ${view.height}`} className={picking || filling ? '' : 'drawing'} onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={() => { drag.current = pan.current = null; setLive(null) }}
      onDoubleClick={() => { if (selected?.type === 'text' && picking && !disabled) type(selected) }}>
      <svg width={view.width} height={view.height}>
        {behind.map(item => <g key={item.id} transform={isBox(item) ? turned(item) : undefined}><Shape item={item} assets={assets} /></g>)}
        {/* Where the page was pulled apart, frames and backgrounds carry on. */}
        {image && !disabled && pushes.map(({ left, right, top, bottom, by }, index) => { const y = by > 0 ? top : bottom - .5, from = y + shiftAt(pushes.filter((_, other) => other !== index), Math.max(0, left) + 1, y) + (by > 0 ? 0 : by)
          return <svg key={index} x={left} y={from} width={right - left} height={Math.abs(by)} viewBox={`${left} ${y} ${right - left} .5`} preserveAspectRatio="none" style={{ overflow: 'hidden' }}><image href={image.url} width={view.width} height={view.height} preserveAspectRatio="none" /></svg> })}
        {image && pageParts(disabled ? [] : pushes, view).map(({ by, areas }, part) => <g key={part} transform={`translate(0 ${by})`}>
          <clipPath id={`part-${page}-${part}`}>{areas.map((area, index) => <rect key={index} {...area} />)}</clipPath>
          <g clipPath={pushes.length ? `url(#part-${page}-${part})` : undefined}>
            <image href={image.url} width={view.width} height={view.height} preserveAspectRatio="none" />
            {!disabled && replaced.flatMap(({ boxes, marks, paper }) => [...boxes, ...marks].map((box, index) => <rect key={`${box.x} ${box.y} ${index}`} x={box.x} y={box.y} width={box.width} height={box.height} fill={paper} stroke={paper} transform={turned(box)} />))}
          </g>
        </g>)}
      </svg>
      {freeImages.map((area, index) => <rect key={index} data-picture={index} className="edit-line edit-picture" tabIndex={0} role="button" aria-label={`${area.all ? 'Drawing' : 'Picture'} ${index + 1} of the PDF. Select it to move or delete it.`} x={area.x} y={area.y + pictureShift(area)} width={area.width} height={area.height}
        onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); event.stopPropagation(); takePicture(area) } }} />)}
      {shown.filter(under).map(show)}
      {free.map((block, index) => <g key={index} transform={`translate(0 ${shiftOf(block.replaces.boxes[0])})`}><rect data-line={index} className="edit-line" tabIndex={0} role="button" aria-label={`Change: ${readable(block.replaces.text)}`} x={block.area.x} y={block.area.y} width={block.area.width} height={block.area.height} transform={turned(block.area)}
        onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); event.stopPropagation(); void change(block) } }} /></g>)}
      {freeNotes.map((note, index) => <rect key={note.name} data-comment={index} className="edit-line edit-picture" tabIndex={0} role="button" aria-label={`Comment of the PDF: ${note.was || 'without words'}`} x={note.source.x} y={note.source.y + pictureShift(note.source)} width={note.source.width} height={note.source.height}
        onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); event.stopPropagation(); takeNote(note) } }} />)}
      {shown.filter(item => !under(item)).map(show)}
      {selected && picking && !disabled && <g className="edit-selection">
        <rect x={left - pad} y={top - pad} width={width + 2 * pad} height={height + 2 * pad} transform={isBox(selected) ? `rotate(${selected.angle} ${left + width / 2} ${top + height / 2})` : undefined} />
        {!isDeleted(selected) && handles(selected, reach * 1.4).map(([handle, point]) => <g key={handle} data-handle={handle} tabIndex={0} role="button" aria-label={`${HANDLE_NAMES[handle]}. Use the arrow keys to change it.`} onKeyDown={event => onHandleKey(event, selected, handle, point)}>
          <circle cx={point[0]} cy={point[1]} r={reach * .8} fill="transparent" stroke="none" /><circle className={handle === 'turn' ? 'turn' : ''} cx={point[0]} cy={point[1]} r={reach * .32} />
        </g>)}
      </g>}
    </svg>
    {draft && <div key={draft.id} ref={typing} contentEditable="plaintext-only" suppressContentEditableWarning role="textbox" aria-multiline="true" tabIndex={0} className="edit-typing" aria-label={`${draft.replaces ? 'Words of this paragraph' : 'Text to add'}. Press Escape when you are done.`} spellCheck={false} dir="auto"
      onInput={onTyping} onBlur={doneTyping} onKeyDown={event => { if (event.key === 'Escape') { event.preventDefault(); event.currentTarget.blur() } event.stopPropagation() }}
      style={{ left: `${(draft.x - before) / view.width * 100}%`, top: `${draft.y / view.height * 100}%`, width: cq(room), minHeight: cq(draft.height), transformOrigin: `${cq(before + draft.width / 2)} 50%`, transform: `rotate(${draft.angle}deg)`,
        textAlign: draft.align, textIndent: `${draft.indent}em`, whiteSpace: draft.wrap ? 'pre-wrap' : 'pre', background: draft.background ?? 'transparent',
        ...look({ ...draft.runs[0], text: '' }), fontSize: cq(draft.size), lineHeight: draft.leading, color: draft.runs[0].color, opacity: draft.opacity }} />}
    {filling && doc.fields.filter(field => field.page === page).map(field => {
      const item = filled.find(item => item.field.id === field.id), value = item ? item.value : field.value, { item: { size }, pieces } = fieldText({ ...field, id: 0, opacity: 1, type: 'field', field, value })
      const place = { left: `${field.x / view.width * 100}%`, top: `${(field.y + shiftOf(field)) / view.height * 100}%`, width: cq(field.width), height: cq(field.height) }
      const words = { className: 'edit-field', 'aria-label': field.label, style: { ...place, fontSize: cq(size), lineHeight: field.lines ? LINE_HEIGHT : undefined, padding: `${field.lines ? cq(2 + field.line) : 0} ${cq(2 + field.line)}`, textAlign: field.align === 'justify' ? undefined : field.align, color: field.color, ...(pieces[0] ? { fontFamily: look(pieces[0].run).fontFamily } : {}) } as const }
      if (typeof value === 'boolean') return <input key={field.id} type={field.kind === 'radio' ? 'radio' : 'checkbox'} className="edit-field" aria-label={field.label} title={field.label} style={place} checked={value} onChange={event => onFill(field, event.target.checked)} onClick={() => { if (field.kind === 'radio' && value) onFill(field, false) }} />
      if (field.kind === 'choice') return <select key={field.id} {...words} value={value} onChange={event => onFill(field, event.target.value)}>{!field.options.some(option => option.value === value) && <option value={value}>{value}</option>}{field.options.map((option, at) => <option key={at} value={option.value}>{option.label}</option>)}</select>
      return field.lines ? <textarea key={field.id} {...words} value={value} maxLength={field.limit} onChange={event => onFill(field, event.target.value)} /> : <input key={field.id} type="text" {...words} value={field.sum ? shownNumber(value, field) : value} readOnly={field.sum !== undefined} title={field.sum && 'Counted from other fields'} maxLength={field.limit} onChange={event => onFill(field, event.target.value)} />
    })}
    {image && !disabled && overfull(placed) && <p className="edit-note edit-full" role="status">This page is full: words run past the room at the bottom.</p>}
    {!image && <p className="edit-note" role="status">{failed ? 'This page could not be shown.' : 'Opening the page…'}</p>}
    {changing && image && scan && <p className="edit-note edit-scan" role="status">{scan === 'reading' ? 'Reading the words of this scan. This can take a few seconds…' : scan === 'empty' ? 'No words could be read in this scan.' : <>{scan === 'unread' ? 'This page is a scan.' : scan.error} <button type="button" onClick={() => void readScan()}>{scan === 'unread' ? 'Read its words' : 'Try again'}</button></>}</p>}
    {changing && image && !scan && blocks?.length === 0 && !freeImages.length && <p className="edit-note" role="status">No words to change on this page.</p>}
  </div>
}
