import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Activity, ArrowUpRight, ChevronLeft, ChevronRight, RefreshCw, ShieldAlert, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn, formatRelativeTime } from '@/utils'
import { resolveAgentName } from '@/utils/agentNodes'
import { type ActivityPage, type ActivityRun, PAGE_SIZE, watchActivity } from './activityFeed'

const PHASES: Record<string, string> = {
  queued: '等待领取', preparing: '准备工作区', analyzing: '分析', implementing: '实现',
  testing: '测试', reviewing: '审查', awaiting_apply: '等待应用',
}

const EVENTS: Record<string, string> = {
  run_start: '运行开始', run_queued: '进入队列', start: '角色启动', phase_start: '阶段开始',
  progress: '进度更新', complete: '阶段完成', node_start: '节点开始执行', node_queued: '节点排队',
  node_complete: '节点完成', node_failed: '节点失败', node_skipped: '节点已跳过', node_warning: '节点警告',
  tool_approval: '工具审批状态更新', context_compressed: '已压缩上下文', workflow_complete: '协作完成',
  development_phase_start: '研发阶段开始', development_phase_complete: '研发阶段完成',
  development_phase_failed: '研发阶段失败', development_files_written: '已写入文件',
  development_tests_complete: '已完成测试', development_context_read: '已读取补充上下文',
}

export function ActivityItem({ run, onNavigate }: { run: ActivityRun; onNavigate: () => void }) {
  const waiting = run.pendingApprovals.length > 0
  const status = waiting ? '待审批' : run.status === 'pending' ? '排队中' : '运行中'
  const team = run.teamName || (run.runKind === 'development' ? '研发工作区' : '专家团队')
  const context = [run.projectName, team].filter(Boolean).join(' · ')
  const title = run.taskTitle || run.requirement || '未命名运行'
  const phase = run.phase && (PHASES[run.phase] || run.phase)
  const names = new Map(run.activeNodes.map(node => [node.id,
    node.name && node.name !== node.id ? node.name : resolveAgentName(node.id)]))
  const nodes = Array.from(names.values()).join('、')
  const tools = run.pendingApprovals.map(item => item.nodeId
    ? (names.get(item.nodeId) || resolveAgentName(item.nodeId)) + ' · ' + item.tool : item.tool).join('、')
  return (
    <li>
      <Link to={'/agent-runs?run=' + encodeURIComponent(run.id) + (waiting ? '&tab=approvals' : '')}
        onClick={onNavigate}
        className="group block space-y-1.5 rounded-lg px-3 py-3 hover:bg-muted/60 focus-visible:outline-primary">
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <span className={cn('inline-flex shrink-0 items-center gap-1.5 font-medium',
            waiting ? 'text-amber-700 dark:text-amber-400' : run.status === 'running' && 'text-primary')}>
            {waiting ? <ShieldAlert size={13} aria-hidden /> : <span className="h-1.5 w-1.5 rounded-full bg-current" />}
            {status}
          </span>
          <span className="min-w-0 truncate" title={context}>{context}</span>
          <time dateTime={new Date(run.updatedAt).toISOString()} className="ml-auto shrink-0">
            {formatRelativeTime(run.updatedAt)}
          </time>
        </div>
        <div className="flex items-start justify-between gap-2">
          <span className="min-w-0 line-clamp-2 break-words text-sm font-semibold" title={title}>{title}</span>
          <ArrowUpRight aria-hidden size={16} className="shrink-0 text-muted-foreground group-hover:text-primary" />
        </div>
        {run.requirement && run.requirement !== title && <p className="line-clamp-2 break-words text-xs text-muted-foreground">
          {run.requirement}
        </p>}
        {(nodes || phase) && <p className="break-words text-xs text-muted-foreground">
          {[phase, nodes && '当前角色 · ' + nodes].filter(Boolean).join(' · ')}
        </p>}
        {waiting && <p className="line-clamp-2 break-words text-xs text-amber-700 dark:text-amber-400" title={tools}>
          待审工具 · {tools}
        </p>}
        {run.lastEvent && <p className="line-clamp-2 break-words text-xs text-muted-foreground">
          最近动态 · {run.lastEvent.message || EVENTS[run.lastEvent.type] || run.lastEvent.type}
        </p>}
      </Link>
    </li>
  )
}

