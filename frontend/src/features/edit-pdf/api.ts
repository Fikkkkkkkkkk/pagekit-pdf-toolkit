import { postPdfWithProgress } from '../../shared/components/postPdfWithProgress'
import type { PdfProgressCallbacks } from '../../shared/components/progressTypes'
import { counts, FAR, fieldText, isPicture, layout, look, pushOf, scanBlocks, usesOwn, type Piece, type Rest } from './geometry'
import type { FieldItem, ImageAsset, Item, Point, TextItem } from './types'

/** An emoji as a picture, because PDF fonts have no colors, or words in a script that only the browser can set. */
type Drawn = { text: string; font: string; color: string }
const drawnAs = ({ run, text }: Piece): Drawn => { const { fontFamily, fontWeight, fontStyle } = look(run); return { text, font: `${fontStyle} ${fontWeight} 120px ${fontFamily}`, color: run.kind === 'emoji' ? '#000000' : run.color } }
/** How far the picture reaches above and below the line and to the sides, in parts of the text's size. As in the backend's processing.py. */
const ABOVE = 1.3, BELOW = .6, PAD = .15
async function drawnPicture({ text, font, color }: Drawn): Promise<Blob> {
  const canvas = document.createElement('canvas'), context = canvas.getContext('2d')!
  context.font = font; context.fontKerning = 'none'
  const width = context.measureText(text).width + 240 * PAD, scale = Math.min(1, 8000 / width)
  canvas.width = Math.ceil(width * scale); canvas.height = Math.round(120 * (ABOVE + BELOW) * scale)
  context.scale(canvas.width / width, scale)
  context.font = font; context.fontKerning = 'none'; context.fillStyle = color
  context.fillText(text, 120 * PAD, 120 * ABOVE)
  return await new Promise((resolve, reject) => canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('An emoji or word could not be added.')), 'image/png'))
}

/** A field is found by its place, and gets its value both as words and as they are drawn. */
function fieldEdit(item: FieldItem, emoji: Drawn[]) {
  const { field: { x, y, width, height }, value } = item, { item: text, pieces } = fieldText(item)
  return { type: 'field', page: item.page, at: [x + width / 2, y + height / 2], value, words: typeof value === 'boolean' || !value.trim() ? null : textEdit(text, emoji, pieces) }
}

/** The browser decides where each piece of text goes, so the PDF looks as the page did. */
function textEdit(item: TextItem, emoji: Drawn[], pieces = layout(item).pieces) {
  const { runs, replaces, ...rest } = item
  return {
    ...rest, replaces: replaces && {
      boxes: replaces.boxes, marks: replaces.marks, scan: replaces.scan, paper: replaces.paper, pushes: pushOf(item),
      links: replaces.links.map(at => ({ at, areas: pieces.filter(piece => piece.run.link === at && piece.text.trim()).map(({ run, x, y, width }) => ({ x: item.x + x, y: item.y + y - run.size * item.size * .8, width, height: run.size * item.size * 1.05 })) })),
    },
    pieces: pieces.map(piece => {
      const { run, text: words, x, y, width, rightToLeft } = piece
      const text = words.replace(/[\u200e\u200f]/g, '')  // The direction is known by now.
      let drawn: number | null = null
      if (isPicture(piece)) {
        const wanted = drawnAs(piece)
        drawn = emoji.findIndex(each => each.text === wanted.text && each.font === wanted.font && each.color === wanted.color)
        if (drawn < 0) drawn = emoji.push(wanted) - 1
      }
      const own = usesOwn(run)
      // Codes of a font are drawn from left to right, so the space after a number in an Arabic line comes first.
      const seen = own && rightToLeft ? text.replace(/^(\s*)(.*?)(\s*)$/, '$3$2$1') : text
      return {
        text: seen, x, y, width, rightToLeft, size: run.size * item.size, font: run.font, bold: run.bold, italic: run.italic, color: run.color,
        underline: run.underline === true, strike: run.strike === true, marker: run.marker ?? null, spacing: run.spacing ?? 0,
        emoji: drawn, face: own || run.kind ? null : run.face ?? null,
        own: own ? { at: run.own!.at, codes: [...seen].map(letter => run.own!.letters.get(letter) ?? (letter === '\xa0' ? run.own!.letters.get(' ') : null) ?? null) } : null,
      }
    }),
  }
}

