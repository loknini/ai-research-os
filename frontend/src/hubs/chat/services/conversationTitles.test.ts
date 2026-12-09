import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { summarizeConversationTitleAPI } from './chatApi'
import { ensureConversationTitle, onTitleUpdated, publishTitle, publishTitleIfCurrent,
  reconcileTitle, repairOpenedTitle, titleSnapshot } from './conversationTitles'
import type { Conversation, Message } from '../types'

const state = vi.hoisted(() => ({ spaceKey: 'alpha' }))
vi.mock('@/stores/appStore', () => ({ useAppStore: { getState: () => state } }))
vi.mock('./chatApi', () => ({ summarizeConversationTitleAPI: vi.fn() }))
const api = vi.mocked(summarizeConversationTitleAPI)
const user: Message = { role: 'user', id: 'q', timestamp: 1, content: '分析注意力' }
const answer: Message = { role: 'assistant', id: 'a', timestamp: 2, content: '从矩阵开始。' }
const record = { id: 'c', title: '新对话' }
const opened = (messages: Message[], title = record.title): Conversation => ({
  ...record, title, messages, createdAt: 1, updatedAt: 2,
})

beforeEach(() => {
  api.mockReset()
  state.spaceKey = 'alpha'
  vi.stubGlobal('window', new EventTarget())
  vi.stubGlobal('CustomEvent', class extends Event {
    detail: unknown
    constructor(name: string, init: CustomEventInit) { super(name); this.detail = init.detail }
  })
})
afterEach(() => vi.unstubAllGlobals())

describe('conversation titles', () => {
  it('coalesces the same branch and retries a later completed branch when the old CAS misses', async () => {
    let finish!: (value: string | null) => void
    api.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
      .mockResolvedValueOnce('注意力矩阵')
    const updates = vi.fn()
    const unsubscribe = onTitleUpdated(updates)
    const before = titleSnapshot()
    const pending = ensureConversationTitle(record, 'a1', before)
    await ensureConversationTitle(record, 'a1', before)
    await ensureConversationTitle(record, 'a2', before)
    await ensureConversationTitle(record, 'a2', before)
    expect(api).toHaveBeenCalledTimes(1)
    finish(null)
    await pending
    expect(api).toHaveBeenCalledTimes(2)
    expect(updates).toHaveBeenCalledTimes(1)
    expect(updates).toHaveBeenCalledWith('c', '注意力矩阵')
    unsubscribe()
  })

  it('repairs opened placeholder sessions with an answer or task receipt and skips named, empty and failed sessions', async () => {
    api.mockResolvedValue(null)
    const before = titleSnapshot()
    const task = { ...user, metadata: { taskRouting: { kind: 'existing', taskId: 'task' } } }
    repairOpenedTitle(opened([]), before)
    repairOpenedTitle(opened([user]), before)
    repairOpenedTitle(opened([{ ...user, metadata: { taskRouting: { kind: 'clarify' } } }]), before)
    repairOpenedTitle(opened([user, { ...answer, content: '[错误: 断开]' }]), before)
    repairOpenedTitle(opened([user, answer], '手动命名'), before)
    expect(api).not.toHaveBeenCalled()
    repairOpenedTitle(opened([user, answer]), before)
    await vi.waitFor(() => expect(api).toHaveBeenCalledTimes(1))
    repairOpenedTitle(opened([task]), before)
    await vi.waitFor(() => expect(api).toHaveBeenCalledTimes(2))
  })

  it('preserves a manual rename against a delayed GET or summary, and lets later reads observe server changes', async () => {
    const before = titleSnapshot()
    let finish!: (value: string) => void
    api.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const pending = ensureConversationTitle(record, 'turn', before)
    publishTitle('alpha', 'c', '手动标题')
    finish('旧主题')
    await pending
    expect(reconcileTitle(record, before).title).toBe('手动标题')
    expect(publishTitleIfCurrent(before, 'c', '迟到的手工提炼')).toBe(false)
    expect(reconcileTitle({ ...record, title: '其他设备的新标题' }, titleSnapshot()).title).toBe('其他设备的新标题')
  })

  it('isolates simultaneous summaries and late reads with identical conversation IDs across spaces', async () => {
    const before = titleSnapshot()
    let finish!: (value: string) => void
    api.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
      .mockResolvedValueOnce('乙空间的标题')
    const updates = vi.fn()
    const unsubscribe = onTitleUpdated(updates)
    const alpha = ensureConversationTitle(record, 'a1', before)
    state.spaceKey = 'beta'
    const later = titleSnapshot()
    await ensureConversationTitle(record, 'a1', later)
    finish('甲空间的标题')
    await alpha
    expect(api.mock.calls.map(call => call[2])).toEqual(['alpha', 'beta'])
    expect(updates).toHaveBeenCalledTimes(1)
    expect(updates).toHaveBeenCalledWith('c', '乙空间的标题')
    expect(reconcileTitle(record, before).title).toBe('甲空间的标题')
    expect(reconcileTitle(record, later).title).toBe('乙空间的标题')
    unsubscribe()
  })
})
