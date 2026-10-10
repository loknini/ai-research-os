import { describe, expect, it } from 'vitest'
import { highlightBox } from './ragProvenance'
import type { RagSourceSpan } from '@/types/rag'

const source: RagSourceSpan = {
  page: 1, pageLabel: null, charStart: 0, charEnd: 10, textStart: 0, textEnd: 10,
  bbox: [20, 40, 60, 80], pageWidth: 200, pageHeight: 400,
}

describe('PDF original-line highlight positioning', () => {
  it.each([
    [0, 10, 10, 20, 10], [90, 80, 10, 10, 20],
    [180, 70, 80, 20, 10], [270, 10, 70, 10, 20],
  ])('maps a page rotated %i degrees', (rotation, left, top, width, height) => {
    const box = highlightBox({ ...source, rotation })!
    expect(parseFloat(box.left)).toBeCloseTo(left)
    expect(parseFloat(box.top)).toBeCloseTo(top)
    expect(parseFloat(box.width)).toBeCloseTo(width)
    expect(parseFloat(box.height)).toBeCloseTo(height)
  })
  it('does not invent a location for older or unaligned text', () => {
    expect(highlightBox({ ...source, bbox: null })).toBeNull()
    expect(highlightBox({ ...source, pageWidth: undefined })).toBeNull()
  })
})
