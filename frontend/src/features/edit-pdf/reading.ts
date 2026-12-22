import type { Align, Font, Own, PageSize, Point, Run } from './types'

/** One letter as a PDF draws it, in points from the top left of the page as it is shown. */
export type Letter = { text: string; x: number; y: number; width: number; size: number; angle: number; font: string; color: string }
/** A line of a block: its left end, right end, and baseline, measured along the block's own angle. */
export type Row = { left: number; right: number; base: number; size: number }
/** Widths are the letters' own, in parts of the block's size, to match another font to them. */
export type Block = { widths: number[]; runs: Run[]; marks: Picture[]; links: Point[]; rows: Row[]; angle: number; size: number; leading: number; indent: number; align: Align; near: number; far: number }
export type PdfFont = { face?: string; font: Font; bold: boolean; italic: boolean; own: Omit<Own, 'at'> | null }

/** Where a picture or a shape is on the page, to know what is beside and below a paragraph. Shapes have a color, and images their place in the order of drawing, unless PDF.js draws several as one. */
export type Picture = { left: number; right: number; top: number; bottom: number; color?: string; order?: number }
/** Where each showing of words has the middles of its letters, and each shape its corners, in the order of drawing. */
export type Steps = { words: Point[][]; shapes: Point[][] }
type Matrix = number[]
type Glyph = { unicode: string; fontChar: string; width: number; originalCharCode: number; isSpace: boolean; isInFont: boolean }
type Cluster = { text: string; at: [number, number]; left: number; right: number; size: number; rise: number; font: string; color: string; turned?: boolean }
type Line = Row & { clusters: Cluster[]; angle: number; spacing: number }

