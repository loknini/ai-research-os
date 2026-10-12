import type { RagRetrieval } from '@/types/rag'
import { RagProvenance, RagOriginalButton } from './RagProvenance'

const MODES: Record<string, string> = {
  vector: '向量与关键词融合', keyword: '关键词', empty: '无结果', error: '检索失败',
}

const BACKENDS: Record<string, string> = {
  faiss: 'FAISS CPU 向量检索', vec: '历史向量检索', brute: '逐条向量计算', none: '未使用向量',
}

const STAGES = [
  ['configurationMs', '索引与配置检查'],
  ['queryEmbeddingMs', '查询嵌入'],
  ['vectorSearchMs', '向量索引召回'],
  ['keywordSearchMs', '关键词召回'],
  ['fallbackScanMs', '回退扫描'],
  ['fusionMs', '正文读取与融合排序'],
  ['rerankMs', '清洗与精排过滤'],
] as const

export function RagRetrievalMetrics({ retrieval }: { retrieval: RagRetrieval }) {
  return (
    <div className="space-y-2 rounded-lg border border-border/60 bg-muted/20 p-3 text-xs">
      <p className="text-sm font-medium">
        检索耗时：{retrieval.elapsedMs} ms（{(retrieval.elapsedMs / 1000).toFixed(2)} 秒）
      </p>
      <p className="text-muted-foreground">
        计时范围：后端检索全过程，包含追问改写与查询嵌入；不含网络传输和回答生成。
        首次请求可能包含模型加载。
      </p>
      <p>向量检索方式：{BACKENDS[retrieval.denseBackend] || retrieval.denseBackend}</p>
      {retrieval.indexRefreshMs != null && <p>索引加载与刷新：{retrieval.indexRefreshMs.toFixed(1)} ms（包含在向量召回耗时中）</p>}
      {!!retrieval.queryRewriteMs && <p>追问查询改写：{retrieval.queryRewriteMs.toFixed(1)} ms</p>}
      {retrieval.queryEmbeddingDetails && <p>
        查询嵌入：{retrieval.queryEmbeddingDetails.coldStart ? '模型冷启动' : '复用已加载模型'}
        {' · '}加载/等待 {(retrieval.queryEmbeddingDetails.modelLoadMs ?? 0).toFixed(1)} ms
        {' · '}分词与推理 {(retrieval.queryEmbeddingDetails.inferenceMs ?? 0).toFixed(1)} ms
        {' · '}{retrieval.queryEmbeddingDetails.device} · 进程 {retrieval.queryEmbeddingDetails.workerPid}
      </p>}
      {retrieval.vectorDegradedReason && <p className="text-amber-600">向量索引异常，已回退逐条计算：{retrieval.vectorDegradedReason}</p>}
      {retrieval.timingsMs && (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-3">
          {STAGES.map(([key, label]) => (
            <div key={key}>
              <dt className="text-muted-foreground">{label}</dt>
              <dd>{(retrieval.timingsMs?.[key] ?? 0).toFixed(1)} ms</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  )
}

export function RagRetrievalDetails({ retrieval, citedRanks = [], showMetrics = true }: {
  retrieval: RagRetrieval
  citedRanks?: number[]
  showMetrics?: boolean
}) {
  return (
    <details className="mt-3 rounded-xl border border-border/60 bg-muted/20 text-xs">
      <summary className="cursor-pointer px-3 py-2 font-medium">
        本次检索详情 · 命中 {retrieval.hits.length}/{retrieval.topK} · {MODES[retrieval.mode] || retrieval.mode}
        {' · 检索耗时 '}{retrieval.elapsedMs} ms
      </summary>
      <div className="space-y-3 border-t border-border/50 p-3">
        {showMetrics && <RagRetrievalMetrics retrieval={retrieval} />}
        <p className="whitespace-pre-wrap break-words">检索问题：{retrieval.question}</p>
        {retrieval.searchQuery && retrieval.searchQuery !== retrieval.question && <div>
          <p className="whitespace-pre-wrap break-words">实际检索查询：{retrieval.searchQuery}</p>
          <p className="text-muted-foreground">{retrieval.queryStrategy === 'rewritten' ? '已结合最近对话补全主题' : '查询改写不可用，使用最近用户主题与当前问题'}</p>
        </div>}
        {retrieval.reason && <p className="text-amber-700 dark:text-amber-400">{retrieval.reason}</p>}
        <p className="text-muted-foreground break-all">
          {retrieval.embeddingModel && <>当前模型：{retrieval.embeddingModel} · </>}
          {retrieval.indexModel && <>索引模型：{retrieval.indexModel} · </>}
          向量候选 {retrieval.denseCandidates ?? 0} · 关键词候选 {retrieval.sparseCandidates ?? 0}
        </p>
        {retrieval.rerankMode && <div className="space-y-1 text-muted-foreground">
          <p>精排：{({ rules: '规则精排', local: '本地 Cross-Encoder', off: '已关闭' } as Record<string, string>)[retrieval.rerankMode] || retrieval.rerankMode}
            {' · '}清洗候选 {retrieval.cleanedCandidates ?? 0} · 过滤候选 {retrieval.filteredCandidates ?? 0}
            {!!retrieval.rerankEvaluated && <> · 模型精排 {retrieval.rerankEvaluated} 条</>}
          </p>
          {retrieval.thresholds && <p>门槛：余弦 {retrieval.thresholds.minCosine} / 关键词覆盖 {retrieval.thresholds.minKeywordCoverage} / 模型精排 {retrieval.thresholds.minRerankScore}</p>}
          {retrieval.rerankFallback && <p className="text-amber-700 dark:text-amber-400">模型精排已回退：{retrieval.rerankFallback}</p>}
          {retrieval.needsReindex && <p className="text-amber-700 dark:text-amber-400">候选中检测到推广提示，已清理返回正文；重新索引后清洗结果才会用于向量。</p>}
          {!!retrieval.rejectedCandidates?.length && <details>
            <summary className="cursor-pointer">查看过滤原因（最多 10 条）</summary>
            {retrieval.rejectedCandidates.map((candidate) => <p key={candidate.chunkId} className="mt-1 break-words">{candidate.fileName}：{candidate.reason}</p>)}
          </details>}
        </div>}
        {retrieval.hits.length === 0 && <p className="text-muted-foreground">没有片段通过检索与相关性筛选。可检查来源或调整门槛。</p>}
        {retrieval.hits.map((hit) => (
          <details key={hit.chunkId} className="rounded-lg border border-border/60 bg-background/50">
            <summary className="cursor-pointer px-3 py-2 break-words">
              [{hit.rank}] {hit.title || hit.fileName} · {hit.fileType === 'pdf' ? 'PDF 第' : '文本第'} {hit.pageStart}{hit.pageEnd !== hit.pageStart ? `–${hit.pageEnd}` : ''} 页
              {citedRanks.includes(hit.rank) && <span className="ml-2 text-primary">回答已引用</span>}
            </summary>
            <div className="space-y-2 px-3 pb-3">
              <p className="text-muted-foreground">
                {hit.denseScore != null && <>{['faiss', 'vec'].includes(retrieval.denseBackend) ? '向量距离换算分' : '余弦相似度'} {hit.denseScore.toFixed(4)} · </>}
                {hit.sparseScore != null && <>关键词召回分 {hit.sparseScore.toFixed(4)} · </>}
                {hit.fusionScore != null && <>融合排序分 {hit.fusionScore.toFixed(6)} · </>}
                {hit.cosineScore != null && <>余弦相关度 {hit.cosineScore.toFixed(4)} · </>}
                {hit.keywordCoverage != null && <>关键词覆盖 {hit.keywordCoverage.toFixed(2)} · </>}
                {hit.rerankScore != null && <>精排分 {hit.rerankScore.toFixed(4)}</>}
              </p>
              <RagProvenance provenance={hit.provenance} />
              <RagOriginalButton docId={hit.docId} fileType={hit.fileType} pageStart={hit.pageStart} provenance={hit.provenance} />
              <p className="break-all text-muted-foreground">来源：{hit.filePath || hit.url} · 切片 ID：{hit.chunkId}</p>
              <p className="max-h-72 overflow-auto whitespace-pre-wrap break-words border-l-2 border-primary/30 pl-2 leading-relaxed">{hit.content}</p>
              {hit.url && <a className="text-primary underline" href={hit.url} target="_blank" rel="noreferrer">打开来源</a>}
            </div>
          </details>
        ))}
        <p className="text-muted-foreground">这里显示送入回答上下文的全部命中；引用卡片只显示回答实际引用的片段。分数用于排序，不代表正确率。</p>
      </div>
    </details>
  )
}
