import { useEffect, useState } from 'react'
import { Document, Page, pdfjs } from 'react-pdf'
import { apiRequest } from '@/services/api'
import type { RagProvenance } from '@/types/rag'
import { highlightBox } from '@/utils/ragProvenance'
import 'react-pdf/dist/Page/TextLayer.css'
import 'react-pdf/dist/Page/AnnotationLayer.css'

pdfjs.GlobalWorkerOptions.workerSrc = '/pdf.worker.min.mjs'

export default function RagPdfPreview({ docId, attachmentId, conversationId, initialPage, provenance, building, onClose }: {
  docId?: string
  attachmentId?: string
  conversationId?: string
  initialPage: number
  provenance?: RagProvenance | null
  building: boolean
  onClose: () => void
}) {
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  const [page, setPage] = useState(initialPage)
  const [pages, setPages] = useState(0)
  const [width, setWidth] = useState(Math.min(900, window.innerWidth - 80))
  useEffect(() => {
    const resize = () => setWidth(Math.min(900, window.innerWidth - 80))
    window.addEventListener('resize', resize)
    return () => window.removeEventListener('resize', resize)
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    let blobUrl = ''
    const endpoint = attachmentId && conversationId
      ? `/api/chat/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}/file`
      : '/api/rag/documents/' + encodeURIComponent(docId || '') + '/file?building=' + building
    apiRequest(endpoint, { signal: controller.signal })
      .then((response) => response.blob())
      .then((blob) => {
        if (controller.signal.aborted) return
        blobUrl = URL.createObjectURL(blob)
        setUrl(blobUrl)
      })
      .catch((e: Error) => { if (!controller.signal.aborted) setError(e.message) })
    return () => { controller.abort(); if (blobUrl) URL.revokeObjectURL(blobUrl) }
  }, [docId, attachmentId, conversationId, building])
  useEffect(() => {
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    document.addEventListener('keydown', escape)
    return () => document.removeEventListener('keydown', escape)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-label="RAG 原文定位" className="flex h-[90vh] max-w-[95vw] flex-col rounded-lg bg-background shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex flex-wrap items-center gap-3 border-b p-3 text-sm">
          <span>PDF 第 {page} / {pages || '…'} 页</span>
          <button type="button" disabled={page <= 1} onClick={() => setPage((n) => n - 1)}>上一页</button>
          <button type="button" disabled={!pages || page >= pages} onClick={() => setPage((n) => n + 1)}>下一页</button>
          <button type="button" onClick={onClose}>关闭</button>
        </div>
        <p className="px-3 pt-2 text-xs text-muted-foreground">{provenance?.sourceSpans.some((span) => span.bbox) ? '黄色区域为引用所在原文行；行内截取也按整行定位。' : '此切片没有可用的原文坐标，已定位到引用页。'}</p>
        {!!provenance?.regionBoxes?.length && provenance.chunkType !== 'body' && <p className="px-3 pt-1 text-xs text-muted-foreground">蓝色框为图示或旁注区域，黄色框为切片引用的文字行。</p>}
        <div className="flex-1 overflow-auto p-3">
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          {!url && !error && <p role="status">正在读取原始 PDF…</p>}
          {url && <Document file={url} onLoadSuccess={({ numPages }) => { setPages(numPages); setPage((n) => Math.max(1, Math.min(n, numPages))) }} onLoadError={(e) => setError(e.message)}>
            <div className="relative w-fit">
              <Page pageNumber={page} width={width} renderTextLayer renderAnnotationLayer />
              <div className="pointer-events-none absolute inset-0">
                {provenance?.chunkType !== 'body' && provenance?.regionBoxes?.filter((region) => region.page === page).map((region, i) => {
                  const box = highlightBox(region)
                  return box ? <div key={'region-' + i} className="absolute border-2 border-blue-500/70 bg-blue-300/10" style={box} /> : null
                })}
                {provenance?.sourceSpans.filter((span) => span.page === page).map((span, i) => {
                  const box = highlightBox(span)
                  return box ? <div key={i} className="absolute border border-amber-500/50 bg-yellow-300/30" style={box} /> : null
                })}
              </div>
            </div>
          </Document>}
        </div>
      </div>
    </div>
  )
}
