import { ChevronLeft, PanelLeft, Plus } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ContextRing } from './ContextRing'
import { DocumentSources } from './DocumentSources'
import type { DocumentScope } from '../services/documentScope'
import { ExpertSettings } from './ExpertSettings'
import { cn } from '@/utils'
import type { ChatContextInfo, ExpertSnapshot } from '../types'

interface BranchTip {
  index: number
  count: number
  role: string
}

interface ChatHeaderProps {
  drawerOpen: boolean
  onToggleDrawer: () => void
  sidebarCollapsed: boolean
  onToggleSidebar: () => void
  conversationTitle?: string
  conversationId?: string
  expertSnapshot?: ExpertSnapshot
  isGenerating: boolean
  onExpertSaved: (id: string, snapshot: ExpertSnapshot) => void
  hasConversation: boolean
  onNewConversation: () => void
  branchTip: BranchTip | null
  contextInfo: ChatContextInfo | null
  contextExpanded: boolean
  onToggleContext: () => void
  scope: DocumentScope
  onSaveScope: (value: DocumentScope) => Promise<void>
}

export function ChatHeader({
  drawerOpen,
  onToggleDrawer,
  sidebarCollapsed,
  onToggleSidebar,
  conversationTitle,
  conversationId,
  expertSnapshot,
  isGenerating,
  onExpertSaved,
  hasConversation,
  onNewConversation,
  branchTip,
  contextInfo,
  contextExpanded,
  onToggleContext,
  scope, onSaveScope,
}: ChatHeaderProps) {
  return (
    <>
        {/* 顶部栏 */}
        <div className="min-h-14 border-b flex flex-wrap items-center justify-between gap-2 px-4 py-2">
          <div className="flex items-center gap-2 min-w-0">
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7"
              onClick={onToggleDrawer}
              aria-label={drawerOpen ? '收起对话列表' : '展开对话列表'}
              title={drawerOpen ? '收起对话列表' : '展开对话列表'}
            >
              <PanelLeft className="w-4 h-4" />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={onToggleSidebar}
              className="lg:hidden"
            >
              <ChevronLeft
                className={cn('w-4 h-4 transition-transform', sidebarCollapsed && 'rotate-180')}
              />
            </Button>
            <h2 className="font-semibold text-sm truncate max-w-[35vw]">
              {conversationTitle || 'AI 助手'}
            </h2>
            {/* 会话内新建对话：免去点开列表再新建（旧生成在后台继续跑，由全局观察器提醒） */}
            <Button
              variant="ghost"
              size="icon"
              className="h-8 w-8"
              title="新建对话"
              onClick={onNewConversation}
            >
              <Plus className="w-4 h-4" />
            </Button>
            {branchTip && (
              <span
                className="inline-flex items-center rounded-full bg-primary/10 px-2 py-0.5 text-[10px] font-medium text-primary"
                title={`当前显示该${branchTip.role === 'user' ? '提问' : '回复'}的第 ${branchTip.index}/${branchTip.count} 个版本`}
              >
                版本 {branchTip.index}/{branchTip.count}
              </span>
            )}
          </div>
          {hasConversation && (
            <div className="flex flex-wrap items-center gap-2 min-w-0">
              {conversationId && <ExpertSettings key={conversationId} conversationId={conversationId} snapshot={expertSnapshot} disabled={isGenerating} onSaved={onExpertSaved} />}
              {contextInfo && (
                <ContextRing
                  value={contextInfo.estimated_tokens}
                  limit={contextInfo.limit}
                  compressed={contextInfo.compressed}
                  lastUsage={contextInfo.last_usage}
                  cumulativeUsage={contextInfo.cumulative_usage}
                  expanded={contextExpanded}
                  onToggle={onToggleContext}
                />
              )}
              <DocumentSources key={conversationId} scope={scope} onSave={onSaveScope} disabled={isGenerating} />
            </div>
          )}
        </div>
    </>
  )
}
