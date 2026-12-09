import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { ApiError, requestJson } from '@/services/api'

interface SkillFields {
  name: string
  description: string
  instructions: string
  enabled: boolean
}
type SkillSummary = Omit<SkillFields, 'instructions'> & { id: string; version: number }
type Skill = SkillSummary & SkillFields
type Revision = Omit<SkillSummary, 'id'> & { createdAt: number; restoredFrom: number | null }
type RevisionDetail = Revision & { instructions: string }
type View = { kind: 'list' | 'new' } | { kind: 'edit'; skill: SkillSummary }

const basePath = '/api/personal-skills'
const skillPath = (id: string) => `${basePath}/${encodeURIComponent(id)}`
const blank: SkillFields = { name: '', description: '', instructions: '', enabled: true }
const textAreaClass = 'w-full rounded-md border border-input bg-background px-3 py-2 text-sm'

function errorMessage(cause: unknown) {
  if (cause instanceof ApiError && cause.code === 'PERSONAL_SKILL_NAME_CONFLICT') return '当前空间已有同名技能，请修改名称。'
  if (cause instanceof ApiError && cause.code === 'PERSONAL_SKILL_VERSION_CONFLICT') return '技能已有新版本，请核对最新内容后再保存。'
  return cause instanceof Error ? cause.message : '请求失败，请重试。'
}

// Changing the URL (or retrying) must never show a previous skill or revision.
function useSkillRead<T>(path: string | null) {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<{ path: string; attempt: number; data?: T; error?: string }>()
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    requestJson<T>(path, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setResult({ path, attempt, data }) })
      .catch(cause => { if (!controller.signal.aborted) setResult({ path, attempt, error: errorMessage(cause) }) })
    return () => controller.abort()
  }, [path, attempt])
  const current = result?.path === path && result?.attempt === attempt ? result : undefined
  return { data: current?.data, error: current?.error, retry: () => setAttempt(n => n + 1) }
}

function ReadStatus({ error, retry }: { error?: string; retry: () => void }) {
  return error ? (
    <div role="alert" className="flex items-center gap-2 text-sm">
      {error}<Button type="button" size="sm" variant="outline" onClick={retry}>重试</Button>
    </div>
  ) : <p role="status" className="text-sm text-muted-foreground">正在读取…</p>
}

