import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import MessageContent from './MessageContent'
import { normalizeMathDelimiters } from '../utils/messageMarkdown'

describe('MessageContent formulas', () => {
  it('renders PCA inline and display formulas with local KaTeX and MathML', () => {
    const html = renderToStaticMarkup(<MessageContent content={String.raw`数据 $X \in \mathbb{R}^{n\times d}$。

$$\Sigma = \frac{1}{n-1}\tilde{X}^T\tilde{X}$$

\(\lambda_i\) 和 \[\Sigma v_i = \lambda_i v_i\]`} />)
    expect(html.match(/class="katex"/g)).toHaveLength(4)
    expect(html.match(/class="katex-display"/g)).toHaveLength(2)
    expect(html).toContain('<math')
    expect(html).not.toContain('katex-error')
    expect(renderToStaticMarkup(<MessageContent content={'2. **计算协方差**\n\n$$x=y$$\n\n3. **特征分解**'} />)).toContain('start="3"')
  })

  it('preserves formulas in code and incomplete streaming fences', () => {
    const code = ['`$x[1]$`', '', '~~~text', String.raw`\[x[1]\]`, '$$x$$', '~~~', '', '```latex', '$$partial$$'].join('\n')
    expect(normalizeMathDelimiters(code)).toBe(code)
    const html = renderToStaticMarkup(<MessageContent content={code} />)
    expect(html).not.toContain('class="katex"')
    expect(html).toContain('$x[1]$')
    // 不完整 LaTeX 不应让整个聊天气泡崩溃。
    expect(renderToStaticMarkup(<MessageContent content={String.raw`$\frac{1}{$`} />)).toContain('katex-error')
  })

  it('keeps array subscripts and code intact while rendering real citations', () => {
    const html = renderToStaticMarkup(<MessageContent content={'$x[1]$，`array[1]`。来源 [1]。'}
      citationSources={[{ rank: 1, fileName: 'test.pdf', filePath: '/test.pdf', fileType: 'pdf', pageStart: 1, pageEnd: 1, snippet: 'test', score: 1 }]} />)
    expect(html.match(/<sup/g)).toHaveLength(1)
    expect(html).toContain('array[1]')
    expect(html).toContain('x[1]</annotation>')
  })
})

describe('MessageContent nested lists', () => {
  it('keeps parent markers outside block paragraphs instead of showing empty dots', () => {
    const content = [
      '**核心定位**：偏重**研究、优化和创新**',
      '',
      '- **主要工作**：',
      '  - 研究和改进 Agent 核心算法',
      '  - 优化模型性能',
      '',
      '- **技能要求**：',
      '  - 扎实的机器学习基础',
    ].join('\n')

    const html = renderToStaticMarkup(<MessageContent content={content} />)

    expect(html).toContain('list-outside')
    expect(html).not.toContain('list-inside')
    expect(html).toContain('<strong>主要工作</strong>：')
    expect(html).toContain('<strong>技能要求</strong>：')
  })

  it('把 GFM 表格渲染为 table，而不是原始竖线文本', () => {
    const content = [
      '| 论文 | 主题 | 相关性 |',
      '| --- | --- | --- |',
      '| BAGEL | 动物知识基准测试 | 高 |',
    ].join('\n')

    const html = renderToStaticMarkup(<MessageContent content={content} />)

    expect(html).toContain('<table')
    expect(html).toContain('>论文</th>')
    expect(html).toContain('>BAGEL</td>')
    expect(html).not.toContain('| 论文 |')
  })
})

describe('MessageContent Chinese emphasis', () => {
  it('renders CJK bold adjacent to punctuation with citation superscripts', () => {
    const html = renderToStaticMarkup(
      <MessageContent
        content={'**决策树（decision tree）**是一类常见的机器学习方法 [1]。'}
        citationSources={[{
          rank: 1, fileName: 'test.pdf', filePath: '/test.pdf', fileType: 'pdf',
          pageStart: 1, pageEnd: 1, snippet: '决策树的定义', score: 1,
        }]}
        onCitationClick={() => {}}
      />
    )
    expect(html).toContain('<strong>决策树（decision tree）</strong>是一类')
    expect(html).toContain('<sup')
    expect(html).toContain('查看引用来源 [1]')
    expect(html).not.toContain('**决策树')
  })

  it.each([
    ['**定义。**下一句', '<strong>定义。</strong>下一句'],
    ['**定义 (definition)**是正文', '<strong>定义 (definition)</strong>是正文'],
    ['正文**「重要概念」**继续', '正文<strong>「重要概念」</strong>继续'],
  ])('renders emphasis next to Chinese text: %s', (content, expected) => {
    expect(renderToStaticMarkup(<MessageContent content={content} />)).toContain(expected)
  })

  it('preserves inline code, fenced code, escaped markers and unfinished streaming text', () => {
    const literal = '**决策树（decision tree）**'
    const content = [
      '`' + literal + '`', '',
      '```', literal, '```', '',
      '\\*\\*决策树（decision tree）\\*\\*', '',
      '**尚未完成（streaming）',
    ].join('\n')
    const html = renderToStaticMarkup(<MessageContent content={content} />)
    expect(html).not.toContain('<strong>')
    expect(html.match(/\*\*决策树（decision tree）\*\*/g)).toHaveLength(3)
    expect(html).toContain('**尚未完成（streaming）')
  })
})
