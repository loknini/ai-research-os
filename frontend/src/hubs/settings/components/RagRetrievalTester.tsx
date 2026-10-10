import { useEffect, useRef, useState } from 'react'
import { apiRequest } from '@/services/api'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { RagRetrievalDetails, RagRetrievalMetrics } from '@/components/RagRetrievalDetails'
import type { RagRetrieval } from '@/types/rag'

export function RagRetrievalTester({ sources }: { sources: { id: string; name: string }[] }) {
  const [question, setQuestion] = useState('')
  const [sourceId, setSourceId] = useState('')
  const [topK, setTopK] = useState(5)
  const [retrieval, setRetrieval] = useState<RagRetrieval | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const controllerRef = useRef<AbortController | null>(null)
  useEffect(() => () => controllerRef.current?.abort(), [])

  const retrieve = async () => {
    const controller = new AbortController()
    controllerRef.current = controller
    setBusy(true)
    setError('')
    setRetrieval(null)
    try {
      const r = await apiRequest('/api/rag/retrieve', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: question.trim(), topK, sourceIds: sourceId ? [sourceId] : null }),
        signal: controller.signal, timeoutMs: 120000,
      })
      const data = await r.json()
      if (!data.success) throw new Error(data.message || '检索失败')
      setRetrieval(data)
    } catch (e) {
      setError(controller.signal.aborted ? '已取消检索' : e instanceof Error ? e.message : '检索失败')
    } finally {
      setBusy(false)
      controllerRef.current = null
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>检索测试</CardTitle>
        <CardDescription>输入问题，直接查看命中切片与分数。只执行检索，不生成回答；无需等待整个论文库索引完成。</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <label className="block text-sm">检索问题
          <textarea value={question} onChange={(e) => setQuestion(e.target.value)} disabled={busy}
            placeholder="例如：这篇论文如何处理长文本检索？" className="mt-1 w-full rounded-md border border-border bg-background p-2" />
        </label>
        <div className="flex flex-wrap items-center gap-3">
          <label className="text-sm">来源
            <select className="ml-2 max-w-64 rounded-md border border-border bg-background p-1.5" value={sourceId} disabled={busy} onChange={(e) => setSourceId(e.target.value)}>
              <option value="">全部已生效来源</option>
              {sources.map((source) => <option key={source.id} value={source.id}>{source.name}</option>)}
            </select>
          </label>
          <label className="text-sm">Top-K
            <select className="ml-2 rounded-md border border-border bg-background p-1.5" value={topK} disabled={busy} onChange={(e) => setTopK(Number(e.target.value))}>
              {[3, 5, 10, 20].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <Button onClick={() => void retrieve()} disabled={busy || !question.trim() || sources.length === 0}>{busy ? '检索中…' : '开始检索'}</Button>
          {busy && <Button variant="outline" onClick={() => controllerRef.current?.abort()}>取消</Button>}
        </div>
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        {retrieval && <>
          <RagRetrievalMetrics retrieval={retrieval} />
          <RagRetrievalDetails retrieval={retrieval} showMetrics={false} />
        </>}
      </CardContent>
    </Card>
  )
}
