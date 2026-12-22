import { useEffect, useRef } from 'react'
import { usePageImage, type OpenPdf } from './preview'

type Props = { doc: OpenPdf; page: number; edited: number[]; disabled: boolean; onGo: (page: number) => void }

function Thumbnail({ doc, number, current, edited, disabled, onGo }: { doc: OpenPdf; number: number; current: boolean; edited: boolean; disabled: boolean; onGo: (page: number) => void }) {
  const button = useRef<HTMLButtonElement>(null)
  const { image } = usePageImage(button, doc, number, 160, true)
  const { width, height } = doc.sizes[number - 1]
  return <button ref={button} type="button" data-thumb={number} className={current ? 'active' : ''} aria-label={`Go to page ${number}${edited ? ', edited' : ''}`} aria-current={current ? 'page' : undefined} onClick={() => onGo(number)} disabled={disabled}>
    <span className="edit-thumb" style={{ aspectRatio: `${width} / ${height}` }}>{image && <img src={image.url} alt="" />}</span><span>{number}{edited ? ' ●' : ''}</span></button>
}

export function PageStrip({ doc, page, edited, disabled, onGo }: Props) {
  const strip = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const list = strip.current!, box = list.getBoundingClientRect(), current = list.querySelector(`[data-thumb="${page}"]`)!.getBoundingClientRect()
    if (current.left < box.left || current.right > box.right) list.scrollBy({ left: current.left + current.width / 2 - box.left - box.width / 2, behavior: 'instant' })
  }, [page])
  return <div className="edit-strip" ref={strip} data-scroller role="group" aria-label="Pages">
    {doc.sizes.map((_, index) => <Thumbnail key={index} doc={doc} number={index + 1} current={index + 1 === page} edited={edited.includes(index + 1)} disabled={disabled} onGo={onGo} />)}
  </div>
}
