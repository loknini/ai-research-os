import { apiRequest } from '@/services/api'

export interface ChatCommand {
  name: string
  toolName?: string
  command: string
  title: string
  description: string
  argumentHint: string
  example: string
  template: string
}

export async function fetchChatCommands(conversationId?: string | null, signal?: AbortSignal): Promise<ChatCommand[]> {
  const query = conversationId ? `?conversationId=${encodeURIComponent(conversationId)}` : ''
  const response = await apiRequest(`/api/chat/commands${query}`, { signal })
  const data = await response.json()
  if (!data.success || !Array.isArray(data.commands)) throw new Error('读取命令失败')
  return data.commands
}
