import { memo } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import remarkCjkFriendly from 'remark-cjk-friendly/parseOnly'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import 'katex/dist/katex.min.css'
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter'
import { oneDark } from 'react-syntax-highlighter/dist/esm/styles/prism'
import { cn } from '@/utils'
import type { RagSource } from '../types'
import { normalizeMathDelimiters, remarkCitations } from '../utils/messageMarkdown'
import { ChatLink } from './ChatLink'

interface MessageContentProps {
  content: string
  deferCodeHighlight?: boolean
  citationSources?: RagSource[]
  onCitationClick?: (rank: number) => void
  conversationId?: string
  onOpenReference?: () => void
}

// 渲染消息内容（支持 Markdown + RAG 引用角标）
const MessageContent = ({
  content,
  deferCodeHighlight = false,
  citationSources,
  onCitationClick,
  conversationId,
  onOpenReference,
}: MessageContentProps) => {
  const processed = normalizeMathDelimiters(content)

  return (
    <div className="chat-markdown text-sm leading-[1.6] min-w-0 [overflow-wrap:anywhere]">
    <ReactMarkdown
      remarkPlugins={[remarkGfm, remarkCjkFriendly, remarkMath,
        [remarkCitations, { ranks: citationSources?.map((source) => source.rank) || [] }]]}
      rehypePlugins={[[rehypeKatex, { trust: false, strict: 'ignore' }]]}
      components={{
        pre({ children }) {
          return <pre className="max-w-full overflow-x-auto [overflow-wrap:normal]">{children}</pre>
        },
        code({ node, inline, className, children, ...props }: any) {
          const match = /language-(\w+)/.exec(className || '')
          return !inline && match && !deferCodeHighlight ? (
            <SyntaxHighlighter
              style={oneDark}
              language={match[1]}
              PreTag="div"
              customStyle={{ fontSize: '13px', lineHeight: 1.6, maxWidth: '100%', overflowX: 'auto' }}
              codeTagProps={{ style: { fontSize: 'inherit', lineHeight: 'inherit' } }}
              {...props}
            >
              {String(children).replace(/\n$/, '')}
            </SyntaxHighlighter>
          ) : (
            <code className={cn(match ? 'block text-[13px]' : 'bg-muted px-1.5 py-0.5 rounded text-[13px]', className)} {...props}>
              {children}
            </code>
          )
        },
        // 正文 14px，保留段落间距与适中的行高。
        p({ children }) {
          return <p className="mb-3 last:mb-0 leading-[1.7]">{children}</p>
        },
        ul({ children }) {
          return (
            <ul className="list-disc list-outside pl-5 mb-3 leading-[1.7] [&>li>p]:mb-1">
              {children}
            </ul>
          )
        },
        ol({ children, start }) {
          return (
            <ol start={start} className="list-decimal list-outside pl-5 mb-3 leading-[1.7] [&>li>p]:mb-1">
              {children}
            </ol>
          )
        },
        li({ children }) {
          return <li className="mb-1.5">{children}</li>
        },
        h1({ children }) {
          return <h1 className="text-lg font-bold mb-3 mt-1 leading-snug">{children}</h1>
        },
        h2({ children }) {
          return <h2 className="text-base font-bold mb-3 mt-1 leading-snug">{children}</h2>
        },
        h3({ children }) {
          return <h3 className="text-sm font-bold mb-2 mt-1 leading-snug">{children}</h3>
        },
        blockquote({ children }) {
          return (
            <blockquote className="border-l-4 border-primary pl-4 italic my-3 leading-[1.7] text-muted-foreground">
              {children}
            </blockquote>
          )
        },
        table({ children }) {
          return (
            <div className="overflow-x-auto my-3">
              <table className="w-full text-sm border-collapse border border-border rounded-lg">
                {children}
              </table>
            </div>
          )
        },
        thead({ children }) {
          return <thead className="bg-muted/80">{children}</thead>
        },
        tbody({ children }) {
          return <tbody>{children}</tbody>
        },
        tr({ children }) {
          return <tr className="border-b border-border last:border-b-0">{children}</tr>
        },
        th({ children }) {
          return (
            <th className="text-left px-3 py-2 font-semibold text-foreground/90">
              {children}
            </th>
          )
        },
        td({ children }) {
          return <td className="px-3 py-2 text-foreground/80">{children}</td>
        },
        // 把形如 [1](#cite-1) 的链接渲染为上标引用角标（可点击或纯视觉）
        a({ href, children }) {
          const citeMatch = typeof href === 'string' ? href.match(/^#cite-(\d+)$/) : null
          if (citeMatch) {
            const rank = parseInt(citeMatch[1], 10)
            return (
              <sup
                className={cn(
                  'inline-block mx-0.5 text-[10px] font-semibold text-primary align-super',
                  onCitationClick && 'cursor-pointer'
                )}
              >
                {onCitationClick ? (
                  <button
                    type="button"
                    onClick={(e) => {
                      e.preventDefault()
                      onCitationClick(rank)
                    }}
                    className="inline-flex h-4 min-w-4 items-center justify-center rounded bg-primary/15 px-1 text-[10px] font-semibold text-primary hover:bg-primary/25 transition-colors align-super"
                    title={`查看引用来源 [${rank}]`}
                  >
                    {children}
                  </button>
                ) : (
                  <span className="inline-flex h-4 min-w-4 items-center justify-center rounded bg-primary/15 px-1">
                    {children}
                  </span>
                )}
              </sup>
            )
          }
          return <ChatLink href={href} conversationId={conversationId} onOpenReference={onOpenReference}
            className="text-primary underline underline-offset-2 hover:opacity-80">{children}</ChatLink>
        },
      }}
    >
      {processed}
    </ReactMarkdown>
    </div>
  )
}

export default memo(MessageContent)
