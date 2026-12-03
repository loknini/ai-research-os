import { afterEach, describe, expect, it, vi } from 'vitest'
import { submitChatMessage } from './useChatSubmission'
import { addMessageAPI } from '../services/chatApi'
import { chatGenerationManager } from '../services/chatGenerationManager'
import type { ChatAttachment, ChatContentPart, Conversation, Message } from '../types'

vi.mock('../services/chatApi', () => ({ addMessageAPI: vi.fn() }))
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

afterEach(() => vi.resetAllMocks())

describe('共享消息提交', () => {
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
    expect(chatGenerationManager.start).toHaveBeenCalledWith([...conversation.messages, saved], conversation.id, conversation.metadata?.rag)
  })

  it('编辑在同一父节点创建分支，保留原图、技能和附件', async () => {
    const original: Message = { id: 'old', role: 'user', parentId: 'system', timestamp: 1,
      content: [{ type: 'text', text: 'old' }, image], metadata: { skill: draft.skill, attachments: [pdf] } }
    const messages: Message[] = [...conversation.messages, original, { id: 'answer', role: 'assistant', content: '', timestamp: 2 }]
    vi.mocked(addMessageAPI).mockResolvedValue(true)
    await submitChatMessage({ ...conversation, messages }, { draft: { edit: original, text: 'edited' }, onSaved: vi.fn() }, new AbortController().signal)
    const saved = vi.mocked(addMessageAPI).mock.calls[0][1]
    expect(saved).toMatchObject({ parentId: 'system', metadata: original.metadata, content: [{ type: 'text', text: 'edited' }, image] })
    expect(chatGenerationManager.start).toHaveBeenCalledWith([messages[0], saved], conversation.id, conversation.metadata?.rag)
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

  it('完整聊天刚关闭知识增强时，即使会话详情仍是开启也按当前开关生成', async () => {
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
