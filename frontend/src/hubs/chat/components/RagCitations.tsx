import { BookOpen } from 'lucide-react'
import { cn } from '@/utils'
import { RagSource } from '../types'
import { RagProvenance, RagOriginalButton } from '@/components/RagProvenance'
import { ChatLink } from './ChatLink'

export function RagCitations({ sources, openRank, onOpenRank, conversationId, onOpenReference }: {
  sources: RagSource[]
  openRank: number | null
  onOpenRank: (rank: number | null) => void
  conversationId?: string
  onOpenReference?: () => void
}) {
  if (!sources.length) return null
  const documentCount = new Set(sources.map(s => s.attachmentId || s.docId || s.url || s.filePath || s.fileName)).size
  return (
    <div id="rag-citations" className="mt-3 rounded-xl border border-border/60 bg-muted/30 p-3">
      <div className="flex items-center gap-2 text-xs text-muted-foreground mb-2">
        <BookOpen className="w-3.5 h-3.5" />
        <span>引用了 {documentCount} 份资料，共 {sources.length} 个片段</span>
        <span className="text-[10px] text-muted-foreground/70">点击角标或卡片展开片段</span>
      </div>
      <div className="space-y-1.5">
        {sources.map((s) => {
          const open = openRank === s.rank
          const pagePrefix = s.fileType === 'pdf' ? 'PDF 第' : '文本第'
          const pageLabel = s.pageEnd && s.pageEnd !== s.pageStart ? `${pagePrefix} ${s.pageStart}-${s.pageEnd} 页` : `${pagePrefix} ${s.pageStart} 页`
          const title = s.title || s.fileName
          return (
            <div
              key={s.rank}
              id={`rag-cite-${s.rank}`}
              className={cn('w-full text-left rounded-lg bg-background/60 border px-2.5 py-2 transition-colors', open ? 'border-primary/40 bg-primary/5' : 'border-border/50 hover:bg-background')}
            >
              <button type="button" onClick={() => onOpenRank(open ? null : s.rank)} aria-expanded={open} className="flex w-full items-center gap-2 text-left text-xs">
                <span className="inline-flex h-4 w-4 items-center justify-center rounded bg-primary/15 text-primary text-[10px] font-semibold flex-shrink-0">{s.rank}</span>
                <span className="font-medium truncate flex-1" title={s.url || s.filePath}>{title}</span>
                <span className="text-[10px] text-muted-foreground whitespace-nowrap flex-shrink-0">{pageLabel}</span>
              </button>
              {s.url && (
                <ChatLink href={s.url} conversationId={conversationId} onOpenReference={onOpenReference}
                  className="mt-1 block truncate text-[10px] text-primary/80 hover:underline"
                >
                  {s.url}
                </ChatLink>
              )}
              {open && <div className="mt-2 space-y-2">
                <RagProvenance provenance={s.provenance} />
                <RagOriginalButton docId={s.docId} attachmentId={s.attachmentId} conversationId={s.conversationId} fileType={s.fileType} pageStart={s.pageStart} provenance={s.provenance} />
                <p className="mt-1.5 text-[11px] leading-relaxed text-muted-foreground whitespace-pre-wrap border-l-2 border-border pl-2 max-h-44 overflow-auto">{s.snippet}</p>
              </div>}
            </div>
          )
        })}
      </div>
    </div>
  )
}
