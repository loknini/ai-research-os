import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { AssistantMessageBody } from './AssistantMessageBody'

describe('AssistantMessageBody tool trace isolation', () => {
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
    expect(html).not.toContain('引用来源（')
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
