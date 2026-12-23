export type WatermarkPosition =
  | 'top-left' | 'top-center' | 'top-right'
  | 'middle-left' | 'middle-center' | 'middle-right'
  | 'bottom-left' | 'bottom-center' | 'bottom-right'

export type WatermarkOptions = {
  kind: 'text' | 'image'
  image: { file: File; url: string; shape: number } | null
  /** Percent of the page width. */
  imageSize: number
  text: string
  position: WatermarkPosition
  rotation: number
  color: string
  opacity: number
  fontFamily: 'helvetica' | 'times' | 'courier'
  fontSize: number
  bold: boolean
  italic: boolean
  underline: boolean
  mosaic: boolean
  layer: 'over' | 'behind'
  /** Empty means from the first page, or to the last. */
  firstPage: string
  lastPage: string
}

export type PagePreview = { pageCount: number; image: string; width: number; height: number }
