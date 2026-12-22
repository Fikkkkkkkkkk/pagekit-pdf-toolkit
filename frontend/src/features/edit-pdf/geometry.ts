import { shownNumber } from './calculate'
import { isRightToLeft, isTab, readBlocks, type Block, type Letter, type PdfFont, type Picture, type Row } from './reading'
import type { Area, Below, BoxItem, FieldItem, Font, ImageItem, Item, PageBlock, PageSize, Point, Run, TextItem } from './types'

export const LINE_HEIGHT = 1.2
/** From the top of a line to its baseline, in parts of the text's size. */
const baseline = (leading: number) => leading / 2 + .35
// The backend draws with these same numbers (backend/app/features/edit_pdf/processing.py).
export const UNDERLINE = 0.12
export const UNDERLINE_WIDTH = 0.06
export const STRIKE = -0.27
export const MARKER = [-0.9, 1.15]  // Its top and height.

export const FONT_STACKS: Record<Font, string> = {
  helvetica: `Arial, Helvetica, "Liberation Sans", sans-serif`,
  times: `"Times New Roman", Times, "Liberation Serif", serif`,
  courier: `"Courier New", Courier, "Liberation Mono", monospace`,
}
export type Handle = 'nw' | 'ne' | 'se' | 'sw' | 'turn' | 'start' | 'end'

const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value))
export const isBox = (item: Item): item is BoxItem => 'width' in item

function turn([x, y]: Point, degrees: number): Point {
  const angle = degrees * Math.PI / 180
  return [x * Math.cos(angle) - y * Math.sin(angle), x * Math.sin(angle) + y * Math.cos(angle)]
}
const middle = (item: BoxItem): Point => [item.x + item.width / 2, item.y + item.height / 2]
/** A point of the box, from -1 to 1 each way, where it shows on the page. */
function spot(item: BoxItem, across: number, down: number, above = 0): Point {
  const [x, y] = turn([across * item.width / 2, down * item.height / 2 - above], item.angle)
  const [centerX, centerY] = middle(item)
  return [centerX + x, centerY + y]
}
/** Give the box a new size while one of its corners stays where it is. */
function resized<T extends BoxItem>(item: T, width: number, height: number, across: number, down: number): T {
  const [fixedX, fixedY] = spot(item, across, down)
  const [x, y] = turn([-across * width / 2, -down * height / 2], item.angle)
  return { ...item, width, height, x: fixedX + x - width / 2, y: fixedY + y - height / 2 }
}

const CORNERS = { nw: [-1, -1], ne: [1, -1], se: [1, 1], sw: [-1, 1] } as const

export function handles(item: Item, reach: number): [Handle, Point][] {
  if (!isBox(item)) return item.type === 'pen' ? [] : [['start', item.points[0]], ['end', item.points[1]]]
  if (item.type === 'note') return []
  const corners = (Object.keys(CORNERS) as (keyof typeof CORNERS)[]).map(name => [name, spot(item, CORNERS[name][0], CORNERS[name][1])] as [Handle, Point])
  return [...corners, ['turn', spot(item, 0, -1, reach)]]
}

export function dragHandle(item: Item, handle: Handle, point: Point): Item {
  if (!isBox(item)) return { ...item, points: handle === 'start' ? [point, item.points[1]] : [item.points[0], point] }
  if (handle === 'turn') {
    const [x, y] = middle(item)
    const angle = Math.round(Math.atan2(point[1] - y, point[0] - x) * 180 / Math.PI + 90)
    const straight = Math.round(angle / 45) * 45
    return { ...item, angle: normalAngle(Math.abs(angle - straight) <= 3 ? straight : angle) }
  }
  const [across, down] = CORNERS[handle as keyof typeof CORNERS]
  const [fixedX, fixedY] = spot(item, -across, -down)
  const [x, y] = turn([point[0] - fixedX, point[1] - fixedY], -item.angle)
  const width = Math.max(4, x * across), height = Math.max(4, y * down)
  if (item.type !== 'text' && item.type !== 'image') return resized(item, width, height, -across, -down)
  const scale = Math.max(width / item.width, height / item.height)
  if (item.type === 'image') return resized(item, item.width * scale, item.height * scale, -across, -down)
  const size = clamp(Math.round(item.size * scale * 2) / 2, 4, 300)
  const { width: textWidth, height: textHeight } = fitText({ ...item, size, width: item.width * size / item.size })
  return resized({ ...item, size }, textWidth, textHeight, -across, -down)
}
export const normalAngle = (angle: number) => ((angle + 180) % 360 + 360) % 360 - 180

/** Move an item, keeping its middle on the page so that it can always be reached. */
export function moved<T extends Item>(item: T, dx: number, dy: number, page: PageSize): T {
  const [x, y, width, height] = bounds(item)
  const right = clamp(dx, -(x + width / 2), page.width - (x + width / 2)), down = clamp(dy, -(y + height / 2), page.height - (y + height / 2))
  return isBox(item) ? { ...item, x: item.x + right, y: item.y + down } : { ...item, points: item.points.map(([a, b]) => [a + right, b + down] as Point) }
}

/** Left, top, width, and height, before any turn. */
export function bounds(item: Item): [number, number, number, number] {
  if (isBox(item)) return [item.x, item.y, item.width, item.height]
  const xs = item.points.map(point => point[0]), ys = item.points.map(point => point[1])
  const left = Math.min(...xs), top = Math.min(...ys)
  return [left, top, Math.max(...xs) - left, Math.max(...ys) - top]
}

