import { requestVoid, uploadForm } from '@/services/api'
import type { ChatAttachment } from '../types'

export async function uploadPdf(conversationId: string, file: File, signal: AbortSignal): Promise<ChatAttachment> {
  const form = new FormData()
  form.append('file', file)
  const result = await uploadForm<{ attachment: ChatAttachment }>(
    `/api/chat/conversations/${encodeURIComponent(conversationId)}/attachments`, form, { signal, timeoutMs: 120000 })
  return result.attachment
}

export const discardPdf = (conversationId: string, id: string) => requestVoid(
  `/api/chat/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(id)}`, { method: 'DELETE' })
