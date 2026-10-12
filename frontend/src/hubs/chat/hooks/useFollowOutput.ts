import { useEffect, useRef } from 'react'
import type { RefObject } from 'react'

/** Follow new output only while the reader stays near the bottom. */
export function useFollowOutput(root: RefObject<HTMLDivElement>, viewKey: string | null,
  messages: unknown, streaming: string, enabled = true) {
  const following = useRef(true)
  useEffect(() => {
    following.current = true
    if (!enabled) return
    const viewport = root.current?.querySelector<HTMLElement>('[data-radix-scroll-area-viewport]')
    if (!viewport) return
    let lastTop = viewport.scrollTop
    const onScroll = () => {
      const top = viewport.scrollTop
      if (viewport.scrollHeight - top - viewport.clientHeight < 80) following.current = true
      else if (top < lastTop - 1) following.current = false
      // Content growth or a delayed programmatic scroll event must not stop following.
      lastTop = top
    }
    viewport.addEventListener('scroll', onScroll, { passive: true })
    return () => viewport.removeEventListener('scroll', onScroll)
  }, [root, viewKey, enabled])
  useEffect(() => {
    if (!enabled || !following.current) return
    const frame = requestAnimationFrame(() => {
      const viewport = root.current?.querySelector<HTMLElement>('[data-radix-scroll-area-viewport]')
      if (viewport && following.current) viewport.scrollTop = viewport.scrollHeight
    })
    return () => cancelAnimationFrame(frame)
  }, [root, viewKey, messages, streaming, enabled])
}