/** A picture of the PDF that was only selected so far. The page itself still shows it. */
export const untouched = (item: Item) => item.type === 'note' ? item.source !== undefined && !item.gone && item.text === item.was : item.type === 'image' && item.source !== undefined && !item.gone && !item.copy && item.x === item.source.x && item.y === item.home && item.width === item.source.width && item.height === item.source.height && !item.angle && item.opacity === 1 && !item.behind
/** Whether an item is a change to the PDF: comments without words are not. */
export const counts = (item: Item) => !untouched(item) && (item.type !== 'note' || item.gone === true || item.text.trim() !== '')
/** Whether an item only marks what was deleted from the PDF. */
export const isDeleted = (item?: Item) => item?.type === 'text' ? !wordsOf(item) : (item?.type === 'image' || item?.type === 'note') && item.gone === true
export const wordsOf = (item: TextItem) => item.runs.map(run => run.text).join('')
const COMMON = /[\n\x20-\x7e\xa0-\u024f\u02c6\u02dc\u0300-\u036f\u0384-\u052f\u0591-\u05f4\u0600-\u06ff\u0750-\u077f\u1e00-\u1eff\u200c-\u200f\u2010-\u2044\u20a0-\u20bf\u2122\ufb50-\ufdff\ufe70-\ufefc]/
/** Letters that come from a font of their own, whatever font is chosen. Lines may break between them (not between signs). */
const OWN_FONTS = { chinese: /[\u3000-\u312d\u3190-\u31b7\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufa0d\ufe30-\ufe4f\uff00-\uffef]/, korean: /[\u3131-\u318e\uac00-\ud7a3]/, sign: /[\u2045-\u214f\u2153-\u2188\u2190-\u2bff]/ }
const KIND_FONTS = { chinese: '"Microsoft YaHei"', korean: '"Malgun Gothic"', sign: '"Segoe UI Symbol"', emoji: '"Segoe UI Emoji"', joined: '"Nirmala UI", "Leelawadee UI", "Myanmar Text"' }
/** As the backend's fonts.py. */
const FACE_FONTS: Record<string, string> = { calibri: 'Calibri', cambria: 'Cambria', georgia: 'Georgia', verdana: 'Verdana', tahoma: 'Tahoma', trebuchet: '"Trebuchet MS"', segoe: '"Segoe UI"', candara: 'Candara', constantia: 'Constantia', corbel: 'Corbel', garamond: 'Garamond', bookman: '"Bookman Old Style"' }
/** Scripts whose letters are put together in ways that only the browser knows. Their words go into the PDF as pictures, with the letters unseen beside them for searching. */
const JOINED = /[\u0900-\u109f\u1780-\u17ff\u1cd0-\u1cff\ua8e0-\ua8ff\ua980-\ua9df\uaa60-\uaa7f]/
export const isPicture = (piece: Piece) => piece.run.kind === 'emoji' || piece.run.kind === 'joined' && piece.text.trim() !== ''
const segments = new Intl.Segmenter(undefined, { granularity: 'word' })
const EMOJI = /\p{Emoji_Presentation}|\p{Emoji}\ufe0f|\p{Regional_Indicator}/u
const splitter = new Intl.Segmenter(undefined, { granularity: 'grapheme' })
/** Letters as they are seen: an emoji may be made of several characters. */
const graphemes = (text: string) => [...splitter.segment(text)].map(({ segment }) => segment)
const kindOf = (letter: string) => EMOJI.test(letter) ? 'emoji' : JOINED.test(letter) ? 'joined' : (Object.keys(OWN_FONTS) as (keyof typeof OWN_FONTS)[]).find(kind => OWN_FONTS[kind].test(letter))
/** A run in parts that one font each can show. */
function byFont(run: Run): Run[] {
  if (!JOINED.test(run.text) && [...run.text].every(letter => run.own?.letters.has(letter) || COMMON.test(letter))) {
    if (!run.own || run.face || usesOwn(run) || RIGHT_TO_LEFT.test(run.text)) return [run]
    // Only the words that the PDF's own font lacks a letter for get another font.
    const parts: Run[] = []
    for (const text of run.text.match(/\s*\S+|\s+/g) ?? []) {
      const last = parts[parts.length - 1], next = { ...run, text }
      if (last && usesOwn(last) === usesOwn(next)) last.text += text; else parts.push(next)
    }
    return parts
  }
  const parts: Run[] = []
  for (const letter of graphemes(run.text)) {
    const last = parts[parts.length - 1], kind = run.own?.letters.has(letter) && !JOINED.test(letter) ? undefined : letter === ' ' && last?.kind !== 'emoji' ? last?.kind : kindOf(letter)
    if (last && last.kind === kind && kind !== 'emoji') last.text += letter
    else parts.push({ ...run, text: letter, kind, ...(kind && { own: undefined, italic: false }) })
  }
  return parts
}
const RIGHT_TO_LEFT = /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]/
/** Whether the PDF's own font has the letters of these words, but for those that have a font of their own. Arabic letters change shape as they join, which a font made for one PDF cannot do. */
export const usesOwn = ({ own, text }: Run) => own !== undefined && !RIGHT_TO_LEFT.test(text) && !JOINED.test(text) && [...text].every(letter => /[\s\u200e\u200f]/.test(letter) || own.letters.has(letter) || !COMMON.test(letter))
/** The CSS font of words. Arabic has no italics; its letters stay upright in the PDF too. */
export function look(run: Run) {
  const own = usesOwn(run)
  return { fontFamily: `${own ? `"${run.own!.family}", ` : run.kind ? `${KIND_FONTS[run.kind]}, ` : run.face ? `${FACE_FONTS[run.face]}, ` : ''}${FONT_STACKS[run.font]}`, fontWeight: !own && run.bold ? 700 : 400, fontStyle: !own && run.italic && !/[\u0600-\u08ff\ufb50-\ufdff\ufe70-\ufeff]/.test(run.text) ? 'italic' as const : 'normal' as const }
}

let ruler: CanvasRenderingContext2D | null = null
function widthOf(run: Run, text: string): number {
  ruler ??= document.createElement('canvas').getContext('2d')!
  const { fontFamily, fontWeight, fontStyle } = look(run)
  // Measured large, because small sizes are rounded to whole pixels.
  ruler.font = `${fontStyle} ${fontWeight} 100px ${fontFamily}`
  ruler.fontKerning = 'none'
  return (ruler.measureText(text).width / 100 + (run.spacing ?? 0) * [...text].length) * run.size
}

