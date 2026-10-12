import { describe, expect, it, vi } from 'vitest'
import { apiRequest } from '@/services/api'
import { fetchChatCommands } from './commandApi'

vi.mock('@/services/api', () => ({ apiRequest: vi.fn() }))

describe('command catalog transport', () => {
  it('uses the space-aware transport, conversation scope and abort signal', async () => {
    const signal = new AbortController().signal
    vi.mocked(apiRequest).mockResolvedValue(new Response(JSON.stringify({ success: true, commands: [] })))
    expect(await fetchChatCommands('conversation/a', signal)).toEqual([])
    expect(apiRequest).toHaveBeenCalledWith('/api/chat/commands?conversationId=conversation%2Fa', { signal })
  })
})
