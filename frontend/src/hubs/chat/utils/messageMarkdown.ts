import type { Root, PhrasingContent } from 'mdast'
import { visit } from 'unist-util-visit'

// 仅转换正文中的完整公式。代码示例和未闭合的流式代码块保留原文。
export function normalizeMathDelimiters(content: string): string {
  const code = /(^ {0,3}(`{3,}|~{3,})[^\n]*\n[\s\S]*?(?:\n {0,3}\2[ \t]*(?=\n|$)|(?![\s\S]))|(`+)[^\n]*?\3)/gm
  const normalize = (text: string) => text
    .replace(/\\\[([\s\S]*?)\\\]/g, (_, math: string) => `\n$$\n${math.trim()}\n$$\n`)
    .replace(/\\\(([^\n]*?)\\\)/g, (_, math: string) => `$${math}$`)
    .replace(/^([ \t]*)\$\$(.+?)\$\$[ \t]*$/gm, (_, indent: string, math: string) => `${indent}$$\n${math}\n${indent}$$`)
  let result = ''
  let offset = 0
  for (const match of content.matchAll(code)) {
    result += normalize(content.slice(offset, match.index)) + match[0]
    offset = match.index! + match[0].length
  }
  return result + normalize(content.slice(offset))
}

// 在 Markdown AST 的正文文本中处理角标，避免把公式 x[1] 和代码里的 [1] 改坏。
export function remarkCitations({ ranks }: { ranks: number[] }) {
  const validRanks = new Set(ranks)
  return (tree: Root) => {
    visit(tree, 'text', (node, index, parent) => {
      if (index == null || !parent || parent.type === 'link' || parent.type === 'linkReference') return
      const nodes: PhrasingContent[] = []
      let offset = 0
      for (const match of node.value.matchAll(/\[(\d+)\]/g)) {
        const rank = Number(match[1])
        if (!validRanks.has(rank)) continue
        if (match.index! > offset) nodes.push({ type: 'text', value: node.value.slice(offset, match.index) })
        nodes.push({ type: 'link', url: `#cite-${rank}`, children: [{ type: 'text', value: match[1] }] })
        offset = match.index! + match[0].length
      }
      if (!nodes.length) return
      if (offset < node.value.length) nodes.push({ type: 'text', value: node.value.slice(offset) })
      parent.children.splice(index, 1, ...nodes)
      return index + nodes.length
    })
  }
}
