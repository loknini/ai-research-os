import { afterEach, describe, expect, it, vi } from 'vitest'
import { addMessageAPI, streamChatCompletion } from './chatApi'
import { chatGenerationManager } from './chatGenerationManager'
import type { RagRetrieval } from '@/types/rag'

vi.mock('./chatApi', () => ({
  streamChatCompletion: vi.fn(),
  addMessageAPI: vi.fn(async () => true),
}))

afterEach(() => {
  chatGenerationManager.clear('retrieval-test')
  vi.clearAllMocks()
})

describe('retrieval snapshot persistence', () => {
  it('publishes and saves all hits when the answer cites none', async () => {
    const retrieval: RagRetrieval = {
      question: 'apple', topK: 5, mode: 'keyword', elapsedMs: 12,
      embedAvailable: false, denseBackend: 'none',
      hits: [{
        rank: 1, chunkId: 'c1', sourceId: 's1', docId: 'd1',
        fileName: 'test.txt', filePath: '/test.txt', fileType: 'txt',
        pageStart: 1, pageEnd: 1, content: 'apple evidence', score: 1,
      }],
    }
    vi.mocked(streamChatCompletion).mockImplementation(async (
      _messages, onChunk, _start, _result, _error, _context,
      _signal, _rag, onSources, _retrieving, _usage, onRetrieval,
    ) => {
      onRetrieval?.(retrieval)
      expect(chatGenerationManager.getActive('retrieval-test')?.ragRetrieval).toEqual(retrieval)
      onSources?.([], 'keyword')
      onChunk('answer without citations')
    })
    await chatGenerationManager.start([{
      id: 'user-1', role: 'user', content: 'apple', timestamp: 1,
    }], 'retrieval-test', { enabled: true })
    expect(addMessageAPI).toHaveBeenCalledTimes(1)
    const saved = vi.mocked(addMessageAPI).mock.calls[0][1]
    expect(saved.content).toBe('answer without citations')
    expect(saved.metadata?.ragRetrieval).toEqual(retrieval)
    expect(saved.metadata?.ragSources).toBeUndefined()
  })
})