/** Spaces that get wider when a line is stretched; browsers widen the ones that do not break as well. */
const gaps = (text: string, run: Run) => isTab(run) ? 0 : text.match(/[ \xa0]/g)?.length ?? 0
/** Words of one style on one line: the left end of their baseline from the top left of the item, their width, and the extra room in each space. */
export type Piece = { run: Run; text: string; x: number; y: number; width: number; space: number; rightToLeft: boolean }
/** The pieces of a line from left to right. Neighbours that read against the line's direction go the other way round. */
function asSeen(pieces: Piece[], rightToLeft: boolean): Piece[] {
  const sides = pieces.map(({ text }) => { const right = /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]/.test(text), left = /[A-Za-z\u00c0-\u024f\u0370-\u052f]/.test(text); return right === left ? null : right })
  const against = (at: number) => sides[at] === !rightToLeft, seen: Piece[] = []
  for (let at = 0; at < pieces.length; at++) {
    let end = at
    if (against(at)) for (let next = at + 1; next < pieces.length && (against(next) || sides[next] === null && !/[\p{L}]/u.test(pieces[next].text)); next++) if (against(next)) end = next
    if (end === at) { seen.push(pieces[at]); continue }
    const group = pieces.slice(at, end + 1).map(piece => ({ ...piece, rightToLeft: !rightToLeft })), last = group[group.length - 1], [blank] = last.text.match(/ *$/)!
    if (blank) last.text = last.text.slice(0, -blank.length)
    const wide = blank ? (widthOf(last.run, blank) + gaps(blank, last.run) * last.space) : 0
    last.width -= wide
    seen.push(...group.reverse())
    if (blank) seen.push({ ...last, text: blank, width: wide, rightToLeft })
    at = end
  }
  return rightToLeft ? seen.reverse() : seen
}
export function layout(item: TextItem): { pieces: Piece[]; width: number; height: number } {
  type Part = { run: Run; text: string; width: number }
  type Token = { blank: boolean; width: number; parts: Part[] }
  type Line = { tokens: Token[]; room: number; last: boolean; rightToLeft: boolean }
  const lines: Line[] = [], paragraphs: { run: Run; text: string }[][] = [[]]
  for (const run of item.runs.flatMap(byFont)) run.text.split('\n').forEach((text, index) => { if (index) paragraphs.push([]); if (text) paragraphs[paragraphs.length - 1].push({ run, text }) })
  for (const parts of paragraphs) {
    let breaks = false  // After a Chinese or Korean letter, a new line may start.
    const tokens: Token[] = [], rightToLeft = isRightToLeft(parts.map(part => part.text).join(''))
    for (const { run, text } of parts) for (const bit of text.match(/ +|[\u3040-\u312d\u3131-\u318e\u3400-\u9fff\uac00-\ud7a3\uf900-\ufa0d][^ \w\u3005-\u3007\u3040-\u312d\u3131-\u318e\u3400-\u9fff\uac00-\ud7a3\uf900-\ufa0d]*|[^ \u3040-\u312d\u3131-\u318e\u3400-\u9fff\uac00-\ud7a3\uf900-\ufa0d]+/g)!) {
      // Thai and its neighbours have no spaces between words.
      if (/[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff]/.test(bit)) { [...segments.segment(bit)].forEach(({ segment, isWordLike }, at) => { const width = widthOf(run, segment); if (!at && !tokens[tokens.length - 1]?.blank && tokens.length || at && !isWordLike) { const token = tokens[tokens.length - 1]; token.width += width; token.parts.push({ run, text: segment, width }) } else tokens.push({ blank: false, width, parts: [{ run, text: segment, width }] }) }); breaks = false; continue }
      const blank = bit[0] === ' ', width = widthOf(run, bit), wide = /^[\u3040-\u9fff\uac00-\ud7a3\uf900-\ufa0d]/.test(bit), starts = wide || breaks && /^[\p{L}\p{N}]/u.test(bit)
      breaks = wide
      if (tokens[tokens.length - 1]?.blank !== blank || starts) tokens.push({ blank, width: 0, parts: [] })
      const token = tokens[tokens.length - 1]
      token.width += width; token.parts.push({ run, text: bit, width })
    }
    const start = (indent: number) => { const line: Line = { tokens: [], room: item.width / item.size - indent, last: false, rightToLeft }; lines.push(line); used = 0; return line }
    let used = 0, line = start(item.indent)
    for (const token of tokens) {
      if (item.wrap && !token.blank && line.tokens.length && used + token.width > line.room * 1.01) {
        if (line.tokens[line.tokens.length - 1].blank) line.tokens.pop()
        line = start(0)
      }
      line.tokens.push(token); used += token.width
    }
    line.last = true
  }
  const natural = lines.map(line => line.tokens.reduce((sum, token) => sum + token.width, 0)), widest = Math.max(...natural), pieces: Piece[] = []
  lines.forEach(({ tokens, room, last, rightToLeft }, index) => {
    const spaces = tokens.reduce((sum, token) => sum + token.parts.reduce((count, part) => count + gaps(part.text, part.run), 0), 0)
    const spare = (item.wrap ? room : widest) - natural[index]
    const space = item.align === 'justify' && !last && spaces ? spare / spaces : 0
    const align = item.align !== 'justify' ? item.align : rightToLeft ? 'right' : 'left'
    const onLine: Piece[] = []
    for (const { run, text, width } of tokens.flatMap(token => token.parts)) {
      const before = onLine[onLine.length - 1], full = width + gaps(text, run) * space
      if (before?.run === run && !(space && run.kind === 'joined')) { before.text += text; before.width += full }
      else onLine.push({ run, text, width: full, x: 0, y: index * item.leading + baseline(item.leading) - run.rise, space, rightToLeft })
    }
    let x = (rightToLeft ? 0 : (item.wrap ? item.width / item.size : widest) - (item.wrap ? room : widest)) + (space ? 0 : { left: 0, center: .5, right: 1 }[align] * spare)
    for (const piece of asSeen(onLine, rightToLeft)) { piece.x = x; x += piece.width; pieces.push(piece) }
  })
  const { size } = item
  return { pieces: pieces.map(piece => ({ ...piece, x: piece.x * size, y: piece.y * size, width: piece.width * size })), width: item.wrap ? item.width : Math.max(size / 2, widest * size), height: lines.length * item.leading * size }
}
/** The words of a filled in field, where they show in it. */
export function fieldText({ field, value, page }: FieldItem): { item: TextItem; pieces: Piece[] } {
  const words = field.kind === 'choice' ? field.options.find(option => option.value === value)?.label ?? String(value) : field.kind === 'check' ? (value ? '\u2713' : '') : field.kind === 'radio' ? (value ? '\u25cf' : '') : shownNumber(String(value), field), marked = typeof value === 'boolean'
  const pad = field.lines || !marked ? 2 + field.line : 0, width = Math.max(1, field.width - 2 * pad), room = Math.max(1, field.height - (field.lines ? 2 * pad : 0))
  const run: Run = { text: words, font: field.font, bold: false, italic: false, size: 1, rise: 0, color: field.color }
  let size = field.size || (field.lines ? 12 : Math.min(marked ? 100 : 14, field.height * (marked ? .8 : .7)))
  const make = (): TextItem => ({ id: 0, page, type: 'text', opacity: 1, runs: [run], size, leading: LINE_HEIGHT, indent: 0, wrap: field.lines, align: marked ? 'center' : field.align, background: null, x: field.x + pad, y: field.y + pad, width, height: room, angle: 0 })
  // Without a size of its own, the text gets smaller until it fits.
  if (!field.size) while (size > 4 && (({ width: wide, height }) => field.lines ? height > room : wide > width + 1)(layout(make()))) size *= .95
  const cell = field.width / field.cells
  if (field.cells) size = Math.min(size, cell * .85 / Math.max(.1, ...graphemes(words).map(letter => widthOf(run, letter))))
  const item = make(), { pieces, width: wide, height } = layout(item)
  if (field.cells) return { item: { ...item, x: field.x, y: field.y, width: field.width, height: field.height }, pieces: graphemes(words).slice(0, field.cells).map((text, at) => { const each = widthOf(run, text) * size; return { run: { ...run, text }, text, x: cell * at + (cell - each) / 2, y: field.height / 2 + size * .35, width: each, space: 0, rightToLeft: false } }) }
  return { item: field.lines ? item : { ...item, y: field.y + (field.height - height) / 2, x: item.x + (width - wide) * { left: 0, center: .5, right: 1, justify: 0 }[item.align] }, pieces }
}
type ScanLine = { size: number; bold: boolean; font: Font; base: number; words: { text: string; left: number; right: number; paper: string; color: string }[] }
/** What the backend read in a scan, as paragraphs that can be changed like those of any page. */
export function scanBlocks({ width, lines, rules }: { width: number; lines: ScanLine[]; rules: number[][] }, page: PageSize): PageBlock[] {
  const scale = page.width / width, letters: Letter[] = [], fonts = new Map<string, PdfFont>()
  const drawn = rules.map(([left, top, right, bottom]): Picture => ({ left: left * scale, right: right * scale, top: top * scale, bottom: bottom * scale, color: '#000000' }))
  for (const { size, bold, font, base, words } of lines) {
    const run: Run = { text: '', font, bold, italic: false, size: 1, rise: 0, color: '' }, id = `${font} ${bold}`
    fonts.set(id, { font, bold, italic: false, own: null })
    const place = (text: string, left: number, wide: number, color: string) => letters.push({ text, x: left * scale, y: base * scale, width: wide * scale, size: size * scale, angle: 0, font: id, color })
    words.forEach(({ text, left, right, color }, at) => {
      const each = graphemes(text), widths = each.map(letter => widthOf(run, letter)), share = (right - left) / (widths.reduce((sum, wide) => sum + wide, 0) || 1), rightward = isRightToLeft(text)
      let x = left
      for (const index of rightward ? [...each.keys()].reverse() : each.keys()) { place(each[index], x, widths[index] * share, color); x += widths[index] * share }
      if (words[at + 1]) place(' ', right, words[at + 1].left - right, color)
    })
  }
  const paperAt = (x: number, y: number) => lines.reduce((best, line) => { const away = Math.abs(line.base * scale - y) + Math.max(0, line.words[0].left * scale - x - 2, x - line.words[line.words.length - 1].right * scale); return away < best.away ? { away, paper: line.words[0].paper } : best }, { away: Infinity, paper: '#ffffff' }).paper
  const blocks = readBlocks(letters, fonts, page, drawn)
  return pageBlocks(blocks, drawn, page).map((block, at) => ({ ...block, replaces: { ...block.replaces, scan: true, paper: paperAt(blocks[at].rows[0].left, blocks[at].rows[0].base) } }))
}
/** Fit a text's box to its words, keeping the top left corner in place. */
export function fitText(item: TextItem): TextItem {
  const { width, height } = layout(item)
  return resized(item, width, height, -1, -1)
}
/** The same runs with new words: what was typed takes the style of the words before it. */
export function retyped(runs: Run[], text: string): Run[] {
  const before = runs.map(run => run.text).join('')
  let start = 0, end = 0
  while (start < Math.min(before.length, text.length) && before[start] === text[start]) start++
  while (end < Math.min(before.length, text.length) - start && before[before.length - 1 - end] === text[text.length - 1 - end]) end++
  if (/[\ud800-\udbff]/.test(before[start - 1] ?? '')) start--  // Emoji are two characters, which stay together.
  if (/[\udc00-\udfff]/.test(before[before.length - end] ?? '')) end--
  const typed = text.slice(start, text.length - end)
  let at = 0, placed = false  // Nothing is typed into the room after a bullet: it goes to the words behind it.
  const next = runs.map((run, index) => {
    const from = at, to = at += run.text.length, here = !placed && (start > from && start <= to && !(start === to && isTab(run) && runs[index + 1]) || start === 0 && index === 0 || start === from && isTab(runs[index - 1]))
    placed ||= here
    return { ...run, text: run.text.slice(0, Math.max(0, start - from)) + (here ? typed : '') + run.text.slice(Math.max(0, Math.min(run.text.length, before.length - end - from))) }
  }).filter(run => run.text)
  return next.length ? next : [{ ...runs[0], text: '' }]
}

