import { useEffect, useRef, useState, type RefObject } from 'react'
import { readScan } from './api'
import { calculationOf } from './calculate'
import { drawings, holds, pageBlocks, scanBlocks } from './geometry'
import { readBlocks, readLetters, type PdfFont, type Picture, type Steps } from './reading'
import type { Area, Field, Font, ImageAsset, PageBlock, PageSize, Point } from './types'

/** With `clear`, the page shows what is behind it. */
export type Hidden = { images: Area[]; fields: string[]; clear?: boolean }
export type Note = { source: Area; name: string; was: string; color: string }
export type OpenPdf = {
  id: string
  sizes: PageSize[]
  /** The fields of the PDF's form that can be filled in. */
  fields: Field[]
  /** A page as a picture, without the images in the places named as hidden and the form fields with these names. */
  render: (page: number, width: number, signal: AbortSignal, hidden?: Hidden) => Promise<Blob>
  blocks: (page: number) => Promise<PageBlock[]>
  /** Whether a page is a scan whose words were not read yet, and reading them, after which they are among its paragraphs. */
  isScan: (page: number) => Promise<boolean>
  readScan: (page: number) => Promise<void>
  /** Start reading a scan before it is asked for, one page at a time. */
  readAhead: (page: number) => void
  pictures: (page: number) => Promise<Picture[]>
  /** The comments that a page already has. */
  notes: (page: number) => Promise<Note[]>
  /** The places of the images and drawings that can be moved, the largest first. */
  images: (page: number) => Promise<Area[]>
  /** One of those images alone, as it shows on the page. */
  imageAt: (page: number, area: Area) => Promise<string>
  close: () => void
}

