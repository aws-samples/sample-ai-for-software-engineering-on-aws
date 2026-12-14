import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, test } from 'vitest'
import { apiCalls, setApiRoutes } from '../test/stubs/app-sdk'
import { auditOf, benchAuditOf, clone, emptyBoard, readinessOf, robotBoard } from '../test/fixtures'
import Rb1TeamApp, { TeamPage } from '../main'

const API = '/api/apps/rb1-team'

describe('审计记录', () => {
  test('the run panel: open once the run has ended, every row with who, step and evidence, filtered by actor', async () => {
    const b = robotBoard('done')
    b.run!.status = 'done'
    b.run!.ended_at = b.at
    setApiRoutes({ [`GET ${API}/board*`]: () => clone(b), [`GET ${API}/runs/${b.run!.id}/audit`]: () => auditOf(b) })
    render(<TeamPage pollMs={60_000} />)
    const panel = await screen.findByTestId('kt-audit')
    expect(panel).toHaveAttribute('open')
    const rows = await within(panel).findAllByTestId('kt-audit-row')
    expect(rows).toHaveLength(auditOf(b).entries.length)
    const console = rows.find((r) => r.textContent?.includes('操作台批准刷写'))!
    expect(console.dataset.actor).toBe('person')
    expect(console).toHaveTextContent('alice@mac (/dev/ttys003)')
    expect(console).toHaveTextContent('11–14 刷写和测试动作')
    expect(console).toHaveTextContent('摘要 c0ffee012345')
    const frozen = rows.find((r) => r.textContent?.includes('需求冻结批准（alice）'))!
    expect(frozen.dataset.actor).toBe('person')
    expect(frozen).toHaveTextContent('3 需求冻结')
    await userEvent.click(within(panel).getByRole('button', { name: 'AI' }))
    expect(within(panel).getAllByTestId('kt-audit-row').every((r) => r.dataset.actor === 'agent')).toBe(true)
    await userEvent.click(within(panel).getByRole('button', { name: '台架' }))
    expect(within(panel).getAllByTestId('kt-audit-row').map((r) => r.dataset.actor)).toEqual(['bench'])
    await userEvent.click(within(panel).getByRole('button', { name: '全部' }))
    expect(within(panel).getAllByTestId('kt-audit-row')).toHaveLength(rows.length)
    expect(within(panel).getByRole('button', { name: 'Markdown' })).toBeEnabled()
  })

  test('the home page lists the bench actions of no run; the board decides none of them', async () => {
    setApiRoutes({ [`GET ${API}/board*`]: () => emptyBoard(), [`GET ${API}/readiness`]: () => readinessOf(), [`GET ${API}/audit/bench`]: () => benchAuditOf() })
    render(<TeamPage pollMs={60_000} />)
    const list = await screen.findByTestId('kt-audit-bench')
    expect(list).toHaveTextContent('台架动作记录（不属于任何运行）')
    const rows = await within(list).findAllByTestId('kt-audit-row')
    expect(rows[0]).toHaveTextContent('操作台批准刷写') // newest first
    expect(rows[1]).toHaveTextContent('向操作台请求刷写')
    const req = await screen.findByTestId('kt-ready-request')
    expect(within(req).queryByRole('button', { name: '批准' })).toBeNull()
    expect(apiCalls.some((c) => c.method === 'POST')).toBe(false)
  })

  test('the event feed marks who acted, as the audit trail has it; the app bar counts what waits for the person', async () => {
    const b = robotBoard('flash')
    const trail = auditOf(b)
    const ev = b.run!.events.at(-1)!
    trail.entries[0] = { ...trail.entries[0], seq: ev.seq, actor: 'bench' }
    setApiRoutes({ [`GET ${API}/board*`]: () => clone(b), [`GET ${API}/runs/${b.run!.id}/audit`]: () => trail })
    render(<Rb1TeamApp pollMs={60_000} />)
    const feed = await screen.findByTestId('kt-feed')
    const row = await waitFor(() => {
      const li = feed.querySelector(`[data-seq="${ev.seq}"]`)!
      expect(li.querySelector('[data-actor="bench"]')).toHaveTextContent('台架')
      return li
    })
    expect(row).toBeTruthy()
    expect(feed.querySelectorAll('.kt-actor')).toHaveLength(1) // an event the trail does not list has none
    const waiting = (b.run!.bench!.state.pending ?? []).filter((r) => !r.expired).length + b.run!.roles.filter((l) => l.gate === 'pending').length
    expect(waiting).toBeGreaterThan(0)
    expect(await screen.findByTestId('kt-needs')).toHaveTextContent(`下一步需要你 ${waiting}`)
    const flow = screen.getByTestId('kt-flow')
    expect(flow.compareDocumentPosition(screen.getByTestId('kt-experts')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy() // 现在 near the top
  })
})

