import { allCommands } from '@/config/navigation'

const detailPaths = { paper: '/paper', run: '/agent-runs', note: '/knowledge' } as const
// Older conversations may link to either of the two redirects into the Lab.
const workspacePaths = new Set([...allCommands.map(command => command.path), '/software', '/experiment'])

export function workspaceDetailHref(kind: keyof typeof detailPaths, id: string, conversationId?: string | null) {
  const query = new URLSearchParams({ [kind]: id })
  if (conversationId) query.set('fromChat', conversationId)
  return detailPaths[kind] + '?' + query
}

/** Resolve a workbench page for React Router, keeping return links on supported detail views. */
export function workspacePageHref(href: string | undefined, conversationId?: string) {
  if (!href || href.startsWith('#')) return
  const location = globalThis.location ?? new URL('https://workspace.invalid/chat')
  try {
    const url = new URL(href, location.href)
    const path = url.pathname.replace(/\/+$/, '') || '/'
    if (url.origin !== location.origin || !workspacePaths.has(path)) return
    if (conversationId && Object.entries(detailPaths).some(([key, route]) =>
      path === route && url.searchParams.get(key))) {
      url.searchParams.set('fromChat', conversationId)
    }
    return path + url.search + url.hash
  } catch {
    return
  }
}
