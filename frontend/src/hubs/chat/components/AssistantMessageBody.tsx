import type { RagRetrieval } from '@/types/rag'
import { RagRetrievalDetails } from '@/components/RagRetrievalDetails'
import { memo, useCallback, useMemo, useState } from 'react'
import { stripToolCallTrace } from '@/utils'
import type { ChatContentPart, RagSource, ReasoningStep } from '../types'
import MessageContent from './MessageContent'
import { RagCitations } from './RagCitations'
import { ReasoningPanel } from './ReasoningPanel'
import { extractTextFromContent } from '../messageUtils'

function AssistantContent({
  content,
  sources,
  onCitationClick,
}: {
  content: string | ChatContentPart[]
  sources?: RagSource[]
  onCitationClick?: (rank: number) => void
}) {
  const text = typeof content === 'string' ? content : extractTextFromContent(content)
  const clean = useMemo(() => stripToolCallTrace(text), [text])
  return <MessageContent content={clean} citationSources={sources} onCitationClick={onCitationClick} />
}

export const AssistantMessageBody = memo(function AssistantMessageBody({
  content,
  reasoning,
  sources,
  retrieval,
}: {
  content: string | ChatContentPart[]
  reasoning?: ReasoningStep[]
  sources?: RagSource[]
  retrieval?: RagRetrieval
}) {
  const [openRank, setOpenRank] = useState<number | null>(null)
  const [showRetrieval, setShowRetrieval] = useState(false)
  const handleCitationClick = useCallback((rank: number) => {
    setOpenRank((previous) => (previous === rank ? null : rank))
    setTimeout(() => {
      document.getElementById(`rag-cite-${rank}`)?.scrollIntoView({
        behavior: 'smooth',
        block: 'nearest',
      })
    }, 60)
  }, [])

  return (
    <>
      {reasoning && reasoning.length > 0 && <ReasoningPanel steps={reasoning} />}
      <AssistantContent
        content={content}
        sources={sources}
        onCitationClick={sources?.length ? handleCitationClick : undefined}
      />
      {retrieval && (
        <div>
          <button type="button" className="text-xs text-muted-foreground hover:text-foreground"
            aria-expanded={showRetrieval} onClick={() => setShowRetrieval((previous) => !previous)}>
            {showRetrieval ? '收起检索详情' : '查看检索详情'}
          </button>
          {showRetrieval && <RagRetrievalDetails retrieval={retrieval} citedRanks={sources?.map((s) => s.rank)} />}
        </div>
      )}
      {sources && sources.length > 0 && (
        <RagCitations sources={sources} openRank={openRank} onOpenRank={setOpenRank} />
      )}
    </>
  )
})
