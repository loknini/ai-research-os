import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { workspaceDetailHref } from '@/utils/chatLinks'
import { requestJson } from '@/services/api'
import { needsRunRefresh, saveRunNote, type RunProgress } from '@/services/runOutput'

const labels = { pending: '已排队', running: '正在运行', completed: '已完成', failed: '运行失败', cancelled: '已取消' }

export function RunReceipt({ runId, conversationId, onOpen }: { runId: string; conversationId?: string; onOpen?: () => void }) {
  const [run, setRun] = useState<RunProgress>()
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    let loading = false
    const load = async () => {
      if (document.hidden || loading || controller.signal.aborted) return
      clearTimeout(timer)
      loading = true
      try {
        const data = await requestJson<{run: RunProgress}>(
          '/api/agent/runs/' + encodeURIComponent(runId) + '/status', { signal: controller.signal })
        if (controller.signal.aborted) return
        setRun(data.run)
        setError('')
        if (needsRunRefresh(data.run)) timer = setTimeout(load, 3000)
      } catch (cause) {
        if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : '无法读取运行状态')
      } finally { loading = false }
    }
    void load()
    document.addEventListener('visibilitychange', load)
    return () => {
      controller.abort()
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', load)
    }
  }, [runId, refresh])
  const approval = run?.waitingFor?.[0]
  const node = (approval && run?.nodes.find(n => n.id === approval.nodeId)) ??
    run?.nodes.find(n => n.status === 'failed') ?? run?.nodes.find(n => n.status === 'running')
  const delivery = run?.delivery
  return <div className="space-y-1">
    {run && <p>{run.waitingApprovalCount ? '等待工具审批' : labels[run.status]}
      {node && ' · ' + node.name}
      {approval && ' · ' + approval.tool}
      {run.status === 'failed' && (node?.errorMessage || run.errorMessage) && ' · ' + (node?.errorMessage || run.errorMessage)}
    </p>}
    <div className="flex flex-wrap items-baseline gap-x-3">
      <Link className="text-primary underline" to={workspaceDetailHref('run', runId, conversationId)} onClick={onOpen}>查看后台运行</Link>
      {delivery?.status === 'saved' && (delivery.noteAvailable && delivery.noteId
        ? <Link className="text-primary underline" to={workspaceDetailHref('note', delivery.noteId, conversationId)} onClick={onOpen}>打开研读笔记</Link>
        : <span>笔记已删除</span>)}
      {run?.status === 'completed' && delivery?.status === 'pending' && <span>正在保存笔记…</span>}
      {delivery?.status === 'failed' && <><span>笔记保存失败{delivery.error && ' · ' + delivery.error}</span>
        <button disabled={saving} className="text-primary underline" onClick={async () => {
          setSaving(true)
          try { await saveRunNote(runId); setRefresh(n => n + 1) }
          catch (cause) { setError(cause instanceof Error ? cause.message : '保存失败') }
          finally { setSaving(false) }
        }}>重试保存</button></>}
    </div>
    {error && <p role="alert">{error} <button className="underline" onClick={() => setRefresh(n => n + 1)}>刷新状态</button></p>}
  </div>
}
