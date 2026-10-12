import { RagDocumentBrowser } from './components/RagDocumentBrowser'
import { RagRetrievalTester } from './components/RagRetrievalTester'
import { RagQualitySettings } from './components/RagQualitySettings'
import type { RagQueue } from '@/types/rag'
import { apiRequest } from '@/services/api'
import { useState, useCallback, useEffect } from 'react'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { toast } from '@/components/ui/toast'
import { cn } from '@/utils'
import {
  FolderSearch,
  RefreshCw,
  Trash2,
  Loader2,
  Database,
  AlertCircle,
  CheckCircle2,
  KeyRound,
} from 'lucide-react'

// ===================== 类型 =====================
interface RagSource {
  id: string
  spaceId: string
  name: string
  kind?: 'local' | 'paper' | 'web'
  targetPaths: string[]
  recursive: boolean
  fileTypes: string[]
  status: 'pending' | 'indexing' | 'ready' | 'partial' | 'failed' | 'cancelled'
  docCount: number
  chunkCount: number
  progress?: number
  totalFiles?: number
  embeddingModel: string | null
  embedMode: 'vector' | 'keyword'
  error: string | null
  createdAt: number
  updatedAt: number
  queue?: RagQueue
}

const KIND_LABELS: Record<string, string> = { local: '本地', paper: '论文库', web: '网页' }

interface RagStats {
  sourceCount: number
  docCount: number
  chunkCount: number
  vectorCount: number
}

interface Capabilities {
  embeddingsConfigured: boolean
  embeddingModel: string
  embedProvider: string
  embedLocalModel?: string
  embedLocalAvailable: boolean
  supportedTypes: string[]
  pdfAvailable: boolean
  vectorBackend?: string
  faissAvailable?: boolean
}

const TYPE_LABELS: Record<string, string> = { pdf: 'PDF', txt: 'TXT', md: 'Markdown' }

const STATUS_META: Record<string, { label: string; cls: string }> = {
  pending: { label: '排队中', cls: 'bg-gray-500/10 text-gray-600' },
  indexing: { label: '索引中', cls: 'bg-blue-500/10 text-blue-600' },
  ready: { label: '就绪', cls: 'bg-green-500/10 text-green-600' },
  partial: { label: '部分完成', cls: 'bg-yellow-500/10 text-yellow-600' },
  failed: { label: '失败', cls: 'bg-red-500/10 text-red-600' },
  cancelled: { label: '已取消', cls: 'bg-gray-500/10 text-gray-600' },
}

/**
 * RAG 文档检索的设置面板：负责「索引源」的录入、索引、重建、删除与文档浏览。
 * 本面板提供独立检索测试；带回答的检索接入 Chat Hub 的「知识增强」开关。
 */
