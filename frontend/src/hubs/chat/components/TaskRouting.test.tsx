import { renderToStaticMarkup } from 'react-dom/server'
import { StaticRouter } from 'react-router-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { TaskRoutingReceipt } from './TaskRouting'
import type { TaskRoute } from '../services/taskRouting'

function receipt(routing: TaskRoute, leaf = true) {
  const message = { id: 'msg', role: 'user' as const, content: '继续', timestamp: 1, metadata: { taskRouting: routing } }
  return renderToStaticMarkup(<StaticRouter location="/chat">
    <TaskRoutingReceipt message={message} conversationId="source-chat" leaf={leaf} busy={false} onChoose={vi.fn()} />
  </StaticRouter>)
}

describe('任务识别回执', () => {
  it('同名候选任务显示项目，历史分支不再接受选择', () => {
    const routing = { kind: 'clarify' as const, message: '请选择任务', candidates: [
      { id: 'a', title: '复算', projectName: '检索' }, { id: 'b', title: '复算', projectName: '生成' },
    ] }
    expect(receipt(routing)).toContain('复算 · 检索')
    expect(receipt(routing)).toContain('复算 · 生成')
    expect(receipt(routing, false)).not.toContain('<button')
  })

  it('项目歧义显示可选项目，已派发的任务可直接打开运行详情', () => {
    expect(receipt({ kind: 'clarify', message: '选择项目', projectCandidates: [{ id: 'p', name: '论文复现' }] }))
      .toContain('论文复现')
    const delivered = receipt({ kind: 'new', message: '已派发', taskTitle: '复核表 3', taskId: 't', runId: 'r' })
    expect(delivered).toContain('href="/task?task=t"')
    expect(delivered).toContain('href="/agent-runs?run=r&amp;fromChat=source-chat"')
  })

  it('论文歧义只显示当前候选，研读回执链接回来源会话', () => {
    const clarification = receipt({ kind: 'clarify', clarificationType: 'paper', message: '请选一篇',
      paperCandidates: [{ id: 'first', title: '候选论文' }] })
    expect(clarification).toContain('候选论文')
    expect(clarification).not.toContain('单独新建任务')
    const dispatch = receipt({ kind: 'new', message: '已派发', papers: [{ id: 'second', title: 'AutoCompass' }],
      teamReason: '团队支持论文研读', reviewFocus: '弱标签', noteRequested: true, runId: 'review' })
    expect(dispatch).toContain('paper=second&amp;fromChat=source-chat')
    expect(dispatch).toContain('团队支持论文研读')
    expect(dispatch).toContain('研读重点 · 弱标签')
    expect(dispatch).toContain('保存到笔记')
  })
})
