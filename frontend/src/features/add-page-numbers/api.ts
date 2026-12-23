import type { NumberOptions } from './types'
import type { PdfProgressCallbacks } from '../../shared/components/progressTypes'
import { postPdfWithProgress } from '../../shared/components/postPdfWithProgress'

export async function addPageNumbers(file: File, options: NumberOptions, progress: PdfProgressCallbacks, signal: AbortSignal): Promise<Blob> {
  const body = new FormData()
  body.append('file', file)
  body.append('position', options.position)
  body.append('start', options.start)
  body.append('text', options.text)
  body.append('first_page', options.firstPage)
  body.append('last_page', options.lastPage)
  body.append('facing', String(options.facing))
  body.append('margin', options.margin)
  body.append('font', options.font)
  body.append('font_size', options.size)
  body.append('color', options.color)

  return (await postPdfWithProgress('/api/add-page-numbers', body, progress, signal)).blob
}