export default function RagSettingsManager() {
  // ---- 能力 & 列表 ----
  const [caps, setCaps] = useState<Capabilities | null>(null)
  const [sources, setSources] = useState<RagSource[]>([])
  const [stats, setStats] = useState<RagStats | null>(null)

  // ---- 索引表单 ----
  const [pathsText, setPathsText] = useState('')
  const [recursive, setRecursive] = useState(true)
  const [types, setTypes] = useState<Record<string, boolean>>({ pdf: true, txt: true, md: true })
  const [indexing, setIndexing] = useState(false)

  const [expandedSource, setExpandedSource] = useState<string | null>(null)
  const isPolling = sources.some((s) => s.status === 'indexing' || Boolean(s.queue?.pending || s.queue?.running))

  // ---------- 拉取能力 / 源列表 ----------
  const loadCapabilities = useCallback(async () => {
    try {
      const r = await apiRequest('/api/rag/capabilities')
      const j = await r.json()
      if (j.success) setCaps(j)
    } catch {
      /* ignore */
    }
  }, [])

  const loadSources = useCallback(async () => {
    try {
      const r = await apiRequest('/api/rag/sources')
      const j = await r.json()
      if (j.success) {
        setSources(j.sources || [])
        setStats(j.stats || null)
      }
    } catch {
      /* ignore */
    }
  }, [])

  useEffect(() => {
    loadCapabilities()
    loadSources()
  }, [loadCapabilities, loadSources])

  // 索引进行中时轮询
  useEffect(() => {
    if (!isPolling) return
    const t = setInterval(() => {
      loadSources()
    }, 2000)
    return () => clearInterval(t)
  }, [isPolling, loadSources])

  // ---------- 提交索引 ----------
  const submitIndex = useCallback(async () => {
    const paths = pathsText
      .split('\n')
      .map((p) => p.trim())
      .filter(Boolean)
    if (paths.length === 0) {
      toast({ title: '请至少填写一个目标路径（文件或目录）', variant: 'error' })
      return
    }
    const selectedTypes = Object.entries(types)
      .filter(([, v]) => v)
      .map(([k]) => k)
    const fileTypes = selectedTypes.length > 0 ? selectedTypes : ['pdf', 'txt', 'md']

    setIndexing(true)
    try {
      const r = await apiRequest('/api/rag/index', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          paths,
          recursive,
          fileTypes,
        }),
      })
      const j = await r.json()
      if (j.success) {
        toast({ title: '已提交索引任务，可在下方查看进度', variant: 'success' })
        setPathsText('')
        await loadSources()
      } else {
        toast({ title: j.message || '提交失败', variant: 'error' })
      }
    } catch (e) {
      console.error(e)
      toast({ title: '提交请求失败', variant: 'error' })
    } finally {
      setIndexing(false)
    }
  }, [pathsText, types, recursive, loadSources])

  // ---------- 网页粘贴 URL 入库（P0：无递归爬取） ----------
  const [webUrlsText, setWebUrlsText] = useState('')
  const [webIndexing, setWebIndexing] = useState(false)
  const submitWebUrls = useCallback(async () => {
    const urls = webUrlsText.split('\n').map((u) => u.trim()).filter(Boolean)
    if (urls.length === 0) {
      toast({ title: '请粘贴至少一个 http(s) 链接', variant: 'error' })
      return
    }
    setWebIndexing(true)
    try {
      const r = await apiRequest('/api/rag/web', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ urls }),
      })
      const j = await r.json()
      if (j.success) {
        toast({
          title: '网页索引任务已进入队列，可在下方查看进度',
          variant: 'success',
        })
        setWebUrlsText('')
        await loadSources()
      } else {
        toast({ title: j.message || '提交失败', variant: 'error' })
      }
    } catch (e) {
      console.error(e)
      toast({ title: '提交请求失败', variant: 'error' })
    } finally {
      setWebIndexing(false)
    }
  }, [webUrlsText, loadSources])

  // ---------- 重新索引 / 取消 / 删除 ----------
  const reindex = useCallback(
    async (sourceId: string) => {
      try {
        const r = await apiRequest(`/api/rag/sources/${sourceId}/reindex`, { method: 'POST' })
        const j = await r.json()
        if (j.success) {
          toast({ title: '已重新提交索引', variant: 'success' })
          await loadSources()
        } else toast({ title: j.message || '操作失败', variant: 'error' })
      } catch {
        toast({ title: '请求失败', variant: 'error' })
      }
    },
    [loadSources]
  )

  const cancelIndex = useCallback(
    async (sourceId: string) => {
      try {
        await apiRequest(`/api/rag/sources/${sourceId}/cancel`, { method: 'POST' })
        await loadSources()
      } catch {
        /* ignore */
      }
    },
    [loadSources]
  )

  const deleteSource = useCallback(
    async (sourceId: string) => {
      try {
        const r = await apiRequest(`/api/rag/sources/${sourceId}`, { method: 'DELETE' })
        const j = await r.json()
        if (j.success) {
          toast({ title: '已删除索引源', variant: 'success' })
          if (expandedSource === sourceId) setExpandedSource(null)
          await loadSources()
        } else toast({ title: j.message || '删除失败', variant: 'error' })
      } catch {
        toast({ title: '删除请求失败', variant: 'error' })
      }
    },
    [loadSources, expandedSource]
  )

  return (
    <div className="space-y-6">
      {/* 能力提示 */}
      {caps && (
        <div className="flex flex-wrap gap-2 text-xs">
          {caps.embedProvider === 'local' ? (
            <Badge variant="secondary" className="bg-purple-500/10 text-purple-600 flex items-center gap-1">
              <KeyRound className="w-3 h-3" /> 本地嵌入
              {caps.embeddingModel ? `（${caps.embeddingModel}）` : ''}
            </Badge>
          ) : caps.embeddingsConfigured ? (
            <Badge variant="secondary" className="bg-green-500/10 text-green-600 flex items-center gap-1">
              <KeyRound className="w-3 h-3" /> API 嵌入
              {caps.embeddingModel ? `（${caps.embeddingModel}）` : ''}
            </Badge>
          ) : (
            <Badge variant="secondary" className="bg-yellow-500/10 text-yellow-600 flex items-center gap-1">
              <AlertCircle className="w-3 h-3" /> 未配置嵌入：将使用关键词检索
            </Badge>
          )}
          {caps.pdfAvailable ? (
            <Badge variant="secondary" className="bg-blue-500/10 text-blue-600">PDF 解析已启用</Badge>
          ) : (
            <Badge variant="secondary" className="bg-yellow-500/10 text-yellow-600">PDF 需 pip install PyMuPDF</Badge>
          )}
          {caps.vectorBackend === 'faiss' ? (
            <Badge variant="secondary" className="bg-purple-500/10 text-purple-600">向量检索 FAISS CPU</Badge>
          ) : (
            <Badge variant="secondary" className="bg-gray-500/10 text-gray-600">分页向量扫描</Badge>
          )}
        </div>
      )}

      {/* 添加索引源 */}
      <Card>
        <CardHeader>
          <div className="flex items-center gap-3">
            <div className="p-2 bg-indigo-500/10 rounded-lg">
              <FolderSearch className="w-5 h-5 text-indigo-500" />
            </div>
            <div>
              <CardTitle>索引源</CardTitle>
              <CardDescription>
                填写一个或多个目标路径（文件或目录，每行一个），系统将自动抓取并切片索引；配置好后在 Chat 中开启「知识增强」即可基于这些文档问答。
              </CardDescription>
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <textarea
            value={pathsText}
            onChange={(e) => setPathsText(e.target.value)}
            placeholder={'例如：\nD:\\papers\\thesis.pdf\nD:\\notes  (目录会递归扫描)'}
            className="w-full h-28 resize-y rounded-lg border border-border bg-background px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-primary/40"
          />

          <div className="flex flex-wrap items-center gap-4">
            <div className="flex items-center gap-2">
              <span className="text-sm text-muted-foreground">文件类型</span>
              {(['pdf', 'txt', 'md'] as const).map((t) => (
                <label key={t} className="flex items-center gap-1.5 text-sm cursor-pointer">
                  <input
                    type="checkbox"
                    checked={types[t]}
                    onChange={(e) => setTypes((prev) => ({ ...prev, [t]: e.target.checked }))}
                    className="accent-primary"
                  />
                  {TYPE_LABELS[t]}
                </label>
              ))}
            </div>
            <label className="flex items-center gap-1.5 text-sm cursor-pointer">
              <input
                type="checkbox"
                checked={recursive}
                onChange={(e) => setRecursive(e.target.checked)}
                className="accent-primary"
              />
              递归子目录
            </label>
          </div>

          <p className="text-xs text-muted-foreground">
            嵌入模型走「设置 → 模型与 API」中的全局配置（全空间共用同一向量空间）；当前：
            {caps?.embedProvider === 'local'
              ? `本地嵌入${caps?.embedLocalModel ? `（${caps.embedLocalModel}）` : ''}`
              : caps?.embeddingsConfigured
                ? `API 嵌入${caps?.embeddingModel ? `（${caps.embeddingModel}）` : ''}`
                : '未配置，将使用关键词检索'}
          </p>

          <Button onClick={submitIndex} disabled={indexing}>
            {indexing ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : <Database className="w-4 h-4 mr-2" />}
            开始索引
          </Button>
        </CardContent>
      </Card>

      {/* 网页粘贴 URL（P0：无递归爬取，仅单页正文抽取） */}
      <Card>
        <CardHeader>
          <div className="flex items-center gap-3">
            <div className="p-2 bg-emerald-500/10 rounded-lg">
              <FolderSearch className="w-5 h-5 text-emerald-500" />
            </div>
            <div>
              <CardTitle>网页收藏</CardTitle>
              <CardDescription>
                粘贴 http(s) 链接（每行一个，单次最多 20 个），系统抓取正文并索引；仅公开页面，不处理登录/付费墙。
              </CardDescription>
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <textarea
            value={webUrlsText}
            onChange={(e) => setWebUrlsText(e.target.value)}
            placeholder={'例如：\nhttps://arxiv.org/abs/2401.00001\nhttps://example.com/blog/post'}
            className="w-full h-20 resize-y rounded-lg border border-border bg-background px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-primary/40"
          />
          <Button onClick={submitWebUrls} disabled={webIndexing}>
            {webIndexing ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : <Database className="w-4 h-4 mr-2" />}
            抓取并索引
          </Button>
        </CardContent>
      </Card>

      <RagQualitySettings />
      <RagRetrievalTester sources={sources} />

      {/* 统计 */}
      {stats && (
        <div className="grid grid-cols-4 gap-3">
          {[
            { label: '索引源', value: stats.sourceCount },
            { label: '文档', value: stats.docCount },
            { label: '切片', value: stats.chunkCount },
            { label: '向量', value: stats.vectorCount },
          ].map((s) => (
            <Card key={s.label}>
              <CardContent className="p-3 text-center">
                <div className="text-2xl font-display font-bold">{s.value}</div>
                <div className="text-xs text-muted-foreground">{s.label}</div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* 索引源列表 */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Database className="w-5 h-5" /> 已配置的索引源
            {isPolling && <Loader2 className="w-4 h-4 animate-spin text-blue-500" />}
          </CardTitle>
        </CardHeader>
        <CardContent>
          {sources.length === 0 ? (
            <p className="text-sm text-muted-foreground py-6 text-center">
              暂无索引源，先在上方添加一个目标路径吧
            </p>
          ) : (
            <div className="space-y-3">
              {sources.map((src) => {
                const meta = STATUS_META[src.status] || STATUS_META.pending
                const kind = src.kind || 'local'
                const isSystem = kind === 'paper' || kind === 'web' || src.id === '__papers__' || src.id === '__web__'
                return (
                  <div key={src.id} className="rounded-lg border border-border p-3">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-medium truncate">{src.name}</span>
                          <Badge variant="secondary" className={cn('flex items-center gap-1', meta.cls)}>
                            {src.status === 'indexing' && <Loader2 className="w-3 h-3 animate-spin" />}
                            {meta.label}
                          </Badge>
                          <Badge variant="secondary" className="bg-violet-500/10 text-violet-600">
                            {KIND_LABELS[kind] || kind}
                          </Badge>
                          {src.embedMode === 'vector' ? (
                            <Badge variant="secondary" className="bg-blue-500/10 text-blue-600">向量</Badge>
                          ) : (
                            <Badge variant="secondary" className="bg-gray-500/10 text-gray-600">关键词</Badge>
                          )}
                          {isSystem && (
                            <Badge variant="secondary" className="bg-gray-500/10 text-gray-500">系统源</Badge>
                          )}
                        </div>
                        <div className="mt-1 text-xs text-muted-foreground break-all">
                          {src.targetPaths.join('  ·  ')}
                        </div>
                        <div className="mt-1 text-xs text-muted-foreground">
                          {src.docCount} 文档 · {src.chunkCount} 切片
                          {src.error && (
                            <span className="ml-2 text-red-600">· {src.error}</span>
                          )}
                        </div>
                        {src.queue && (
                          <div className="mt-2 space-y-1 text-xs text-muted-foreground">
                            <p>排队 {src.queue.pending} 项 · 执行中 {src.queue.running} 项（手动任务优先于待执行的自动论文索引）</p>
                            {src.queue.latestJob && (
                              <>
                                <p>最近任务：{({ queued: '排队', discovering: '扫描文件', extracting: '解析与切片', pipeline: '解析与嵌入并行', embedding: '生成向量', activating: '激活索引', done: '完成', failed: '失败', cancelled: '已取消' } as Record<string, string>)[src.queue.latestJob.phase] || src.queue.latestJob.phase}
                                  {src.queue.latestJob.checkpoint.totalFiles != null && ` · 已解析 ${src.queue.latestJob.checkpoint.processedFiles ?? 0}/${src.queue.latestJob.checkpoint.totalFiles} 文件`}
                                  {src.queue.latestJob.checkpoint.totalChunks != null && ` · 已嵌入 ${src.queue.latestJob.checkpoint.embeddedChunks ?? 0}/${src.queue.latestJob.checkpoint.totalChunks} 片${src.queue.latestJob.phase === 'pipeline' ? '（当前已发现）' : ''}`}
                                </p>
                                {src.queue.latestJob.error && <p className="text-destructive">{src.queue.latestJob.error}</p>}
                                {!!src.queue.latestJob.checkpoint.skippedPaths?.length && (
                                  <details>
                                    <summary className="cursor-pointer">跳过 {src.queue.latestJob.checkpoint.skippedPaths.length} 个文件（未解析或不支持）</summary>
                                    <ul className="mt-1 max-h-40 overflow-auto break-all">
                                      {src.queue.latestJob.checkpoint.skippedPaths.map((path) => <li key={path}>{path}</li>)}
                                    </ul>
                                  </details>
                                )}
                              </>
                            )}
                          </div>
                        )}
                        {/* 索引进度条：indexing 时按 2s 轮询推进，替代干转圈 */}
                        {src.status === 'indexing' && (
                          <div className="mt-2">
                            <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
                              <div
                                className="h-full rounded-full bg-primary transition-[width] duration-500"
                                style={{ width: `${Math.min(100, Math.max(0, src.progress ?? 0))}%` }}
                              />
                            </div>
                            <div className="mt-1 text-[11px] text-muted-foreground">
                              索引中 {Math.min(100, Math.max(0, Math.round(src.progress ?? 0)))}%
                              {src.totalFiles ? ` · ${src.docCount}/${src.totalFiles} 文件` : ''}
                              {src.chunkCount ? ` · ${src.chunkCount} 切片` : ''}
                            </div>
                          </div>
                        )}
                      </div>
                      <div className="flex items-center gap-1 shrink-0">
                        {(src.status === 'indexing' || Boolean(src.queue?.pending || src.queue?.running)) ? (
                          <Button variant="ghost" size="sm" onClick={() => cancelIndex(src.id)}>
                            取消
                          </Button>
                        ) : isSystem ? (
                          <span className="text-xs text-muted-foreground px-2">自动维护</span>
                        ) : (
                          <Button variant="ghost" size="sm" onClick={() => reindex(src.id)} title="重新索引">
                            <RefreshCw className="w-3.5 h-3.5" />
                          </Button>
                        )}
                        {!isSystem && (
                          <Button
                            variant="ghost"
                            size="sm"
                            className="text-red-500"
                            onClick={() => deleteSource(src.id)}
                            title="删除"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </Button>
                        )}
                      </div>
                    </div>

                    {/* 展开文档列表 */}
                    <button
                      className="mt-2 text-xs text-muted-foreground hover:text-foreground"
                      onClick={() => setExpandedSource((v) => (v === src.id ? null : src.id))}
                    >
                      {expandedSource === src.id ? '收起文档' : `查看文档与切片（${src.docCount}）`}
                    </button>
                    {expandedSource === src.id && (
                      <RagDocumentBrowser sourceId={src.id}
                        buildingAvailable={Boolean(src.queue?.running && src.queue.latestJob?.generationId)}
                        updatedAt={src.queue?.latestJob?.updatedAt} />
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </CardContent>
      </Card>

      <p className="text-xs text-muted-foreground flex items-center gap-1">
        <CheckCircle2 className="w-3.5 h-3.5" />
        问答检索请在 Chat Hub 中开启「知识增强」，引用片段显示在消息下方，检索详情可按需点击查看。
      </p>
    </div>
  )
}