export async function openPdf(file: File | Blob): Promise<OpenPdf> {
  if (file instanceof File) {
    if (!file.name.toLowerCase().endsWith('.pdf')) throw new Error('Choose a .pdf file.')
    if (!file.size || file.size > 25 * 1024 * 1024) throw new Error('Choose a nonempty PDF up to 25 MB.')
  }
  const { getDocument, GlobalWorkerOptions, OPS } = await import('pdfjs-dist')
  GlobalWorkerOptions.workerSrc = new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url).toString()
  const task = getDocument({ data: await file.arrayBuffer(), fontExtraProperties: true })  // For the names and files of the fonts.
  try {
    const pdf = await task.promise
    if (await pdf.getPermissions()) throw Object.assign(new Error(), { name: 'PasswordException' })  // It opens, but its owner set a password against changes.
    const sizes = await Promise.all(Array.from({ length: pdf.numPages }, async (_, index) => {
      const { width, height } = (await pdf.getPage(index + 1)).getViewport({ scale: 1 })
      return { width, height }
    }))
    const fonts = new Map<string, PdfFont>(), loading = new Map<string, Promise<void>>(), faces: FontFace[] = [], pages = new Map<number, Promise<PageBlock[]>>(), pictures = new Map<number, Promise<Picture[]>>(), steps = new Map<number, Steps>()
    let closed = false
    const fields: Field[] = []
    for (let number = 1; number <= sizes.length && (number > 1 || await pdf.getFieldObjects()); number++) {
      const page = await pdf.getPage(number), view = page.getViewport({ scale: 1 }).transform
      for (const widget of await page.getAnnotations()) {
        const kind = widget.fieldType === 'Tx' ? 'text' : widget.fieldType === 'Ch' ? 'choice' : widget.checkBox ? 'check' : widget.radioButton && 'radio'
        const counted = kind === 'text' ? calculationOf(widget.actions) : {}
        if (widget.subtype !== 'Widget' || !kind || widget.readOnly && !counted.sum || widget.hidden || widget.password) continue
        const { fontName = '', fontSize = 0, fontColor } = widget.defaultAppearanceData ?? {}, value = Array.isArray(widget.fieldValue) ? widget.fieldValue[0] ?? '' : widget.fieldValue ?? ''
        const hex = (color?: ArrayLike<number> | null) => color ? `#${[...Array.from(color)].map(part => part.toString(16).padStart(2, '0')).join('')}` : null
        fields.push({ ...boxOf(widget.rect, view), ...counted, id: widget.id, page: number, name: widget.fieldName, kind, label: widget.alternativeText || widget.fieldName,
          value: kind === 'check' ? value === widget.exportValue : kind === 'radio' ? value === widget.buttonValue : String(value).replace(/\r\n?/g, '\n'),
          options: (widget.options ?? []).map((option: { exportValue: string; displayValue: string }) => ({ value: option.exportValue, label: option.displayValue })),
          lines: widget.multiLine === true, cells: widget.comb ? widget.maxLen : 0, limit: widget.maxLen || 10_000, font: fontStyle(fontName.replace(/^TiRo/, 'Times')).font, size: fontSize, color: hex(fontColor) ?? '#000000',
          align: (['left', 'center', 'right'] as const)[widget.textAlignment ?? 0] ?? 'left', fill: hex(widget.backgroundColor), border: hex(widget.borderColor), line: widget.borderColor ? widget.borderStyle?.width || 1 : 0 })
      }
    }
    async function letters(number: number) {
      const page = await pdf.getPage(number), list = await page.getOperatorList()
      await Promise.all([...new Set(list.argsArray.flatMap((args, index) => list.fnArray[index] === OPS.setFont ? [args[0] as string] : []))].map(id => { if (!loading.has(id)) loading.set(id, load(id)); return loading.get(id) }))
      async function load(id: string) {
        const font = await new Promise<{ name?: string; fallbackName?: string; data?: Uint8Array<ArrayBuffer>; isType3Font?: boolean; missingFile?: boolean; vertical?: boolean }>(resolve => { page.commonObjs.get(id, resolve); setTimeout(resolve, 3000, {}) })  // A broken font may never come.
        const family = `${task.docId}-${id}`
        let own: PdfFont['own'] = null
        if (font.data && !font.isType3Font && !font.missingFile && !font.vertical) {
          const face = new FontFace(family, font.data, { ascentOverride: '90%', descentOverride: '21%', lineGapOverride: '0%' })  // Lines stay evenly spaced when fonts are mixed.
          await face.load().then(() => { if (!closed) { document.fonts.add(face); faces.push(face); own = { family, letters: new Map() } } }, () => {})
        }
        fonts.set(id, { ...fontStyle(font.name ?? '', font.fallbackName), own })
      }
      const found = readLetters(OPS, list, page.getViewport({ scale: 1 }).transform, fonts)
      pictures.set(number, Promise.resolve(found.pictures)); steps.set(number, found.steps)
      return { ...found, links: (await page.getAnnotations()).flatMap(({ subtype, rect }: { subtype: string; rect: number[] }) => {
        if (subtype !== 'Link') return []
        const { x, y, width, height } = boxOf(rect, page.getViewport({ scale: 1 }).transform)
        return [{ left: x, right: x + width, top: y, bottom: y + height }]
      }) }
    }
    const picturesOf = (number: number) => pictures.get(number) ?? letters(number).then(found => found.pictures)
    const read = new Set<number>()  // The scans whose words were read.
    /** Pictures that cover most of a page with hardly any words are a scan. */
    const looksScanned = async (number: number) => {
      const { width, height } = sizes[number - 1], pictures = await picturesOf(number)
      return pictures.reduce((sum, { color, left, right, top, bottom }) => sum + (color ? 0 : Math.max(0, Math.min(right, width) - Math.max(left, 0)) * Math.max(0, Math.min(bottom, height) - Math.max(top, 0))), 0) > width * height * .6
    }
    const areaOf = ({ left, right, top, bottom }: Picture): Area => ({ x: left, y: top, width: right - left, height: bottom - top, angle: 0 })
    /** Tells the renderer which images and form fields to draw. It may draw several at once, which then count as several. */
    async function filter(number: number, { images: areas, fields: names }: Hidden, others: boolean) {
      const orders = new Set((await picturesOf(number)).filter(picture => picture.order !== undefined && areas.some(area => area.all ? holds(area, areaOf(picture)) : samePlace(areaOf(picture), area))).map(({ order }) => order))
      const wholes = areas.filter(({ all }) => all), { words, shapes } = steps.get(number)!, counted = { words: [] as number[], shapes: [] as number[] }
      const within_ = (points: Point[] = []) => wholes.some(area => points.filter(([x, y]) => holds(area, { x, y, width: 0, height: 0 })).length > points.length / 2)
      const whole = (points: Point[] = []) => points.length > 0 && wholes.some(area => points.every(([x, y]) => holds(area, { x, y, width: 0, height: 0 })))
      const starts: number[] = [], within: boolean[] = []  // How many images come before each step, and whether it draws a hidden field.
      const PAINT = new Set([OPS.shadingFill, OPS.paintSolidColorImageMask]), COUNTS = new Map<number, (args: unknown[]) => number>([
        [OPS.paintImageXObject, () => 1], [OPS.paintInlineImageXObject, () => 1], [OPS.paintImageMaskXObject, () => 1],
        [OPS.paintImageXObjectRepeat, args => (args[3] as ArrayLike<number>).length / 2], [OPS.paintImageMaskXObjectRepeat, args => (args[5] as ArrayLike<number>).length / 2],
        [OPS.paintInlineImageXObjectGroup, args => (args[1] as unknown[]).length], [OPS.paintImageMaskXObjectGroup, args => (args[0] as unknown[]).length]])
      return (index: number, { fnArray, argsArray }: { fnArray: number[]; argsArray: unknown[][] }) => {
        for (let at = starts.length; at <= index; at++) {
          within.push(fnArray[at] === OPS.beginAnnotation ? names.includes(argsArray[at][0] as string) : at > 0 && within[at - 1] && fnArray[at - 1] !== OPS.endAnnotation)
          counted.words.push(at ? counted.words[at - 1] + Number(fnArray[at - 1] === OPS.showText) : 0); counted.shapes.push(at ? counted.shapes[at - 1] + Number(fnArray[at - 1] === OPS.constructPath) : 0)
          starts.push(at ? starts[at - 1] + (COUNTS.get(fnArray[at - 1])?.(argsArray[at - 1]) ?? 0) : 0)
        }
        if (within[index]) return false
        if (COUNTS.has(fnArray[index])) return orders.has(starts[index]) !== others
        if (fnArray[index] === OPS.showText) return within_(words[counted.words[index]]) !== others
        if (fnArray[index] === OPS.constructPath && argsArray[index][0] !== OPS.endPath) return whole(shapes[counted.shapes[index]]) !== others
        return others || !PAINT.has(fnArray[index])
      }
    }
    const scans = new Map<number, ReturnType<typeof readScan>>()
    let reading = false
    const scanOf = (number: number) => {
      if (!scans.has(number)) { const found = readScan(file, number); scans.set(number, found); found.catch(() => scans.delete(number)) }
      return scans.get(number)!
    }
    const this_: OpenPdf = {
      id: task.docId, sizes, fields,
      close: () => { closed = true; faces.forEach(face => document.fonts.delete(face)); void task.destroy() },
      pictures: picturesOf,
      isScan: async number => !read.has(number) && (await this_.blocks(number)).length <= 3 && await looksScanned(number),
      async readScan(number) {
        const own = await this_.blocks(number), found = scanBlocks(await scanOf(number), sizes[number - 1])
        read.add(number)
        // Words that the PDF has as words are not taken from the picture as well.
        pages.set(number, Promise.resolve([...own, ...found.filter(({ area }) => !own.some(({ area: other }) => other.x < area.x + area.width && other.x + other.width > area.x && other.y < area.y + area.height && other.y + other.height > area.y))]))
      },
      readAhead(number) {
        if (reading || closed) return
        reading = true
        scanOf(number).catch(() => {}).finally(() => { reading = false })
      },
      async images(number) {
        if (read.has(number) || await this_.isScan(number)) return []  // The page itself.
        const all = (await picturesOf(number)).filter(({ order, left, right, top, bottom }) => order !== undefined && right - left > 6 && bottom - top > 6 && right > 2 && bottom > 2 && left < sizes[number - 1].width - 2 && top < sizes[number - 1].height - 2).map(areaOf)
        return [...all.filter((area, at) => !all.slice(0, at).some(other => samePlace(area, other))), ...drawings(await this_.blocks(number), await picturesOf(number), sizes[number - 1])].sort((a, b) => b.width * b.height - a.width * a.height)
      },
      async notes(number) {
        const page = await pdf.getPage(number)
        return (await page.getAnnotations()).flatMap(({ subtype, id, rect, contentsObj, color, inReplyTo }): Note[] => subtype !== 'Text' || inReplyTo ? [] : [{ source: boxOf(rect, page.getViewport({ scale: 1 }).transform), name: id, was: contentsObj?.str ?? '', color: color ? `#${[...color as ArrayLike<number> & Iterable<number>].map(part => part.toString(16).padStart(2, '0')).join('')}` : '#ffe45c' }])
      },
      async imageAt(number, area) {
        const page = await pdf.getPage(number), scale = Math.min(3, 1600 / Math.max(area.width, area.height)), canvas = document.createElement('canvas')
        canvas.width = Math.ceil(area.width * scale); canvas.height = Math.ceil(area.height * scale)
        await page.render({ canvas, canvasContext: canvas.getContext('2d')!, viewport: page.getViewport({ scale, offsetX: -area.x * scale, offsetY: -area.y * scale }), background: 'rgba(0,0,0,0)', operationsFilter: await filter(number, { images: [area], fields: [] }, false) }).promise
        return canvas.toDataURL()
      },
      async render(number, width, signal, hidden = { images: [], fields: [] }) {
        if (hidden.images.length || hidden.fields.length) await this_.blocks(number)  // Finds what is where.
        const page = await pdf.getPage(number)
        const size = sizes[number - 1]
        const viewport = page.getViewport({ scale: Math.min(width / size.width, width * 4 / 3 / size.height) })
        const canvas = document.createElement('canvas')
        canvas.width = Math.ceil(viewport.width)
        canvas.height = Math.ceil(viewport.height)
        signal.throwIfAborted()
        const drawing = page.render({ canvas, canvasContext: canvas.getContext('2d')!, viewport, ...(hidden.clear && { background: 'rgba(0,0,0,0)' }), ...((hidden.images.length || hidden.fields.length) && { operationsFilter: await filter(number, hidden, true) }) })
        const stop = () => drawing.cancel()
        signal.addEventListener('abort', stop)
        await drawing.promise.finally(() => signal.removeEventListener('abort', stop))
        return await new Promise<Blob>((resolve, reject) => canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('This page could not be shown.')), 'image/png'))
      },
      blocks(number) {
        // The first time, every page is read in the background, to learn which letters each font has.
        if (!pages.size) void (async () => { for (let next = 1; next <= Math.min(pdf.numPages, 200) && !closed; next++) await letters(next).catch(() => {}) })()
        if (!pages.has(number)) pages.set(number, letters(number).then(({ letters: found, pictures, links }) => pageBlocks(readBlocks(found, fonts, sizes[number - 1], pictures, links), pictures, sizes[number - 1])))
        return pages.get(number)!
      },
    }
    return this_
  } catch (caught) {
    void task.destroy()
    if (caught instanceof Error && caught.name === 'PasswordException') throw new Error('This PDF is password protected. Choose an unlocked PDF.')
    throw new Error('This PDF could not be opened. Choose a readable PDF.')
  }
}

