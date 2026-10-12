export interface StreamingTextPacerOptions { intervalMs?: number }

/** Coalesce transport deltas without inventing a slow typing queue. */
export class StreamingTextPacer {
  private pending: string[] = []
  private timer: ReturnType<typeof setTimeout> | null = null
  private readonly intervalMs: number

  constructor(private readonly onFlush: (text: string) => void, options: StreamingTextPacerOptions = {}) {
    this.intervalMs = options.intervalMs ?? 50
  }

  push(text: string): void {
    if (!text) return
    this.pending.push(text)
    if (!this.timer) this.timer = setTimeout(() => this.flushNow(), this.intervalMs)
  }

  flushNow(): void {
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
    if (!this.pending.length) return
    const text = this.pending.join('')
    this.pending = []
    this.onFlush(text)
  }

  /** Completion and tool boundaries must never wait for artificial typing. */
  drain(): Promise<void> { this.flushNow(); return Promise.resolve() }

  cancel(): void {
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
    this.pending = []
  }
}