function SkillList({ onOpen, onHistory }: { onOpen: (view: View) => void; onHistory: (id: string) => void }) {
  const list = useSkillRead<{ skills: SkillSummary[] }>(basePath)
  if (!list.data) return <ReadStatus {...list} />
  if (!list.data.skills.length) return <p className="text-sm text-muted-foreground">当前空间还没有个人技能。</p>
  return <ul className="divide-y">
    {list.data.skills.map(skill => <li key={skill.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
      <div className="min-w-0 flex-1 basis-60">
        <div className="flex flex-wrap items-center gap-2">
          <span className="break-words font-medium">{skill.name}</span>
          <Badge variant="outline">v{skill.version}</Badge>
          {!skill.enabled && <Badge variant="secondary">已停用</Badge>}
        </div>
        <p className="mt-1 break-words text-sm text-muted-foreground">{skill.description}</p>
      </div>
      <div className="flex gap-2">
        <Button size="sm" variant="outline" onClick={() => onOpen({ kind: 'edit', skill })}>编辑</Button>
        <Button size="sm" variant="ghost" onClick={() => onHistory(skill.id)}>版本历史</Button>
      </div>
    </li>)}
  </ul>
}

function SkillForm({ initial, onSaved, onBack }: { initial?: Skill; onSaved: (skill: Skill) => void; onBack: () => void }) {
  const [changes, setChanges] = useState<Partial<SkillFields>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [conflict, setConflict] = useState(false)
  const latest = useSkillRead<{ skill: Skill }>(conflict && initial ? skillPath(initial.id) : null)
  const base = latest.data?.skill ?? initial
  const source = base ?? blank
  const draft = { ...source, ...changes }
  function edit<K extends keyof SkillFields>(field: K, value: SkillFields[K]) {
    setChanges(previous => {
      const next = { ...previous }
      if (value === source[field]) delete next[field]
      else next[field] = value
      return next
    })
  }
  const canSave = draft.name.trim() && draft.description.trim() && draft.instructions.trim() &&
    (!base || draft.name.trim() !== base.name || draft.description.trim() !== base.description ||
      draft.instructions.trim() !== base.instructions || draft.enabled !== base.enabled)

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy || !canSave || (conflict && !latest.data)) return
    setBusy(true)
    setError('')
    const fields: SkillFields = {
      name: draft.name.trim(), description: draft.description.trim(),
      instructions: draft.instructions, enabled: draft.enabled,
    }
    try {
      const { skill } = await requestJson<{ skill: Skill }>(base ? skillPath(base.id) : basePath, {
        method: base ? 'PUT' : 'POST',
        body: JSON.stringify(base ? { ...fields, expectedVersion: base.version } : fields),
      })
      onSaved(skill)
    } catch (cause) {
      setError(errorMessage(cause))
      if (cause instanceof ApiError && cause.code === 'PERSONAL_SKILL_VERSION_CONFLICT') {
        if (conflict) latest.retry()
        setConflict(true)
      }
    } finally {
      setBusy(false)
    }
  }

  return <form onSubmit={save} className="space-y-4">
    <h4 className="font-medium">{initial ? '编辑个人技能' : '新建个人技能'}</h4>
    {conflict && (latest.data ? <details open className="rounded-lg border p-3 text-sm">
      <summary>当前已保存的 v{latest.data.skill.version} · {latest.data.skill.name} · {latest.data.skill.enabled ? '已启用' : '已停用'}</summary>
      <p className="my-2 break-words">{latest.data.skill.description}</p>
      <pre className="max-h-48 overflow-y-auto whitespace-pre-wrap break-words">{latest.data.skill.instructions}</pre>
    </details> : <ReadStatus {...latest} />)}
    <fieldset className="space-y-3" disabled={busy || (conflict && !latest.data)}>
      <label className="block space-y-1 text-sm">技能名称
        <Input required maxLength={80} value={draft.name} onChange={e => edit('name', e.target.value)} />
      </label>
      <label className="block space-y-1 text-sm">适用场景
        <Input required maxLength={512} value={draft.description} onChange={e => edit('description', e.target.value)} />
      </label>
      <label className="block space-y-1 text-sm">技能指令
        <textarea required rows={7} maxLength={16000} className={textAreaClass} value={draft.instructions}
          onChange={e => edit('instructions', e.target.value)} />
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={draft.enabled} onChange={e => edit('enabled', e.target.checked)} />
        在当前空间启用
      </label>
    </fieldset>
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    <div className="flex gap-2">
      <Button type="submit" size="sm" disabled={!canSave || busy || (conflict && !latest.data)}>
        {busy ? '正在保存…' : conflict && base ? `基于 v${base.version} 保存草稿` : '保存技能'}
      </Button>
      <Button type="button" size="sm" variant="outline" disabled={busy} onClick={onBack}>取消</Button>
    </div>
  </form>
}

function EditSkill({ id, onSaved, onBack }: { id: string; onSaved: (skill: Skill) => void; onBack: () => void }) {
  const current = useSkillRead<{ skill: Skill }>(skillPath(id))
  if (!current.data) return <>
    <ReadStatus {...current} />
    <Button size="sm" variant="outline" onClick={onBack}>返回个人技能</Button>
  </>
  return <SkillForm initial={current.data.skill} onSaved={onSaved} onBack={onBack} />
}

