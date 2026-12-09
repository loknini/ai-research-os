import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAppStore } from '@/stores/appStore'
import { fetchProjects, fetchTasks } from '@/hubs/task/services/tasksApi'
import type { SoftwareProject, Task } from '@/types'
import type { Message } from '../types'
import type { RouteChoice, TaskRoute } from '../services/taskRouting'
import { RunReceipt } from './RunReceipt'
import { workspaceDetailHref } from '@/utils/chatLinks'

const modes = { auto: '自动识别', chat: '只聊天', new: '新建任务', existing: '关联已有任务' }
const selectClass = 'max-w-full rounded border border-border bg-background px-1.5 py-1 text-xs'

export function TaskRoutingControls({ choice, onChange, disabled }: {
  choice: RouteChoice; onChange: (choice: RouteChoice) => void; disabled: boolean
}) {
  const [tasks, setTasks] = useState<Task[]>([])
  const [projects, setProjects] = useState<SoftwareProject[]>([])
  const [error, setError] = useState('')
  const space = useAppStore(state => state.spaceKey)
  const manual = choice.mode === 'existing' || choice.mode === 'new'
  useEffect(() => {
    if (!manual) return
    let active = true
    setError('')
    setProjects([])
    setTasks([])
    Promise.all([fetchTasks(), fetchProjects()]).then(([available, groups]) => {
      if (!active) return
      const activeProjects = groups.filter(project => project.status !== 'archived')
      setTasks(available.filter(task => (task.status === 'todo' || task.status === 'in_progress') &&
        (!task.projectId || activeProjects.some(project => project.id === task.projectId))))
      setProjects(activeProjects)
    }).catch(() => { if (active) setError('未能读取任务和项目') })
    return () => { active = false }
  }, [manual, space])

  return <fieldset disabled={disabled} className="my-1 flex min-w-0 flex-wrap items-center gap-2 text-xs">
    <label>本条消息 <select className={selectClass} value={choice.mode}
      onChange={e => onChange({ mode: e.target.value as RouteChoice['mode'] })}>
      {Object.entries(modes).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select></label>
    {manual && <>
      {choice.mode === 'new' ? <select aria-label="所属项目" className={selectClass} value={choice.projectId ?? ''}
        onChange={e => onChange({ ...choice, projectId: e.target.value || undefined })}>
        <option value="">自动识别项目</option>
        {projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
      </select> : <select aria-label="已有任务" className={selectClass} value={choice.taskId ?? ''}
        onChange={e => onChange({ ...choice, taskId: e.target.value || undefined })}>
        <option value="">选择任务</option>
        {tasks.map(task => <option key={task.id} value={task.id}>
          {task.title}{task.projectId ? ' · ' + (projects.find(p => p.id === task.projectId)?.name || '项目') : ''}
        </option>)}
      </select>}
      <select aria-label="任务执行方式" className={selectClass} value={choice.dispatch == null ? 'auto' : String(choice.dispatch)}
        onChange={e => onChange({ ...choice, dispatch: e.target.value === 'auto' ? undefined : e.target.value === 'true' })}>
        <option value="auto">按意图派发</option><option value="false">仅记录</option><option value="true">派给后台团队</option>
      </select>
      <span className="text-muted-foreground">派发内容为本条消息的文字。</span>
      {error && <span role="alert">{error}</span>}
    </>}
  </fieldset>
}

export type ResolveRoute = (messageId: string, choice: RouteChoice) => void

export function TaskRoutingReceipt({ message, conversationId, leaf, busy, onChoose, onOpen }: {
  message: Message; conversationId?: string; leaf: boolean; busy: boolean; onChoose: ResolveRoute; onOpen?: () => void
}) {
  const routing = message.metadata?.taskRouting as TaskRoute | undefined
  const request = message.metadata?.routingRequest as RouteChoice | undefined
  if (message.role !== 'user') return null
  const canChoose = leaf && !busy
  if (!routing || routing.kind === 'chat') {
    return request && canChoose ? <button className="text-xs text-primary underline" onClick={() => onChoose(message.id, request)}>
      {routing ? '继续回答' : '继续处理这条消息'}
    </button> : null
  }
  return <div className="my-1 space-y-1 rounded-lg border border-border bg-background p-2 text-xs text-foreground" role="status">
    <p>{routing.message}</p>
    {routing.teamReason && <p>{routing.teamReason}</p>}
    {routing.papers?.map(paper => <Link key={paper.id} className="block text-primary underline"
      to={workspaceDetailHref('paper', paper.id, conversationId)} onClick={onOpen}>{paper.title}</Link>)}
    {routing.reviewFocus && <p>研读重点 · {routing.reviewFocus}</p>}
    {routing.noteRequested && <p>交付方式 · 保存到笔记</p>}
    {routing.kind === 'clarify' ? canChoose && <div className="flex flex-wrap gap-1.5">
      {routing.paperCandidates?.map(paper => <button key={paper.id} className="rounded border px-2 py-1"
        onClick={() => onChoose(message.id, { mode: 'auto', ...request, paperId: paper.id })}>{paper.title}</button>)}
      {routing.projectCandidates?.map(project => <button key={project.id} className="rounded border px-2 py-1 hover:bg-muted"
        onClick={() => onChoose(message.id, { mode: 'auto', ...request, projectId: project.id })}>{project.name}</button>)}
      {routing.candidates?.map(task => <button key={task.id} className="rounded border px-2 py-1 hover:bg-muted"
        onClick={() => onChoose(message.id, { ...request, mode: 'existing', taskId: task.id, projectId: task.projectId })}>
        {task.title}{task.projectName ? ' · ' + task.projectName : ''}
      </button>)}
      {routing.clarificationType !== 'paper' && !routing.projectCandidates?.length && <button className="rounded border px-2 py-1 hover:bg-muted"
        onClick={() => onChoose(message.id, { ...request, mode: 'new', taskId: undefined, projectId: routing.projectId ?? request?.projectId })}>单独新建任务</button>}
      <button className="rounded border px-2 py-1 hover:bg-muted" onClick={() => onChoose(message.id, { mode: 'chat' })}>只聊天</button>
    </div> : <div className="flex flex-wrap items-center gap-3">
      {routing.projectName && <span>{routing.projectName}</span>}
      {routing.taskId && <Link className="text-primary underline" to={'/task?task=' + encodeURIComponent(routing.taskId)} onClick={onOpen}>{routing.taskTitle || '查看任务'}</Link>}
      {routing.runId && <RunReceipt key={routing.runId} runId={routing.runId} conversationId={conversationId} onOpen={onOpen} />}
    </div>}
  </div>
}
