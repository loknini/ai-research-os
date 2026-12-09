import { useAppStore } from '@/stores/appStore'
import { summarizeConversationTitleAPI } from './chatApi'
import { extractTextFromContent } from '../messageUtils'
import type { Conversation } from '../types'

const PLACEHOLDER = '新对话'
let revision = 0
const changes = new Map<string, { revision: number; title: string }>()
interface PendingTitle { leaf: string; next?: string }
const pending = new Map<string, PendingTitle>()

export function titleSnapshot() {
  return { spaceKey: useAppStore.getState().spaceKey.trim().toLowerCase(), revision }
}
type Snapshot = ReturnType<typeof titleSnapshot>
type TitleRecord = Pick<Conversation, 'id' | 'title'>

function key(spaceKey: string, id: string) { return JSON.stringify([spaceKey, id]) }

// Apply only edits made after the GET started. A later GET can observe a rename from another client.
export function reconcileTitle<T extends TitleRecord>(record: T, snapshot: Snapshot): T {
  const change = changes.get(key(snapshot.spaceKey, record.id))
  return change && change.revision > snapshot.revision ? { ...record, title: change.title } : record
}

export function publishTitle(spaceKey: string, conversationId: string, title: string) {
  changes.set(key(spaceKey, conversationId), { revision: ++revision, title })
  window.dispatchEvent(new CustomEvent('chat-title-updated', { detail: { spaceKey, conversationId, title } }))
}

export function publishTitleIfCurrent(snapshot: Snapshot, id: string, title: string) {
  const changed = changes.get(key(snapshot.spaceKey, id))
  if (changed && changed.revision > snapshot.revision) return false
  publishTitle(snapshot.spaceKey, id, title)
  return true
}

export function onTitleUpdated(apply: (id: string, title: string) => void) {
  function listener(event: Event) {
    const { spaceKey, conversationId, title } = (event as CustomEvent<{
      spaceKey: string; conversationId: string; title: string
    }>).detail
    if (spaceKey === titleSnapshot().spaceKey) apply(conversationId, title)
  }
  window.addEventListener('chat-title-updated', listener)
  return () => window.removeEventListener('chat-title-updated', listener)
}

// One request at a time. A new completed branch that arrives during inference may
// invalidate the server's compare-and-set, so retry it after the older request settles.
export async function ensureConversationTitle(record: TitleRecord, leaf: string, snapshot: Snapshot) {
  if (!leaf || reconcileTitle(record, snapshot).title !== PLACEHOLDER) return
  const id = key(snapshot.spaceKey, record.id)
  const active = pending.get(id)
  if (active) {
    if (leaf !== active.leaf) active.next = leaf
    return
  }
  const request: PendingTitle = { leaf }
  pending.set(id, request)
  try {
    do {
      request.next = undefined
      try {
        const title = await summarizeConversationTitleAPI(record.id, false, snapshot.spaceKey)
        if (reconcileTitle(record, snapshot).title !== PLACEHOLDER) return
        if (title) {
          publishTitleIfCurrent(snapshot, record.id, title)
          return
        }
      } catch (error) {
        console.warn('Conversation title summary failed:', error)
      }
      if (!request.next || reconcileTitle(record, snapshot).title !== PLACEHOLDER) return
      request.leaf = request.next
    } while (true)
  } finally {
    pending.delete(id)
  }
}

export function repairOpenedTitle(conversation: Conversation, snapshot: Snapshot) {
  if (conversation.title !== PLACEHOLDER) return
  let hasQuestion = false
  const complete = conversation.messages.some(message => {
    if (message.role === 'user') {
      hasQuestion ||= !!extractTextFromContent(message.content).trim() || !!message.metadata?.attachments?.length
      const receipt = message.metadata?.taskRouting
      return !!receipt?.taskId && (receipt.kind === 'new' || receipt.kind === 'existing')
    }
    return hasQuestion && message.role === 'assistant' &&
      !!extractTextFromContent(message.content).replace(/(?:^|\n\s*\n)\[错误[:：][\s\S]*\]\s*$/, '').trim()
  })
  const leaf = conversation.currentLeafId ?? conversation.messages[conversation.messages.length - 1]?.id
  if (complete && leaf) void ensureConversationTitle(conversation, leaf, snapshot)
}
