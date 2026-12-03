import { useCallback, useEffect, useRef, useState } from 'react'
import { generateId } from '@/utils'
import { useAppStore } from '@/stores/appStore'
import { addMessageAPI, fetchConversationDetail } from '../services/chatApi'
import { chatGenerationManager } from '../services/chatGenerationManager'
import type { ChatAttachment, ChatContentPart, ChatSkill, Conversation, Message } from '../types'

type MessageDraft =
  | { text: string; skill: ChatSkill | null; prepareAttachments: (id: string) => Promise<{
      images: ChatContentPart[]; attachments: ChatAttachment[]
    }> }
  | { text: string; edit: Message }

interface Submission {
  draft: MessageDraft
  rag?: { enabled: boolean; sourceIds: string[] }
  onSaved: (updated: Conversation) => void
}

// The full page and floating panel can both be mounted for the same conversation.
const pendingConversations = new Set<string>()

export function isChatSubmissionPending(conversationId: string) {
  return pendingConversations.has(conversationId)
}

export async function submitChatMessage(conversation: Conversation, { draft, rag, onSaved }: Submission, signal: AbortSignal) {
  const id = conversation.id
  signal.throwIfAborted()
  if (pendingConversations.has(id) || chatGenerationManager.isActive(id)) {
    throw new Error('当前会话正在发送消息')
  }
  pendingConversations.add(id)
  try {
    let history = conversation.messages
    let text = draft.text.trim()
    let images: ChatContentPart[]
    let metadata: Message['metadata']
    let parentId: Message['parentId']
    if ('edit' in draft) {
      const index = history.findIndex(message => message.id === draft.edit.id && message.role === 'user')
      if (index < 0) throw new Error('找不到需要编辑的提问')
      const original = history[index]
      history = history.slice(0, index)
      parentId = original.parentId
      metadata = original.metadata
      images = Array.isArray(original.content) ? original.content.filter(part => part.type === 'image_url') : []
    } else {
      const prepared = await draft.prepareAttachments(id)
      signal.throwIfAborted()
      images = prepared.images
      if (!text && prepared.attachments.length) text = '请概括附件的主要内容。'
      metadata = { ...(draft.skill ? { skill: draft.skill } : {}), attachments: prepared.attachments }
      parentId = history[history.length - 1]?.id
    }
    if (!text && !images.length) throw new Error('请填写消息或添加附件')
    const message: Message = {
      id: generateId(), role: 'user', timestamp: Date.now(), parentId, metadata,
      content: images.length ? [...(text ? [{ type: 'text' as const, text }] : []), ...images] : text,
    }
    if (!await addMessageAPI(id, message)) throw new Error('保存消息失败')
    const messages = [...history, message]
    // A stop during the write can still leave a committed message. Show it once
    // and clear the submitted draft, but honour the stop before starting a reply.
    onSaved({ ...conversation, messages, currentLeafId: message.id })
    signal.throwIfAborted()
    const settings = rag ?? conversation.metadata?.rag
    void chatGenerationManager.start(messages, id, settings?.enabled ? settings : undefined)
  } finally {
    pendingConversations.delete(id)
  }
}

export function useChatSubmission(conversationId: string | null, conversation: Conversation | null) {
  const active = useRef<AbortController | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => () => {
    active.current?.abort()
    active.current = null
  }, [])
  const submit = useCallback(async (
    createConversation: (signal: AbortSignal) => Promise<Conversation | null>, options: Submission,
  ) => {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setSubmitting(true)
    let unsubscribe: (() => void) | undefined
    try {
      const current = conversationId
        ? conversation?.id === conversationId ? conversation : await fetchConversationDetail(conversationId)
        : await createConversation(controller.signal)
      if (!current) {
        if (conversationId) throw new Error('会话详情尚未加载，请重试')
        return // The create action reports its own error.
      }
      if (useAppStore.getState().chatConversationId !== current.id) return
      unsubscribe = useAppStore.subscribe(state => {
        if (state.chatConversationId !== current.id) controller.abort()
      })
      await submitChatMessage(current, {
        ...options,
        onSaved: updated => {
          if (active.current === controller && useAppStore.getState().chatConversationId === current.id) {
            options.onSaved(updated)
          }
        },
      }, controller.signal)
    } catch (error) {
      if (!controller.signal.aborted) throw error
    } finally {
      unsubscribe?.()
      if (active.current === controller) {
        active.current = null
        setSubmitting(false)
      }
    }
  }, [conversationId, conversation])

  return { submit, submitting, cancelSubmission: () => active.current?.abort() }
}