/** The words of a scanned page, read by the backend on this computer. */
export async function readScan(file: Blob, page: number): Promise<Parameters<typeof scanBlocks>[0]> {
  const body = new FormData()
  body.append('file', file, 'source.pdf'); body.append('page', String(page))
  const response = await fetch('/api/edit-pdf/scan', { method: 'POST', body }), found = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(found.error ?? 'The words of this scan could not be read.')
  return found
}

/** What does not fit on a page goes to the next, which may be a new one: at which height it starts there, and how what is there makes room. */
export type Flow = Rest & { page: number; insert: boolean; at: number; room?: Rest['take'][number]
  /** The header above and the footer below these heights are put on the new page as well. */
  keep?: { top: number; bottom: number } }
type Edit = { type: string; id?: number; source?: unknown; y?: number; height?: number; angle?: number; size?: number; leading?: number; points?: Point[]; pieces?: { y: number; text: string }[]; replaces?: { links: { areas: { y: number }[] }[] } }
/** An item below the cut is sent as far down, and a text across it in two parts. */
function apart(edit: Edit, cut: number): Edit[] {
  if (edit.type === 'field' || edit.type === 'note' && edit.source) return [edit]
  if (edit.points) return [Math.min(...edit.points.map(([, y]) => y)) > cut - 1 ? { ...edit, points: edit.points.map(([x, y]) => [x, y + FAR]) } : edit]
  const { y = 0, height = 0, pieces } = edit
  if (y > cut - 1 && !edit.replaces) return [{ ...edit, y: y + FAR }]
  const line = (edit.leading ?? 1) * (edit.size ?? 1), above = Math.max(0, Math.round((cut - y) / line)) * line
  if (!pieces || edit.angle || y + height < cut + 1) return [edit]
  const rest = pieces.filter(piece => piece.y >= above), links = (edit.replaces?.links ?? []).map(link => ({ ...link, areas: link.areas.map(area => area.y > cut - 1 ? { ...area, y: area.y + FAR } : area) }))
  return [{ ...edit, height: Math.max(1, above), pieces: pieces.filter(piece => piece.y < above), replaces: edit.replaces && { ...edit.replaces, links } }, ...(rest.some(piece => piece.text.trim()) ? [{ ...edit, replaces: undefined, y: y + above + FAR, height: height - above, pieces: rest.map(piece => ({ ...piece, y: piece.y - above })) }] : [])]
}

export async function editPdf(file: File, items: Item[], assets: ImageAsset[],
  callbacks: PdfProgressCallbacks, signal: AbortSignal, flow?: Flow): Promise<Blob> {
  const body = new FormData()
  body.append('file', file)
  // Only the images still on a page are sent, numbered in the order they are sent.
  const used = [...new Set(items.flatMap(item => item.type === 'image' && !item.source ? [item.image] : []))]
  used.forEach(index => body.append('images', assets[index].file))
  const emoji: Drawn[] = []
  const edits = items.filter(counts).map(item => item.type === 'image' && !item.source ? { ...item, image: used.indexOf(item.image) }  : item.type === 'text' ? textEdit(item, emoji) : item.type === 'field' ? fieldEdit(item, emoji) : { ...item, url: undefined })
  body.append('edits', JSON.stringify(flow ? edits.flatMap(edit => edit.page === flow.page ? apart(edit, 'id' in edit ? flow.cuts[edit.id as number] ?? Infinity : Infinity) : [edit]) : edits))
  if (flow) body.append('flow', JSON.stringify({ page: flow.page, insert: flow.insert, take: flow.take, from: flow.cut + FAR, at: flow.at, room: flow.room, paper: flow.paper, keep: flow.keep }))
  for (const each of emoji) body.append('emoji', await drawnPicture(each), 'emoji.png')
  return (await postPdfWithProgress('/api/edit-pdf', body, callbacks, signal)).blob
}
