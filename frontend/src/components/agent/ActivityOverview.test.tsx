import { renderToStaticMarkup } from 'react-dom/server'
import { StaticRouter } from 'react-router-dom/server'
import { describe, expect, it } from 'vitest'
import { ActivityItem } from './ActivityOverview'
import type { ActivityRun } from './activityFeed'

const running: ActivityRun = {
  id: 'r/1', requirement: '继续执行', taskTitle: '复核统计结果', projectName: '复现基线',
  teamName: '证据组', runKind: 'dag', status: 'running',
  phase: null, updatedAt: Date.now(), pendingApprovals: [],
  activeNodes: [{ id: 'custom', name: '资料员' }, { id: 'reviewer', name: 'reviewer' }],
  lastEvent: { type: 'tool', message: '已读取附表', createdAt: Date.now() },
}

function render(run: ActivityRun) {
  return renderToStaticMarkup(<StaticRouter location="/task">
    <ActivityItem run={run} onNavigate={() => {}} />
  </StaticRouter>)
}

describe('跨任务状态项', () => {
  it('显示并行角色、所属团队、最近动作，并以具体运行作为导航目标', () => {
    const html = render(running)
    for (const value of ['复核统计结果', '继续执行', '复现基线 · 证据组', '资料员、评审者', '已读取附表', 'href="/agent-runs?run=r%2F1"']) {
      expect(html).toContain(value)
    }
  })
  it('等待人工介入时显示工具名并直接导航到该运行的审批视图', () => {
    const html = render({ ...running, pendingApprovals: [{ id: 'a', tool: 'write_note', nodeId: 'custom' }] })
    for (const value of ['待审批', '资料员 · write_note', 'href="/agent-runs?run=r%2F1&amp;tab=approvals"']) {
      expect(html).toContain(value)
    }
  })
  it('按后端研发阶段展示进度，无节点的排队任务不杜撰活跃角色', () => {
    const html = render({ ...running, status: 'pending', runKind: 'development', teamName: null,
      phase: 'queued', activeNodes: [], lastEvent: null, taskTitle: null, projectName: null })
    for (const value of ['排队中', '研发工作区', '等待领取', '继续执行']) expect(html).toContain(value)
    expect(html).not.toContain('资料员')
  })
})
