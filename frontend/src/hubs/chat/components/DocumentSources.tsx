import { useEffect, useRef, useState } from 'react'
import { BookOpen } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { requestJson } from '@/services/api'
import type { DocumentScope } from '../services/documentScope'

interface Source { id: string; name: string }

export function DocumentSources({ scope, onSave, disabled }: {
  scope: DocumentScope; onSave: (value: DocumentScope) => Promise<void>; disabled: boolean
}) {
  const [open, setOpen] = useState(false)
  const [sources, setSources] = useState<Source[]>([])
  const [draft, setDraft] = useState(scope)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const panel = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    setLoading(true)
    requestJson<{ sources: Source[] }>('/api/rag/sources', { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setSources(data.sources) })
      .catch(() => { if (!controller.signal.aborted) setError('暂时无法加载文档来源') })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    const outside = (event: MouseEvent) => { if (!panel.current?.contains(event.target as Node)) setOpen(false) }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      controller.abort()
      document.removeEventListener('mousedown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open])
  const selected = draft.enabled ? draft.sourceIds : []
  const label = !scope.enabled || scope.sourceIds?.length === 0 ? '无' : scope.sourceIds ? scope.sourceIds.length : '自动'
  return <div className="relative" ref={panel}>
    <Button size="sm" variant="ghost" disabled={disabled || saving} aria-expanded={open}
      onClick={() => { setDraft(scope); setError(''); setOpen(!open) }}>
      <BookOpen className="mr-1 h-4 w-4" />文档来源 · {label}
    </Button>
    {open && <div className="absolute right-0 top-full z-30 mt-1 w-64 space-y-2 rounded-lg border bg-popover p-3 text-sm shadow-lg">
      <label className="block">索引文档的检索范围
        <select className="mt-1 block w-full rounded border bg-background p-1" disabled={saving}
          value={!draft.enabled ? 'none' : selected == null ? 'all' : 'selected'}
          onChange={e => setDraft({ enabled: e.target.value !== 'none', sourceIds: e.target.value === 'selected' ? scope.sourceIds ?? [] : null })}>
          <option value="all">按需检索全部来源</option><option value="selected">仅检索选中的来源</option>
          <option value="none">不检索索引文档</option>
        </select>
      </label>
      {draft.enabled && selected != null && <div className="max-h-48 overflow-auto">
        {!sources.length && <p className="text-xs text-muted-foreground">{loading ? '正在加载…' : '暂无可用来源'}</p>}
        {sources.map(source => <label key={source.id} className="flex items-center gap-2 py-1">
          <input type="checkbox" disabled={saving} checked={selected.includes(source.id)}
            onChange={e => setDraft({ enabled: true, sourceIds: e.target.checked ? [...selected, source.id] : selected.filter(id => id !== source.id) })} />
          {source.name}
        </label>)}
      </div>}
      {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
      <Button size="sm" disabled={saving} onClick={async () => {
        setSaving(true)
        try { await onSave(draft); setOpen(false) }
        catch { setError('保存范围失败，请重试') }
        finally { setSaving(false) }
      }}>应用</Button>
    </div>}
  </div>
}
