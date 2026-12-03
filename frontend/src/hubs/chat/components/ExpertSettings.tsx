import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { SlidersHorizontal, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { ExpertConfig, ExpertSnapshot, ExpertTemplate } from '../types'
import { deleteExpertTemplate, fetchExpertTemplates, saveConversationExpert, saveExpertTemplate } from '../services/expertApi'
import { fetchChatCommands } from '../services/commandApi'

const DEFAULT_CONFIG: ExpertConfig = {
  name: '研究助手', domain: '通用科研', instructions: '', language: 'auto', style: 'balanced', toolNames: null,
}
const TOOLS = [
  ['get_stats', '工作台统计'], ['web_search', '网络搜索'], ['arxiv_reader', 'arXiv 阅读'],
  ['create_note', '创建笔记'], ['create_task', '创建任务'], ['create_project', '创建项目'],
]
const FIELD_CLASS = 'w-full rounded-lg border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20'

interface Props {
  conversationId: string
  snapshot?: ExpertSnapshot
  disabled: boolean
  onSaved: (id: string, snapshot: ExpertSnapshot) => void
}

export function ExpertSettings(props: Props) {
  const [open, setOpen] = useState(false)
  return <>
    <Button variant="ghost" size="sm" disabled={props.disabled} onClick={() => setOpen(true)} title="配置本会话专家">
      <SlidersHorizontal className="w-4 h-4 sm:mr-1" />
      <span className="hidden sm:inline max-w-[120px] truncate">{props.snapshot?.config?.name || '配置专家'}</span>
    </Button>
    {open && <ExpertEditor {...props} onClose={() => setOpen(false)} />}
  </>
}

function ExpertEditor({ conversationId, snapshot, onSaved, onClose }: Props & { onClose: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const [templates, setTemplates] = useState<ExpertTemplate[]>([])
  const [skillOptions, setSkillOptions] = useState<string[][] | null>(null)
  const [templateId, setTemplateId] = useState(snapshot?.templateId || '')
  const [config, setConfig] = useState<ExpertConfig>({ ...DEFAULT_CONFIG, ...snapshot?.config })
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const selected = templates.find((template) => template.id === templateId)
  const tools = [...TOOLS, ...(skillOptions ?? [])]
  const unavailable = skillOptions === null ? [] : (config.toolNames ?? []).filter(id => !tools.some(([name]) => name === id))

  useEffect(() => {
    dialogRef.current?.showModal()
    let active = true
    fetchExpertTemplates().then((items) => {
      if (!active) return
      setTemplates(items)
      setTemplateId((id) => items.some((item) => item.id === id) ? id : '')
    }).catch((reason) => { if (active) setError(String(reason.message || reason)) })
      .finally(() => { if (active) setLoading(false) })
    const controller = new AbortController()
    fetchChatCommands(undefined, controller.signal).then(items => {
      if (active) setSkillOptions(items.filter(item => !TOOLS.some(([id]) => id === item.name))
        .map(item => [item.name, item.title]))
    }).catch(() => { if (active) setError('未能读取本机技能，请重新打开专家设置。') })
    return () => { active = false; controller.abort() }
  }, [])

  function field<K extends keyof ExpertConfig>(key: K, value: ExpertConfig[K]) {
    setConfig((previous) => ({ ...previous, [key]: value }))
    setNotice('')
  }

  async function perform(action: () => Promise<void>) {
    setBusy(true)
    setError('')
    setNotice('')
    try { await action() } catch (reason) {
      setError(reason instanceof Error ? reason.message : '保存失败')
    } finally { setBusy(false) }
  }

  function saveTemplate(overwrite: boolean) {
    void perform(async () => {
      const saved = await saveExpertTemplate(selectedConfig(), overwrite ? selected?.id : undefined)
      setTemplates((previous) => [saved, ...previous.filter((template) => template.id !== saved.id)])
      setTemplateId(saved.id)
      setConfirmDelete(false)
      setNotice('模板已保存；点击「应用到本会话」保存会话配置。已有会话保持原配置。')
    })
  }

  function selectedConfig(): ExpertConfig {
    return unavailable.length ? { ...config, toolNames: config.toolNames!.filter(id => !unavailable.includes(id)) } : config
  }

  return createPortal(<dialog ref={dialogRef} onCancel={onClose}
    aria-labelledby="expert-settings-title"
    className="w-[calc(100%_-_2rem)] max-w-2xl max-h-[90dvh] rounded-xl border bg-background text-foreground p-0 shadow-xl backdrop:bg-black/40">
    <form onSubmit={(event) => {
      event.preventDefault()
      void perform(async () => {
        const saved = await saveConversationExpert(conversationId, selectedConfig(), selected?.id)
        onSaved(conversationId, saved)
        onClose()
      })
    }}>
      <div className="flex justify-between items-center border-b px-5 py-4">
        <h2 id="expert-settings-title" className="font-semibold">本会话专家</h2>
        <Button type="button" variant="ghost" size="icon" disabled={busy} onClick={onClose} aria-label="关闭专家设置"><X className="w-4 h-4" /></Button>
      </div>
      <fieldset disabled={busy} className="px-5 py-4 space-y-4">
        <p className="text-xs text-muted-foreground">选择模板后可单独修改。应用时保存一份会话快照，模板后续变更不会改动此会话。</p>
        <label className="block text-sm space-y-1">专家模板
          <select className={FIELD_CLASS} value={templateId} disabled={loading} onChange={(event) => {
            const id = event.target.value
            setTemplateId(id)
            setConfirmDelete(false)
            const template = templates.find((item) => item.id === id)
            if (template) setConfig({ ...template.config })
            setNotice('')
          }}>
            <option value="">{loading ? '加载模板…' : '自定义（保留当前配置）'}</option>
            {templates.map((template) => <option key={template.id} value={template.id}>{template.config.name}{template.builtin ? ' · 内置' : ''}</option>)}
          </select>
        </label>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="text-sm space-y-1">专家名称<input className={FIELD_CLASS} required maxLength={60} value={config.name} onChange={(event) => field('name', event.target.value)} /></label>
          <label className="text-sm space-y-1">专业领域<input className={FIELD_CLASS} maxLength={160} value={config.domain} onChange={(event) => field('domain', event.target.value)} /></label>
          <label className="text-sm space-y-1">回答语言<select className={FIELD_CLASS} value={config.language} onChange={(event) => field('language', event.target.value as ExpertConfig['language'])}>
            <option value="auto">跟随提问语言</option><option value="zh">中文</option><option value="en">English</option>
          </select></label>
          <label className="text-sm space-y-1">回答风格<select className={FIELD_CLASS} value={config.style} onChange={(event) => field('style', event.target.value as ExpertConfig['style'])}>
            <option value="balanced">适中</option><option value="concise">简洁</option><option value="detailed">详细</option><option value="socratic">循序引导</option>
          </select></label>
        </div>
        <label className="block text-sm space-y-1">专家指引<textarea className={FIELD_CLASS} rows={5} maxLength={8000} value={config.instructions} placeholder="例如：优先解释数学直觉；引用论文时注明出处；先给结论，再给推导。" onChange={(event) => field('instructions', event.target.value)} /></label>
        <div className="space-y-2 text-sm">
          <p>可用工具</p>
          <label className="flex items-center gap-2"><input type="checkbox" checked={config.toolNames === null} onChange={(event) => field('toolNames', event.target.checked ? null : tools.map(([name]) => name))} />使用普通 Chat 默认工具</label>
          {config.toolNames !== null && <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            {tools.map(([name, label]) => <label key={name} className="flex items-center gap-2 break-all"><input type="checkbox" checked={config.toolNames!.includes(name)} onChange={(event) => field('toolNames', event.target.checked ? [...config.toolNames!, name] : config.toolNames!.filter((item) => item !== name))} />{label}</label>)}
          </div>}
          {unavailable.length > 0 && <p className="text-xs text-muted-foreground">以下技能当前不可用，保存后将移除：{unavailable.join('、')}</p>}
          <p className="text-xs text-muted-foreground">知识来源继续在聊天顶部「知识增强 / 来源」选择，并独立保存在本会话。工具受当前技能启停状态约束；代码执行需进入专家团队发起 Agent 任务。</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="outline" size="sm" disabled={!config.name.trim()} onClick={() => saveTemplate(false)}>另存为模板</Button>
          {selected && !selected.builtin && <>
            <Button type="button" variant="outline" size="sm" disabled={!config.name.trim()} onClick={() => saveTemplate(true)}>更新此模板</Button>
            <Button type="button" variant="ghost" size="sm" className="text-destructive" onClick={() => setConfirmDelete((value) => !value)}>删除此模板</Button>
          </>}
        </div>
        {confirmDelete && selected && !selected.builtin && <div className="flex flex-wrap items-center gap-2 text-sm">
          <span>删除「{selected.config.name}」？已有会话配置会保留。</span>
          <Button type="button" variant="destructive" size="sm" onClick={() => {
            void perform(async () => {
              await deleteExpertTemplate(selected.id)
              setTemplates((previous) => previous.filter((template) => template.id !== selected.id))
              setTemplateId('')
              setConfirmDelete(false)
              setNotice('模板已删除，本会话当前配置仍保留。')
            })
          }}>确认删除</Button>
        </div>}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        {notice && <p role="status" className="text-sm text-muted-foreground">{notice}</p>}
      </fieldset>
      <div className="border-t px-5 py-3 flex justify-end gap-2">
        <Button type="button" variant="outline" disabled={busy} onClick={onClose}>取消</Button>
        <Button type="submit" disabled={busy || !config.name.trim()}>{busy ? '保存中…' : '应用到本会话'}</Button>
      </div>
    </form>
  </dialog>, document.body)
}
