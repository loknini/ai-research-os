import { requestJson } from './api'

export interface NoteDelivery {
  status: 'pending' | 'failed' | 'saved'
  noteId: string | null
  noteAvailable: boolean
  error: string | null
}

export interface RunProgress {
  id: string
  status: 'pending' | 'running' | 'completed' | 'cancelled' | 'failed'
  teamName: string | null
  errorMessage: string | null
  nodes: { id: string; name: string; status: string; errorMessage: string | null }[]
  waitingApprovalCount: number
  waitingFor: { nodeId: string | null; tool: string }[]
  delivery: NoteDelivery | null
}

export async function saveRunNote(id: string): Promise<NoteDelivery> {
  const result = await requestJson<{ delivery: NoteDelivery }>(
    '/api/agent/runs/' + encodeURIComponent(id) + '/note', { method: 'POST' })
  return result.delivery
}

export function needsRunRefresh(run: RunProgress) {
  return run.status === 'pending' || run.status === 'running' ||
    (run.status === 'completed' && run.delivery?.status === 'pending')
}
