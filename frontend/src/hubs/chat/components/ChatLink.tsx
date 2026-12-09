import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { workspacePageHref } from '@/utils/chatLinks'

interface ChatLinkProps {
  href?: string
  conversationId?: string
  onOpenReference?: () => void
  className: string
  children: ReactNode
}

export function ChatLink({ href, conversationId, onOpenReference, className, children }: ChatLinkProps) {
  const page = workspacePageHref(href, conversationId)
  if (page) {
    return <Link to={page} className={className} onClick={event => {
      if (event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
        onOpenReference?.()
      }
    }}>{children}</Link>
  }
  if (href?.startsWith('#')) return <a href={href} className={className}>{children}</a>
  return <a href={href} target="_blank" rel="noopener noreferrer" className={className}>{children}</a>
}
