import { useMemo } from 'react'
import { unified } from 'unified'
import remarkParse from 'remark-parse'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import type { Root } from 'mdast'
import { visit } from 'unist-util-visit'
import MessageContent from './MessageContent'
import type { RagSource } from '../types'
import { normalizeMathDelimiters } from '../utils/messageMarkdown'

const parser = unified().use(remarkParse).use(remarkGfm).use(remarkMath).freeze()

/** AST boundaries keep lists, tables, fences and math together. References require the whole document. */
export function streamingBlocks(content: string) {
  const normalized = normalizeMathDelimiters(content)
  const tree = parser.parse(normalized) as Root
  let references = false
  visit(tree, node => {
    if (['definition', 'linkReference', 'imageReference', 'footnoteDefinition', 'footnoteReference'].includes(node.type)) references = true
  })
  if (references) return [{ key: 0, content: normalized, deferCodeHighlight: true }]
  return tree.children.map((node, index) => {
    const start = node.position!.start.offset!
    const text = normalized.slice(start, node.position!.end.offset!)
    const last = index === tree.children.length - 1
    const fence = /^ {0,3}(`{3,}|~{3,})/.exec(text)
    const lines = text.trimEnd().split('\n')
    const closed = fence && lines.length > 1 && new RegExp(`^ {0,3}${fence[1][0]}{${fence[1].length},}[ \\t]*$`).test(lines[lines.length - 1])
    return { key: start, content: text, deferCodeHighlight: node.type === 'code' && last && !closed }
  })
}

export function StreamingMessageContent({ content, citationSources, conversationId }: {
  content: string; citationSources?: RagSource[]; conversationId?: string
}) {
  const blocks = useMemo(() => streamingBlocks(content), [content])
  return <div className="space-y-3">{blocks.map(block => <MessageContent key={block.key}
    content={block.content} deferCodeHighlight={block.deferCodeHighlight} citationSources={citationSources}
    conversationId={conversationId} />)}</div>
}
