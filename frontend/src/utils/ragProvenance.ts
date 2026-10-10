import type { RagRegionBox } from '@/types/rag'

// PDF.js displays rotated pages. PyMuPDF coordinates refer to unrotated pages.
export function highlightBox(span: RagRegionBox) {
  if (!span.bbox || !span.pageWidth || !span.pageHeight) return null
  const [x0, y0, x1, y1] = span.bbox
  const w = span.pageWidth, h = span.pageHeight
  const rotation = ((span.rotation ?? 0) % 360 + 360) % 360
  const points = [[x0, y0], [x1, y1]].map(([x, y]) => {
    if (rotation === 90) return [(h - y) / h, x / w]
    if (rotation === 180) return [(w - x) / w, (h - y) / h]
    if (rotation === 270) return [y / h, (w - x) / w]
    return [x / w, y / h]
  })
  const left = Math.min(points[0][0], points[1][0])
  const top = Math.min(points[0][1], points[1][1])
  return { left: left * 100 + '%', top: top * 100 + '%',
    width: Math.abs(points[1][0] - points[0][0]) * 100 + '%',
    height: Math.abs(points[1][1] - points[0][1]) * 100 + '%' }
}
