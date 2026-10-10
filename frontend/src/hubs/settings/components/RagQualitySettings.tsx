import { useEffect, useState } from 'react'
import { apiRequest } from '@/services/api'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'

interface QualityOptions {
  cleaningEnabled: boolean
  rerankMode: 'rules' | 'local' | 'off'
  rerankModel: string
  rerankCandidates: number
  minCosine: number
  minKeywordCoverage: number
  minRerankScore: number
}

export function RagQualitySettings() {
  const [options, setOptions] = useState<QualityOptions | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    apiRequest('/api/settings/rag', { signal: controller.signal })
      .then((response) => response.json())
      .then((data) => {
        if (!controller.signal.aborted) {
          if (!data.success) throw new Error(data.message || '配置加载失败')
          setOptions(data.config)
        }
      })
      .catch((error: Error) => { if (!controller.signal.aborted) setMessage(error.message) })
    return () => controller.abort()
  }, [])
  const save = async () => {
    setBusy(true)
    setMessage('')
    try {
      const response = await apiRequest('/api/settings/rag', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(options),
      })
      const data = await response.json()
      if (!data.success) throw new Error(data.message || '保存失败')
      setOptions(data.config)
      setMessage('已保存。精排与门槛立即影响后续检索；清洗后的向量需要重新索引。')
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '保存失败')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>清洗与检索质量</CardTitle>
        <CardDescription>配置对所有空间生效。先清洗输入，再精排候选；低相关度时允许返回少于 Top-K 或无结果。门槛需用实际问题校准。</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {message && <p role="status" className="text-muted-foreground">{message}</p>}
        {options && <>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={options.cleaningEnabled} disabled={busy}
              onChange={(event) => setOptions({ ...options, cleaningEnabled: event.target.checked })} />
            清理推广提示和多页重复页边文本
          </label>
          <p className="text-xs text-muted-foreground">原始文件保留。已有切片可查看清洗预览；重新索引后清洗结果用于生成向量。</p>
          <label className="block">精排方式
            <select className="ml-2 rounded border border-border bg-background p-1.5" value={options.rerankMode} disabled={busy}
              onChange={(event) => setOptions({ ...options, rerankMode: event.target.value as QualityOptions['rerankMode'] })}>
              <option value="rules">规则精排（无需额外模型）</option>
              <option value="local">本地 Cross-Encoder</option>
              <option value="off">关闭精排与相关性门槛</option>
            </select>
          </label>
          {options.rerankMode === 'local' && <>
            <label className="block">已下载的 Cross-Encoder 模型目录
              <input className="mt-1 w-full rounded border border-border bg-background p-2" value={options.rerankModel} disabled={busy}
                onChange={(event) => setOptions({ ...options, rerankModel: event.target.value })} placeholder="填写本机精排模型目录" />
            </label>
            <p className="text-xs text-muted-foreground">需要已安装 torch/transformers 和已训练的精排模型。模型不匹配时回退规则精排，并在检索详情显示原因；不自动下载。</p>
          </>}
          <div className="grid gap-3 sm:grid-cols-2">
            {([
              ['minCosine', '余弦相关度门槛', -1, 1, 0.05],
              ['minKeywordCoverage', '关键词覆盖门槛', 0, 1, 0.05],
              ['minRerankScore', 'Cross-Encoder 分数门槛', 0, 1, 0.05],
              ['rerankCandidates', 'Cross-Encoder 最大候选数', 5, 100, 1],
            ] as const).map(([key, label, min, max, step]) => (
              <label key={key}>{label}
                <input type="number" min={min} max={max} step={step} value={options[key]} disabled={busy}
                  className="mt-1 w-full rounded border border-border bg-background p-1.5"
                  onChange={(event) => setOptions({ ...options, [key]: Number(event.target.value) })} />
              </label>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">规则模式下，关键词覆盖或余弦相关度至少满足一项；本地模型还需通过 Cross-Encoder 门槛。分数不代表答案正确率。</p>
          <Button onClick={() => void save()} disabled={busy}>{busy ? '保存中…' : '保存质量配置'}</Button>
        </>}
      </CardContent>
    </Card>
  )
}
