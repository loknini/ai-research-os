import { apiRequest } from '@/services/api'
import { useState, useEffect, useCallback } from 'react'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Badge } from '@/components/ui/badge'
import { toast } from '@/components/ui/toast'
import {
  Puzzle,
  RefreshCw,
  Play,
  Terminal,
  Loader2,
  CheckCircle2,
  XCircle,
  ChevronDown,
  ChevronUp,
} from 'lucide-react'

const SOURCE_LABELS = {
  project: '项目技能', agents: '共享技能目录', codex: 'Codex', workbuddy: 'WorkBuddy', codebuddy: 'CodeBuddy',
}

interface SkillInfo {
  name: string
  skillName?: string
  source?: keyof typeof SOURCE_LABELS
  type: 'instruction' | 'tool'
  description: string
  enabled: boolean
  hasScript?: boolean
  path?: string
}

export default function SkillManager() {
  const [skills, setSkills] = useState<SkillInfo[]>([])
  const [adminRequired, setAdminRequired] = useState(false)
  const [sourceFilter, setSourceFilter] = useState('all')
  const [loading, setLoading] = useState(false)
  const [toggling, setToggling] = useState<string | null>(null)
  const [expanded, setExpanded] = useState<string | null>(null)
  const [paramsDraft, setParamsDraft] = useState<Record<string, string>>({})
  const [running, setRunning] = useState<string | null>(null)
  const [results, setResults] = useState<Record<string, any>>({})
  const visibleSkills = skills.filter(skill => sourceFilter === 'all' || (skill.source ?? 'project') === sourceFilter)

  const loadSkills = useCallback(async () => {
    setLoading(true)
    try {
      const resp = await apiRequest('/api/skills')
      setAdminRequired(resp.status === 403)
      if (resp.status === 403) {
        setSkills([])
        return
      }
      const data = await resp.json()
      if (data.success && Array.isArray(data.skills)) {
        setSkills(data.skills)
      } else {
        toast({ title: '加载技能列表失败', description: data.error || data.message, variant: 'error' })
      }
    } catch (e) {
      console.error('load skills error', e)
      toast({ title: '加载技能列表失败', description: '无法连接到后端服务器', variant: 'error' })
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadSkills()
  }, [loadSkills])

  const handleReload = async () => {
    setLoading(true)
    try {
      const resp = await apiRequest('/api/skills/reload', { method: 'POST' })
      const data = await resp.json()
      if (data.success) {
        toast({ title: '已重新扫描技能目录', description: `生效技能 ${data.count} 个`, variant: 'success' })
      } else {
        toast({ title: '重新扫描失败', description: data.error || data.message, variant: 'error' })
      }
    } catch (e) {
      console.error('reload skills error', e)
      toast({ title: '重新扫描失败', description: '无法连接到后端服务器', variant: 'error' })
    } finally {
      loadSkills()
    }
  }

  const handleToggle = async (name: string, enabled: boolean) => {
    setToggling(name)
    try {
      const resp = await apiRequest(`/api/skills/${encodeURIComponent(name)}/enabled`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled }),
      })
      const data = await resp.json()
      if (data.success) {
        setSkills((prev) => prev.map((s) => (s.name === name ? { ...s, enabled } : s)))
        toast({ title: enabled ? '已启用技能' : '已禁用技能', description: name, variant: 'success' })
      } else {
        toast({ title: '操作失败', description: data.error || data.message, variant: 'error' })
      }
    } catch (e) {
      console.error('toggle skill error', e)
      toast({ title: '操作失败', description: '无法连接到后端服务器', variant: 'error' })
    } finally {
      setToggling(null)
    }
  }

  const handleRun = async (name: string) => {
    const raw = (paramsDraft[name] || '{}').trim()
    let params: Record<string, any> = {}
    if (raw) {
      try {
        const parsed = JSON.parse(raw)
        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
          params = parsed
        } else {
          toast({ title: '参数必须是 JSON 对象', variant: 'error' })
          return
        }
      } catch (e) {
        toast({ title: '参数 JSON 解析失败', description: (e as Error).message, variant: 'error' })
        return
      }
    }
    setRunning(name)
    setResults((prev) => ({ ...prev, [name]: undefined }))
    try {
      const resp = await apiRequest(`/api/skills/${encodeURIComponent(name)}/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ params }),
      })
      const data = await resp.json()
      if (data.success) {
        setResults((prev) => ({ ...prev, [name]: data.result }))
        if (data.result?.success === false) {
          toast({ title: '技能调用失败', description: data.result.error || name, variant: 'error' })
        } else {
          toast({ title: '技能调用完成', description: name, variant: 'success' })
        }
      } else {
        setResults((prev) => ({ ...prev, [name]: { error: data.error || data.message } }))
        toast({ title: '技能执行失败', description: data.error || data.message, variant: 'error' })
      }
    } catch (e) {
      console.error('run skill error', e)
      setResults((prev) => ({ ...prev, [name]: { error: '无法连接到后端服务器' } }))
      toast({ title: '技能执行失败', description: '无法连接到后端服务器', variant: 'error' })
    } finally {
      setRunning(null)
    }
  }

  if (adminRequired) return (
    <Card>
      <CardHeader>
        <CardTitle>全局技能</CardTitle>
        <CardDescription>从其他设备管理后端已安装的技能，需要先验证系统管理令牌。</CardDescription>
      </CardHeader>
      <CardContent><Button size="sm" variant="outline" disabled={loading} onClick={loadSkills}>重新读取全局技能</Button></CardContent>
    </Card>
  )

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-3">
          <div className="p-2 bg-purple-500/10 rounded-lg">
            <Puzzle className="w-5 h-5 text-purple-500" />
          </div>
          <div className="flex-1">
            <CardTitle>全局技能</CardTitle>
            <CardDescription>
              自动发现后端所在电脑的技能。启用外部技能后，此部署的聊天和专家团队可以使用其指引。
            </CardDescription>
          </div>
          <Button variant="outline" size="sm" onClick={handleReload} disabled={loading}>
            {loading ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <RefreshCw className="w-4 h-4 mr-2" />}
            重新扫描
          </Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {skills.length > 0 && <label className="flex items-center gap-2 text-sm">
          来源
          <select className="rounded border bg-background px-2 py-1" value={sourceFilter}
            onChange={(event) => setSourceFilter(event.target.value)}>
            <option value="all">全部来源</option>
            {Object.entries(SOURCE_LABELS).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>}
        {skills.length === 0 && (
          <p className="text-sm text-muted-foreground">
            尚未发现技能。可以在后端用户的技能目录中安装技能，然后点击「重新扫描」。
          </p>
        )}

        {skills.length > 0 && visibleSkills.length === 0 &&
          <p className="text-sm text-muted-foreground">该来源当前没有已安装的技能。</p>}
        {visibleSkills.map((skill) => {
          const name = skill.name
          const title = skill.skillName ?? name
          const isOpen = expanded === name
          const result = results[name]
          return (
            <div
              key={skill.name}
              className="rounded-lg border border-border bg-muted/40 p-4 space-y-3"
            >
              <div className="flex items-start gap-3">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-medium text-foreground">{title}</span>
                    <Badge variant="outline">{SOURCE_LABELS[skill.source ?? 'project']}</Badge>
                    <Badge
                      className={
                        skill.type === 'tool'
                          ? 'bg-violet-500/10 text-violet-600'
                          : 'bg-emerald-500/10 text-emerald-600'
                      }
                    >
                      {skill.type === 'tool' ? '工具型' : '指令型'}
                    </Badge>
                    {!skill.enabled && (
                      <Badge variant="secondary" className="bg-gray-500/10 text-gray-500">
                        已禁用
                      </Badge>
                    )}
                  </div>
                  <p className="text-sm text-muted-foreground mt-1 break-words">
                    {skill.description || '（无描述）'}
                  </p>
                </div>

                {/* 启用开关 */}
                <label className="flex items-center gap-2 text-sm text-muted-foreground shrink-0">
                  <input
                    type="checkbox"
                    checked={skill.enabled}
                    disabled={toggling === name}
                    onChange={(e) => handleToggle(name, e.target.checked)}
                    className="rounded border-gray-300"
                  />
                  启用
                </label>
              </div>

              <div className="flex gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setExpanded(isOpen ? null : name)}
                >
                  {isOpen ? <ChevronUp className="w-4 h-4 mr-1" /> : <ChevronDown className="w-4 h-4 mr-1" />}
                  {isOpen ? '收起' : '详情与测试'}
                </Button>
              </div>

              {isOpen && (
                <div className="space-y-2 pt-1">
                  {title !== name && (
                    <p className="text-xs text-muted-foreground">工具 ID <code>{name}</code></p>
                  )}
                  {skill.path && <p className="break-all text-xs text-muted-foreground">技能文件 <code>{skill.path}</code></p>}
                  <label className="text-xs font-medium text-muted-foreground">
                    参数 (JSON 对象，可留空传 {'{}'})
                  </label>
                  <Input
                    value={paramsDraft[name] ?? '{}'}
                    onChange={(e) =>
                      setParamsDraft((prev) => ({ ...prev, [name]: e.target.value }))
                    }
                    placeholder={skill.source && skill.source !== 'project' ? '{"reference":"references/guide.md"}' : '{}'}
                    className="font-mono text-xs"
                  />
                  <Button size="sm" onClick={() => handleRun(name)} disabled={!skill.enabled || running === name}>
                    {running === name ? (
                      <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                    ) : (
                      <Play className="w-4 h-4 mr-2" />
                    )}
                    执行技能
                  </Button>

                  {result !== undefined && (
                    <div
                      className={`mt-2 rounded-md p-3 text-xs ${
                        result && result.success === false
                          ? 'bg-red-500/10 text-red-600'
                          : 'bg-emerald-500/10 text-emerald-700'
                      }`}
                    >
                      <div className="flex items-center gap-1.5 mb-1">
                        {result && result.success === false ? (
                          <XCircle className="w-3.5 h-3.5" />
                        ) : (
                          <CheckCircle2 className="w-3.5 h-3.5" />
                        )}
                        <span className="font-medium">执行结果</span>
                      </div>
                      <pre className="whitespace-pre-wrap break-words max-h-64 overflow-auto">
                        {JSON.stringify(result, null, 2)}
                      </pre>
                    </div>
                  )}
                </div>
              )}
            </div>
          )
        })}

        <div className="flex items-start gap-2 pt-1 text-xs text-muted-foreground">
          <Terminal className="w-4 h-4 mt-0.5 shrink-0" />
          <p>
            启用 arXiv 检索后，可在允许使用它的会话中输入 <code>/skill arxiv-reader {'{"arxiv_id":"1706.03762"}'}</code> 查找指定论文。
          </p>
        </div>
      </CardContent>
    </Card>
  )
}
