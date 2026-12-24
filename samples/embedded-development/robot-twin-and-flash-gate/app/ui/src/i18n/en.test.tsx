/**
 * The board in English: the page loads in the language this browser keeps (set here before anything loads), the
 * titles of the board, the check wall, the bench panel, the scorecard and the audit trail switch, an event with a
 * code is said in English and an older run's event without one keeps its Chinese text, and 中文 / English remembers
 * the choice.
 */
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, test, vi } from 'vitest'

vi.hoisted(() => localStorage.setItem('rb1-team:lang', 'en'))

import { apiCalls, setApiRoutes } from '../test/stubs/app-sdk'
import { auditOf, clone, runningBoard, scorecardOf, robotBoard } from '../test/fixtures'
import Rb1TeamApp from '../main'
import { errorText } from '../board/useBoard'
import { GateDialog } from '../board/Header'
import { lang, LANG_KEY, locale } from './index'
import type { Board } from '../types'

const API = '/api/apps/rb1-team'

function serve(b: Board) {
  const trail = auditOf(b)
  setApiRoutes({
    [`GET ${API}/board*`]: () => clone(b),
    [`GET ${API}/runs/${b.run!.id}/audit*`]: () => trail,
    [`GET ${API}/scorecard`]: () => scorecardOf(robotBoard('done')),
  })
}