/** A rectangle of the PDF, as it shows on the page. */
function boxOf(rect: number[], [a, b, c, d, e, f]: number[]): Area {
  const xs = [0, 2].map(at => rect[at] * a + rect[at + 1] * c + e), ys = [0, 2].map(at => rect[at] * b + rect[at + 1] * d + f)
  return { x: Math.min(...xs), y: Math.min(...ys), width: Math.abs(xs[0] - xs[1]), height: Math.abs(ys[0] - ys[1]), angle: 0 }
}
export const samePlace = (a: Area, b: Area) => Math.max(Math.abs(a.x - b.x), Math.abs(a.y - b.y), Math.abs(a.width - b.width), Math.abs(a.height - b.height)) < .5

/** Fonts of many PDFs that this computer may have too. The backend knows their files (backend/app/features/edit_pdf/fonts.py). */
const FACES: [RegExp, string][] = [[/^calibri/i, 'calibri'], [/^cambria(?!math)/i, 'cambria'], [/^georgia/i, 'georgia'], [/^verdana/i, 'verdana'], [/^tahoma/i, 'tahoma'], [/^trebuchet/i, 'trebuchet'], [/^segoeui(?!symbol|emoji|historic)/i, 'segoe'], [/^candara/i, 'candara'], [/^constantia/i, 'constantia'], [/^corbel/i, 'corbel'], [/^garamond/i, 'garamond'], [/^bookmanoldstyle/i, 'bookman']]
function fontStyle(name: string, family?: string): { face?: string; font: Font; bold: boolean; italic: boolean } {
  const plain = name.replace(/^[A-Z]{6}\+/, '').replace(/[\s_]/g, '')
  return {
    face: /light|semi|condensed|narrow|black/i.test(plain) ? undefined : FACES.find(([known]) => known.test(plain))?.[1],
    font: /cour|mono|consol/i.test(name) || family === 'monospace' ? 'courier' : family === 'serif' || /times|georgia|garamond|cambria|palat|book|arabic/i.test(name) ? 'times' : 'helvetica',
    bold: /bold|black|heavy|demi/i.test(name), italic: /ital|obli/i.test(name),
  }
}

