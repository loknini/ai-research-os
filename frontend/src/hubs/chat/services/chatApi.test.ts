import { beforeEach, describe, expect, it, vi } from 'vitest'
import { openEventStream } from '@/services/api'
import { streamChatCompletion } from './chatApi'

vi.mock('@/services/api', () => ({
  apiRequest: vi.fn(),
  openEventStream: vi.fn(),
}))

describe('streamChatCompletion', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })
  it('任务回执进入后续上下文，显式只聊天只对当前消息生效', async () => {
    vi.mocked(openEventStream).mockImplementation(async () => new Response('data: [DONE]\n\n'))
    const work = { id: 'work', role: 'user' as const, content: '比较两个模型', timestamp: 1,
      metadata: { taskRouting: { kind: 'new', message: '已派发', taskTitle: '模型比较' } } }
    const chat = { id: 'question', role: 'user' as const, content: '刚才建了什么任务？', timestamp: 2,
      metadata: { taskRouting: { kind: 'chat', chatOnly: true } } }
    await streamChatCompletion([work, chat], vi.fn())
    const body = () => JSON.parse(vi.mocked(openEventStream).mock.lastCall![1]!.body as string)
    expect(body()).toMatchObject({ taskRouted: true, chatOnly: true, messages: [
      { role: 'user', content: work.content }, { role: 'assistant', content: '已派发 · 模型比较' },
      { role: 'user', content: chat.content },
    ] })
    await streamChatCompletion([chat, { id: 'later', role: 'user', content: '下一问', timestamp: 3 }], vi.fn())
    expect(body()).not.toHaveProperty('chatOnly')
    expect(body()).not.toHaveProperty('taskRouted')
  })
  it('carries only user attachments from the supplied branch, deduplicated, across follow-ups', async () => {
    vi.mocked(openEventStream).mockImplementation(async () => new Response('data: [DONE]\n\n'))
    const user = { id: 'u1', role: 'user' as const, content: 'Read PDF', timestamp: 1,
      metadata: { attachments: [{ id: 'pdf-one' }, { id: 'pdf-one' }] } }
    await streamChatCompletion([user,
      { id: 'a1', role: 'assistant', content: 'answer', timestamp: 2, metadata: { attachments: [{ id: 'ignored' }] } },
      { id: 'u2', role: 'user', content: 'Explain further', timestamp: 3 }], vi.fn(),
      undefined, undefined, undefined, undefined, undefined, undefined, undefined, undefined, undefined, undefined, 'local-conversation')
    const payload = JSON.parse(vi.mocked(openEventStream).mock.calls[0][1]!.body as string)
    expect(payload.attachment_ids).toEqual(['pdf-one'])
    expect(payload.current_attachment_ids).toEqual([])
    expect(payload.conversationId).toBe('local-conversation')
    expect(payload.userMessageId).toBe('u2')
    expect(payload.messages.every((message: object) => !('metadata' in message))).toBe(true)
    await streamChatCompletion([{ id: 'other-branch', role: 'user', content: 'different topic', timestamp: 4 }], vi.fn())
    expect(JSON.parse(vi.mocked(openEventStream).mock.calls[1][1]!.body as string).attachment_ids).toEqual([])
  })
  it('刚上传的 PDF 只携带最近一批附件', async () => {
    vi.mocked(openEventStream).mockResolvedValue(new Response('data: [DONE]\n\n'))
    const upload = (id: string) => ({
      id, role: 'user' as const, content: '请读', timestamp: 0, metadata: { attachments: [{ id }] },
    })
    await streamChatCompletion([upload('old'), upload('latest'), {
      id: 'ask', role: 'user', timestamp: 1, content: '只看刚上传的PDF，作者的结论是什么？',
    }], vi.fn())
    const payload = JSON.parse(vi.mocked(openEventStream).mock.lastCall![1]!.body as string)
    expect(payload.attachment_ids).toEqual(['latest'])
    expect(payload.rag_auto).toBe(true)
  })
  it('shows attachment failures returned in the shared SSE message field', async () => {
    vi.mocked(openEventStream).mockResolvedValue(new Response('data: {"type":"error","message":"PDF cache missing"}\n\n'))
    const onError = vi.fn()
    await streamChatCompletion([], vi.fn(), undefined, undefined, onError)
    expect(onError).toHaveBeenCalledWith('PDF cache missing')
  })

  it('保留检索命中，即使回答没有引用，并单独分发详情事件', async () => {
    const retrieval = {
      question: 'apple', hits: [{ chunkId: 'c1', content: 'apple evidence' }],
      topK: 5, mode: 'keyword', elapsedMs: 12, denseBackend: 'none', embedAvailable: false,
    }
    const payload = [
      { type: 'rag_retrieval', retrieval },
      { type: 'text', content: 'answer without citations' },
      { type: 'rag_sources', sources: [], mode: 'keyword' },
    ].map((frame) => `data: ${JSON.stringify(frame)}\n\n`).join('') + 'data: [DONE]\n\n'
    vi.mocked(openEventStream).mockResolvedValue(new Response(payload))
    const onRetrieval = vi.fn()
    const onSources = vi.fn()
    const onChunk = vi.fn()
    await streamChatCompletion([], onChunk, undefined, undefined, undefined, undefined,
      undefined, { enabled: true }, onSources, undefined, undefined, onRetrieval, 'expert-conversation')
    expect(JSON.parse(vi.mocked(openEventStream).mock.calls[0][1]!.body as string)).toMatchObject({
      conversationId: 'expert-conversation', rag_enabled: true,
    })
    expect(onRetrieval).toHaveBeenCalledWith(retrieval)
    expect(onSources).toHaveBeenCalledWith([], 'keyword')
    expect(onChunk).toHaveBeenCalledTimes(1)
    expect(onChunk).toHaveBeenCalledWith('answer without citations')
  })

  it('dispatches the ordered workspace references separately from answer text', async () => {
    const references = { papers: [{ id: 'p2', title: '乙' }, { id: 'p1', title: '甲' }] }
    vi.mocked(openEventStream).mockResolvedValue(new Response(
      'data: ' + JSON.stringify({ type: 'workspace_refs', references }) + '\n\ndata: [DONE]\n\n',
    ))
    const onText = vi.fn()
    const onRefs = vi.fn()
    await streamChatCompletion([], onText, undefined, undefined, undefined, undefined, undefined,
      undefined, undefined, undefined, undefined, undefined, 'reference-conversation', onRefs)
    expect(onRefs).toHaveBeenCalledWith(references)
    expect(onText).not.toHaveBeenCalled()
  })

  it('按 SSE 协议解析跨帧文本、上下文与结束标记', async () => {
    const frames = [
      { type: 'context', estimated_tokens: 350, limit: 16000, compressed: false },
      { type: 'text', content: '\n\n' },
      { type: 'text', content: '你好！' },
      { type: 'text', content: '我是 Agnes。' },
    ]
    const payload = frames.map((frame) => `data: ${JSON.stringify(frame)}\n\n`).join('')
      + 'data: [DONE]\n\n'
    vi.mocked(openEventStream).mockResolvedValue(
      new Response(payload, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
    )

    const chunks: string[] = []
    const contexts: Array<{ estimated_tokens: number; limit: number; compressed: boolean }> = []
    const errors: string[] = []

    await streamChatCompletion(
      [],
      (chunk) => chunks.push(chunk),
      undefined,
      undefined,
      (error) => errors.push(error),
      (context) => contexts.push(context)
    )

    expect(chunks.join('')).toBe('\n\n你好！我是 Agnes。')
    expect(chunks.some((chunk) => chunk.startsWith('data:'))).toBe(false)
    expect(chunks.join('')).not.toContain('[DONE]')
    expect(contexts).toEqual([
      { estimated_tokens: 350, limit: 16000, compressed: false },
    ])
    expect(errors).toEqual([])
  })
  it('sends only the current user skill selection and leaves visible text unchanged', async () => {
    vi.mocked(openEventStream).mockImplementation(async () => new Response('data: [DONE]\n\n'))
    const selected = { id: 'u1', role: 'user' as const, content: 'PCA 论文', timestamp: 1,
      metadata: { skill: { name: 'arxiv_reader', title: 'arXiv 论文检索' } } }
    await streamChatCompletion([selected], vi.fn())
    const first = JSON.parse(vi.mocked(openEventStream).mock.calls[0][1]!.body as string)
    expect(first.skill).toEqual({ name: 'arxiv_reader' })
    expect(first.messages[0].content).toBe('PCA 论文')
    await streamChatCompletion([selected, { id: 'u2', role: 'user', content: '解释一下', timestamp: 2 }], vi.fn())
    expect(JSON.parse(vi.mocked(openEventStream).mock.calls[1][1]!.body as string).skill).toBeUndefined()
  })
})