/** The same runs with another style for the words between two places. */
export function restyled(runs: Run[], from: number, to: number, change: (run: Run) => Run): Run[] {
  let at = 0
  return runs.flatMap(run => {
    const start = Math.max(0, from - at), end = Math.min(run.text.length, to - at)
    at += run.text.length
    return start >= end ? [run] : [{ ...run, text: run.text.slice(0, start) }, change({ ...run, text: run.text.slice(start, end) }), { ...run, text: run.text.slice(end) }].filter(part => part.text)
  })
}
/** Where a box is that lies between two heights along a baseline, turned as the baseline is. */
function areaOf(left: number, right: number, base: number, above: number, under: number, angle: number): Area {
  const [x, y] = turn([(left + right) / 2, base + (under - above) / 2], angle), width = right - left, height = above + under
  return { x: x - width / 2, y: y - height / 2, width, height, angle }
}
/** The paragraphs of a page as texts of ours, as close to them as our fonts allow. */
export function pageBlocks(blocks: Block[], pictures: Picture[], page: PageSize): PageBlock[] {
  return blocks.map(block => {
    const { rows, size, leading, align, angle } = block, first = rows[0], text = block.runs.map(run => run.text).join('')
    const left = Math.min(...rows.map(row => row.left)), right = Math.max(...rows.map(row => row.right)), middle = (left + right) / 2, reach = Math.min(middle - block.near, block.far - middle)
    const [from, to] = rows.length > 1 ? [left + (block.indent < 0 ? -block.indent * size : 0) * (isRightToLeft(text) ? 0 : 1), right] : align === 'center' ? [middle - reach, middle + reach] : align === 'right' ? [Math.min(left, block.near), right] : [left - block.indent * size, Math.max(right, block.far)]
    // Another font is made a little larger or smaller, to be as wide as the original.
    const runs = block.runs.map((run, index) => {
      if (isTab(run)) return { ...run, spacing: run.spacing! - widthOf({ ...run, spacing: 0 }, run.text) }
      const width = usesOwn(run) ? 0 : widthOf({ ...run, spacing: 0 }, run.text.replace(/\s/g, ''))
      return width ? { ...run, size: run.size * clamp(block.widths[index] / width, .8, 1.15) } : run
    })
    const height = rows.length * leading * size, up = baseline(leading) * size, half = size * .1
    const item: PageBlock['item'] = { type: 'text', opacity: 1, runs, size, leading, indent: block.indent, wrap: true, align, background: null, ...areaOf(from, to, first.base, up, height - up, angle) }
    // Letters set closer together than their font says would need more lines than there were.
    for (let tries = 0; tries < 8 && layout({ ...item, id: 0, page: 0 }).height > height + 1; tries++) item.runs = item.runs.map(run => ({ ...run, size: run.size * .98 }))
    return {
      item,
      replaces: { boxes: rows.map(row => areaOf(row.left - half, row.right + half, row.base, size * .8, size * .25, angle)), marks: block.marks.map(({ left, right, top, bottom }) => ({ x: left, y: top, width: right - left, height: bottom - top, angle: 0 })), links: block.links, height, text, below: angle ? [] : below(block, blocks, pictures, page) },
      area: areaOf(left, right, first.base, size * .8, rows[rows.length - 1].base - first.base + size * .25, angle),
    }
  })
}
type Extent = { top: number; bottom: number }
export const holds = (area: Area, inner: { x: number; y: number; width: number; height: number }) => inner.x >= area.x - .1 && inner.y >= area.y - .1 && inner.x + inner.width <= area.x + area.width + .1 && inner.y + inner.height <= area.y + area.height + .1
/** Shapes that touch, with everything within them: charts, diagrams, and tables. */
export function drawings(blocks: PageBlock[], pictures: Picture[], page: PageSize): Area[] {
  const marks = blocks.flatMap(({ replaces }) => replaces.marks)
  const shapes = pictures.filter(({ color, left, right, top, bottom }) => color && (right - left) * (bottom - top) < page.width * page.height * .5 && right > 0 && bottom > 0 && left < page.width && top < page.height && !marks.some(({ x, y, width, height }) => Math.abs(x - left) + Math.abs(y - top) + Math.abs(x + width - right) + Math.abs(y + height - bottom) < 1)).sort((a, b) => a.left - b.left)
  const groups: { left: number; right: number; top: number; bottom: number }[] = []
  for (const { left, right, top, bottom } of shapes) {
    const next = { left, right, top, bottom }
    // Joining two groups may make them reach a third.
    for (let at = groups.length - 1; at >= 0; at--) {
      const group = groups[at]
      if (group.left > next.right + 3 || group.right < next.left - 3 || group.top > next.bottom + 3 || group.bottom < next.top - 3) continue
      Object.assign(next, { left: Math.min(group.left, next.left), right: Math.max(group.right, next.right), top: Math.min(group.top, next.top), bottom: Math.max(group.bottom, next.bottom) })
      groups.splice(at, 1); at = groups.length
    }
    groups.push(next)
  }
  // The labels along a chart belong to it.
  for (const { area, item, replaces: { boxes, text } } of blocks) if (boxes.length === 1 && text.length <= 16 && !item.angle) {
    const group = groups.find(group => group.right - group.left > 18 && group.bottom - group.top > 18 && area.x < group.right + 10 && area.x + area.width > group.left - 10 && area.y < group.bottom + 10 && area.y + area.height > group.top - 10)
    if (group) Object.assign(group, { left: Math.min(group.left, area.x), right: Math.max(group.right, area.x + area.width), top: Math.min(group.top, area.y), bottom: Math.max(group.bottom, area.y + area.height) })
  }
  return groups.filter(({ left, right, top, bottom }) => right - left > 18 && bottom - top > 18 && (right - left) * (bottom - top) < page.width * page.height * .6)
    .map(({ left, right, top, bottom }): Area => ({ x: left - 1, y: top - 1, width: right - left + 2, height: bottom - top + 2, angle: 0, all: true }))
    // A picture that repeats cannot be told from its copies.
    .filter(area => !pictures.some(({ color, order, left, right, top, bottom }) => !color && order === undefined && holds(area, { x: left, y: top, width: right - left, height: bottom - top })))
}
/** Where the part of the page ends that moves: above its page number and footer. The boxes are of its paragraphs, the lowest first. */
function footerTop(boxes: (Extent & { size: number })[], pictures: Picture[], page: PageSize): number {
  let bottom = page.height, lowest = page.height
  for (const [index, box] of boxes.entries()) {
    const above = Math.max(0, ...boxes.slice(index + 1).filter(next => next.bottom <= box.top + 1).map(next => next.bottom)), next = boxes[index + 1]
    if (box.top < page.height * .88) break
    lowest = Math.min(lowest, box.top - 1)
    // Words that follow the rest without a gap are the end of the page's text, unless they are one small line.
    const ruled = pictures.some(line => line.color && line.bottom - line.top < 2 && line.right - line.left > page.width * .4 && line.bottom < box.top + 1 && line.bottom > box.top - 14)
    if (bottom < page.height && !ruled) continue  // Above the page number, only words under a line are part of the footer.
    if (box.top - above > box.size * 1.4 || !index && next && next.bottom <= box.top + 1 && box.size < next.size * .95) bottom = lowest
  }
  if (!boxes.some(box => box.top < page.height * .88)) return page.height
  // A line or a box drawn for the footer stays with it, and so does a page number that is a picture.
  const words = Math.max(0, ...boxes.filter(box => box.top < bottom).map(box => box.bottom))
  return Math.min(bottom, ...pictures.filter(({ top, bottom: end }) => top < bottom && top >= words - 1 && (bottom < page.height ? top > page.height * .88 && end > bottom - 20 : top > page.height * .92 && end - top < 20 && top > words + 8)).map(({ top }) => top - 1))
}
/** Where a page's words start and end, without its header and footer, how far down words may go, and where the footer is. */
export function bodyOf(blocks: PageBlock[], pictures: Picture[], page: PageSize): { start: number; filled: number; limit: number; footer: number } {
  const boxes = blocks.map(({ area, item }) => ({ top: area.y, bottom: area.y + area.height, size: item.size })).sort((a, b) => b.bottom - a.bottom), footer = footerTop(boxes, pictures, page)
  const drawn = pictures.filter(({ top, bottom }) => bottom - top < page.height * .5 && bottom > 0)
  let start = 0
  const down = [...boxes].sort((a, b) => a.top - b.top)
  for (const [index, box] of down.entries()) {
    const next = Math.min(Infinity, ...down.slice(index + 1).filter(other => other.top >= box.bottom - 1).map(other => other.top))
    if (box.bottom > page.height * .12 || next === Infinity) break
    if (next - box.bottom > box.size * 1.4) { start = box.bottom; break }
  }
  start = Math.max(start, ...drawn.filter(({ top, bottom }) => start && top < start + 8 && bottom < page.height * .14).map(({ bottom }) => bottom))
  const body: Extent[] = [...boxes, ...drawn].filter(({ top, bottom }) => top >= start - 1 && bottom <= footer + 1 && (!start || bottom > start + 1)), filled = Math.max(start, ...body.map(({ bottom }) => bottom))
  return { start: body.length ? Math.min(...body.map(({ top }) => top)) : Math.max(start, page.height * .08), filled, limit: footer < page.height ? footer - 4 : page.height - clamp(page.height - filled, 24, 72), footer }
}
export const FAR = 10_000
/** What does not fit on a page: the height from which it starts (for each item its own), how tall it is, and how the page's own part of it is taken off. Or why that cannot be done. */
export type Rest = { cut: number; cuts: Record<number, number>; height: number; take: { left: number; right: number; top: number; bottom: number; by: number }[]; paper?: string }
export function restOf(items: Item[], blocks: PageBlock[], pictures: Picture[], page: PageSize): Rest | string {
  type Lump = Extent & { left: number; right: number; start?: number; end?: number; id?: number }
  const pushes = items.flatMap(pushOf), { limit, footer } = bodyOf(blocks, pictures, page), texts = items.filter(item => item.type === 'text'), scan = texts.find(({ replaces }) => replaces?.scan)
  const sources = items.flatMap(item => item.type === 'image' && item.source && !item.copy && !untouched(item) ? [item.source] : []), gone = [...texts.flatMap(({ replaces }) => replaces ? replaces.marks : []), ...sources]
  const taken = (area: Area) => sources.some(source => source.all && holds(source, area))
  const own = blocks.filter(({ item, replaces: { boxes: [box] } }) => !item.angle && !taken(box) && !texts.some(({ replaces }) => replaces && replaces.boxes[0].x === box.x && replaces.boxes[0].y === box.y)).flatMap(({ replaces }) => replaces.boxes.map(({ x, y, width, height }) => ({ left: x, right: x + width, top: y, bottom: y + height })))
  const drawn = scan ? [] : pictures.filter(({ left, right, top, bottom }) => bottom - top < page.height * .5 && !taken({ x: left, y: top, width: right - left, height: bottom - top, angle: 0 }) && !gone.some(({ x, y, width, height }) => Math.abs(x - left) + Math.abs(y - top) + Math.abs(x + width - right) + Math.abs(y + height - bottom) < 1))
  const lumps: Lump[] = [], frames: Lump[] = []
  for (const { left, right, top, bottom, color } of [...own.map(box => ({ ...box, color: undefined })), ...drawn]) {
    if (top >= footer) continue
    const x = clamp((left + right) / 2, 1, page.width - 1), from = shiftAt(pushes, x, top + .5), to = shiftAt(pushes, x, bottom - .5)
    // A frame that got taller is cut in two; anything else stays whole.
    if (color && bottom - top > 1 && from !== to) frames.push({ left, right, top: top + from, bottom: bottom + to })
    else lumps.push({ left, right, start: top, end: bottom, top: top + from, bottom: bottom + from })
  }
  for (const item of items) {
    if (item.type === 'field' || item.type === 'note' && item.source || untouched(item) || isDeleted(item)) continue
    const [x, y, width, height] = bounds(item), place = { left: x, right: x + width, id: item.id }
    if (item.type !== 'text' || item.angle) { lumps.push({ ...place, top: y, bottom: y + height }); continue }
    const line = item.leading * item.size
    for (let at = 0; at < Math.round(height / line); at++) lumps.push({ ...place, top: y + at * line, bottom: y + (at + 1) * line - .1 * item.size })
  }
  const over = (a: Lump, b: Lump) => a.left < b.right && a.right > b.left, going = new Set(lumps.filter(({ bottom }) => bottom > limit + .5))
  if (!going.size) lumps.filter(({ bottom }, _, all) => bottom === Math.max(...all.map(lump => lump.bottom))).forEach(lump => going.add(lump))
  let cut = limit, groups: (Lump & { start: number })[] = []
  for (let before = -1; before < going.size;) {
    before = going.size
    cut = Math.min(limit, ...[...going].map(({ top }) => top))
    const crossed = frames.filter(({ top, bottom }) => top < cut && bottom > cut + .5), left = Math.min(...crossed.map(frame => frame.left)), right = Math.max(...crossed.map(frame => frame.right))
    // What is below something that goes, goes too, and so does what is beside it in the same frame. Other columns stay.
    for (const lump of lumps) if (!going.has(lump) && ([...going].some(other => over(lump, other) && lump.bottom > other.top + .5) || lump.left >= left && lump.right <= right && lump.bottom > cut + .5)) going.add(lump)
    groups = []
    for (const lump of [...going].filter((lump): lump is Lump & { start: number } => lump.start !== undefined).sort((a, b) => a.left - b.left)) {
      const last = groups[groups.length - 1]
      if (last && lump.left < last.right + 4) { last.right = Math.max(last.right, lump.right); last.start = Math.min(last.start, lump.start) } else groups.push({ ...lump })
    }
    for (const lump of lumps) if (!going.has(lump) && lump.end !== undefined && groups.some(group => over(lump, group) && lump.end! > group.start + 1)) going.add(lump)
  }
  if (cut < page.height * .2) return 'What does not fit is almost the whole page. Shorten some words, or make the text smaller.'
  const first = Math.min(footer, ...groups.map(({ start }) => start - .5)), whole = !lumps.some(lump => !going.has(lump) && lump.end !== undefined && lump.end > first + 1.5), cuts: Record<number, number> = {}
  for (const { id, top } of going) if (id !== undefined) cuts[id] = Math.min(cuts[id] ?? Infinity, top)
  return { cut, cuts, height: Math.max(cut, ...[...going].map(({ bottom }) => bottom), ...frames.map(({ bottom }) => bottom)) - cut, paper: scan?.replaces?.paper,
    take: (whole ? [{ left: WIDE[0], right: WIDE[1], start: first + .5 }] : groups.map(({ left, right, start }) => ({ left: left - 2, right: right + 2, start }))).map(({ left, right, start }) => ({ left, right, top: start - .5, bottom: footer, by: FAR })) }
}
/** What moves when a paragraph grows: the page from there on. When that would tear words beside it apart, only its own column moves, down to the first thing wider than the column. Page numbers and footers stay. */
function below(block: Block, blocks: Block[], pictures: Picture[], page: PageSize): Below[] {
  const end = (rows: Row[]) => rows[rows.length - 1].base
  const boxes = blocks.filter(other => !other.angle).map(other => ({ other, top: other.rows[0].base - other.size * .75, bottom: end(other.rows) + other.size * .25, left: Math.min(...other.rows.map(row => row.left)), right: Math.max(...other.rows.map(row => row.right)) })).sort((a, b) => b.bottom - a.bottom)
  const bottom = footerTop(boxes.map(box => ({ ...box, size: box.other.size })), pictures, page)
  const top = end(block.rows) + block.size * .3
  if (top >= bottom) return []
  const mine = boxes.find(box => box.other === block)!, beside = boxes.filter(box => box.right < mine.left || box.left > mine.right), long = beside.filter(box => box.right - box.left > box.other.size * 10)
  // Lines of the next column may be read as several paragraphs. They belong together all the same.
  const torn = (height: number) => boxes.some(box => box.other !== block && box.top < height - 1 && box.bottom > height + 1)
    || long.some(box => box.bottom <= height + 1 && box.bottom > height - box.other.size && long.some(next => next.top >= height - 1 && next.top - box.bottom < box.other.size * .6 && next.left < box.right && next.right > box.left && Math.abs(next.other.size - box.other.size) < box.other.size * .15))
  const part = (left: number, right: number, from: number, to: number) => {
    const held = [...boxes, ...pictures].filter(box => box.top > from - 1 && box.bottom <= to + 1 && box.left < right && box.right > left)
    const next = [...beside, ...pictures.filter(box => box.bottom - box.top < page.height * .5 && (box.right < mine.left || box.left > mine.right))].filter(box => box.left < right && box.right > left && box.bottom <= from + 1)
    return { left, right, top: from, bottom: to, filled: Math.max(from, ...held.map(box => box.bottom)), spare: Math.max(0, mine.bottom - Math.max(0, ...next.map(box => box.bottom))) }
  }
  if (!torn(top)) return [part(...WIDE, top, bottom)]
  const left = block.near - 2, right = block.far + 2
  // In a table, the row ends at the border below the paragraph, and the rows after it move as a whole.
  const middle = (Math.min(...block.rows.map(row => row.left)) + Math.max(...block.rows.map(row => row.right))) / 2
  const row = Math.min(...pictures.filter(({ color, left, right, top: from, bottom: to }) => color && left < middle && right > middle && to > top && (to - from < 2 || from < block.rows[0].base)).map(({ bottom: to }) => to)) - 2
  const wide = Math.min(bottom, row > top && !torn(row) ? row : Infinity, ...[...boxes, ...pictures].filter(box => box.top > top - 1 && box.left < right && box.right > left && (box.left < left - 1 || box.right > right + 1)).map(box => box.top - 3))
  return [part(left, right, top, wide), ...(wide < bottom && !torn(wide) ? [part(...WIDE, wide, bottom)] : [])]
}
const WIDE = [-10_000, 10_000] as const  // Also what reaches over the page's edges.