export function ActivityOverview({ collapsed }: { collapsed: boolean }) {
  const titleId = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const watcher = useRef<ReturnType<typeof watchActivity>>()
  const [offset, setOffset] = useState(0)
  const [snapshot, setSnapshot] = useState<{ page: ActivityPage; offset: number; time: number }>()
  const [health, setHealth] = useState<'ready' | 'stale' | 'error'>('ready')

  useEffect(() => {
    const feed = watchActivity(offset, {
      updated(page) {
        setSnapshot({ page, offset, time: Date.now() })
        setHealth('ready')
        if (offset && offset >= page.activeCount) {
          setOffset(Math.max(0, Math.floor((page.activeCount - 1) / PAGE_SIZE) * PAGE_SIZE))
        }
      },
      failed: () => setHealth('error'),
      stale: () => setHealth('stale'),
    })
    watcher.current = feed
    return () => feed.stop()
  }, [offset])

  const totals = snapshot?.page
  const page = snapshot?.offset === offset ? snapshot.page : undefined
  const stale = health !== 'ready'
  const count = stale ? '?' : totals?.activeCount ?? '…'
  const label = 'Agent 状态总览'
  const summary = stale
    ? snapshot ? '上次状态待更新' : '状态暂不可用'
    : totals ? totals.activeCount + ' 项在途，其中 ' + totals.waitingCount + ' 项待审批' : '正在读取'
  const close = () => dialog.current?.close()

  return <>
    <Button type="button" variant="outline" aria-label={label + '，' + summary} aria-haspopup="dialog"
      title={label + ' · ' + summary} className={cn('relative gap-2', collapsed ? 'h-10 w-10 p-0' : 'w-full justify-start px-3')}
      onClick={() => { dialog.current?.showModal(); void watcher.current?.refresh() }}>
      <Activity aria-hidden size={16} className="shrink-0 text-primary" />
      {!collapsed && <span className="truncate">{label}</span>}
      <span className={cn('rounded-full bg-muted px-1.5 text-xs tabular-nums',
        !!totals?.waitingCount && !stale && 'bg-amber-100 text-amber-800 dark:bg-amber-900 dark:text-amber-200',
        collapsed ? 'absolute -right-2 -top-1.5' : 'ml-auto')}>{count}</span>
    </Button>
    <dialog ref={dialog} aria-labelledby={titleId} onClose={() => setOffset(0)}
      onClick={event => { if (event.target === event.currentTarget) close() }}
      className="m-auto w-[calc(100%_-_2rem)] max-w-xl overflow-hidden rounded-xl border bg-background p-0 text-foreground shadow-2xl backdrop:bg-black/40">
      <div className="flex max-h-[85dvh] select-text flex-col">
        <header className="flex shrink-0 items-start justify-between gap-2 border-b px-4 py-3 sm:px-6">
          <div className="min-w-0">
            <h2 id={titleId} className="text-lg font-semibold">{label}</h2>
            <p className="mt-1 text-xs text-muted-foreground">当前空间{totals && ' · ' + totals.activeCount + ' 项在途，其中 ' + totals.waitingCount + ' 项待审批'}</p>
          </div>
          <div className="flex shrink-0">
            <Button variant="ghost" size="icon" aria-label="刷新状态" onClick={() => void watcher.current?.refresh()}><RefreshCw size={16} /></Button>
            <Button variant="ghost" size="icon" aria-label="关闭总览" onClick={close}><X size={18} /></Button>
          </div>
        </header>
        <div className="min-h-0 overflow-y-auto px-2 py-2 sm:px-3">
          {stale && <p role="status" className="m-2 rounded-md bg-muted px-3 py-2 text-sm">
            {health === 'error' ? '刷新失败，将自动重试。' : '正在重新同步。'}
            {snapshot && '上次同步于 ' + new Date(snapshot.time).toLocaleTimeString('zh-CN') + '。'}
          </p>}
          {page?.runs.length ? <ul className="divide-y divide-border/60">
            {page.runs.map(run => <ActivityItem key={run.id} run={run} onNavigate={close} />)}
          </ul> : !stale && <p className="px-3 py-10 text-center text-sm text-muted-foreground" role="status">
            {page?.activeCount === 0 ? '当前空间没有在途任务' : '正在读取任务…'}
          </p>}
        </div>
        <footer className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t px-4 py-2 sm:px-6">
          <Link className="rounded text-sm text-primary hover:underline" to="/agent-runs" onClick={close}>运行历史</Link>
          {(offset > 0 || page?.hasMore) && <nav aria-label="总览分页" className="flex items-center gap-1">
            <Button aria-label="上一页" variant="ghost" size="icon" disabled={!offset} onClick={() => setOffset(offset - PAGE_SIZE)}><ChevronLeft size={16} /></Button>
            <span className="text-xs text-muted-foreground">第 {offset / PAGE_SIZE + 1} 页</span>
            <Button aria-label="下一页" variant="ghost" size="icon" disabled={!page?.hasMore} onClick={() => setOffset(offset + PAGE_SIZE)}><ChevronRight size={16} /></Button>
          </nav>}
        </footer>
      </div>
    </dialog>
  </>
}