const RIGHT_TO_LEFT = /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]/
const MARK = /^\p{M}+$/u
const MIRRORED: Record<string, string> = { '(': ')', ')': '(', '[': ']', ']': '[', '{': '}', '}': '{', '«': '»', '»': '«', '<': '>', '>': '<' }
const LIST_MARK = /^(\(?([a-z]|[ivx]+)[.)]|o|\(?(\d{1,3}|\d+(\.\d+)+)[.)]?|[^\p{L}\p{N}\p{M}\s"'“‘(\[])$/iu
/** By its first letter, or by an unseen mark before it for lines such as an English one that starts with an Arabic word. */
export const isRightToLeft = (text: string) => /^[^\p{L}\u200e\u200f]*[\u200f\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]/u.test(text)
/** Whether most letters are Arabic or Hebrew. */
const mostlyRightToLeft = (letters: string[]) => letters.filter(letter => RIGHT_TO_LEFT.test(letter)).length * 2 > letters.length

const times = ([a, b, c, d, e, f]: Matrix, [g, h, i, j, k, l]: Matrix): Matrix => [a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + l]

/** Follow the page's drawing commands to find every letter that can be seen. Also gathers what each font can show. */
export function readLetters(OPS: Record<string, number>, list: { fnArray: number[]; argsArray: unknown[] }, viewport: Matrix, fonts: Map<string, PdfFont>): { letters: Letter[]; pictures: Picture[]; steps: Steps } {
  const steps: Steps = { words: [], shapes: [] }, letters: Letter[] = [], pictures: Picture[] = [], saved: State[] = []
  type State = { page: Matrix; font: string; size: number; letter: number; word: number; stretch: number; leading: number; rise: number; mode: number; color: string; stroke: string }
  let state: State = { page: viewport, font: '', size: 0, letter: 0, word: 0, stretch: 1, leading: 0, rise: 0, mode: 0, color: '#000000', stroke: '#000000' }
  let line: Matrix = [1, 0, 0, 1, 0, 0], text = line, annotation = 0, order = -1
  const images: string[] = []  // By name, to see which repeat.
  const move = (x: number, y: number) => { line = text = times([1, 0, 0, 1, x, y], line) }
  const colorOf = (args: unknown[]) => typeof args[0] === 'string' ? args[0] : `#${(args as number[]).map(value => Math.round(value).toString(16).padStart(2, '0')).join('')}`
  list.fnArray.forEach((name, at) => {
    const args = (list.argsArray[at] ?? []) as never[]
    switch (name) {
      case OPS.save: saved.push({ ...state }); break
      case OPS.restore: state = saved.pop() ?? state; break
      case OPS.transform: state.page = times(args as Matrix, state.page); break
      case OPS.paintFormXObjectBegin: saved.push({ ...state }); if (args[0]) state.page = times([...(args[0] as Matrix)], state.page); break
      case OPS.paintFormXObjectEnd: state = saved.pop() ?? state; break
      case OPS.beginAnnotation: annotation++; break
      case OPS.endAnnotation: annotation--; break
      case OPS.beginText: line = text = [1, 0, 0, 1, 0, 0]; break
      case OPS.setTextMatrix: line = text = [...((args as unknown[]).length === 6 ? args as Matrix : args[0] as Matrix)]; break
      case OPS.moveText: move(args[0], args[1]); break
      case OPS.setLeadingMoveText: state.leading = args[1]; move(args[0], args[1]); break
      case OPS.nextLine: move(0, state.leading); break
      case OPS.setLeading: state.leading = -args[0]; break
      case OPS.setFont: state.font = args[0]; state.size = args[1]; break
      case OPS.setCharSpacing: state.letter = args[0]; break
      case OPS.setWordSpacing: state.word = args[0]; break
      case OPS.setHScale: state.stretch = args[0] / 100; break
      case OPS.setTextRise: state.rise = args[0]; break
      case OPS.setTextRenderingMode: state.mode = args[0]; break
      case OPS.constructPath: {
        const [paint, , edges] = args as unknown as [number, unknown, ArrayLike<number> | null]
        steps.shapes.push([])
        if (paint === OPS.endPath || !edges) break  // An outline that only cuts off what is drawn next.
        const corners = [[edges[0], edges[1]], [edges[2], edges[1]], [edges[0], edges[3]], [edges[2], edges[3]]].map(([x, y]) => times([1, 0, 0, 1, x, y], state.page)), xs = corners.map(corner => corner[4]), ys = corners.map(corner => corner[5])
        if (annotation) break
        steps.shapes[steps.shapes.length - 1] = corners.map(([, , , , x, y]) => [x, y])
        pictures.push({ left: Math.min(...xs), right: Math.max(...xs), top: Math.min(...ys), bottom: Math.max(...ys), color: paint === OPS.stroke || paint === OPS.closeStroke ? state.stroke : state.color })
        break
      }
      case OPS.paintImageXObject: case OPS.paintInlineImageXObject: case OPS.paintImageMaskXObject: {
        const [a, b, c, d, x, y] = state.page
        images.push(String((args[0] as { data?: unknown }).data ?? args[0]).slice(0, 60)); order++
        if (annotation) break
        pictures.push({ left: x + Math.min(0, a) + Math.min(0, c), right: x + Math.max(0, a) + Math.max(0, c), top: y + Math.min(0, b) + Math.min(0, d), bottom: y + Math.max(0, b) + Math.max(0, d), order })
        break
      }
      case OPS.setFillRGBColor: state.color = colorOf(args); break
      case OPS.setStrokeRGBColor: state.stroke = colorOf(args); break
      case OPS.setFillColorN: state.color = ''; break
      case OPS.showText: {
        const font = fonts.get(state.font), middles: Point[] = []
        steps.words.push(middles)
        for (const glyph of args[0] as (Glyph | number | null)[]) {
          if (typeof glyph === 'number') { text = times([1, 0, 0, 1, -glyph / 1000 * state.size * state.stretch, 0], text); continue }
          if (!glyph) continue
          const step = (glyph.width / 1000 * state.size + state.letter + (glyph.isSpace ? state.word : 0)) * state.stretch
          const [a, b, c, d, x, y] = times([1, 0, 0, 1, 0, state.rise], times(text, state.page))
          const turned = state.size < 0 ? -1 : 1, half = glyph.width / 2000 * state.size * state.stretch
          if (!annotation) middles.push([x + half * a + state.size * .25 * c, y + half * b + state.size * .25 * d])
          // Symbols without a real character are known in the browser by a code of its own.
          const letter = /^[\ue000-\uf8ff]$/.test(glyph.unicode) && font?.own && glyph.fontChar?.length === 1 ? glyph.fontChar : glyph.unicode
          if (font?.own && letter.length === 1 && glyph.isInFont && !font.own.letters.has(letter)) font.own.letters.set(letter, glyph.originalCharCode)
          if (!annotation && state.mode !== 3 && letter) letters.push({
            text: letter.replace(/[\ufb00-\ufdff\ufe70-\ufefc]/g, letter => letter.normalize('NFKC').trim()).replace(/[\0-\x1f\xa0]/g, ' '), x, y, width: glyph.width / 1000 * Math.abs(state.size) * state.stretch * Math.hypot(a, b),
            size: Math.abs(state.size) * Math.hypot(c, d), angle: Math.round(Math.atan2(b * turned, a * turned) * 1800 / Math.PI) / 10, font: state.font, color: state.color })
          text = times([1, 0, 0, 1, step, 0], text)
        }
      }
    }
  })
  for (const picture of pictures) if (picture.order !== undefined && [-2, -1, 0].some(from => [0, 1, 2].every(step => images[picture.order! + from + step] === images[picture.order!]))) picture.order = undefined
  return { letters: letters.filter(({ text: value, size }) => value && size >= 2), pictures, steps }
}

/** Around right-to-left words, some PDFs name a bracket after the one that looks the other way. One that no other bracket on the line goes with is named after how it must look. */
function namedBrackets(seen: Cluster[]): Cluster[] {
  const next = [...seen], filled = (from: number, step: number) => { let at = from; while (seen[at] && !seen[at].text.trim()) at += step; return at }
  const rightward = (at: number) => RIGHT_TO_LEFT.test(seen[at]?.text ?? '') && /\p{L}/u.test(seen[at].text)
  for (const [open, close] of ['()', '[]', '{}']) {
    const waiting: number[] = [], alone = new Set<number>()
    seen.forEach(({ text }, at) => { if (text === open) waiting.push(at); else if (text === close && waiting.pop() === undefined) alone.add(at) })
    waiting.forEach(at => alone.add(at))
    for (const at of alone) {
      const before = filled(at - 1, -1), after = filled(at + 1, 1), left = rightward(after), right = rightward(before)
      // It goes with the nearer word when there are such words on both sides.
      const opens = left && (!right || seen[after].left - seen[at].right < seen[at].left - seen[before].right)
      const near = opens ? seen[after].left - seen[at].right : right ? seen[at].left - seen[before].right : Infinity, other = seen[opens ? before : after], away = !other ? Infinity : opens ? seen[at].left - other.right : other.left - seen[at].right
      if (near <= away + .5 && seen[at].text !== (opens ? open : close)) next[at] = { ...seen[at], text: opens ? open : close, turned: true }
    }
  }
  return next
}

/** Letters from left to right, put in the order they are read. */
function readingOrder(drawn: Cluster[], base: boolean): Cluster[] {
  const letters = drawn.map(cluster => cluster.text).join('').match(/\p{L}/gu) ?? []
  if (!letters.some(letter => RIGHT_TO_LEFT.test(letter))) return drawn
  const seen = namedBrackets(drawn)
  const strong = seen.map(({ text }) => RIGHT_TO_LEFT.test(text) && /[\p{L}\p{M}]/u.test(text) ? 'R' : /[\p{L}\p{N}]/u.test(text) ? 'L' : '')
  // Spaces and punctuation go with the words on both sides, or else with the line.
  const kinds = strong.map((kind, at) => {
    if (kind) return kind
    const before = strong.slice(0, at).filter(Boolean).pop(), after = strong.slice(at).find(Boolean)
    return before && before === after ? before : base ? 'R' : 'L'
  })
  const runs: Cluster[][] = []
  kinds.forEach((kind, at) => { if (at && kind === kinds[at - 1]) runs[runs.length - 1].push(seen[at]); else runs.push([seen[at]]) })
  let at = 0
  const ordered = runs.map(run => { const kind = kinds[at]; at += run.length; return kind === 'R' ? run.reverse().map(cluster => ({ ...cluster, text: MIRRORED[cluster.text] ?? cluster.text })) : run })
  return (base ? ordered.reverse() : ordered).flat()
}

/** The middle of a letter, where the backend looks for it too (backend/app/features/edit_pdf/existing.py). */
function middleOf(x: number, y: number, width: number, size: number, angle: number): [number, number] {
  const turn = angle * Math.PI / 180, cos = Math.cos(turn), sin = Math.sin(turn)
  return [x + width / 2 * cos + size * .25 * sin, y + width / 2 * sin - size * .25 * cos]
}

function toLine(letters: (Letter & { left: number; base: number })[], angle: number): Line | null {
  const size = Math.max(...letters.filter(({ text }) => text.trim()).map(letter => letter.size)), full = letters.filter(letter => letter.size > size * .82 && !MARK.test(letter.text))
  if (!full.some(({ text }) => text.trim())) return null
  const base = full.map(letter => letter.base).sort((a, b) => a - b)[Math.floor(full.length / 2)]
  const clusters: Cluster[] = []
  for (const { text, x, y, left, width, size: own, base: at, font, color } of letters) {
    if (MARK.test(text)) continue
    const last = clusters[clusters.length - 1]
    if (last && last.text === text && text.trim() && Math.abs(last.left - left) < own * .1) continue  // Drawn twice to look bold.
    clusters.push({ text, at: middleOf(x, y, width, own, angle), left, right: left + width, size: own, rise: base - at, font, color })
  }
  for (const mark of letters) if (MARK.test(mark.text)) {
    // Marks start near the left of their letter, or a hair before it.
    const middle = mark.left + mark.width / 2, bases = clusters.filter(({ text }) => text.trim())
    const owner = bases.filter(({ left }) => left <= middle + mark.size * .06).pop() ?? bases[0]
    // Two shapes hold more than one letter: Allah, whose doubling belongs to its second lam, and lam with alef.
    const inner = /لله/.test(owner.text) && mark.text.includes('\u0651') ? owner.text.lastIndexOf('ه') : /^ل[اأإآ]/.test(owner.text) && middle > (owner.left + owner.right) / 2 ? 1 : owner.text.length
    owner.text = owner.text.slice(0, inner) + mark.text + owner.text.slice(inner)
  }
  // Letters set apart on purpose all have the same room between them.
  const rooms = clusters.slice(1).flatMap((cluster, at) => cluster.text.trim() && clusters[at].text.trim() ? [(cluster.left - clusters[at].right) / size] : []).sort((a, b) => a - b), usual = rooms[Math.floor(rooms.length / 2)] ?? 0
  const spacing = usual > .06 && rooms.length > 3 && rooms.filter(room => Math.abs(room - usual) < .03).length > rooms.length * .7 ? Math.round(usual * 100) / 100 : 0
  const spaced: Cluster[] = []
  for (const cluster of clusters) {
    const last = spaced[spaced.length - 1]
    if (last?.text.trim() && cluster.text.trim() && cluster.left - last.right > size * (.17 + spacing)) spaced.push({ ...last, text: ' ', left: last.right, right: cluster.left })
    if (cluster.text.trim() || last?.text.trim()) spaced.push(cluster)
  }
  // A number such as [2] is often followed by a tab: kept about as wide as it is, with spaces that do not break.
  const gaps = spaced.flatMap(({ text }, at) => !text.trim() && at ? [{ at, room: (spaced[at + 1]?.left ?? 0) - spaced[at - 1].right }] : [])
  const numbered = gaps.length > 0 && /^[([]?\w{1,4}[\]).]+$/.test(spaced.slice(0, gaps[0].at).map(({ text }) => text).join(''))
  if (gaps.length && gaps[0].room > size * (numbered ? .5 : .9) && gaps.slice(1).every(({ room }) => room < gaps[0].room / (numbered ? 1.2 : 1.5))) spaced[gaps[0].at] = { ...spaced[gaps[0].at], text: '\xa0'.repeat(Math.round(gaps[0].room / size / .27)) }
  while (spaced.length && !spaced[spaced.length - 1].text.trim()) spaced.pop()
  return spaced.length ? { clusters: spaced, left: spaced[0].left, right: spaced[spaced.length - 1].right, base, size, angle, spacing } : null
}

/** The letters of a page as lines, one for each column or cell. */
function toLines(all: Letter[], pictures: Picture[]): Line[] {
  const lines: Line[] = [], borders = pictures.filter(({ left, right, top, bottom }) => right - left < 2 && bottom - top > 8)
  for (const angle of new Set(all.map(letter => letter.angle))) {
    const turn = angle * Math.PI / 180, cos = Math.cos(turn), sin = Math.sin(turn)
    const letters = all.filter(letter => letter.angle === angle).map(letter => ({ ...letter, left: letter.x * cos + letter.y * sin, base: letter.y * cos - letter.x * sin }))
    const rows: (typeof letters)[] = []
    for (const letter of letters.filter(({ text }) => !MARK.test(text)).sort((a, b) => a.base - b.base)) {
      const row = rows[rows.length - 1]
      if (row && Math.abs(letter.base - row[row.length - 1].base) < Math.min(letter.size, row[row.length - 1].size) * .13) row.push(letter); else rows.push([letter])
    }
    type Part = { letters: typeof letters; left: number; right: number; base: number; size: number }
    const parts: Part[] = []
    for (const row of rows) {
      row.sort((a, b) => a.left - b.left)
      const pieces: Part[] = []
      for (const letter of row) {
        const part = pieces[pieces.length - 1], blank = !letter.text.trim()
        const gap = part ? letter.left - part.right : 0, words = part?.letters.map(({ text }) => text).join('').trim()
        const cut = part && !blank && !angle && borders.some(border => border.left > part.right - 1 && border.right < letter.left + 1 && border.top < letter.base - letter.size * .3 && border.bottom > letter.base - letter.size * .3)
        if (part && !cut && (blank || gap < Math.max(letter.size, part.size) * 1.2 && !(gap > letter.size * .4 && LIST_MARK.test(words!)))) {
          part.letters.push(letter)
          if (!blank) { part.right = Math.max(part.right, letter.left + letter.width); part.size = Math.max(part.size, letter.size) }
        } else if (!blank) pieces.push({ letters: [letter], left: letter.left, right: letter.left + letter.width, base: letter.base, size: letter.size })
      }
      parts.push(...pieces)
    }
    // A stretched line has gaps as wide as those between columns. It fills the same width as a line next to it.
    for (let at = 0; at < parts.length; at++) {
      const first = parts[at]
      for (let end = parts.length - 1; end > at; end--) {
        const last = parts[end]
        if (last.base !== first.base && Math.abs(last.base - first.base) > .5 || last.left < first.right) continue
        if (parts.some(other => Math.abs(other.left - first.left) < 1.5 && Math.abs(other.right - last.right) < 1.5 && other !== first && Math.abs(other.base - first.base) < first.size * 2)) {
          for (const next of parts.splice(at + 1, end - at)) { first.letters.push(...next.letters); first.right = next.right }
          break
        }
      }
    }
    // Small raised or lowered letters, such as note numbers, belong to the words beside them.
    for (const small of [...parts]) {
      const owner = parts.find(part => part !== small && small.size < part.size * .82 && Math.abs(part.base - small.base) < part.size * .6 && small.left < part.right + part.size * .3 && small.right > part.left - part.size * .3)
      if (!owner) continue
      owner.letters = [...owner.letters, ...small.letters].sort((a, b) => a.left - b.left)
      owner.left = Math.min(owner.left, small.left); owner.right = Math.max(owner.right, small.right)
      parts.splice(parts.indexOf(small), 1)
    }
    for (const mark of letters.filter(({ text }) => MARK.test(text))) {
      const near = parts.filter(part => Math.abs(part.base - mark.base) < part.size * .8 && mark.left > part.left - 2 && mark.left < part.right + 2)
      near.sort((a, b) => Math.abs(a.base - mark.base) - Math.abs(b.base - mark.base))[0]?.letters.push(mark)
    }
    for (const part of parts) { const line = toLine(part.letters, angle); if (line) lines.push(line) }
  }
  return lines
}

const PLAIN: PdfFont = { font: 'helvetica', bold: false, italic: false, own: null }
const words = (line: Line) => line.clusters.map(cluster => cluster.text).join('')
/** The underlines, strikes, and markers that were drawn for a line's words, and not for a table or a box around them. */
function marksOf(line: Line, pictures: Picture[]): { kind: 'underline' | 'strike' | 'marker'; mark: Picture }[] {
  const { left, right, base, size } = line
  return line.angle ? [] : pictures.flatMap(mark => {
    const tall = mark.bottom - mark.top, middle = (mark.top + mark.bottom) / 2 - base
    if (!mark.color || mark.left < left - size * .35 || mark.right > right + size * .35 || mark.right - mark.left < size * .2) return []
    const kind = tall > size * .6 ? mark.color !== '#ffffff' && mark.top > base - size * 1.35 && mark.bottom < base + size * .6 && 'marker' : tall < size * .16 && (middle > -size * .02 && middle < size * .32 ? 'underline' : middle < -size * .15 && middle > -size * .5 && 'strike')
    return kind ? [{ kind, mark }] : []
  })
}

/** The room between a list's bullet or number and its words: one space, made as wide as that room. */
export const isTab = (run?: Run) => run?.text === '\xa0' && run.spacing !== undefined
/** Bullets and numbers that stand apart are put before the paragraph they belong to. */
function withMarks(blocks: Block[], pictures: Picture[]): Block[] {
  const text = (block: Block) => block.runs.map(run => run.text).join(''), gone = new Set<Block>()
  const joined = blocks.map(block => {
    const [row] = block.rows, { size } = block
    if (block.angle || block.align !== 'left' && block.align !== 'justify' || !/^["'“‘(]?\p{L}/u.test(text(block)) || isRightToLeft(text(block))) return block
    const mark = blocks.find(({ rows: [other], angle, ...rest }, at) => !gone.has(blocks[at]) && !angle && Math.abs(other.base - row.base) < size * .1 && other.right < row.left && row.left - other.right < size * 4 && /^([^\p{L}\p{N}\s]|\(?\w{1,4}[.)]|\d+(\.\d+)+)$/u.test(rest.runs.map(run => run.text).join('')))
    // A border between them makes them two cells of a table. A symbol that only its own font has must be known there.
    if (!mark || !mark.runs.every(({ text: words, own }) => /^[\w.()•*–—-]+$/.test(words) || own && [...words].every(letter => own.letters.has(letter))) || pictures.some(({ left, right, top, bottom }) => right - left < 2 && left > mark.rows[0].right - 1 && right < row.left + 1 && top < row.base - size * .3 && bottom > row.base - size * .3)) return block
    gone.add(mark)
    const scale = mark.size / size, sized = mark.runs.map(run => ({ ...run, size: run.size * scale, rise: run.rise * scale }))
    return { ...block, near: Math.min(mark.near, mark.rows[0].left), indent: (mark.rows[0].left - Math.min(...(block.rows.length > 1 ? block.rows.slice(1) : block.rows).map(({ left }) => left))) / size, rows: [{ ...row, left: mark.rows[0].left }, ...block.rows.slice(1)],
      marks: [...mark.marks, ...block.marks], links: [...new Set([...mark.links, ...block.links])], widths: [...mark.widths.map(width => width * scale), 0, ...block.widths],
      runs: [...sized, { ...block.runs[0], text: '\xa0', size: 1, rise: 0, underline: undefined, strike: undefined, marker: undefined, link: undefined, spacing: (row.left - mark.rows[0].right) / size }, ...block.runs] }
  })
  return joined.filter((_, at) => !gone.has(blocks[at]))
}

/** The words of a page as paragraphs. A line that stands alone is a paragraph of its own. */
export function readBlocks(letters: Letter[], fonts: Map<string, PdfFont>, page: PageSize, pictures: Picture[] = [], links: Picture[] = []): Block[] {
  const lines = toLines(letters, pictures).sort((a, b) => a.angle - b.angle || a.base - b.base || a.left - b.left), used = new Set<Line>(), blocks: Block[] = []
  const listed = new Set(lines.filter(line => LIST_MARK.test(words(line))))
  const margin = Math.min(...lines.filter(line => !line.angle).map(line => line.left)), places = links.map((link): Point => [(link.left + link.right) / 2, (link.top + link.bottom) / 2])
  const bold = (line: Line) => line.clusters.filter(cluster => cluster.text.trim()).map(cluster => fonts.get(cluster.font)?.bold ?? false)
  const leftward = (line: Line) => mostlyRightToLeft(words(line).match(/\p{L}/gu) ?? [])
  const beside = (line: Line, other: Line) => other.angle === line.angle && other !== line && Math.abs(other.base - line.base) < line.size * .6
  for (const first of lines) {
    if (used.has(first)) continue
    const over = lines.filter(line => line.angle === first.angle && line.left < first.right && line.right > first.left)
    // How far the text may run: to the edges of its column, but not into words beside it.
    const edge = (line: Line) => Math.min(Math.max(...over.map(other => other.right)), ...lines.filter(other => beside(line, other) && other.left > line.right).map(other => other.left - line.size))
    const start = (line: Line) => Math.max(Math.min(...over.map(other => other.left)), ...lines.filter(other => beside(line, other) && other.right < line.left).map(other => other.right + line.size))
    const rows = [first], rightward = isRightToLeft(words(first))
    used.add(first)
    for (;;) {
      if (listed.has(first)) break
      const last = rows[rows.length - 1], pitch = rows.length > 1 ? last.base - rows[rows.length - 2].base : 0
      const next = lines.find(line => !used.has(line) && !listed.has(line) && line.angle === last.angle && line.base > last.base + last.size * .8 && line.base < last.base + last.size * 2.3 && line.left < last.right && line.right > last.left)
      if (!next || Math.abs(next.size - last.size) > last.size * .06 || pitch && Math.abs(next.base - last.base - pitch) > pitch * .06 || isRightToLeft(words(next)) !== rightward) break
      // Lines in the two directions that share no font have nothing to do with each other.
      if (leftward(last) !== leftward(next) && !last.clusters.some(({ text, font }) => text.trim() && next.clusters.some(other => other.text.trim() && other.font === font))) break
      const starts = (line: Line) => rightward ? -line.right : line.left, ends = (line: Line) => rightward ? -line.left : line.right
      // Long lines that end at the same place are a paragraph, whatever is beside them.
      const flush = rows.length > 1 && words(last).length > 25 && Math.abs(ends(last) - ends(rows[rows.length - 2])) < 1
      // A number or symbol on the same line starts a row of a table, unless it is the end of a paragraph in another column.
      const short = (line: Line) => words(line).length <= 12
      if (!flush && lines.some(line => beside(next, line) && Math.abs(line.base - next.base) < next.size * .1 && short(line) && !lines.some(above => above.angle === line.angle && above.base < line.base - 1 && above.base > line.base - line.size * 2.3 && above.left < line.right && above.right > line.left && !short(above)))) break
      // A bold line above a plain one is a heading, and the other way around.
      const [heavy, light] = [bold(last), bold(next)]
      if (heavy.every(Boolean) && !light.some(Boolean) || light.every(Boolean) && !heavy.some(Boolean)) break
      // The side where lines start must agree. Only the first line may start further in.
      const further = starts(last) - starts(next)
      // The other lines of a list item start below its words, not below its number.
      const mark = rows.length === 1 && !rightward && LIST_MARK.test(words(last).split(/\s/)[0]) ? last.clusters.findIndex(cluster => !cluster.text.trim()) : -1, hangs = mark > 0 && Math.abs(last.clusters[mark + 1].left - next.left) < last.size * .35
      if (rows.length > 1 ? Math.abs(further) > 1.5 : !hangs && further < -last.size * .2 || further > last.size * 5) break
      if (!flush && lines.some(line => beside(next, line) && line.right < next.left && next.left - line.right < next.size * 4 && listed.has(line))) break
      const text = words(next), opening = text.split(/\s/)[0], word = opening.length / text.length * (next.right - next.left)
      const far = rightward ? -Math.max(...rows.map(start)) : Math.min(...rows.map(edge)), spare = far - ends(last)
      // The longest line of its column says nothing about how wide the column is. It ends a paragraph when it looks like an end.
      if (!last.angle && !flush && Math.abs(ends(last) - ends(next)) > 1 && !/^\p{Ll}/u.test(text) && !over.some(line => line !== last && line !== next && ends(line) > ends(last) - last.size) && (/[.!?:;\u061f\u06d4]["”’»)]?$/.test(words(last)) || (rightward ? -margin : page.width - margin) - ends(last) > page.width * .3)) break
      // Two lines may be equally long by chance, as in a centered list; three are a paragraph.
      const again = lines.some(line => line !== last && line !== next && line.angle === last.angle && Math.abs(starts(line) - starts(next)) < 1.5 && Math.abs(line.base - last.base) < last.size * 5)
      const full = spare < word + last.size * .25 || again && Math.abs(ends(last) - ends(next)) < 1 || rows.length > 1 && Math.abs(ends(last) - ends(rows[rows.length - 2])) < 1
      if (!full && !(/^\p{Ll}/u.test(text) && spare < (far - starts(last)) * .4) || LIST_MARK.test(opening) && /[.)•]/.test(opening)) break
      used.add(next); rows.push(next)
    }
    const { size, angle } = rows[0], runs: (Run & { from: string })[] = [], widths: number[] = [], marks = rows.map(line => marksOf(line, pictures))
    const base = mostlyRightToLeft(rows.map(words).join('').match(/\p{L}/gu) ?? [])
    rows.forEach((line, at) => {
      const ordered = readingOrder(line.clusters, base), before = runs[runs.length - 1], spacing = line.spacing || undefined
      if (at && before && !/[-\s]$/.test(before.text)) before.text += ' '
      for (const cluster of ordered) {
        const own = fonts.get(cluster.font) ?? PLAIN, last = runs[runs.length - 1], ratio = Math.round(cluster.size / size * 50) / 50, rise = Math.abs(cluster.rise) < size * .1 ? 0 : cluster.rise / size
        const middle = (cluster.left + cluster.right) / 2, over = marks[at].filter(({ mark }) => mark.left <= middle && mark.right >= middle), has = (kind: string) => over.some(mark => mark.kind === kind) || undefined
        const link = angle ? undefined : places[links.findIndex(({ left, right, top, bottom }) => left <= middle && right >= middle && top < line.base - size * .25 && bottom > line.base - size * .25)]
        const extra = { underline: has('underline'), strike: has('strike'), marker: over.find(({ kind }) => kind === 'marker')?.mark.color, link, spacing }
        const alike = last && last.underline === extra.underline && last.strike === extra.strike && last.marker === extra.marker && last.link === link && last.spacing === spacing
        const same = last && last.from === cluster.font && !cluster.turned && last.own !== undefined === (own.own !== null) && last.size === ratio && Math.abs(last.rise - rise) < .05 && last.color === cluster.color
        if (last && alike && (same || !cluster.text.trim())) last.text += cluster.text
        else { runs.push({ text: cluster.text, from: cluster.font, font: own.font, face: own.face, bold: own.bold, italic: own.italic, size: ratio, rise, color: cluster.color, own: own.own && !cluster.turned ? { ...own.own, at: cluster.at } : undefined, ...extra }); widths.push(0) }
        if (cluster.text.trim()) widths[widths.length - 1] += (cluster.right - cluster.left) / size
      }
    })
    for (const run of runs) run.text = run.text.replace(/ (?=\p{M})/gu, '').replace(/ +/g, ' ')
    if (isRightToLeft(runs.map(run => run.text).join('')) !== base) runs[0].text = (base ? '\u200f' : '\u200e') + runs[0].text
    const last = rows[rows.length - 1], left = Math.min(...rows.map(row => row.left)), right = Math.max(...rows.map(row => row.right)), body = rows.length > 1 ? rows.slice(1) : rows
    const even = rows.length > 1 && rows.slice(0, -1).every(row => Math.abs((rightward ? row.left - left : right - row.right)) < 1)
    // A single line may grow to the page's margins, or up to what is beside it.
    const alone = rows.length === 1, edges = Math.min(...lines.filter(line => line.angle === angle).map(line => line.left)), before = lines.filter(line => beside(first, line) && line.right <= first.left), after = lines.filter(line => beside(first, line) && line.left >= first.right)
    // Lines beside a paragraph need not be level with its first one.
    const near = alone ? Math.max(edges, ...before.map(line => line.right + size)) : Math.min(left, Math.max(...rows.map(start)))
    const far = alone ? Math.max(right, Math.min(Math.max(page.width - edges, ...lines.filter(line => line.angle === angle).map(line => line.right)), ...after.map(line => line.left - size))) : Math.max(right, Math.min(...rows.map(edge))), middle = (left + right) / 2
    // Single lines keep their place in the column when their length changes.
    const centered = rows.length > 1 && rows.every(row => Math.abs((row.left + row.right) / 2 - middle) < 3) && rows.some(row => row.left - left > 3)
    const align: Align = centered ? 'center' : rows.length > 1 ? even ? 'justify' : rightward ? 'right' : 'left' : left - near > size * 2 && Math.abs(middle - (near + far) / 2) < 3 ? 'center' : rightward || left - near > size * 4 && far - right < 1.5 ? 'right' : 'left'
    blocks.push({ widths, marks: marks.flat().map(({ mark }) => mark), links: [...new Set(runs.map(run => run.link))].filter(link => link !== undefined), runs: runs.map(({ from: _, ...run }) => run), rows: rows.map(({ left: from, right: to, base, size: tall }) => ({ left: from, right: to, base, size: tall })), angle, size, align, near, far,
      leading: rows.length > 1 ? (last.base - rows[0].base) / (rows.length - 1) / size : 1.2, indent: rows.length > 1 && !centered ? (rightward ? Math.max(...body.map(row => row.right)) - rows[0].right : rows[0].left - Math.min(...body.map(row => row.left))) / size : 0 })
  }
  return withMarks(blocks, pictures)
}
