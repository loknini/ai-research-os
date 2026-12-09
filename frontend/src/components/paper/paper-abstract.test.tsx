import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { PaperAbstract } from './paper-abstract'

describe('PaperAbstract', () => {
  it('lets the browser wrap a source line break and keeps blank-line paragraphs', () => {
    const text = 'Map matchers\r\nestimate pose.\r\n \t\r\n\r\nGPS-based supervision.'
    const html = renderToStaticMarkup(<PaperAbstract text={text} />)
    expect(html).toContain('whitespace-normal')
    expect(html).toContain('<p>Map matchers\nestimate pose.</p><p>GPS-based supervision.</p>')
  })

  it('keeps a continuous abstract as one paragraph', () => {
    const text = '研究对比了 GPS-based 方法与视觉定位方法。'
    expect(renderToStaticMarkup(<PaperAbstract text={text} />)).toContain(`<p>${text}</p>`)
  })
})
