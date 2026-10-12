import { useCallback, useEffect, useRef, useState } from 'react'
import { generateId } from '@/utils'
import { useAppStore } from '@/stores/appStore'
import { discardPdf, uploadPdf } from '../services/attachmentApi'
import type { ChatAttachment, ChatContentPart } from '../types'

export interface AttachmentDraft {
  id: string
  file: File
  preview?: string
  status: 'pending' | 'processing' | 'ready' | 'error'
  error?: string
  attachment?: ChatAttachment
  conversationId?: string
}

function imageContent(file: File, signal: AbortSignal): Promise<ChatContentPart> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    const abort = () => reader.abort()
    const cleanup = () => signal.removeEventListener('abort', abort)
    reader.onload = () => { cleanup(); resolve({ type: 'image_url', image_url: { url: String(reader.result) } }) }
    reader.onerror = () => { cleanup(); reject(new Error('图片读取失败')) }
    reader.onabort = () => { cleanup(); reject(new DOMException('已取消', 'AbortError')) }
    if (signal.aborted) { reject(new DOMException('已取消', 'AbortError')); return }
    signal.addEventListener('abort', abort, { once: true })
    reader.readAsDataURL(file)
  })
}

export function useChatAttachments(conversationId?: string | null) {
  const [drafts, setDrafts] = useState<AttachmentDraft[]>([])
  const [processing, setProcessing] = useState(false)
  const [error, setError] = useState('')
  const draftsRef = useRef(drafts)
  const controller = useRef<AbortController | null>(null)
  const previousConversation = useRef(conversationId)
  const spaceKey = useAppStore(state => state.spaceKey)
  const previousSpace = useRef(spaceKey)
  const update = useCallback((items: AttachmentDraft[]) => { draftsRef.current = items; setDrafts(items) }, [])
  const clear = useCallback((discard = false) => {
    controller.current?.abort()
    for (const draft of draftsRef.current) {
      if (draft.preview) URL.revokeObjectURL(draft.preview)
      if (discard && draft.attachment && draft.conversationId) {
        void discardPdf(draft.conversationId, draft.attachment.id).catch(() => {})
      }
    }
    update([])
    setError('')
  }, [update])
  useEffect(() => {
    const changedSpace = previousSpace.current !== spaceKey
    if (changedSpace || (previousConversation.current && previousConversation.current !== conversationId)) clear(!changedSpace)
    previousConversation.current = conversationId
    previousSpace.current = spaceKey
  }, [conversationId, spaceKey, clear])
  useEffect(() => () => {
    controller.current?.abort()
    for (const draft of draftsRef.current) if (draft.preview) URL.revokeObjectURL(draft.preview)
  }, [])

  const add = useCallback((files: File[]) => {
    const items = [...draftsRef.current]
    const errors: string[] = []
    for (const file of files) {
      const isPdf = file.name.toLowerCase().endsWith('.pdf')
      const isImage = file.type.startsWith('image/')
      if (!isPdf && !isImage) { errors.push(`${file.name}：仅支持图片和 PDF`); continue }
      const limit = isPdf ? 25 : 10
      if (!file.size || file.size > limit * 1024 * 1024) { errors.push(`${file.name}：文件须非空且不超过 ${limit} MB`); continue }
      if (items.length >= 5) { errors.push('每次最多选择 5 个附件'); break }
      if (items.some(item => item.file.name === file.name && item.file.size === file.size && item.file.lastModified === file.lastModified)) continue
      items.push({ id: generateId(), file, status: 'pending', preview: isImage && !isPdf ? URL.createObjectURL(file) : undefined })
    }
    update(items)
    setError(errors.join('；'))
  }, [update])
  const remove = useCallback((id: string) => {
    const draft = draftsRef.current.find(item => item.id === id)
    if (draft?.preview) URL.revokeObjectURL(draft.preview)
    if (draft?.attachment && draft.conversationId) void discardPdf(draft.conversationId, draft.attachment.id).catch(() => {})
    update(draftsRef.current.filter(item => item.id !== id))
  }, [update])
  const prepare = useCallback(async (id: string) => {
    if (controller.current) throw new Error('附件正在处理中')
    const active = new AbortController()
    controller.current = active
    setProcessing(true)
    setError('')
    const images: ChatContentPart[] = [], attachments: ChatAttachment[] = []
    try {
      for (const draft of [...draftsRef.current]) {
        if (active.signal.aborted) throw new DOMException('已取消', 'AbortError')
        const change = (patch: Partial<AttachmentDraft>) => update(draftsRef.current.map(item => item.id === draft.id ? { ...item, ...patch } : item))
        change({ status: 'processing', error: undefined })
        try {
          if (draft.preview) images.push(await imageContent(draft.file, active.signal))
          else {
            const attachment = draft.attachment && draft.conversationId === id
              ? draft.attachment : await uploadPdf(id, draft.file, active.signal)
            attachments.push(attachment)
            change({ attachment, conversationId: id })
          }
          change({ status: 'ready' })
        } catch (caught) {
          change({ status: 'error', error: caught instanceof Error ? caught.message : '附件处理失败' })
          throw caught
        }
      }
      return { images, attachments }
    } catch (caught) {
      setError(caught instanceof Error && caught.name !== 'AbortError' ? caught.message : '附件处理已取消')
      throw caught
    } finally {
      controller.current = null
      setProcessing(false)
    }
  }, [update])
  return { drafts, error, processing, add, remove, prepare, clear, cancel: () => controller.current?.abort() }
}
