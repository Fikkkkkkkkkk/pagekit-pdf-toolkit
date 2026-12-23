import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'
import type { PDFDocumentLoadingTask, PDFDocumentProxy } from 'pdfjs-dist'

/** An area of a page, in parts of the page as it is shown. */
export type Box = { page: number; left: number; top: number; right: number; bottom: number }

type Props<T extends Box> = {
  file: File
  boxes: T[]
  onChange: (boxes: T[]) => void
  /** Makes the box that was drawn. Without it, boxes can only be changed. */
  create: (box: Box) => T
  selected: number | null
  onSelect: (index: number | null) => void
  name: (box: T, index: number) => string
  look?: (box: T) => ReactNode
  black?: boolean
  addLabel: string
  /** The size of a box added with the button, in points. */
  size?: [number, number]
  page: number
  onPage: (page: number) => void
  disabled: boolean
}

const SMALLEST = 4  // Points.
const within = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value))

/** Shows the pages of a PDF one by one, with boxes to draw, move, and resize with a pointer or the keyboard. */
export function PageBoxes<T extends Box>({ file, boxes, onChange, create, selected, onSelect, name, look, black, addLabel, size = [150, 24], page, onPage, disabled }: Props<T>) {
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null)
  const [view, setView] = useState<{ image: string; width: number; height: number; page: number } | null>(null)
  const [error, setError] = useState('')
  const [drawn, setDrawn] = useState<Box | null>(null)
  const [finger, setFinger] = useState(false)
  const added = useRef(false)
  const stage = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; y: number; index: number | null; resize: boolean; box: Box } | null>(null)

  useEffect(() => {
    let task: PDFDocumentLoadingTask | null = null, gone = false
    setPdf(null); setView(null); setError('')
    void (async () => {
      const { getDocument, GlobalWorkerOptions } = await import('pdfjs-dist')
      GlobalWorkerOptions.workerSrc = new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url).toString()
      const data = await file.arrayBuffer()
      if (gone) return
      task = getDocument({ data })
      const opened = await task.promise
      if (!gone) setPdf(opened)
    })().catch(caught => { if (!gone) setError(caught instanceof Error && caught.name === 'PasswordException' ? 'This PDF is password protected. Unlock it first, then try again.' : 'This PDF could not be shown. Choose a readable PDF.') })
    return () => { gone = true; void task?.destroy() }
  }, [file])

  useEffect(() => {
    if (!pdf) return
    let gone = false
    void (async () => {
      const source = await pdf.getPage(page), plain = source.getViewport({ scale: 1 }), viewport = source.getViewport({ scale: Math.min(1500 / plain.width, 2200 / plain.height) })
      const canvas = document.createElement('canvas')
      canvas.width = Math.ceil(viewport.width); canvas.height = Math.ceil(viewport.height)
      await source.render({ canvas, canvasContext: canvas.getContext('2d')!, viewport }).promise
      source.cleanup()
      if (!gone) setView({ image: canvas.toDataURL('image/png'), width: plain.width, height: plain.height, page })
    })().catch(() => { if (!gone) setError('This page could not be shown.') })
    return () => { gone = true }
  }, [pdf, page])

  function point(event: PointerEvent) {
    const area = stage.current!.getBoundingClientRect()
    return { x: (event.clientX - area.left) / area.width, y: (event.clientY - area.top) / area.height }
  }

  function change(index: number, box: Box) { onChange(boxes.map((each, at) => at === index ? { ...each, ...box } : each)) }

  function moved(box: Box, x: number, y: number, resize: boolean): Box {
    const small = { x: SMALLEST / view!.width, y: SMALLEST / view!.height }
    if (resize) return { ...box, right: within(box.right + x, box.left + small.x, 1), bottom: within(box.bottom + y, box.top + small.y, 1) }
    const across = within(x, -box.left, 1 - box.right), down = within(y, -box.top, 1 - box.bottom)
    return { ...box, left: box.left + across, right: box.right + across, top: box.top + down, bottom: box.bottom + down }
  }

  function start(event: PointerEvent<HTMLDivElement>) {
    if (disabled || !view || event.button || !event.isPrimary) return
    const target = event.target as HTMLElement, holder = target.closest<HTMLElement>('[data-box]')
    const { x, y } = point(event), index = holder ? Number(holder.dataset.box) : null
    if (index === null && event.pointerType === 'touch' && !finger) { onSelect(null); return }  // A finger scrolls the page until drawing is switched on.
    drag.current = { x, y, index, resize: target.tagName === 'I', box: index === null ? { page, left: x, top: y, right: x, bottom: y } : boxes[index] }
    onSelect(index)
    if (index === null) event.preventDefault()
    stage.current!.setPointerCapture(event.pointerId)
  }

  function move(event: PointerEvent<HTMLDivElement>) {
    const from = drag.current
    if (!from || !event.isPrimary) return
    const { x, y } = point(event)
    if (from.index !== null) change(from.index, moved(from.box, x - from.x, y - from.y, from.resize))
    else setDrawn({ page, left: within(Math.min(x, from.x), 0, 1), top: within(Math.min(y, from.y), 0, 1), right: within(Math.max(x, from.x), 0, 1), bottom: within(Math.max(y, from.y), 0, 1) })
  }

  useEffect(() => {  // The arrow keys go to a new box at once.
    if (added.current) stage.current?.querySelector<HTMLElement>(`[data-box="${boxes.length - 1}"]`)?.focus({ preventScroll: true })
    added.current = false
  }, [boxes.length])

  function add(box: Box) { added.current = true; onChange([...boxes, create(box)]); onSelect(boxes.length) }

  function stop(event: PointerEvent) {
    if (!event.isPrimary) return
    if (drag.current?.index === null && drawn && view && (drawn.right - drawn.left) * view.width >= SMALLEST && (drawn.bottom - drawn.top) * view.height >= SMALLEST) add(drawn)
    drag.current = null
    setDrawn(null)
  }

  function remove(index: number) { onChange(boxes.filter((_, at) => at !== index)); onSelect(null); stage.current?.focus() }

  function press(event: KeyboardEvent, index: number) {
    if (disabled || !view) return
    const step = event.ctrlKey ? 1 : 6, [x, y] = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[event.key] ?? [0, 0]
    if (x || y) change(index, moved(boxes[index], x / view.width, y / view.height, event.shiftKey))
    else if (event.key === 'Delete' || event.key === 'Backspace') remove(index)
    else return
    event.preventDefault()
  }

  function addInMiddle() {
    if (!view) return
    const across = Math.min(size[0] / view.width, 0.9) / 2, down = Math.min(size[1] / view.height, 0.9) / 2
    const offset = boxes.filter(box => box.page === page).length % 8 * 0.05
    add({ page, left: 0.5 - across, right: 0.5 + across, top: Math.min(0.3 + offset, 1 - down * 2), bottom: Math.min(0.3 + offset, 1 - down * 2) + down * 2 })
  }

  const style = (box: Box) => ({ left: `${box.left * 100}%`, top: `${box.top * 100}%`, width: `${(box.right - box.left) * 100}%`, height: `${(box.bottom - box.top) * 100}%` })
  if (error) return <div className="word-message word-message--error" role="alert"><p>{error}</p></div>
  if (!pdf || !view) return <p className="tool-note" role="status">Preparing the pages…</p>
  return <div className="page-boxes">
    <div className="page-boxes__bar">
      <button type="button" onClick={() => { onSelect(null); onPage(page - 1) }} disabled={page <= 1} aria-label="Previous page">←</button>
      <span aria-live="polite">Page {page} of {pdf.numPages}</span>
      <button type="button" onClick={() => { onSelect(null); onPage(page + 1) }} disabled={page >= pdf.numPages} aria-label="Next page">→</button>
      <button type="button" onClick={addInMiddle} disabled={disabled || view.page !== page}>{addLabel}</button>
      {navigator.maxTouchPoints > 0 && <button type="button" aria-pressed={finger} onClick={() => setFinger(!finger)} disabled={disabled}>Draw with finger</button>}
      {/* Always there, so that the page does not jump under the finger. */}
      <button type="button" onClick={() => remove(selected!)} disabled={disabled || selected === null || !boxes[selected]}>Remove selected</button>
    </div>
    <div ref={stage} tabIndex={-1} className={`page-boxes__page${finger ? ' page-boxes__page--draw' : ''}`} onPointerDown={start} onPointerMove={move} onPointerUp={stop} onPointerCancel={() => { drag.current = null; setDrawn(null) }}>
      <img src={view.image} alt={`Page ${view.page}`} />
      {view.page === page && boxes.map((box, index) => box.page === page && <div key={index} data-box={index} role="button" tabIndex={0} aria-label={name(box, index)} aria-pressed={index === selected} className={`page-boxes__box${black ? ' page-boxes__box--black' : ''}${index === selected ? ' page-boxes__box--on' : ''}`} style={style(box)} onFocus={() => onSelect(index)} onKeyDown={event => press(event, index)}>{look?.(box)}{index === selected && <i />}</div>)}
      {drawn && <div className={`page-boxes__box${black ? ' page-boxes__box--black' : ''}`} style={style(drawn)} />}
    </div>
    <p>Drag on the page to draw a box, or use the button to add one. {navigator.maxTouchPoints > 0 && 'On a touch screen, switch on “Draw with finger” first; switch it off to scroll over the page. '}Arrow keys move the selected box, Shift with an arrow key resizes it, and Delete removes it.</p>
  </div>
}
