import { afterEach, describe, expect, it, vi } from 'vitest'
import { submitChatMessage } from './useChatSubmission'
import { addMessageAPI, summarizeConversationTitleAPI } from '../services/chatApi'
import { chatGenerationManager } from '../services/chatGenerationManager'
import { routeMessage } from '../services/taskRouting'
import type { ChatAttachment, ChatContentPart, Conversation, Message } from '../types'

vi.mock('../services/chatApi', () => ({ addMessageAPI: vi.fn(), summarizeConversationTitleAPI: vi.fn() }))
vi.mock('../services/taskRouting', async importOriginal => ({
  ...await importOriginal<typeof import('../services/taskRouting')>(), routeMessage: vi.fn(),
}))
vi.mock('../services/chatGenerationManager', () => ({
  chatGenerationManager: { isActive: vi.fn(), start: vi.fn() },
}))

const conversation: Conversation = {
  id: 'research', title: '论文', messages: [{ id: 'system', role: 'system', content: '', timestamp: 0 }],
  createdAt: 0, updatedAt: 0, metadata: { rag: { enabled: true, sourceIds: ['papers'] } },
}
const pdf: ChatAttachment = { id: 'pdf', fileName: 'paper.pdf', fileSize: 45, charCount: 5, pageCount: 1, fileType: 'pdf' }
const image: ChatContentPart = { type: 'image_url', image_url: { url: 'data:image/png;base64,abc' } }
const draft = {
  text: '', skill: { name: 'arxiv_reader', title: '论文' },
  prepareAttachments: async () => ({ images: [image], attachments: [pdf] }),
}
const plain = { text: '帮我核验表 3', skill: null, prepareAttachments: async () => ({ images: [], attachments: [] }) }
const withoutRag = { enabled: false, sourceIds: [] }

afterEach(() => vi.resetAllMocks())

