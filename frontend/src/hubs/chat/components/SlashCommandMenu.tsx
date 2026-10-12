import { Loader2, Search } from 'lucide-react'
import { cn } from '@/utils'
import type { ChatCommand } from '../services/commandApi'

export function SlashCommandMenu({ open, matches, status, selectedIndex, choose, listId }: {
  open: boolean
  matches: ChatCommand[]
  status: 'loading' | 'ready' | 'error'
  selectedIndex: number
  choose: (command: ChatCommand) => void
  listId: string
}) {
  if (!open) return null
  return <div className="absolute bottom-full left-0 right-0 z-50 mb-2 min-w-0 overflow-hidden rounded-xl border bg-popover text-popover-foreground shadow-lg">
    <div className="border-b px-3 py-2 text-xs text-muted-foreground">选择技能</div>
    <div id={listId} role="listbox" aria-label="可用聊天命令" className="max-h-[min(320px,45vh)] overflow-y-auto p-1">
      {status === 'loading' && <p role="status" className="flex items-center gap-2 px-3 py-3 text-sm"><Loader2 className="h-4 w-4 animate-spin" />正在读取可用命令…</p>}
      {status === 'error' && <p role="status" className="px-3 py-3 text-sm">读取失败，请重新输入 / 重试。</p>}
      {status === 'ready' && !matches.length && <p role="status" className="px-3 py-3 text-sm text-muted-foreground">没有可用的匹配命令。可检查专家工具配置或技能启用状态。</p>}
      {matches.map((command, index) => <button key={command.name} id={`${listId}-${index}`} role="option" aria-selected={index === selectedIndex}
        type="button" tabIndex={-1} onMouseDown={event => event.preventDefault()} onClick={() => choose(command)}
        title={command.description}
        className={cn('flex w-full min-w-0 items-center gap-2 rounded-lg px-3 py-2 text-left hover:bg-accent', index === selectedIndex && 'bg-accent')}>
        <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
        <span className="shrink-0 whitespace-nowrap text-sm font-medium">{command.title}</span>
        <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">{command.description}</span>
      </button>)}
    </div>
    <div className="border-t px-3 py-2 text-[11px] text-muted-foreground">↑↓ 选择 · Enter / Tab 填入 · Esc 关闭</div>
  </div>
}
