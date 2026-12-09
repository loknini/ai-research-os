export function PaperAbstract({ text }: { text: string }) {
  const abstract = text.trim()
  if (!abstract) return null

  // arXiv 元数据有时按固定列宽折行，空行才是段落边界。
  const paragraphs = abstract.replace(/\r\n?/g, '\n').split(/\n(?:[ \t]*\n)+/)
  return (
    <div className="space-y-2 whitespace-normal [overflow-wrap:anywhere]">
      {paragraphs.map((paragraph, index) => <p key={index}>{paragraph}</p>)}
    </div>
  )
}
