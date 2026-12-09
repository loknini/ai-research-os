export interface DocumentScope {
  enabled: boolean
  sourceIds?: string[] | null
}

/** No saved choice means automatic retrieval. An empty saved selection stays empty. */
export function documentScope(saved?: DocumentScope): DocumentScope {
  return { enabled: saved?.enabled ?? true, sourceIds: saved?.sourceIds ?? null }
}
