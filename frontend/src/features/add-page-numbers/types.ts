export type NumberPosition = 'top-left' | 'top-center' | 'top-right' | 'bottom-left' | 'bottom-center' | 'bottom-right'

export type PdfPreview = {
  pageCount: number
  thumbnail: string
}

export type NumberOptions = {
  position: NumberPosition
  start: string
  /** {n} is the number, and {p} the last one. */
  text: string
  /** Empty means from the first page, or to the last. */
  firstPage: string
  lastPage: string
  facing: boolean
  margin: 'small' | 'medium' | 'large'
  font: 'helvetica' | 'times' | 'courier'
  size: string
  color: string
}
