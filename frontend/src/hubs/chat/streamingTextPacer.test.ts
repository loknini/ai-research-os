import { afterEach, describe, expect, it, vi } from 'vitest'
import { StreamingTextPacer } from './streamingTextPacer'

describe('StreamingTextPacer', () => {
  afterEach(() => vi.useRealTimers())

  it('coalesces bursts once and displays all received text without typing delay', async () => {
    vi.useFakeTimers()
    const flushed: string[] = []
    const pacer = new StreamingTextPacer(text => flushed.push(text))
    pacer.push('a'.repeat(1000))
    pacer.push('????')
    await vi.advanceTimersByTimeAsync(49)
    expect(flushed).toEqual([])
    await vi.advanceTimersByTimeAsync(1)
    expect(flushed).toEqual(['a'.repeat(1000) + '????'])
    expect(vi.getTimerCount()).toBe(0)
    pacer.push('last delta')
    await pacer.drain()
    expect(flushed[1]).toBe('last delta')
    expect(vi.getTimerCount()).toBe(0)
  })

  it('flushes immediately at semantic boundaries', () => {
    vi.useFakeTimers()
    const flushed: string[] = []
    const pacer = new StreamingTextPacer((text) => flushed.push(text))

    pacer.push('before tool')
    pacer.flushNow()

    expect(flushed).toEqual(['before tool'])
    expect(vi.getTimerCount()).toBe(0)
  })

  it('cancels queued text without emitting it', async () => {
    vi.useFakeTimers()
    const flushed: string[] = []
    const pacer = new StreamingTextPacer((text) => flushed.push(text))

    pacer.push('partial answer')
    pacer.cancel()
    await vi.runAllTimersAsync()

    expect(flushed).toEqual([])
  })
})
