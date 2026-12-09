import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ReturnToChat } from '@/components/chat/return-to-chat'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Header } from '@/components/layout/header'
import { PaperAbstract } from '@/components/paper/paper-abstract'
import { Button } from '@/components/ui/button'
import { PDFPreviewDialog } from '@/components/ui/pdf-viewer'
import { requestJson, ApiError } from '@/services/api'
import type { Paper } from '@/types'

export function PaperDetail({ id, fromChat }: { id: string; fromChat: string | null }) {
  const [paper, setPaper] = useState<Paper>()
  const [error, setError] = useState('')
  const [preview, setPreview] = useState(false)
  const arxivId = paper?.arxivId ?? ''
  const legacyArxivId = /^[a-z][a-z0-9-]*(?:\.[a-z]{2})?\/\d{7}(?:v[1-9]\d*)?$/i.test(arxivId)

  useEffect(() => {
    const controller = new AbortController()
    requestJson<{ paper: Paper }>('/api/papers/record?' + new URLSearchParams({ paperId: id }), { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setPaper(result.paper) })
      .catch(cause => {
        if (!controller.signal.aborted) setError(cause instanceof ApiError && cause.status === 404
          ? '当前空间找不到这篇论文。' : '暂时无法读取论文，请刷新重试。')
      })
    return () => controller.abort()
  }, [id])

  return <div className="flex h-screen flex-col">
    <Header title="论文中心" />
    <div className="flex-1 overflow-auto p-4 sm:p-6">
      <div className="mx-auto max-w-5xl">
        <nav aria-label="论文详情导航" className="flex flex-wrap items-center gap-4">
          <ReturnToChat conversationId={fromChat} />
          <Link to="/paper" className="text-sm text-primary underline">查看论文库</Link>
        </nav>
        {paper ? <article className="mt-4 space-y-4 [overflow-wrap:anywhere]">
          <h1 className="text-2xl font-semibold">{paper.title}</h1>
          <p className="text-sm text-muted-foreground">{[paper.authors.join('、'), paper.publishedDate].filter(Boolean).join(' · ')}</p>
          {legacyArxivId && <a className="text-primary underline" href={'https://arxiv.org/pdf/' + arxivId}
            target="_blank" rel="noopener noreferrer">在 arXiv 打开原文 PDF</a>}
          {arxivId && !arxivId.includes('/') && (paper.localPath || paper.pdfUrl) && (
            <Button variant="outline" onClick={() => setPreview(true)}>打开原文 PDF</Button>
          )}
          {paper.abstract && (
            <section>
              <h2 className="mb-1 font-semibold">摘要</h2>
              <PaperAbstract text={paper.abstract} />
            </section>
          )}
          {paper.summary && <section><h2 className="mb-1 font-semibold">论文总结</h2><div className="prose prose-sm dark:prose-invert">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{paper.summary}</ReactMarkdown>
          </div></section>}
        </article> : <p role="status" className="mt-4">{error || '正在读取论文…'}</p>}
      </div>
      {paper && preview && <PDFPreviewDialog isOpen={preview} url={'/api/papers/' + encodeURIComponent(arxivId) + '/pdf'}
        title={paper.title} onClose={() => setPreview(false)} />}
    </div>
  </div>
}
