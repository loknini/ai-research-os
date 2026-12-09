import { afterEach, describe, expect, it, vi } from 'vitest'
import { addMessageAPI, streamChatCompletion, summarizeConversationTitleAPI } from './chatApi'
import { chatGenerationManager } from './chatGenerationManager'
import type { RagRetrieval } from '@/types/rag'
import type { Message } from '../types'

vi.mock('./chatApi', () => ({
  streamChatCompletion: vi.fn(),
  addMessageAPI: vi.fn(async () => true),
  summarizeConversationTitleAPI: vi.fn(async () => null),
}))

afterEach(() => {
  chatGenerationManager.clear('retrieval-test')
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

describe('retrieval snapshot persistence', () => {
  it('saves workspace references on the answer in the generating branch', async () => {
    const references = { papers: [{ id: 'p2', title: 'Second' }, { id: 'p1', title: 'First' }],
      notes: [{ id: 'n1', title: 'Note', excerpt: 'evidence' }] }
    vi.mocked(streamChatCompletion).mockImplementation(async (...args) => {
      args[1]('当前空间有两篇论文。')
      args[13]?.(references)
    })
    await chatGenerationManager.start([
      { id: 'q1', role: 'user', content: '旧问题', timestamp: 1 },
      { id: 'a1', role: 'assistant', content: '旧回答', timestamp: 2 },
      { id: 'q2', role: 'user', content: '列出论文', timestamp: 3, parentId: 'a1' },
    ], 'retrieval-test')
    expect(addMessageAPI).toHaveBeenCalledWith('retrieval-test', expect.objectContaining({
      parentId: 'q2', metadata: { workspaceRefs: references },
    }))
    expect(summarizeConversationTitleAPI).toHaveBeenCalledWith('retrieval-test', false, '')
  })

  it('skips automatic naming after a successful reply in a renamed conversation', async () => {
    vi.mocked(streamChatCompletion).mockImplementation(async (_messages, chunk) => { chunk('回答') })
    await chatGenerationManager.start([{ id: 'q', role: 'user', content: '问题', timestamp: 1 }],
      'retrieval-test', undefined, '研究笔记')
    expect(summarizeConversationTitleAPI).not.toHaveBeenCalled()
  })
  it.each([
    { content: '/skill web_search {"query":"PCA"}', phase: 'working' },
    { content: [{ type: 'text', text: '/skill arxiv_reader {"query":"PCA"}' }], phase: 'working' },
    { content: 'PCA 论文', metadata: { skill: { name: 'arxiv_reader', title: 'arXiv 论文检索' } }, phase: 'working' },
    { content: '解释 PCA 的计算步骤', phase: 'writing' },
  ] as { content: Message['content']; metadata?: Message['metadata']; phase: string }[])(
    'starts in $phase for $content with knowledge enhancement enabled', async ({ content, metadata, phase }) => {
      vi.stubGlobal('window', new EventTarget())
      vi.mocked(streamChatCompletion).mockImplementation(async (_messages, onChunk) => {
        expect(chatGenerationManager.getActive('retrieval-test')?.phase).toBe(phase)
        onChunk('回答')
      })
      // 历史中的命令不能让下一条普通问题跳过检索。
      await chatGenerationManager.start([
        { id: 'old-user', role: 'user', content: '/skill web_search {"query":"PCA"}', timestamp: 1 },
        { id: 'old-answer', role: 'assistant', content: '已搜索', timestamp: 2 },
        { id: 'current-user', role: 'user', content, metadata, timestamp: 3 },
      ], 'retrieval-test', { enabled: true })
      expect(chatGenerationManager.getActive('retrieval-test')?.phase).toBe('writing')
      expect(vi.mocked(addMessageAPI).mock.calls[0][1].metadata?.ragRetrieval).toBeUndefined()
    },
  )

  it('publishes and saves all hits when the answer cites none', async () => {
    vi.stubGlobal('window', new EventTarget())
    vi.stubGlobal('CustomEvent', class extends Event {
      detail: unknown
      constructor(type: string, init: CustomEventInit) {
        super(type)
        this.detail = init.detail
      }
    })
    let finishTitle!: (title: string) => void
    vi.mocked(summarizeConversationTitleAPI).mockReturnValueOnce(new Promise((resolve) => {
      finishTitle = resolve
    }))
    const titleUpdated = vi.fn()
    window.addEventListener('chat-title-updated', titleUpdated)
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
      _signal, _rag, onSources, _retrieving, _usage, onRetrieval, conversationId,
    ) => {
      expect(conversationId).toBe('retrieval-test')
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
    expect(summarizeConversationTitleAPI).toHaveBeenCalledWith('retrieval-test', false, '')
    // 标题模型还没返回，回答已经保存且进入完成状态。
    expect(chatGenerationManager.getActive('retrieval-test')?.status).toBe('completed')
    expect(titleUpdated).not.toHaveBeenCalled()
    finishTitle('资料主题')
    await vi.waitFor(() => expect(titleUpdated).toHaveBeenCalledTimes(1))
    expect((titleUpdated.mock.calls[0][0] as CustomEvent).detail).toEqual({
      spaceKey: '', conversationId: 'retrieval-test', title: '资料主题',
    })
    window.removeEventListener('chat-title-updated', titleUpdated)
  })
})
