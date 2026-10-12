import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { RagRetrievalDetails, RagRetrievalMetrics } from './RagRetrievalDetails'
import type { RagRetrieval } from '@/types/rag'

const retrieval: RagRetrieval = {
  question: 'apple', topK: 5, mode: 'vector', elapsedMs: 50,
  embedAvailable: true, denseBackend: 'faiss',
  timingsMs: {
    configurationMs: 2, queryEmbeddingMs: 7, vectorSearchMs: 11,
    keywordSearchMs: 13, fallbackScanMs: 0, fusionMs: 17,
  },
  hits: [{
    rank: 1, chunkId: 'c1', sourceId: 's1', docId: 'd1',
    fileName: 'test.txt', filePath: '/test.txt', fileType: 'txt',
    pageStart: 1, pageEnd: 1, content: 'apple', score: 0.9, denseScore: 0.9,
  }],
}

describe('RAG retrieval latency and score meaning', () => {
  it('shows original followup, contextual query and embedding cold start separately', () => {
    const html = renderToStaticMarkup(<RagRetrievalDetails retrieval={{ ...retrieval,
      question: '每一步公式是什么？', searchQuery: 'PCA 主成分分析计算公式', queryStrategy: 'rewritten', queryRewriteMs: 12,
      queryEmbeddingDetails: { coldStart: true, modelLoadMs: 17000, inferenceMs: 18, device: 'cpu', workerPid: 12 },
    }} />)
    expect(html).toContain('每一步公式是什么？')
    expect(html).toContain('实际检索查询：PCA 主成分分析计算公式')
    expect(html).toContain('模型冷启动')
    expect(html).toContain('17000.0 ms')
    expect(html).toContain('分词与推理 18.0 ms')
  })
  it('shows stage latency outside a collapsed details panel', () => {
    const html = renderToStaticMarkup(<RagRetrievalMetrics retrieval={retrieval} />)
    expect(html).toContain('检索耗时：50 ms')
    expect(html).toContain('查询嵌入')
    expect(html).toContain('7.0 ms')
    expect(html).toContain('向量索引召回')
    expect(html).toContain('FAISS CPU 向量检索')
    expect(html).toContain('不含网络传输和回答生成')
    expect(html).not.toContain('<details')
  })

  it('labels distance scores separately from brute force cosine scores', () => {
    const vec = renderToStaticMarkup(<RagRetrievalDetails retrieval={retrieval} />)
    expect(vec).toContain('向量距离换算分')
    expect(vec).not.toContain('余弦相似度')
    const brute = renderToStaticMarkup(
      <RagRetrievalDetails retrieval={{ ...retrieval, denseBackend: 'brute' }} />
    )
    expect(brute).toContain('余弦相似度')
    expect(brute).toContain('逐条向量计算')
  })

  it('shows quality gates, rejection and model fallback alongside precision scores', () => {
    const html = renderToStaticMarkup(<RagRetrievalDetails retrieval={{
      ...retrieval, rerankMode: 'rules', cleanedCandidates: 2, filteredCandidates: 3,
      rerankFallback: '模型目录不存在', needsReindex: true,
      thresholds: { minCosine: 0.35, minKeywordCoverage: 0.25, minRerankScore: 0.5 },
      rejectedCandidates: [{ chunkId: 'noise', fileName: 'noise.txt', reason: '清洗后无正文' }],
      timingsMs: { ...retrieval.timingsMs!, rerankMs: 6 },
      hits: [{ ...retrieval.hits[0], cosineScore: 0.8, keywordCoverage: 1, rerankScore: 0.9 }],
    }} />)
    expect(html).toContain('清洗与精排过滤')
    expect(html).toContain('6.0 ms')
    expect(html).toContain('清洗候选 2')
    expect(html).toContain('过滤候选 3')
    expect(html).toContain('模型精排已回退')
    expect(html).toContain('清洗后无正文')
    expect(html).toContain('重新索引')
    expect(html).toContain('余弦相关度 0.8000')
  })

  it('renders historical snapshots without stage timings', () => {
    const html = renderToStaticMarkup(
      <RagRetrievalDetails retrieval={{ ...retrieval, timingsMs: undefined }} />
    )
    expect(html).toContain('检索耗时')
    expect(html).toContain('apple')
    expect(html).not.toContain('查询嵌入</dt>')
  })
})