describe('共享消息提交', () => {
  it.each([undefined, { enabled: true, sourceIds: ['papers'] }, { enabled: true, sourceIds: [] }])(
    '会话的索引来源范围不会跳过委托识别', async rag => {
      vi.mocked(addMessageAPI).mockResolvedValue(true)
      vi.mocked(routeMessage).mockResolvedValue({ kind: 'new', runId: 'review', taskId: 'task', message: '已派发' })
      await submitChatMessage({ ...conversation, metadata: { rag } }, {
        draft: { ...plain, text: '把第二篇论文交给团队研读' }, onSaved: vi.fn(),
      }, new AbortController().signal)
      expect(routeMessage).toHaveBeenCalledOnce()
      expect(chatGenerationManager.start).not.toHaveBeenCalled()
    },
  )
  it('在任务回执落库后为占位会话提炼标题', async () => {
    vi.mocked(addMessageAPI).mockResolvedValue(true)
    vi.mocked(routeMessage).mockResolvedValue({ kind: 'existing', taskId: 't', message: '已关联' })
    vi.mocked(summarizeConversationTitleAPI).mockResolvedValue(null)
    await submitChatMessage({ ...conversation, title: '新对话' }, {
      draft: plain, rag: withoutRag, onSaved: vi.fn(),
    }, new AbortController().signal)
    expect(summarizeConversationTitleAPI).toHaveBeenCalledWith(conversation.id, false, '')
    expect(chatGenerationManager.start).not.toHaveBeenCalled()
  })
  it('只路由已写入的消息，任务回执不启动聊天工具', async () => {
    vi.mocked(addMessageAPI).mockResolvedValue(true)
    const routing = { kind: 'new' as const, message: '已派发', taskId: 'task', runId: 'run' }
    vi.mocked(routeMessage).mockResolvedValue(routing)
    const onSaved = vi.fn()
    const signal = new AbortController().signal
    await submitChatMessage(conversation, { draft: plain, rag: withoutRag, onSaved }, signal)
    const message = vi.mocked(addMessageAPI).mock.calls[0][1]
    expect(routeMessage).toHaveBeenCalledWith(conversation.id, message.id, { mode: 'auto' }, signal)
    const updated = onSaved.mock.calls[onSaved.mock.calls.length - 1][0] as Conversation
    expect(updated.messages[updated.messages.length - 1].metadata?.taskRouting).toEqual(routing)
    expect(chatGenerationManager.start).not.toHaveBeenCalled()
  })

  it('选择歧义回执时复用同一消息；只聊继续正常回答', async () => {
    const saved: Message = { role: 'user', id: 'saved', timestamp: 2, content: '继续实验',
      metadata: { taskRouting: { kind: 'clarify', message: '选择任务' } } }
    const thread = { ...conversation, messages: [...conversation.messages, saved], currentLeafId: saved.id }
    const signal = new AbortController().signal
    vi.mocked(routeMessage).mockResolvedValue({ kind: 'chat', message: '' })
    await submitChatMessage(thread, { draft: { resumeId: 'saved' }, choice: { mode: 'chat' }, onSaved: vi.fn() }, signal)
    expect(routeMessage).toHaveBeenCalledWith(conversation.id, 'saved', { mode: 'chat' }, signal)
    expect(addMessageAPI).not.toHaveBeenCalled()
    const history = vi.mocked(chatGenerationManager.start).mock.calls[0][0]
    expect(history[history.length - 1].metadata?.taskRouting.kind).toBe('chat')
    await expect(submitChatMessage(thread, { draft: { resumeId: 'old-branch' }, onSaved: vi.fn() }, signal)).rejects.toThrow('分支')
    expect(routeMessage).toHaveBeenCalledTimes(1)
  })

  it('派发响应丢失时允许对相同消息重试，无静默降级或重复写入', async () => {
    vi.mocked(addMessageAPI).mockResolvedValue(true)
    vi.mocked(routeMessage).mockRejectedValueOnce(new Error('连接失败'))
    const onSaved = vi.fn()
    const signal = new AbortController().signal
    const choice = { mode: 'new' as const, dispatch: true }
    await expect(submitChatMessage(conversation, { draft: plain, choice, rag: withoutRag, onSaved }, signal)).rejects.toThrow('连接失败')
    const saved = onSaved.mock.calls[0][0] as Conversation
    vi.mocked(routeMessage).mockResolvedValue({ kind: 'new', message: '已创建', taskId: 'task' })
    await submitChatMessage(saved, { draft: { resumeId: saved.currentLeafId! }, onSaved }, signal)
    expect(vi.mocked(routeMessage).mock.calls[1]).toEqual(vi.mocked(routeMessage).mock.calls[0])
    expect(addMessageAPI).toHaveBeenCalledTimes(1)
    expect(chatGenerationManager.start).not.toHaveBeenCalled()
  })

  it.each(['false', 'exception'])('保存失败（%s）时保留草稿，不启动生成，并允许重试', async failure => {
    const save = vi.mocked(addMessageAPI)
    if (failure === 'false') save.mockResolvedValueOnce(false)
    else save.mockRejectedValueOnce(new Error('network'))
    const onSaved = vi.fn()
    const signal = new AbortController().signal
    await expect(submitChatMessage(conversation, { draft, onSaved }, signal)).rejects.toThrow()
    expect(onSaved).not.toHaveBeenCalled()
    expect(chatGenerationManager.start).not.toHaveBeenCalled()

    save.mockResolvedValueOnce(true)
    await submitChatMessage(conversation, { draft, onSaved }, signal)
    const saved = save.mock.calls[1][1]
    expect(saved).toMatchObject({
      role: 'user', parentId: 'system',
      content: [{ type: 'text', text: '请概括附件的主要内容。' }, image],
      metadata: { skill: draft.skill, attachments: [pdf] },
    })
    expect(onSaved).toHaveBeenCalledWith({ ...conversation, messages: [...conversation.messages, saved], currentLeafId: saved.id })
    expect(chatGenerationManager.start).toHaveBeenCalledWith([...conversation.messages, saved], conversation.id, conversation.metadata?.rag, conversation.title)
  })

  it('编辑在同一父节点创建分支，保留原图、技能和附件', async () => {
    const original: Message = { id: 'old', role: 'user', parentId: 'system', timestamp: 1,
      content: [{ type: 'text', text: 'old' }, image], metadata: { skill: draft.skill, attachments: [pdf] } }
    const messages: Message[] = [...conversation.messages, original, { id: 'answer', role: 'assistant', content: '', timestamp: 2 }]
    vi.mocked(addMessageAPI).mockResolvedValue(true)
    await submitChatMessage({ ...conversation, messages }, { draft: { edit: original, text: 'edited' }, onSaved: vi.fn() }, new AbortController().signal)
    const saved = vi.mocked(addMessageAPI).mock.calls[0][1]
    expect(saved).toMatchObject({ parentId: 'system', metadata: original.metadata, content: [{ type: 'text', text: 'edited' }, image] })
    expect(chatGenerationManager.start).toHaveBeenCalledWith([messages[0], saved], conversation.id, conversation.metadata?.rag, conversation.title)
  })

  it('附件准备时停止会阻止写入', async () => {
    const controller = new AbortController()
    const options = { draft: { ...draft, prepareAttachments: async () => {
      controller.abort()
      return { images: [], attachments: [pdf] }
    } }, onSaved: vi.fn() }
    await expect(submitChatMessage(conversation, options, controller.signal)).rejects.toMatchObject({ name: 'AbortError' })
    expect(addMessageAPI).not.toHaveBeenCalled()
    expect(chatGenerationManager.start).not.toHaveBeenCalled()
  })

  it('完整聊天清空文档范围时，按当前选择生成', async () => {
    vi.mocked(addMessageAPI).mockResolvedValue(true)
    await submitChatMessage(conversation, {
      draft, onSaved: vi.fn(), rag: { enabled: false, sourceIds: [] },
    }, new AbortController().signal)
    expect(vi.mocked(chatGenerationManager.start).mock.calls[0][2]).toBeUndefined()
  })

  it('同一个会话只提交一次，写入期间停止只展示已确认保存的用户消息', async () => {
    const controller = new AbortController()
    const onSaved = vi.fn()
    let confirmSave!: (ok: boolean) => void
    vi.mocked(addMessageAPI).mockReturnValue(new Promise(resolve => { confirmSave = resolve }))
    const sending = submitChatMessage(conversation, { draft, onSaved }, controller.signal)
    await expect(submitChatMessage(conversation, { draft, onSaved }, controller.signal)).rejects.toThrow('正在发送')
    expect(addMessageAPI).toHaveBeenCalledTimes(1)
    controller.abort()
    confirmSave(true)
    await expect(sending).rejects.toMatchObject({ name: 'AbortError' })
    expect(onSaved).toHaveBeenCalledOnce()
    expect(chatGenerationManager.start).not.toHaveBeenCalled()
  })
})
