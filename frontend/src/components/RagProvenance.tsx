import { lazy, Suspense, useState } from 'react'
import type { RagProvenance as Provenance } from '@/types/rag'

const RagPdfPreview = lazy(() => import('./RagPdfPreview'))

export function RagProvenance({ provenance }: { provenance?: Provenance | null }) {
  if (!provenance) return <p className="text-xs text-muted-foreground">章节与原文位置尚未生成，重新索引后补充。</p>
  const labels = [...new Set(provenance.sourceSpans.map((span) => span.pageLabel).filter(Boolean))]
  return (
    <div className="space-y-1 text-xs text-muted-foreground">
      {provenance.chunkType && <p>切片类型：{({ body: '正文', figure: '图示', table: '表格', aside: '旁注', unknown: '未确认区域' } as Record<string, string>)[provenance.chunkType]}</p>}
      {provenance.caption && <p>图题：{provenance.caption}</p>}
      {provenance.layoutStatus === 'uncertain' && <p>版面归属待确认，已保留原始文字。</p>}
      {!!provenance.textWarnings?.length && <p>图内存在疑似识别异常的短字符，请核对原图。</p>}
      {!!provenance.excludedRegions?.length && <details>
        <summary className="cursor-pointer">已排除页眉页脚 · {provenance.excludedRegions.length} 处</summary>
        {provenance.excludedRegions.map((region, i) => <p key={i}>第 {region.page} 页 · {region.text} · {region.reason === 'repeated-position' ? '相邻页同位置重复' : '页边标题与页码配对'}</p>)}
      </details>}
      <p>章节：{provenance.sectionPath.length ? provenance.sectionPath.join(' → ') : '未识别'}</p>
      {provenance.sectionSource && <p>章节依据：{({ 'pdf-outline': 'PDF 目录', 'pdf-outline-page': 'PDF 目录（按页，页内边界未确认）', heading: '明确标题', markdown: 'Markdown 标题', 'paper-metadata': '论文元数据' } as Record<string, string>)[provenance.sectionSource] || provenance.sectionSource}</p>}
      {!!labels.length && <p>PDF 页标签：{labels.join('、')}（文件内定义，可能与印刷页码不同）</p>}
      {!!provenance.sourceSpans.length && <details>
        <summary className="cursor-pointer">原文位置 · {provenance.sourceSpans.length} 个文本片段</summary>
        <div className="mt-1 max-h-32 overflow-auto space-y-1">
          {provenance.sourceSpans.map((span, i) => <p key={i}>
            第 {span.page} 页 · 原页抽取字符 [{span.charStart}, {span.charEnd})
            {span.bbox && <> · 页面坐标 ({span.bbox.map((n) => n.toFixed(1)).join(', ')})</>}
          </p>)}
        </div>
      </details>}
    </div>
  )
}

export function RagOriginalButton({ docId, attachmentId, conversationId, fileType, pageStart, provenance, building = false }: {
  docId?: string
  attachmentId?: string
  conversationId?: string
  fileType: string
  pageStart: number
  provenance?: Provenance | null
  building?: boolean
}) {
  const [open, setOpen] = useState(false)
  if ((!docId && !(attachmentId && conversationId)) || fileType !== 'pdf') return null
  return <>
    <button type="button" className="text-xs text-primary underline" onClick={() => setOpen(true)}>打开原文 · PDF 第 {pageStart} 页</button>
    {open && <Suspense fallback={<p role="status" className="text-xs">正在加载原文预览…</p>}>
      <RagPdfPreview docId={docId} attachmentId={attachmentId} conversationId={conversationId} initialPage={pageStart} provenance={provenance} building={building} onClose={() => setOpen(false)} />
    </Suspense>}
  </>
}
