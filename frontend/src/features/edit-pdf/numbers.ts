import { fitText, wordsOf } from './geometry'
import type { OpenPdf } from './preview'
import type { PageBlock, PageSize, Run, TextItem } from './types'

const TOTAL = /^(\s*(?:\/|of|daripada|dari)\s*)(\d+)(?!\d)/i
const plain = (text: string) => text.toLowerCase().replace(/[^\p{L}]/gu, '')
const words = ({ item }: PageBlock) => wordsOf(item as TextItem)
/** Short words near the top or bottom edge, where page numbers are. */
const atEdge = ({ item, area }: PageBlock, { height }: PageSize) => !item.angle && words({ item } as PageBlock).length <= 120 && (area.y > height * .86 || area.y + area.height < height * .14)
/** The numbers in a text that stand alone, unlike the parts of a date or of 2.3. */
const numbers = (text: string) => [...text.matchAll(/(?<![\p{L}\d]|\d[.,/:-])\d{1,5}(?![\p{L}\d]|[.,:-]\d|\/\d+\/)/gu)].map(({ index, 0: found }) => ({ at: index, length: found.length, value: Number(found) }))

/** Whether some of these words are at the same height of a page near this one too, apart from their numbers. Then they are its header or footer. */
export async function repeats(doc: OpenPdf, page: number, part: (block: PageBlock) => boolean): Promise<boolean> {
  const look = (block: PageBlock) => words(block).replace(/\d+/g, '#').trim(), here = (await doc.blocks(page)).filter(block => !block.item.angle && part(block))
  for (const other of [page - 1, page + 1, page - 2, page + 2]) {
    if (!here.length || other < 1 || other > doc.sizes.length) continue
    if ((await doc.blocks(other)).some(block => here.some(mine => look(mine) === look(block) && Math.abs(mine.area.y - block.area.y) < 3))) return true
  }
  return false
}

/** How much the printed page numbers are ahead of the pages' places in the PDF, if the pages are numbered. */
export async function numbering(doc: OpenPdf): Promise<number | null> {
  const votes = new Map<number, number>(), count = doc.sizes.length
  for (let page = 1; page <= count; page++)
    for (const ahead of new Set((await doc.blocks(page)).filter(block => atEdge(block, doc.sizes[page - 1])).flatMap(block => numbers(words(block)).map(({ value }) => value - page)))) votes.set(ahead, (votes.get(ahead) ?? 0) + 1)
  const [best] = [...votes].sort((a, b) => b[1] - a[1])
  if (count === 1) return (await doc.blocks(1)).some(block => atEdge(block, doc.sizes[0]) && /^(\p{L}+\s)?\D?1\D?$/u.test(words(block).trim())) ? 0 : null
  return best && best[1] >= Math.max(2, count / 3) ? best[0] : null
}

function put(runs: Run[], at: number, length: number, text: string): Run[] {
  let end = 0, placed = false
  return runs.map(run => {
    const start = end
    end += run.text.length
    if (at >= end || at + length <= start) return run
    const next = run.text.slice(0, Math.max(0, at - start)) + (placed ? '' : text) + run.text.slice(Math.min(run.text.length, at + length - start))
    placed = true
    return { ...run, text: next }
  })
}

/** New words for the page numbers and the table of contents, after what did not fit on a page went to the next one. `added` tells whether that is a new page. */
export async function renumbered(before: OpenPdf, now: OpenPdf, from: number, added: boolean, newId: () => number, taken: (page: number, block: PageBlock) => boolean): Promise<TextItem[]> {
  const ahead = await numbering(before), shift = added ? 1 : 0, items: TextItem[] = []
  type Change = { at: number; length: number; to: number }
  function change(page: number, block: PageBlock, changes: Change[]) {
    const real = changes.filter(({ at, length, to }) => words(block).slice(at, at + length) !== String(to)).sort((a, b) => b.at - a.at)
    if (!real.length || taken(page, block)) return
    const runs = real.reduce((runs, { at, length, to }) => put(runs, at, length, String(to)), block.item.runs)
    items.push(fitText({ ...block.item, id: newId(), page, runs: runs.map(run => run.color ? run : { ...run, color: '#000000' }), replaces: { ...block.replaces, below: [], paper: block.replaces.paper ?? '#ffffff' } }))
  }
  if (added && ahead !== null) for (let page = 1; page <= now.sizes.length; page++) {
    const old = (page > from ? page - 1 : page) + ahead
    const found = (await now.blocks(page)).filter(block => atEdge(block, now.sizes[page - 1])).flatMap(block => numbers(words(block)).filter(({ value }) => value === old).map(number => ({ block, ...number }))).sort((a, b) => words(a.block).length - words(b.block).length || Number(TOTAL.test(words(b.block).slice(b.at + b.length))) - Number(TOTAL.test(words(a.block).slice(a.at + a.length))) || b.at - a.at)[0]
    if (!found) continue
    const { block, at, length } = found, total = TOTAL.exec(words(block).slice(at + length))
    change(page, block, [{ at, length, to: page + ahead }, ...(total && Number(total[2]) === before.sizes.length ? [{ at: at + length + total[1].length, length: total[2].length, to: now.sizes.length }] : [])])
  }
  const has = async (doc: OpenPdf, page: number, title: string) => page >= 1 && page <= doc.sizes.length && (await doc.blocks(page)).some(block => plain(words(block)).startsWith(title))
  for (let page = 1; page <= Math.min(now.sizes.length, 40); page++) {
    const blocks = await now.blocks(page), entries: { block: PageBlock; at: number; length: number; value: number; title: string; dots: boolean }[] = []
    for (const block of blocks) {
      if (block.item.angle || atEdge(block, now.sizes[page - 1]) && words(block).length < 12) continue
      const text = words(block)
      for (const { index, 0: all, 1: title, 2: value } of text.matchAll(/(.*?)\s*(?:[.…·]\s?){4,}\s*(\d{1,4})(?=\s|$)/gu)) entries.push({ block, at: index + all.length - value.length, length: value.length, value: Number(value), title: plain(title), dots: true })
      if (!/^\s*\d{1,4}\s*$/.test(text)) continue
      const beside = blocks.filter(other => other !== block && !other.item.angle && other.area.x < block.area.x && Math.abs(other.replaces.boxes[other.replaces.boxes.length - 1].y - block.area.y) < block.item.size * .6).map(words).join('')
      if (plain(beside)) entries.push({ block, at: text.search(/\d/), length: text.trim().length, value: Number(text), title: plain(beside), dots: false })
    }
    // Numbers in a column can mean anything. They are page numbers when the words beside them are found on those pages.
    const sure: typeof entries = []
    for (const entry of entries) if (entry.title.length > 2 && await has(before, entry.value - (ahead ?? 0), entry.title)) sure.push(entry)
    if (sure.length < 2) continue
    const changes = new Map<PageBlock, Change[]>()
    for (const entry of entries) {
      const old = entry.value - (ahead ?? 0), known = sure.includes(entry)
      if (!known && !entry.dots) continue
      const next = old > from ? old + shift : old === from && known && !await has(now, from, entry.title) && await has(now, from + 1, entry.title) ? old + 1 : old
      changes.set(entry.block, [...changes.get(entry.block) ?? [], { at: entry.at, length: entry.length, to: next + (ahead ?? 0) }])
    }
    for (const [block, each] of changes) change(page, block, each)
  }
  return items
}