export type Push = Below & { by: number }
/** How far a changed paragraph moves what is below it. Deleting its words leaves the page as it is, unless the gap is closed. */
export function pushOf(item?: Item): Push[] {
  if (item?.type !== 'text' || !item.replaces) return []
  const wanted = wordsOf(item).trim() ? item.height - item.replaces.height : item.closed ? -item.replaces.height : 0, by = Math.max(wanted, -(item.replaces.below[0]?.spare ?? 0))
  // A shorter column leaves a gap: pulling up the whole page would run into the column beside it.
  return Math.abs(by) > .5 ? item.replaces.below.slice(0, by < 0 ? 1 : undefined).map(area => ({ ...area, by })) : []
}
export const shiftAt = (pushes: Push[], x: number, y: number) => pushes.reduce((sum, { left, right, top, bottom, by }) => sum + (x >= left && x <= right && y > top && y < bottom ? by : 0), 0)
/** The items of a page after one of them changed: those below it move along. */
export function pushed(items: Item[], before?: Item, after?: Item): Item[] {
  const from = pushOf(before), to = pushOf(after), id = (after ?? before)?.id, mine = items.filter(item => item.page === (after ?? before)?.page && item.id !== id), others = mine.flatMap(pushOf)
  // Items added by the user are placed on the page as it shows, so the areas are compared where they are now.
  const now = (areas: Push[], x: number, y: number) => shiftAt(areas.map(area => { const moved = shiftAt([...others, ...from], (Math.max(0, area.left) + area.right) / 2, area.top + 1); return { ...area, top: area.top + moved, bottom: area.bottom + moved } }), x, y)
  return items.map(item => {
    if (!mine.includes(item) || item.type === 'field' || !from.length && !to.length) return item
    const [x, y, width, height] = bounds(item), own = item.type === 'text' ? item.replaces?.boxes[0] : item.type === 'note' ? item.source : untouched(item) || isDeleted(item) ? (item as ImageItem).source : undefined
    const at: Point = own ? [own.x + own.width / 2, own.y + own.height / 2] : [x + width / 2, y + height / 2], shift = own ? shiftAt : now, by = shift(to, ...at) - shift(from, ...at)
    return !by ? item : isBox(item) ? { ...item, y: item.y + by, ...(own && item.type === 'image' && { home: item.home! + by }) } : { ...item, points: item.points.map(([a, b]) => [a, b + by] as Point) }
  })
}
/** Whether a paragraph pushes words past the room left on its page. */
export function overfull(items: Item[]): Item | undefined {
  return items.find(item => pushOf(item).some(({ left, filled, bottom, by }) => by > 0 && filled + by + shiftAt(items.filter(other => other !== item && other.page === item.page).flatMap(pushOf), Math.max(0, left) + 1, filled - 1) > bottom))
}
/** The page in parts that each move as one, those that move down first. */
export function pageParts(pushes: Push[], page: PageSize): { by: number; areas: { x: number; y: number; width: number; height: number }[] }[] {
  const cuts = (values: number[], end: number) => [...new Set([0, ...values.map(value => clamp(value, 0, end)), end])].sort((a, b) => a - b)
  const xs = cuts(pushes.flatMap(push => [push.left, push.right]), page.width), ys = cuts(pushes.flatMap(push => [push.top, push.bottom]), page.height), parts = new Map<number, { x: number; y: number; width: number; height: number }[]>()
  ys.slice(1).forEach((bottom, row) => xs.slice(1).forEach((right, column) => {
    const x = xs[column], y = ys[row], by = Math.round(shiftAt(pushes, (x + right) / 2, (y + bottom) / 2) * 100) / 100
    parts.set(by, [...parts.get(by) ?? [], { x, y, width: right - x, height: bottom - y }])
  }))
  return [...parts].sort((a, b) => b[0] - a[0]).map(([by, areas]) => ({ by, areas }))
}

/** The first character of a text that no font for it can show, if any. */
export function unsupported(item: TextItem): string | undefined {
  return item.runs.flatMap(run => graphemes(run.text).filter(letter => !run.own?.letters.has(letter) && !kindOf(letter)).flatMap(letter => [...letter])).find(character => !COMMON.test(character))
}

export function arrow([start, end]: Point[], line: number): { shaft: Point[]; head: Point[] } {
  const length = Math.hypot(end[0] - start[0], end[1] - start[1])
  if (!length) return { shaft: [start, end], head: [] }
  const along = (end[0] - start[0]) / length, across = (end[1] - start[1]) / length
  const size = Math.min(length, 6 + 3 * line), half = size * 0.45
  const base: Point = [end[0] - along * size, end[1] - across * size]
  return { shaft: [start, base], head: [end, [base[0] - across * half, base[1] + along * half], [base[0] + across * half, base[1] - along * half]] }
}