/** The page behind a line and the color of its words, read from the picture of the page. */
export async function lineColors(image: Blob, size: PageSize, { x, y, width, height, angle }: Area): Promise<{ paper: string; color: string }> {
  const picture = await createImageBitmap(image), scale = picture.width / size.width
  const turn = angle * Math.PI / 180, wide = (Math.abs(width * Math.cos(turn)) + Math.abs(height * Math.sin(turn))) * scale, tall = (Math.abs(width * Math.sin(turn)) + Math.abs(height * Math.cos(turn))) * scale
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(wide)); canvas.height = Math.max(1, Math.round(tall))
  const context = canvas.getContext('2d')!
  context.fillStyle = '#fff'; context.fillRect(0, 0, canvas.width, canvas.height)
  context.drawImage(picture, wide / 2 - (x + width / 2) * scale, tall / 2 - (y + height / 2) * scale)
  picture.close()
  const { data } = context.getImageData(0, 0, canvas.width, canvas.height), counts = new Map<number, number>()
  for (let at = 0; at < data.length; at += 4) { const color = data[at] << 16 | data[at + 1] << 8 | data[at + 2]; counts.set(color, (counts.get(color) ?? 0) + 1) }
  const colors = [...counts].sort((a, b) => b[1] - a[1]), paper = colors[0][0]
  const away = (color: number) => Math.hypot((color >> 16) - (paper >> 16), (color >> 8 & 255) - (paper >> 8 & 255), (color & 255) - (paper & 255))
  const color = colors.reduce((best, [next, count]) => count > 2 && away(next) > away(best) ? next : best, paper)
  const hex = (value: number) => `#${value.toString(16).padStart(6, '0')}`
  return { paper: hex(paper), color: color === paper ? '#000000' : hex(color) }
}

