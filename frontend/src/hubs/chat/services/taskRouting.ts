import { requestJson } from '@/services/api'
import type { Message } from '../types'

export interface RouteChoice {
  mode: 'auto' | 'chat' | 'new' | 'existing'
  taskId?: string
  projectId?: string
  dispatch?: boolean
  teamId?: string
  paperId?: string
}

export interface TaskRoute {
  kind: 'chat' | 'new' | 'existing' | 'clarify'
  chatOnly?: boolean
  message: string
  taskId?: string
  taskTitle?: string
  projectId?: string
  projectName?: string
  runId?: string
  teamReason?: string
  reviewFocus?: string
  noteRequested?: boolean
  papers?: { id: string; title: string }[]
  clarificationType?: 'paper'
  paperCandidates?: { id: string; title: string }[]
  candidates?: { id: string; title: string; projectId?: string; projectName?: string }[]
  projectCandidates?: { id: string; name: string }[]
}

export function hasDedicatedChatContext(message: Message) {
  return !!(message.metadata?.skill ||
    (typeof message.content === 'string' && message.content.trimStart().startsWith('/')) ||
    message.metadata?.attachments?.length || Array.isArray(message.content))
}

export async function routeMessage(conversationId: string, messageId: string, choice: RouteChoice, signal: AbortSignal) {
  const data = await requestJson<{ success: boolean; routing: TaskRoute }>('/api/chat/task-routing', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ conversationId, messageId, ...choice }), signal,
  })
  if (!data.success || !data.routing) throw new Error('任务识别失败，请重试')
  return data.routing
}
