import type { RagRetrieval } from '@/types/rag'
import { RagRetrievalDetails } from '@/components/RagRetrievalDetails'
import { memo, useCallback, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { stripToolCallTrace } from '@/utils'
import type { ChatContentPart, RagSource, ReasoningStep, WorkspaceRefs } from '../types'
import MessageContent from './MessageContent'
import { RagCitations } from './RagCitations'
import { ReasoningPanel } from './ReasoningPanel'
import { extractTextFromContent } from '../messageUtils'
import { workspaceDetailHref } from '@/utils/chatLinks'

const skillActionLabels = { read: '已读取技能', created: '已创建技能', updated: '已更新技能', reused: '已复用技能' }

function SkillResultLinks({ steps, onOpen }: { steps: ReasoningStep[]; onOpen?: () => void }) {
  const linked = new Map<string, { name: string; action: keyof typeof skillActionLabels; replay: boolean }>()
  for (const step of steps) {
    if (step.kind !== 'tool' || step.status !== 'success' || step.result?.success !== true) continue
    const read = step.name === 'read_personal_skill'
    const replay = step.name === 'assess_skill_change' && step.result.decision === 'already_applied'
    if (!read && !replay && step.name !== 'save_personal_skill') continue
    const result = replay ? step.result.receipt : step.result
    if (result?.success !== true) continue
    const skill = read ? result : result.skill
    const action = read ? 'read' : result.action
    if (!read && action !== 'created' && action !== 'updated' && action !== 'reused') continue
    if (typeof skill?.id !== 'string' || !/^[a-f0-9]{32}$/.test(skill.id) ||
        typeof skill.name !== 'string' || !skill.name.trim() || !Number.isSafeInteger(skill.version) || skill.version < 1) continue
    const path = `/settings?skill=${skill.id}&version=${skill.version}#extensions`
    const prior = linked.get(path)
    if (prior && (action === 'read' || prior.action === 'created' || prior.action === 'updated')) continue
    linked.set(path, { name: `${skill.name} · v${skill.version}`, action, replay })
  }
  if (!linked.size) return null
  return <ul aria-label="个人技能记录" className="space-y-1 text-sm">
    {[...linked].map(([path, item]) => <li key={path} className="flex flex-wrap items-baseline gap-x-2">
      <span className="text-muted-foreground">{item.replay ? '此前' : ''}{skillActionLabels[item.action]}</span>
      <Link to={path} onClick={onOpen} className="break-words text-primary underline">{item.name}</Link>
    </li>)}
  </ul>
}

function AssistantContent({
  content,
  sources,
  onCitationClick,
  conversationId,
  onOpenReference,
}: {
  content: string | ChatContentPart[]
  sources?: RagSource[]
  onCitationClick?: (rank: number) => void
  conversationId?: string
  onOpenReference?: () => void
}) {
  const text = typeof content === 'string' ? content : extractTextFromContent(content)
  const clean = useMemo(() => stripToolCallTrace(text), [text])
  return <MessageContent content={clean} citationSources={sources} onCitationClick={onCitationClick}
    conversationId={conversationId} onOpenReference={onOpenReference} />
}

export const AssistantMessageBody = memo(function AssistantMessageBody({
  content,
  reasoning,
  sources,
  retrieval,
  workspaceRefs,
  onOpenReference,
  conversationId,
}: {
  content: string | ChatContentPart[]
  reasoning?: ReasoningStep[]
  sources?: RagSource[]
  retrieval?: RagRetrieval
  workspaceRefs?: WorkspaceRefs
  onOpenReference?: () => void
  conversationId?: string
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
        conversationId={conversationId}
        onOpenReference={onOpenReference}
      />
      {reasoning && <SkillResultLinks steps={reasoning} onOpen={onOpenReference} />}
      {!!workspaceRefs?.papers?.length && (
        <ol aria-label="论文清单" className="list-outside list-decimal space-y-1 pl-6">
          {workspaceRefs.papers.map(paper => (
            <li key={paper.id}>
              <Link className="break-words text-primary underline" to={workspaceDetailHref('paper', paper.id, conversationId)} onClick={onOpenReference}>{paper.title}</Link>
            </li>
          ))}
        </ol>
      )}
      {workspaceRefs?.focusPaper && !workspaceRefs.papers?.some(paper => paper.id === workspaceRefs.focusPaper?.id) && (
        <Link className="block break-words text-primary underline" to={workspaceDetailHref('paper', workspaceRefs.focusPaper.id, conversationId)} onClick={onOpenReference}>{workspaceRefs.focusPaper.title}</Link>
      )}
      {!!workspaceRefs?.notes?.length && (
        <ol aria-label="笔记原文" className="list-outside list-decimal space-y-2 pl-6">
          {workspaceRefs.notes.map(note => (
            <li key={note.id}>
              <Link className="break-words text-primary underline" to={workspaceDetailHref('note', note.id, conversationId)} onClick={onOpenReference}>{note.title}</Link>
              {note.excerpt && <blockquote className="mt-1 whitespace-pre-wrap break-words border-l-2 border-border pl-2 text-sm">{note.excerpt}</blockquote>}
            </li>
          ))}
        </ol>
      )}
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
        <RagCitations sources={sources} openRank={openRank} onOpenRank={setOpenRank}
          conversationId={conversationId} onOpenReference={onOpenReference} />
      )}
    </>
  )
})
