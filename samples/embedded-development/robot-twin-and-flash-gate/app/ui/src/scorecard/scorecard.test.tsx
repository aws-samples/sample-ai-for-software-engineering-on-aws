import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, test } from 'vitest'
import type { Scorecard } from '../types'
import { setApiRoutes } from '../test/stubs/app-sdk'
import { clone, emptyBoard } from '../test/fixtures'
import Rb1TeamApp from '../main'
import { ScorecardView } from './ScorecardView'

const API = '/api/apps/rb1-team'

const EMPTY: Scorecard = {
  runs: [],
  total: { runs: 0, findings: null, overturned: null, logdiff: null, candidates: null, build_rounds: null, caught: null, blocked: null,
    refused_for: null, bench: null, rerun_differs: null, tool_calls: null },
}

const ONE: Scorecard = {
  runs: [{
    id: 'r1214done', title: 'REQ-RB1-007', status: 'done', started_at: 1_800_000_000, signed: true, hours: null,
    candidates: { tried: 3, passed: 1 }, times: { freeze_s: 1800, first_twin_pass_s: 5400, signoff_s: null },
    build_rounds: 1, caught: { build: 1, static: 0, twin: 2 }, blocked: { trace: 1 }, tiers: { mock: 1, simulation: 2 },
    twin: null, refused_for: { signature: 1, digest: 0, sequence: 0 }, unsafe_refusals: 0, not_predicted: 0, back_to_back: null,
    bench: { approved: 3, refused: 1, reconciled: 0, confirmed: 1, reverted: 1, moves: 1 }, findings: null, overturned: null, logdiff: null,
    rerun_differs: [], tool_calls: null, commit_sizes: { commits: 6, max_not_moved: 48, median_not_moved: 3, max_sha: 'c6579f9' },
  }],
  total: { runs: 1, findings: null, overturned: null, logdiff: null, candidates: { tried: 3, passed: 1 }, build_rounds: 1,
    caught: { build: 1, static: 0, twin: 2 }, blocked: { trace: 1 }, refused_for: { signature: 1, digest: 0, sequence: 0 },
    bench: { approved: 3, refused: 1, reconciled: 0, confirmed: 1, reverted: 1, moves: 1 }, rerun_differs: 0, tool_calls: null },
}

const cards = () => Object.fromEntries(screen.getAllByTestId('sc-card').map((c) => [c.querySelector('.cto-eyebrow')!.textContent, c.querySelector('.cto-value')!.textContent]))

describe('评分卡', () => {
  test('the cards may not run out of their width; the head says only measured figures are shown', async () => {
    setApiRoutes({ [`GET ${API}/scorecard`]: () => clone(ONE) })
    render(<ScorecardView pollMs={60_000} />)
    await screen.findAllByTestId('sc-card')
    const css = [...document.querySelectorAll('style')].map((x) => x.textContent).join('\n')
    expect(css).toMatch(/\.sc-root \.cto-card \{ min-width: 0; overflow-wrap: anywhere; \}/)
    expect(css).toMatch(/grid-template-columns: repeat\(auto-fill, minmax\(210px, 1fr\)\)/)
    expect(document.querySelector('.sc-head p')!.textContent).toMatch(/不写 0。共 1 次运行。$/)
  })

  test('with no runs every figure is empty, none is 0; engineer hours are always empty (D7)', async () => {
    setApiRoutes({ [`GET ${API}/scorecard`]: () => clone(EMPTY) })
    render(<ScorecardView pollMs={60_000} />)
    await waitFor(() => expect(screen.getAllByTestId('sc-card')).toHaveLength(7))
    expect(Object.values(cards())).toEqual(['—', '—', '—', '—', '—', '—', '—'])
    expect(screen.getByTestId('sc-runs')).toHaveTextContent('还没有运行')
    expect(screen.queryByText(/permission|权限类别的工具调用：\d/)).toBeNull()
  })

  test('a run: its figures, the sums, and what it never reached stays empty', async () => {
    setApiRoutes({ [`GET ${API}/scorecard`]: () => clone(ONE) })
    render(<ScorecardView pollMs={60_000} />)
    await waitFor(() => expect(screen.getAllByTestId('sc-run')).toHaveLength(1))
    expect(cards()).toMatchObject({ '孪生里过了的候选 / 试过的': '1 / 3', 构建修复轮数: '1', '试运行 确认 / 退回': '1 / 1',
      '闸门拒绝 签名 / 摘要 / 序号': '1 / 0 / 0', '台架动作：批准 / 拒绝 / 核对': '3 / 1 / 0', 按阶段的工程师工时: '—' })
    const cells = within(screen.getByTestId('sc-run')).getAllByRole('cell').map((c) => c.textContent)
    expect(cells.slice(1)).toEqual(['1 / 3', '30 分钟', '1 小时 30 分', '—', '1', 'build 1、twin 2', 'trace 1', '1 / 1', '1 / 0 / 0', '3 / 1 / 0',
      'mock 1、simulation 2', '—', '0', '0', '48 / 3'])
  })

  test('a median of whole numbers shows whole, or with the one decimal of a half', async () => {
    // statistics.median of an even count is a float: 3.0 is 3 once parsed, 2.5 stays 2.5; nothing else can occur
    for (const [median, shown] of [[JSON.parse('3.0'), '48 / 3'], [2.5, '48 / 2.5']] as const) {
      const one = clone(ONE)
      one.runs[0].commit_sizes!.median_not_moved = median
      setApiRoutes({ [`GET ${API}/scorecard`]: () => one })
      const { unmount } = render(<ScorecardView pollMs={60_000} />)
      expect((await screen.findByTestId('sc-commits')).textContent).toBe(shown)
      unmount()
    }
  })

  test('in servers mode the tool calls by permission class have a card of their own', async () => {
    const one = clone(ONE)
    one.total.tool_calls = { 'read-only': 4, 'controlled-write': 31, sign: 1, refused: 3 }
    setApiRoutes({ [`GET ${API}/scorecard`]: () => one })
    render(<ScorecardView pollMs={60_000} />)
    await waitFor(() => expect(screen.getAllByTestId('sc-card')).toHaveLength(8))
    expect(Object.values(cards())).toContain('read-only 4 / controlled-write 31 / sign 1')
    expect(screen.getByText('服务器拒绝 3')).toBeTruthy()
  })

  test('评分卡 is a tab next to 团队看板', async () => {
    const user = userEvent.setup()
    setApiRoutes({ [`GET ${API}/board*`]: () => clone(emptyBoard()), [`GET ${API}/scorecard`]: () => clone(EMPTY) })
    render(<Rb1TeamApp pollMs={60_000} />)
    const tabs = screen.getAllByRole('tab').map((t) => t.textContent)
    expect(tabs).toEqual(['团队看板', '评分卡', '设置'])
    await user.click(screen.getByRole('tab', { name: '评分卡' }))
    await waitFor(() => expect(screen.getByTestId('sc-root')).toBeInTheDocument())
    expect(window.location.search).toBe('?view=score')
    window.history.replaceState(null, '', '/')
  })
})
