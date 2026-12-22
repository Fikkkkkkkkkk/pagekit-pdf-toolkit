export type Point = [number, number]
export type Align = 'left' | 'center' | 'right' | 'justify'
export type Font = 'helvetica' | 'times' | 'courier'

/** A font of the PDF itself: its name in the browser, the code of each letter seen in it, and a letter drawn in it, by which the backend finds it. */
export type Own = { family: string; letters: Map<string, number>; at: Point }
/** Words of one style. Size and rise are in parts of the text's size. */
export type Run = { text: string; font: Font; bold: boolean; italic: boolean; size: number; rise: number; color: string; own?: Own; underline?: boolean; strike?: boolean
  /** The color behind marked words, the room added after each letter (in parts of the run's size), and the middle of the PDF's link over the words. */
  marker?: string; spacing?: number; link?: Point
  /** Set while text is laid out, for letters that need a font of their own. */
  kind?: 'chinese' | 'korean' | 'sign' | 'emoji' | 'joined'
  /** The PDF's font as this computer may have it whole, for letters that the PDF's own copy lacks. */
  face?: string }

// Positions and sizes are in PDF points from the top left of the page as it is shown.
type Base = { id: number; page: number; opacity: number }
type Box = Base & { x: number; y: number; width: number; height: number; angle: number }
/** With `all`, everything that is drawn within: a drawing made of lines, with its words. */
export type Area = { x: number; y: number; width: number; height: number; angle: number; all?: boolean }
/** A part of the page below a paragraph, which moves when the paragraph gets longer or shorter. `filled` is where its content ends, and `spare` how far it can move up without covering what is beside the paragraph. */
export type Below = { left: number; right: number; top: number; bottom: number; filled: number; spare: number }
/** Words of the PDF itself that a text takes the place of: a box for each line, the lines and markers drawn with them, the links over them, their full height, and the color of the page behind them. */
export type Replaced = { boxes: Area[]; marks: Area[]; links: Point[]; height: number; text: string; paper: string; below: Below[]; scan?: boolean }
export type PageBlock = { item: Omit<TextItem, 'id' | 'page' | 'replaces'>; replaces: Omit<Replaced, 'paper'> & { paper?: string }; area: Area }
/** Leading is the distance between lines, and indent that of the first one, in parts of the text's size. With `wrap`, the lines are broken to fit the width. `closed` pulls the page together where words were deleted. */
export type TextItem = Box & { type: 'text'; runs: Run[]; size: number; leading: number; indent: number; wrap: boolean; align: Align; background: string | null; replaces?: Replaced; closed?: boolean }
/** A picture of the PDF itself has a source: where it was, and at what height it starts out now that what is above it may have grown. It can be gone (deleted), or a copy of one that stays. */
export type ImageItem = Box & { type: 'image'; image: number; url?: string; source?: Area; home?: number; gone?: boolean; copy?: boolean
  /** Drawn under what the page itself shows. */
  behind?: boolean }
export type ShapeItem = Box & { type: 'rectangle' | 'ellipse'; color: string | null; fill: string | null; line: number }
export type HighlightItem = Box & { type: 'highlight'; color: string }
export type PathItem = Base & { type: 'line' | 'arrow' | 'pen'; points: Point[]; color: string; line: number }
/** A comment: a small sign on the page with words that readers open. One that the PDF already has keeps its place, name, and first words, and can be gone (deleted). */
export type NoteItem = Box & { type: 'note'; text: string; color: string; source?: Area; name?: string; was?: string; gone?: boolean }
/** A field of the PDF's form, where the PDF has it. Radio buttons share a name; each is a field here. */
export type Field = Area & { id: string; page: number; name: string; kind: 'text' | 'choice' | 'check' | 'radio'; value: string | boolean; label: string; options: { value: string; label: string }[]; lines: boolean; cells: number; limit: number; font: Font; size: number; color: string; align: Align; fill: string | null; border: string | null; line: number
  /** The names of the fields it is the total of, how it shows a number, and whether it counts in a way PageKit cannot follow. */
  sum?: { how: 'SUM' | 'AVG' | 'PRD' | 'MIN' | 'MAX'; of: string[] }; format?: { decimals: number; style: number; negative: number; currency: string; before: boolean }; scripted?: boolean }
export type FieldItem = Box & { type: 'field'; field: Field; value: string | boolean }
export type BoxItem = FieldItem | NoteItem | TextItem | ImageItem | ShapeItem | HighlightItem
export type Item = BoxItem | PathItem

export type Tool = 'select' | 'change' | 'fill' | Exclude<Item['type'], 'image' | 'field'>
export type Style = { color: string; fill: string | null; line: number; marker: string; font: Font; size: number; bold: boolean; italic: boolean; underline: boolean; align: Align; background: string | null; opacity: number }
export type PageSize = { width: number; height: number }
export type ImageAsset = { file: File; url: string; width: number; height: number }