function SkillHistory({ id, selected, onSelect, onSaved, onBack }: {
  id: string; selected?: number; onSelect: (version: number) => void; onSaved: (skill: Skill) => void; onBack: () => void
}) {
  const path = `${skillPath(id)}/versions`
  const history = useSkillRead<{ versions: Revision[] }>(path)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const versions = history.data?.versions
  const head = versions?.[0]
  const version = selected ?? head?.version
  const detail = useSkillRead<{ version: RevisionDetail }>(head && version ? `${path}/${version}` : null)
  const revision = detail.data?.version

  async function restore() {
    if (!head || !revision || revision.version === head.version || busy) return
    setBusy(true)
    setError('')
    try {
      const result = await requestJson<{ skill: Skill }>(`${path}/${revision.version}/restore`, {
        method: 'POST', body: JSON.stringify({ expectedVersion: head.version }),
      })
      onSaved(result.skill)
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === 'PERSONAL_SKILL_VERSION_CONFLICT') {
        setError('当前版本已更新，请核对版本列表再恢复。')
        history.retry()
      } else setError(errorMessage(cause))
    } finally {
      setBusy(false)
    }
  }

  return <div className="space-y-3">
    <h4 className="break-words font-medium">{head ? `${head.name} · 版本历史` : '版本历史'}</h4>
    {!versions ? <ReadStatus {...history} /> : <label className="flex items-center gap-2 text-sm">
      查看版本
      <select className="rounded-md border bg-background p-2" disabled={busy} value={version}
        onChange={e => { onSelect(Number(e.target.value)); setError('') }}>
        {selected && !versions.some(v => v.version === selected) &&
          <option value={selected} disabled>v{selected}（未找到）</option>}
        {versions.map(v => <option key={v.version} value={v.version}>
          v{v.version}{v.version === head?.version ? '（当前）' : ''} · {new Date(v.createdAt).toLocaleString()}
        </option>)}
      </select>
    </label>}
    {head && (revision ? <div className="space-y-2 rounded-lg border p-3 text-sm">
      <p className="break-words font-medium">{revision.name} · {revision.enabled ? '已启用' : '已停用'}</p>
      {revision.restoredFrom != null && <p className="text-muted-foreground">恢复自 v{revision.restoredFrom}</p>}
      <p className="break-words">{revision.description}</p>
      <pre className="max-h-72 overflow-y-auto whitespace-pre-wrap break-words">{revision.instructions}</pre>
    </div> : <ReadStatus {...detail} />)}
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    <div className="flex gap-2">
      {revision && head && revision.version !== head.version && <Button size="sm" disabled={busy} onClick={restore}>
        {busy ? '正在恢复…' : `将 v${revision.version} 恢复为新版本`}
      </Button>}
      <Button size="sm" variant="outline" disabled={busy} onClick={onBack}>返回个人技能</Button>
    </div>
  </div>
}

export default function PersonalSkillManager() {
  const [view, setView] = useState<View>({ kind: 'list' })
  const [notice, setNotice] = useState('')
  const location = useLocation()
  const navigate = useNavigate()
  const params = new URLSearchParams(location.search)
  const skillId = params.get('skill')
  const rawVersion = params.get('version')
  const version = rawVersion === null ? undefined : Number(rawVersion)
  const validLink = !!skillId && /^[a-f0-9]{32}$/.test(skillId) &&
    (rawVersion === null || (/^[1-9]\d*$/.test(rawVersion) && Number.isSafeInteger(version)))
  const card = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (skillId) card.current?.scrollIntoView({ block: 'start' })
  }, [skillId])
  function showHistory(id: string | null, selected?: number) {
    const search = new URLSearchParams(location.search)
    if (id) search.set('skill', id)
    else search.delete('skill')
    if (selected) search.set('version', String(selected))
    else search.delete('version')
    navigate({ pathname: location.pathname, search: search.toString(), hash: 'extensions' }, { replace: true })
  }
  const back = () => {
    setView({ kind: 'list' })
    if (skillId !== null) showHistory(null)
  }
  const open = (next: View) => { setNotice(''); setView(next) }
  const saved = (skill: Skill) => { setNotice(`已保存「${skill.name}」v${skill.version}`); back() }
  return <Card ref={card}>
    <CardHeader>
      <div className="flex items-center justify-between gap-3">
        <CardTitle>个人技能</CardTitle>
        {view.kind === 'list' && skillId === null && <Button size="sm" onClick={() => open({ kind: 'new' })}>新建技能</Button>}
      </div>
      <CardDescription>技能指令保存在当前空间。启用后可在聊天框输入 / 选择技能。</CardDescription>
    </CardHeader>
    <CardContent className="space-y-3">
      {skillId !== null ? validLink ? (
        <SkillHistory key={skillId} id={skillId} selected={version} onSelect={v => showHistory(skillId, v)}
          onSaved={saved} onBack={back} />
      ) : (
        <div className="space-y-2"><p role="alert">个人技能链接无效。</p>
          <Button size="sm" variant="outline" onClick={back}>返回个人技能</Button>
        </div>
      ) : <>
        {notice && <p role="status" className="text-sm text-muted-foreground">{notice}</p>}
        {view.kind === 'list' && <SkillList onOpen={open} onHistory={id => { setNotice(''); showHistory(id) }} />}
        {view.kind === 'new' && <SkillForm onSaved={saved} onBack={back} />}
        {view.kind === 'edit' && <EditSkill id={view.skill.id} onSaved={saved} onBack={back} />}
      </>}
    </CardContent>
  </Card>
}
