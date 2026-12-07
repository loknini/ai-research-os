import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { requestJson } from '@/services/api'
import { PAGE_SIZE, watchActivity } from './activityFeed'

vi.mock('@/services/api', () => ({ requestJson: vi.fn() }))

const request = vi.mocked(requestJson)
const idle = { success: true, activeCount: 0, waitingCount: 0, hasMore: false, runs: [] }
const active = { ...idle, activeCount: 7, waitingCount: 2 }
const callbacks = () => ({ updated: vi.fn(), failed: vi.fn(), stale: vi.fn() })
let visibility: EventTarget & { hidden: boolean }

beforeEach(() => {
  vi.useFakeTimers()
  request.mockReset()
  visibility = Object.assign(new EventTarget(), { hidden: false })
  vi.stubGlobal('document', visibility)
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

describe('当前空间的在途运行', () => {
  it('空闲期间继续发现任务，每轮完成后开始计时，不对各个任务请求详情', async () => {
    request.mockResolvedValueOnce(idle).mockResolvedValue(active)
    const ui = callbacks()
    const feed = watchActivity(PAGE_SIZE, ui)
    await vi.advanceTimersByTimeAsync(29_999)
    expect(request).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(ui.updated).toHaveBeenLastCalledWith(active)
    await vi.advanceTimersByTimeAsync(5_000)
    expect(request).toHaveBeenCalledTimes(3)
    expect(request.mock.calls.every(([url]) => url === '/api/agent/activity?limit=10&offset=10')).toBe(true)
    feed.stop()
  })

  it('手动刷新合并进行中的请求，切换空间后丢弃旧响应', async () => {
    let resolve!: (result: typeof active) => void
    request.mockReturnValueOnce(new Promise(done => { resolve = done })).mockResolvedValue(idle)
    const first = callbacks()
    const old = watchActivity(0, first)
    await old.refresh()
    await vi.advanceTimersByTimeAsync(60_000)
    expect(request).toHaveBeenCalledTimes(1)
    const signal = request.mock.calls[0][1]?.signal
    old.stop()
    expect(signal?.aborted).toBe(true)
    const second = callbacks()
    const current = watchActivity(0, second)
    resolve(active)
    await vi.advanceTimersByTimeAsync(0)
    expect(first.updated).not.toHaveBeenCalled()
    expect(second.updated).toHaveBeenCalledWith(idle)
    expect(request).toHaveBeenCalledTimes(2)
    current.stop()
  })

  it('隐藏时暂停，长时间后恢复会标记旧快照，服务恢复后自动重试成功', async () => {
    request.mockResolvedValueOnce(active).mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(idle)
    const ui = callbacks()
    const feed = watchActivity(0, ui)
    await vi.advanceTimersByTimeAsync(0)
    visibility.hidden = true
    visibility.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(120_000)
    expect(request).toHaveBeenCalledTimes(1)
    visibility.hidden = false
    visibility.dispatchEvent(new Event('visibilitychange'))
    expect(ui.stale).toHaveBeenCalledOnce()
    await vi.advanceTimersByTimeAsync(0)
    expect(ui.failed).toHaveBeenCalledOnce()
    expect(ui.updated).toHaveBeenLastCalledWith(active)
    await vi.advanceTimersByTimeAsync(15_000)
    expect(ui.updated).toHaveBeenLastCalledWith(idle)
    feed.stop()
  })
})
