import { useEffect, useState } from 'react'
import { apiRequest } from '@/services/api'
import { Button } from '@/components/ui/button'
import { RagProvenance, RagOriginalButton } from '@/components/RagProvenance'
import type { RagChunk, RagDocument } from '@/types/rag'

interface DocumentPage { documents: RagDocument[]; total: number }
interface ChunkPage { chunks: RagChunk[]; total: number; embeddedCount: number }

function ChunkPreview({ document, building, refresh }: {
  document: RagDocument
  building: boolean
  refresh: number
}) {
  const [offset, setOffset] = useState(0)
  const [page, setPage] = useState<ChunkPage | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    apiRequest(`/api/rag/documents/${encodeURIComponent(document.id)}/chunks?limit=10&offset=${offset}&building=${building}`, { signal: controller.signal })
      .then((r) => r.json())
      .then((data) => {
        if (controller.signal.aborted) return
        if (!data.success) throw new Error(data.message || '切片加载失败')
        setPage(data)
      })
      .catch((e: Error) => { if (!controller.signal.aborted) setError(e.message || '切片加载失败') })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [document.id, building, offset, refresh])

  return (
    <div className="mt-3 space-y-3 rounded-lg border border-primary/20 bg-primary/5 p-3">
      <p className="text-sm font-medium break-words">{document.fileName} · 文档切片预览</p>
      {building && <p className="text-xs text-amber-700 dark:text-amber-400">正在构建的切片尚未用于检索；完成后会切换为已生效索引。</p>}
      {page && <p className="text-xs text-muted-foreground">共 {page.total} 片 · 已有向量 {page.embeddedCount}/{page.total}</p>}
      {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
      {loading && <p role="status" className="text-xs text-muted-foreground">正在加载切片…</p>}
      {!loading && page?.total === 0 && <p className="text-xs text-muted-foreground">暂无切片，文档可能尚在解析中。</p>}
      {page?.chunks.map((chunk) => (
        <div key={chunk.id} className="rounded-md border border-border bg-background p-3">
          <div className="flex flex-wrap gap-2 text-xs text-muted-foreground">
            <span>切片 {chunk.chunkIndex + 1}</span>
            <span>{document.fileType === 'pdf' ? 'PDF 第' : '文本第'} {chunk.pageStart}{chunk.pageEnd !== chunk.pageStart ? `–${chunk.pageEnd}` : ''} 页</span>
            <span>切片正文字符 [{chunk.charStart}, {chunk.charEnd})</span>
            <span>约 {chunk.tokenCount} tokens</span>
            <span className={chunk.embedded ? 'text-green-700 dark:text-green-400' : 'text-amber-700 dark:text-amber-400'}>{chunk.embedded ? '已有向量' : '尚无向量'}</span>
          </div>
          <div className="mt-2 space-y-2">
            <RagProvenance provenance={chunk.provenance} />
            <RagOriginalButton docId={document.id} fileType={document.fileType} pageStart={chunk.pageStart} provenance={chunk.provenance} building={building} />
          </div>
          <p className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words text-xs leading-relaxed">{chunk.content}</p>
          {!!chunk.removedLines?.length && <details className="mt-2 text-xs">
            <summary className="cursor-pointer text-primary">清洗预览 · 排除 {chunk.removedLines.length} 行</summary>
            <p className="mt-2 text-muted-foreground">此预览保留当前索引；重新索引后清洗结果用于生成向量。</p>
            <p className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap leading-relaxed">{chunk.cleanedContent || '清洗后无正文'}</p>
            {chunk.removedLines.map((line, index) => <p key={index} className="mt-1 break-words text-muted-foreground">{line.reason}：{line.text}</p>)}
          </details>}
        </div>
      ))}
      {page && page.total > 10 && (
        <div className="flex items-center gap-3 text-xs">
          <Button size="sm" variant="outline" disabled={loading || offset === 0} onClick={() => setOffset((v) => Math.max(0, v - 10))}>上一页切片</Button>
          <span>{offset + 1}–{Math.min(offset + 10, page.total)} / {page.total}</span>
          <Button size="sm" variant="outline" disabled={loading || offset + 10 >= page.total} onClick={() => setOffset((v) => v + 10)}>下一页切片</Button>
        </div>
      )}
    </div>
  )
}

export function RagDocumentBrowser({ sourceId, buildingAvailable, updatedAt }: {
  sourceId: string
  buildingAvailable: boolean
  updatedAt?: number
}) {
  const [building, setBuilding] = useState(false)
  const [offset, setOffset] = useState(0)
  const [page, setPage] = useState<DocumentPage | null>(null)
  const [selected, setSelected] = useState<RagDocument | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    if (!buildingAvailable && building) {
      setBuilding(false)
      setOffset(0)
      setSelected(null)
    }
  }, [buildingAvailable, building])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    apiRequest(`/api/rag/documents?sourceId=${encodeURIComponent(sourceId)}&limit=20&offset=${offset}&building=${building}`, { signal: controller.signal })
      .then((r) => r.json())
      .then((data) => {
        if (controller.signal.aborted) return
        if (!data.success) throw new Error(data.message || '文档加载失败')
        if (offset > 0 && offset >= data.total) setOffset(0)
        setPage(data)
      })
      .catch((e: Error) => { if (!controller.signal.aborted) setError(e.message || '文档加载失败') })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [sourceId, building, offset, refresh, updatedAt])

  const changePage = (next: number) => {
    setOffset(next)
    setSelected(null)
    setPage(null)
  }
  const changeMode = (next: boolean) => {
    setBuilding(next)
    changePage(0)
  }

  return (
    <div className="mt-3 space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant={building ? 'outline' : 'default'} onClick={() => changeMode(false)}>已生效文档</Button>
        {buildingAvailable && <Button size="sm" variant={building ? 'default' : 'outline'} onClick={() => changeMode(true)}>正在构建</Button>}
        <Button size="sm" variant="ghost" onClick={() => setRefresh((v) => v + 1)} disabled={loading}>刷新</Button>
      </div>
      {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
      {loading && <p role="status" className="text-xs text-muted-foreground">正在加载文档…</p>}
      {!loading && page?.total === 0 && <p className="text-xs text-muted-foreground">{building ? '还没有解析完成的文档。' : '暂无已生效文档；若索引正在运行，可切换到「正在构建」查看。'}</p>}
      <div className="max-h-72 overflow-auto space-y-1">
        {page?.documents.map((doc) => (
          <button key={doc.id} type="button" title={doc.filePath}
            onClick={() => setSelected((prev) => prev?.id === doc.id ? null : doc)}
            className="flex w-full items-center justify-between gap-2 rounded-md border border-border/60 px-2 py-2 text-left text-xs hover:bg-muted">
            <span className="truncate">{doc.fileName}</span>
            <span className="shrink-0 text-muted-foreground">{doc.pageCount} 页 · {doc.chunkCount} 片 · 查看切片</span>
          </button>
        ))}
      </div>
      {page && page.total > 20 && (
        <div className="flex items-center gap-3 text-xs">
          <Button size="sm" variant="outline" disabled={loading || offset === 0} onClick={() => changePage(Math.max(0, offset - 20))}>上一页文档</Button>
          <span>{offset + 1}–{Math.min(offset + 20, page.total)} / {page.total}</span>
          <Button size="sm" variant="outline" disabled={loading || offset + 20 >= page.total} onClick={() => changePage(offset + 20)}>下一页文档</Button>
        </div>
      )}
      {selected && <ChunkPreview key={`${selected.id}:${building}`} document={selected} building={building} refresh={refresh + (updatedAt || 0)} />}
    </div>
  )
}
