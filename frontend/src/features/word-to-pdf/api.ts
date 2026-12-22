import type { PdfProgressCallbacks } from '../../shared/components/progressTypes'
import { postPdfWithProgress } from '../../shared/components/postPdfWithProgress'

/** Lets the server open LibreOffice ahead of time. Converting also works without it, only slower. */
export function prepareWordToPdf() {
  void fetch('/api/word-to-pdf/prepare', { method: 'POST' }).catch(() => undefined)
}

export async function convertWordToPdf(file: File, progress: PdfProgressCallbacks, signal: AbortSignal): Promise<{ blob: Blob; name: string }> {
  const body = new FormData()
  body.append('file', file)
  const { blob, disposition } = await postPdfWithProgress('/api/word-to-pdf', body, progress, signal)
  return { blob, name: /filename="?([^";]+)"?/.exec(disposition)?.[1] || `PageKit-converted-${Date.now()}.pdf` }
}
