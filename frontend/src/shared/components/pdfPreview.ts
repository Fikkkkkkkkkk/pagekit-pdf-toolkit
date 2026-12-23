export type Preview = { count: number; pages: string[] }

export const PREVIEW_PAGES = 20

/** Pictures of the first pages of the finished PDF, handed over as each one is ready. */
export async function previewPages(pdf: Blob, signal: AbortSignal, onPages: (preview: Preview) => void): Promise<void> {
  const { getDocument, GlobalWorkerOptions } = await import('pdfjs-dist')
  GlobalWorkerOptions.workerSrc = new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url).toString()
  const task = getDocument({ data: await pdf.arrayBuffer() })
  try {
    const document = await task.promise, pages: string[] = []
    for (let number = 1; number <= Math.min(document.numPages, PREVIEW_PAGES) && !signal.aborted; number++) {
      const page = await document.getPage(number), viewport = page.getViewport({ scale: 900 / page.getViewport({ scale: 1 }).width })
      const canvas = window.document.createElement('canvas')
      canvas.width = Math.ceil(viewport.width); canvas.height = Math.ceil(viewport.height)
      await page.render({ canvas, canvasContext: canvas.getContext('2d')!, viewport }).promise
      pages.push(canvas.toDataURL('image/png'))
      page.cleanup()
      if (!signal.aborted) onPages({ count: document.numPages, pages: [...pages] })
    }
  } finally { await task.destroy() }
}
