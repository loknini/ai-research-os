import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { AssistantMessageBody } from './AssistantMessageBody'
import { StaticRouter } from 'react-router-dom/server'
import type { ReasoningStep } from '../types'

describe('AssistantMessageBody tool trace isolation', () => {
  it('links only successful skill operations to their saved versions and keeps a write receipt after a repeated read', () => {
    const id = 'a'.repeat(32)
    const skill = { id, name: '论文阅读', version: 2 }
    const result = (name: string, payload: object): ReasoningStep => ({
      kind: 'tool', name, status: 'success', result: { success: true, ...payload },
    })
    const steps: ReasoningStep[] = [
      result('assess_skill_change', { decision: 'already_applied',
        receipt: { success: true, action: 'created', skill: { ...skill, version: 1 } } }),
      result('save_personal_skill', { action: 'updated', skill }),
      result('read_personal_skill', skill),
      result('save_personal_skill', { action: 'reused', skill: { ...skill, id: 'b'.repeat(32) } }),
      result('read_personal_skill', { ...skill, id: 'c'.repeat(32) }),
      result('web_search', { action: 'created', skill: { ...skill, version: 98 } }),
      result('save_personal_skill', { success: false, action: 'updated', skill: { ...skill, version: 99 } }),
    ]
    const html = renderToStaticMarkup(<StaticRouter location="/chat">
      <AssistantMessageBody content="已处理。" reasoning={steps} />
    </StaticRouter>)
    expect(html.match(/href="\/settings\?skill=/g)).toHaveLength(4)
    expect(html).toContain(`href="/settings?skill=${id}&amp;version=2#extensions"`)
    for (const action of ['此前已创建技能', '已更新技能', '已复用技能', '已读取技能']) expect(html).toContain(action)
    expect(html).not.toMatch(/&amp;version=9[89]#extensions/)
  })
  it('renders the saved paper order, avoids repeating the focus and links to note evidence', () => {
    const first = { id: 'p/2', title: '乙论文' }
    const second = { id: 'p1', title: '甲论文' }
    const html = renderToStaticMarkup(<StaticRouter location="/chat">
      <AssistantMessageBody conversationId="会话&1" content="已找到资料。" workspaceRefs={{ papers: [first, second], focusPaper: first,
        notes: [{ id: 'n & 1', title: '实验记录', excerpt: '观察到召回率提高。' }] }} />
    </StaticRouter>)
    expect(html).toContain('aria-label="论文清单"')
    expect(html.indexOf('乙论文')).toBeLessThan(html.indexOf('甲论文'))
    expect(html.match(/乙论文/g)).toHaveLength(1)
    expect(html).toContain('href="/paper?paper=p%2F2&amp;fromChat=%E4%BC%9A%E8%AF%9D%261"')
    expect(html).toContain('href="/knowledge?note=n+%26+1&amp;fromChat=%E4%BC%9A%E8%AF%9D%261"')
    expect(html).toContain('观察到召回率提高。')
  })
  it('adds the actual return conversation only to local paper, run and note detail links', () => {
    vi.stubGlobal('location', new URL('https://lab.example/knowledge'))
    try {
      const html = renderToStaticMarkup(<StaticRouter location="/knowledge">
        <AssistantMessageBody conversationId="c/3" workspaceRefs={{ focusPaper: { id: 'p2', title: '引用' } }}
          content={'[正文](/paper?paper=id&fromChat=other) [运行](/agent-runs?run=a&tab=approvals) [笔记](/knowledge?note=b) [同站](https://lab.example/paper?paper=x&view=reader#abstract) [外站](https://papers.example/paper?paper=z) [外部笔记](https://other.example/knowledge?note=b)'} />
      </StaticRouter>)
      expect(html).toContain('href="/paper?paper=id&amp;fromChat=c%2F3"')
      expect(html).toContain('href="/paper?paper=x&amp;view=reader&amp;fromChat=c%2F3#abstract"')
      expect(html).toContain('href="/paper?paper=p2&amp;fromChat=c%2F3"')
      expect(html).toContain('href="/agent-runs?run=a&amp;tab=approvals&amp;fromChat=c%2F3"')
      expect(html).toContain('href="/knowledge?note=b&amp;fromChat=c%2F3"')
      expect(html).toContain('href="https://papers.example/paper?paper=z" target="_blank"')
      expect(html).toContain('href="https://other.example/knowledge?note=b" target="_blank"')
      expect(html).not.toContain('fromChat=other')
    } finally {
      vi.unstubAllGlobals()
    }
  })
  it('opens workbench pages in the same tab from both message text and citations, even without a conversation ID', () => {
    vi.stubGlobal('location', new URL('http://localhost:5173/chat'))
    try {
      const html = renderToStaticMarkup(<StaticRouter location="/chat">
        <AssistantMessageBody
          content={'[专家团队](/teams) [运行历史](http://localhost:5173/agent-runs?tab=all#history) [设置](settings) [原文](/api/papers/123/pdf) [其他服务](http://localhost:8000/teams) [段落](#intro)'}
          sources={[{ rank: 1, fileName: '任务', filePath: '', fileType: 'text', pageStart: 1, pageEnd: 1,
            snippet: '任务', score: 1, url: '/task?task=123' }]} />
      </StaticRouter>)
      const links = html.match(/<a\b[^>]*>/g) ?? []
      for (const href of ['/teams', '/agent-runs?tab=all#history', '/settings', '/task?task=123', '#intro']) {
        const link = links.find(tag => tag.includes('href="' + href + '"'))
        expect(link).toBeDefined()
        expect(link).not.toContain('target="_blank"')
      }
      for (const href of ['/api/papers/123/pdf', 'http://localhost:8000/teams']) {
        expect(links.find(tag => tag.includes('href="' + href + '"'))).toContain('target="_blank"')
      }
    } finally {
      vi.unstubAllGlobals()
    }
  })
  it('keeps retrieval details hidden until requested', () => {
    const html = renderToStaticMarkup(
      <AssistantMessageBody content="answer without citations" retrieval={{
        question: 'apple', topK: 5, mode: 'keyword', elapsedMs: 12,
        embedAvailable: false, denseBackend: 'none',
        hits: [{
          rank: 1, chunkId: 'c1', sourceId: 's1', docId: 'd1',
          fileName: 'test.txt', filePath: '/test.txt', fileType: 'txt',
          pageStart: 1, pageEnd: 1, content: 'apple evidence', score: 1,
        }],
      }} />
    )
    expect(html).toContain('查看检索详情')
    expect(html).toContain('aria-expanded="false"')
    expect(html).not.toContain('本次检索详情')
    expect(html).not.toContain('apple evidence')
    expect(html).not.toContain('引用了')
  })

  it('does not render raw tool protocol or a production debug panel', () => {
    const html = renderToStaticMarkup(
      <AssistantMessageBody
        content={'可见回答<tool_call><function=web_search>secret</function></tool_call>完成'}
      />
    )

    expect(html).toContain('可见回答')
    expect(html).toContain('完成')
    expect(html).not.toContain('tool_call')
    expect(html).not.toContain('secret')
    expect(html).not.toContain('模型原始工具调用痕迹')
  })
})