/** A picture of a page, drawn once it is near the part being looked at. */
export function usePageImage(holder: RefObject<HTMLElement | null>, doc: OpenPdf, page: number, width: number, keep = false, hidden: Hidden = { images: [], fields: [] }) {
  const without = JSON.stringify(hidden), url = useRef('')
  const [image, setImage] = useState<{ blob: Blob; url: string } | null>(null)
  const [near, setNear] = useState(false)
  const [failed, setFailed] = useState(false)
  function show(blob: Blob | null) {
    URL.revokeObjectURL(url.current)
    url.current = blob ? URL.createObjectURL(blob) : ''
    setImage(blob && { blob, url: url.current })
  }
  useEffect(() => {
    let work: AbortController | null = null
    const watcher = new IntersectionObserver(entries => {
      const close = entries[entries.length - 1].isIntersecting
      setNear(close)
      if (!close) { if (!keep || !url.current) { work?.abort(); work = null; show(null) } return }
      if (work) return
      const mine = work = new AbortController()
      setFailed(false)
      doc.render(page, width, mine.signal, JSON.parse(without) as Hidden).then(blob => { if (!mine.signal.aborted) show(blob) }, () => { if (!mine.signal.aborted) setFailed(true) })
    }, { root: holder.current!.closest('[data-scroller]'), rootMargin: '60%' })
    watcher.observe(holder.current!)
    return () => { watcher.disconnect(); work?.abort() }  // The picture stays until the next one is there.
  }, [holder, doc, page, width, keep, without])
  useEffect(() => () => { URL.revokeObjectURL(url.current) }, [])
  return { image, near, failed }
}

export async function readImage(file: File): Promise<ImageAsset> {
  if (!['image/png', 'image/jpeg'].includes(file.type) || file.size > 10 * 1024 * 1024) throw new Error('Choose a PNG or JPG image up to 10 MB.')
  const image = await createImageBitmap(file, { imageOrientation: 'from-image' }).catch(() => { throw new Error('This image could not be opened. Choose another PNG or JPG.') })
  try {
    if (image.width * image.height > 25_000_000) throw new Error('Choose an image below 25 megapixels.')
    // The page shows a smaller copy; the PDF gets the file itself.
    const scale = Math.min(1, 1600 / Math.max(image.width, image.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(image.width * scale))
    canvas.height = Math.max(1, Math.round(image.height * scale))
    canvas.getContext('2d')!.drawImage(image, 0, 0, canvas.width, canvas.height)
    return { file, url: canvas.toDataURL(file.type), width: image.width, height: image.height }
  } finally { image.close() }
}