describe('the board in English', () => {
  test('the page loads in English when this browser chose it, dates and numbers in en-US', () => {
    expect(lang()).toBe('en')
    expect(locale()).toBe('en-US')
    expect(document.documentElement.lang).toBe('en')
  })

  test('the board, the check wall, the bench panel and the audit trail have English titles', async () => {
    const b = robotBoard('done')
    b.run!.status = 'done'
    b.run!.ended_at = b.at
    serve(b)
    render(<Rb1TeamApp pollMs={60_000} />)
    const bar = await screen.findByTestId('kt-appbar')
    expect(within(bar).getByRole('tab', { name: 'Team board' })).toHaveAttribute('aria-selected', 'true')
    expect(within(bar).getByRole('tab', { name: 'Scorecard' })).toBeInTheDocument()
    const wall = await screen.findByTestId('kt-wall')
    expect(within(wall).getByRole('heading', { name: 'Check wall' })).toBeInTheDocument()
    expect(screen.getByTestId('kt-bench')).toHaveAccessibleName('Robot')
    const trust = screen.getByTestId('kt-bench-trust')
    expect(trust).toHaveTextContent('These gates are not a boundary against the agents (D8)')
    expect(trust).toHaveTextContent("an agent's shell runs as the same user as Kiro Crew")
    expect(trust).toHaveTextContent('The real boundary is a separate user or a container the agents cannot reach')
    expect(screen.getByTestId('kt-freeze')).toHaveAccessibleName('Requirement freeze')
    const audit = await screen.findByTestId('kt-audit')
    expect(within(audit).getByRole('heading', { name: 'Audit trail' })).toBeInTheDocument()
    await waitFor(() => expect(apiCalls.some((c) => c.path === `${API}/runs/${b.run!.id}/audit?lang=en`)).toBe(true))
    // the roles by their English names, from the team file's title_en
    const analyst = screen.getAllByTestId('kt-lane').find((l) => l.dataset.role === 'analyst')!
    expect(analyst).toHaveTextContent('Analyst')
    expect(analyst).not.toHaveTextContent('分析')
    // an event with a code is said in English; the agents' own words stay as they wrote them
    const feed = screen.getByTestId('kt-feed')
    expect(feed).toHaveTextContent(`Run started: ${b.run!.title}`)
    expect(feed).toHaveTextContent('Independent rerun before sign-off: PASS')
    expect(feed).toHaveTextContent('Requirement freeze approved (alice)')
    expect(feed).not.toHaveTextContent('运行开始')
  })

  test('the scorecard has English titles', async () => {
    serve(robotBoard('done'))
    render(<Rb1TeamApp pollMs={60_000} />)
    await userEvent.click(await screen.findByRole('tab', { name: 'Scorecard' }))
    expect(await screen.findByRole('heading', { name: 'Scorecard' })).toBeInTheDocument()
    expect(screen.getAllByText('Candidates passed / tried in the twin').length).toBeGreaterThan(0)
    // two sentences, not "(—), not 0.2 runs in total."; what a figure is of on its own line
    expect(document.querySelector('.sc-head p')!.textContent).toMatch(/left blank \(—\), not 0\. \d+ runs in total\.$/)
    const trials = screen.getAllByTestId('sc-card').find((c) => c.textContent?.startsWith('Trial starts'))!
    expect(trials.querySelector('.cto-value')!.textContent).toMatch(/^\d+ \/ \d+$|^—$/)
  })

  test('an older run whose events have only text shows that text as it is', async () => {
    const b = runningBoard()
    expect(b.run!.events.every((e) => e.code === null)).toBe(true)
    serve(b)
    render(<Rb1TeamApp pollMs={60_000} />)
    const feed = await screen.findByTestId('kt-feed')
    expect(feed).toHaveTextContent('运行开始：活动报名小站')
    expect(within(await screen.findByTestId('kt-appbar')).getByRole('tab', { name: 'Team board' })).toBeInTheDocument()
  })

  test('an error the dictionary knows is said by its code; others keep the app\'s words', () => {
    const said = errorText(new Error('API 400: {"error": "退回要写明打回给谁", "code": "no_target"}'))
    expect(said).toContain('Send back: Developer · fix')
    expect(said).not.toContain('退回')
    expect(errorText(new Error('API 409: {"error": "已经签过了", "code": "signed"}'))).toContain('It has been signed off already')
    // what the app passes on stays as it said it, inside the English sentence; the app's own Chinese words do not
    const refused = errorText(new Error('API 409: {"error": "没批成：digest mismatch", "code": "bench_refused", "detail": "digest mismatch"}'))
    expect(refused).toContain('Not approved (digest mismatch)')
    expect(refused).not.toContain('没批成')
    expect(errorText(new Error('API 400: {"error": "要写明是谁补登的（by）", "code": "invalid_finding"}'))).toBe('The finding is not valid (400)') // the app's own words are not passed on
    // the three that keep an outside reason in detail (#32 review): said in English, with no Chinese around it
    const cjk = /[\u3400-\u9fff\uff00-\uffef]/
    for (const body of [
      '{"error": "独立重跑后 release.sh 没通过，不能签字放行：unit: FAIL", "code": "not_signable", '
        + '"detail": "unit: FAIL"}',
      '{"error": "团队没有叫 lint 的检查", "code": "invalid_finding", "detail": "lint"}',
      '{"error": "这个运行没有在检查之后停下来等人决定", "code": "not_held"}',
    ]) expect(errorText(new Error(`API 409: ${body}`))).not.toMatch(cjk)
    const withDetail = errorText(new Error('API 409: {"error": "x", "code": "not_signable", "detail": "unit: FAIL"}'))
    expect(withDetail).toContain('(unit: FAIL)')
    expect(errorText(new Error('API 409: {"error": "x", "code": "no_such_code"}'))).toContain('x')
  })

  test('the English audit trail downloads as audit-<run>.en.*, not as the signed audit.md', async () => {
    const b = robotBoard('done')
    b.run!.status = 'done'
    b.run!.ended_at = b.at
    serve(b)
    const names: string[] = []
    Object.assign(URL, { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} })
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { names.push(this.download) })
    render(<Rb1TeamApp pollMs={60_000} />)
    const audit = await screen.findByTestId('kt-audit')
    await userEvent.click(await within(audit).findByRole('button', { name: 'JSON' }))
    await waitFor(() => expect(names).toEqual([`audit-${b.run!.id}.en.json`]))
  })

  test('the delivery labels at a gate are English, the values sent stay the stored ones', async () => {
    const onConfirm = vi.fn(async () => {})
    render(<GateDialog label="Scope" decision="approve" delivery={{ name: 'x', kind: '修复', size: '中', line: '内部系统', why: '', confirmed: false }}
      onConfirm={onConfirm} onCancel={() => {}} />)
    const kind = screen.getByRole('combobox', { name: /kind|type/i }) as HTMLSelectElement
    expect([...kind.options].map((o) => [o.value, o.textContent])).toEqual([['新应用', 'New app'], ['新功能', 'New feature'], ['修复', 'Fix']])
    expect(kind.value).toBe('修复')
  })

  test('中文 / English: the choice is kept in this browser (the page reloads in it)', async () => {
    serve(robotBoard('flash'))
    render(<Rb1TeamApp pollMs={60_000} />)
    const sw = await screen.findByTestId('kt-lang')
    expect(within(sw).getByRole('button', { name: 'English' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(within(sw).getByRole('button', { name: '中文' }))
    expect(localStorage.getItem(LANG_KEY)).toBe('zh')
  })
})
