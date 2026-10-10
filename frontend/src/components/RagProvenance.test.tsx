import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { RagProvenance, RagOriginalButton } from './RagProvenance'
import { RagCitations } from '@/hubs/chat/components/RagCitations'
import type { RagProvenance as Provenance } from '@/types/rag'

const provenance: Provenance = {
  version: 'paragraph-source-v1', sectionPath: ['第4章 决策树', '4.2 信息增益'],
  sectionSource: 'pdf-outline', offsetBasis: 'original-page-text',
  sourceSpans: [{
    page: 91, pageLabel: '75', charStart: 30, charEnd: 60,
    textStart: 0, textEnd: 30, bbox: [40, 50, 320, 70],
    pageWidth: 400, pageHeight: 600,
  }],
}

describe('RAG provenance display', () => {
  it('shows figure attribution, uncertain layout and excluded margins', () => {
    const html = renderToStaticMarkup(<RagProvenance provenance={{
      ...provenance, chunkType: 'figure', caption: '图2.1 过拟合、欠拟合',
      layoutStatus: 'uncertain', textWarnings: ['isolated-figure-glyphs'],
      excludedRegions: [{ page: 91, kind: 'header', text: '第二章 模型评估与选择',
        reason: 'repeated-position', bbox: [40, 10, 320, 20], charStart: 0, charEnd: 12 }],
    }} />)
    expect(html).toContain('切片类型：图示')
    expect(html).toContain('图题：图2.1 过拟合、欠拟合')
    expect(html).toContain('版面归属待确认')
    expect(html).toContain('疑似识别异常')
    expect(html).toContain('已排除页眉页脚')
    expect(html).toContain('相邻页同位置重复')
  })
  it('distinguishes PDF page labels, chapters and original-page offsets', () => {
    const html = renderToStaticMarkup(<RagProvenance provenance={provenance} />)
    expect(html).toContain('第4章 决策树 → 4.2 信息增益')
    expect(html).toContain('PDF 页标签：75')
    expect(html).toContain('原页抽取字符 [30, 60)')
    expect(html).toContain('40.0, 50.0, 320.0, 70.0')
  })
  it('keeps historical citations readable with missing metadata', () => {
    expect(renderToStaticMarkup(<RagProvenance />)).toContain('重新索引后补充')
    expect(renderToStaticMarkup(<RagOriginalButton fileType="pdf" pageStart={91} />)).toBe('')
  })
  it('shows a source button for indexed PDFs, and no button for text', () => {
    expect(renderToStaticMarkup(<RagOriginalButton docId="doc" fileType="pdf" pageStart={91} />)).toContain('打开原文 · PDF 第 91 页')
    expect(renderToStaticMarkup(<RagOriginalButton docId="doc" fileType="txt" pageStart={1} />)).toBe('')
  })
  it('renders provenance and original access outside the citation toggle button', () => {
    const html = renderToStaticMarkup(<RagCitations sources={[{
      rank: 1, docId: 'doc', fileName: 'book.pdf', filePath: 'book.pdf',
      fileType: 'pdf', pageStart: 91, pageEnd: 92, snippet: 'evidence', score: .8, provenance,
    }]} openRank={1} onOpenRank={() => {}} />)
    expect(html).toContain('PDF 第 91-92 页')
    expect(html).toContain('第4章 决策树 → 4.2 信息增益')
    expect(html).toContain('打开原文')
    expect(html).not.toMatch(/<button[^>]*>(?:(?!<\/button>).)*<button/s)
  })
})
