import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { StreamingMessageContent, streamingBlocks } from './StreamingMessageContent'

describe('streaming Markdown blocks', () => {
  it('keeps lists, tables, fenced code and display math in complete blocks', () => {
    const content = '正文。\n\n1. 第一项\n2. 第二项\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\n$$\nx=y\n$$\n\n```python\nx = 1\n```\n\n正在继续'
    const blocks = streamingBlocks(content)
    expect(blocks.map(block => block.content)).toHaveLength(6)
    expect(blocks[1].content).toContain('2. 第二项')
    expect(blocks[4].deferCodeHighlight).toBe(false)
    const next = streamingBlocks(content + '回答')
    expect(next.slice(0, -1)).toEqual(blocks.slice(0, -1))
    const html = renderToStaticMarkup(<StreamingMessageContent content={content} />)
    expect(html).toContain('<table')
    expect(html).toContain('katex')
    expect(html.match(/<li/g)).toHaveLength(2)
  })
  it('defers incomplete code highlighting and resolves document-wide references', () => {
    const unfinished = '正文\n\n```python\nprint("hi")'
    const blocks = streamingBlocks(unfinished)
    expect(blocks[blocks.length - 1].deferCodeHighlight).toBe(true)
    const html = renderToStaticMarkup(<StreamingMessageContent content={unfinished} />)
    expect(html).toContain('print(')
    expect(html).not.toContain('token')
    const reference = '[来源][paper]\n\n后续正文\n\n[paper]: https://example.org'
    expect(streamingBlocks(reference)).toHaveLength(1)
    expect(renderToStaticMarkup(<StreamingMessageContent content={reference} />)).toContain('href="https://example.org"')
  })
})
