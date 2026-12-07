import { requestJson } from '@/services/api'

export interface ActivityRun {
  id: string
  requirement: string
  taskTitle: string | null
  projectName: string | null
  teamName: string | null
  status: 'pending' | 'running'
  runKind: string
  phase: string | null
  updatedAt: number
  activeNodes: { id: string; name: string }[]
  pendingApprovals: { id: string; tool: string; nodeId: string | null }[]
  lastEvent: { type: string; message: string | null; createdAt: number } | null
}

export interface ActivityPage {
  activeCount: number
  waitingCount: number
  hasMore: boolean
  runs: ActivityRun[]
}

export const PAGE_SIZE = 10
const ACTIVE_INTERVAL = 5_000
const IDLE_INTERVAL = 30_000
const RETRY_INTERVAL = 15_000

/** One paginated summary for the whole space, irrespective of the selected run. */
export function watchActivity(offset: number, callbacks: {
  updated: (page: ActivityPage) => void
  failed: () => void
  stale: () => void
}) {
  let timer: ReturnType<typeof setTimeout> | undefined
  let pending: AbortController | undefined
  let stopped = false
  let lastSuccess = 0
  let nextInterval = IDLE_INTERVAL

  async function refresh() {
    if (stopped || pending || document.hidden) return
    clearTimeout(timer)
    if (lastSuccess && Date.now() - lastSuccess > nextInterval + 5_000) callbacks.stale()
    pending = new AbortController()
    try {
      const page = await requestJson<ActivityPage & { success: boolean }>(
        '/api/agent/activity?limit=' + PAGE_SIZE + '&offset=' + offset,
        { signal: pending.signal, timeoutMs: 8_000 },
      )
      if (stopped) return
      if (!page?.success) throw new Error('Activity query unsuccessful')
      lastSuccess = Date.now()
      nextInterval = page.activeCount ? ACTIVE_INTERVAL : IDLE_INTERVAL
      callbacks.updated(page)
    } catch {
      if (stopped) return
      nextInterval = RETRY_INTERVAL
      callbacks.failed()
    } finally {
      pending = undefined
      if (!stopped && !document.hidden) timer = setTimeout(refresh, nextInterval)
    }
  }

  function onVisibilityChange() {
    clearTimeout(timer)
    if (!document.hidden) void refresh()
  }

  document.addEventListener('visibilitychange', onVisibilityChange)
  void refresh()
  return {
    refresh,
    stop() {
      stopped = true
      clearTimeout(timer)
      pending?.abort()
      document.removeEventListener('visibilitychange', onVisibilityChange)
    },
  }
}
