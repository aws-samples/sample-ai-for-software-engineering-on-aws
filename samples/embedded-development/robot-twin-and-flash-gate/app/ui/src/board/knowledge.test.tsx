import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, test } from 'vitest'
import { apiCalls, apiError, setApiRoutes } from '../test/stubs/app-sdk'
import { clone, emptyBoard, knowledgeOf, knowledgeTextOf, readinessOf, robotBoard } from '../test/fixtures'
import { TeamPage } from '../main'

const API = '/api/apps/rb1-team'

describe('知识库', () => {
  test('the home page shows the documents as cards by kind with key, figures and the index state; one opens as plain text', async () => {
    const user = userEvent.setup()
    setApiRoutes({ [`GET ${API}/board*`]: () => emptyBoard(), [`GET ${API}/readiness`]: () => readinessOf(), [`GET ${API}/knowledge`]: () => knowledgeOf(),
      [`GET ${API}/knowledge/file*`]: (_b, path) => knowledgeTextOf(new URL(path, 'http://x').searchParams.get('path') ?? '') })
    render(<TeamPage pollMs={60_000} />)
    const home = await screen.findByTestId('kt-kb-home')
    expect(within(screen.getByTestId('kt-empty')).getByTestId('kt-kb-home')).toBe(home)
    expect(await within(home).findByTestId('kt-kb-index')).toHaveTextContent('Kiro Crew 来源「rb1」：8 份文档 · 已同步')
    expect(home).not.toHaveAttribute('open')
    expect(within(home).getByTestId('kt-kb-sum')).toHaveTextContent(/^知识库\d+ 份文档 · 已索引$/)
    const groups = within(home).getAllByTestId('kt-kb-group')
    const paths = (g: HTMLElement) => within(g).getAllByTestId('kt-kb-doc').map((d) => d.dataset.path)
    expect(groups.map((g) => [g.dataset.group, paths(g)])).toEqual([
      ['说明和规则', ['rb1-robot-notes.md', 'team-rules.md']],
      ['需求、危害和测试', ['requirement.md', 'hazard-log.md', 'tests/push-tests.yaml', 'tests/drive-tests.yaml']],
      ['事实条目', ['facts/']],
    ])
    const docs = within(home).getAllByTestId('kt-kb-doc')
    const doc = (p: string) => docs.find((d) => d.dataset.path === p)!
    const chips = (p: string) => [...doc(p).querySelectorAll('.kt-lib-chip')].map((c) => c.textContent)
    expect(doc('rb1-robot-notes.md')).toHaveTextContent('RB-1 机器人说明RB1-NOTESPDF 版')
    expect(within(doc('rb1-robot-notes.md')).getByTestId('kt-kb-pdf')).toHaveAttribute('title', expect.stringContaining('rb1-robot-notes.pdf'))
    expect(chips('rb1-robot-notes.md')).toEqual(['节 30', '页 8'])
    expect(chips('requirement.md')).toEqual(['验收条件 7'])
    expect(chips('tests/push-tests.yaml')).toEqual(['测试点 6'])
    expect(chips('tests/drive-tests.yaml')).toEqual(['测试点 20'])
    expect(within(doc('facts/')).getAllByRole('button', { name: /^查看/ })).toHaveLength(2)
    expect(docs.some((d) => d.dataset.path === 'rb1-robot-notes.pdf')).toBe(false) // the PDF is a note, not a card
    expect(within(doc('team-rules.md')).queryByRole('button', { name: '团队规则' })).toBeNull() // the title is not a link
    await user.click(within(doc('team-rules.md')).getByRole('button', { name: '查看 团队规则' }))
    const viewer = await screen.findByTestId('kt-kb-viewer')
    expect(apiCalls.some((c) => c.path === `${API}/knowledge/file?path=team-rules.md`)).toBe(true)
    const pre = await within(viewer).findByTestId('kt-kb-text')
    expect(pre.tagName).toBe('PRE')
    expect(pre.textContent).toContain('<b>不渲染</b> **也不渲染 Markdown**')
    expect(pre.querySelector('b')).toBeNull()
    await user.click(within(viewer).getByRole('button', { name: '关闭文档' }))
    expect(screen.queryByTestId('kt-kb-viewer')).toBeNull()
  })

  test('during a run the panel has a chip per cited document with its citations; a chip opens the viewer', async () => {
    const user = userEvent.setup()
    setApiRoutes({ [`GET ${API}/board*`]: () => clone(robotBoard('flash')),
      [`GET ${API}/knowledge/file*`]: (_b, path) => knowledgeTextOf(new URL(path, 'http://x').searchParams.get('path') ?? '') })
    render(<TeamPage pollMs={60_000} />)
    const kb = await screen.findByTestId('kt-kb')
    const chips = within(kb).getAllByTestId('kt-kb-chip')
    expect(chips.map((c) => [c.dataset.key, c.textContent])).toEqual([
      ['RB1-NOTES', 'RB1-NOTES RB-1 机器人说明引用 7'], ['TR', 'TR 团队规则引用 4'], ['REQ-RB1-007', 'REQ-RB1-007 变更请求 REQ-RB1-007引用 5'], ['HL', 'HL 危害记录引用 2']])
    await user.click(within(chips[1]).getByRole('button'))
    const viewer = await screen.findByTestId('kt-kb-viewer')
    expect(await within(viewer).findByTestId('kt-kb-text')).toHaveTextContent('# 团队规则')
  })

  test('a refused file shows the reason', async () => {
    const user = userEvent.setup()
    setApiRoutes({ [`GET ${API}/board*`]: () => emptyBoard(), [`GET ${API}/knowledge`]: () => knowledgeOf(),
      [`GET ${API}/knowledge/file*`]: () => {
        throw apiError(404, 'not_found', '知识库里没有 team-rules.md')
      } })
    render(<TeamPage pollMs={60_000} />)
    const docs = await screen.findAllByTestId('kt-kb-doc')
    await user.click(within(docs.find((d) => d.dataset.path === 'team-rules.md')!).getByRole('button', { name: '查看 团队规则' }))
    expect(await within(screen.getByTestId('kt-kb-viewer')).findByRole('alert')).toHaveTextContent('读不到：知识库里没有 team-rules.md')
  })
})
