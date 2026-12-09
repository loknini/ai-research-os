import { describe, expect, it } from 'vitest'
import { matchingCommands, slashQuery } from './slashCommands'
import type { ChatCommand } from '../services/commandApi'

const web: ChatCommand = { name: 'web_search', title: '联网搜索', command: '/skill web-search',
  description: '搜索网络', argumentHint: '填写 query', example: '/skill web-search PCA', template: '/skill web-search {"query":""}' }
const arxiv: ChatCommand = { ...web, name: 'arxiv_reader', title: '论文检索', command: '/skill arxiv-reader' }

describe('slash command drafts', () => {
  it.each([['/', ''], ['/skill', ''], ['/skill ', ''], ['/skill web', 'web'], ['/WEB', 'web'], ['/联网', '联网'],
    ['/skill personal:123', 'personal:123']])(
    'recognizes command-only prefix %s', (input, query) => { expect(slashQuery(input)).toBe(query) })
  it.each(['消息中 /skill', 'https://example.org/', '/skill web_search {"query":"PCA"}', '/skill web_search PCA', '/\n']) (
    'does not open a menu while writing arguments or ordinary text: %s', input => { expect(slashQuery(input)).toBeNull() })
  it('filters by command name or Chinese label', () => {
    expect(matchingCommands([web, arxiv], '联网')).toEqual([web])
    expect(matchingCommands([web, arxiv], 'arxiv')).toEqual([arxiv])
    expect(matchingCommands([web, arxiv], slashQuery('/skill arxiv-r')!)).toEqual([arxiv])
    expect(matchingCommands([web, arxiv], slashQuery('/skill arxiv_r')!)).toEqual([arxiv])
    expect(matchingCommands([web, arxiv], 'missing')).toEqual([])
  })
})
