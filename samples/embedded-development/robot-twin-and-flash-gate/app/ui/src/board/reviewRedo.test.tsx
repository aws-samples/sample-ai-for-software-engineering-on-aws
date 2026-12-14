import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, test } from 'vitest'
import type { Board } from '../types'
import { apiCalls, setApiRoutes } from '../test/stubs/app-sdk'
import { clone, robotBoard } from '../test/fixtures'
import { TeamPage } from '../main'

const API = '/api/apps/rb1-team'
const SAID = '要改：上一轮的 R-1 没改，src/limits.h 的 GUARD-SPEED 没引事实条目'

/** The rb1 run ended on a 要改 review after its rounds. */
function endedBoard(): Board {
  const b = robotBoard('flash')
  const run = b.run!
  run.status = 'failed'
  b.runs[0].status = 'failed'
  run.bench = { ...run.bench!, step: null, running: null }
  run.review_redo = { role: 'reviewer', summary: SAID, targets: ['developer'] }
  return b
}

describe('按评审意见再改一轮', () => {
  test('the person writes the decision; 同意 sends it with the name', async () => {
    const user = userEvent.setup()
    localStorage.setItem('rb1-team:signer', '王工')
    setApiRoutes({
      [`GET ${API}/board*`]: () => clone(endedBoard()),
      [`POST ${API}/runs/r1006a/retry`]: () => ({ ok: true, run: 'r1006a', roles: ['developer'], status: 'fixing' }),
    })
    render(<TeamPage pollMs={60_000} />)
    const box = within(await screen.findByTestId('kt-review-redo'))
    expect(box.getByText(`评审：${SAID}`)).toBeInTheDocument()
    const note = box.getByLabelText('你的决定') as HTMLTextAreaElement
    await user.type(note, 'R-1：GUARD-SPEED 引事实条目')
    await user.click(box.getByRole('button', { name: '同意，按评审意见再改一轮' }))
    await waitFor(() => expect(apiCalls.filter((c) => c.method === 'POST').map((c) => [c.path, c.body])).toEqual([
      [`${API}/runs/r1006a/retry`, { note: note.value.trim(), by: '王工' }],
    ]))
  })
  test('a held bench step has its own 重试 button that carries on from it', async () => {
    const user = userEvent.setup()
    localStorage.setItem('rb1-team:signer', '王工')
    const b = robotBoard('flash')
    b.run!.status = 'failed'
    b.run!.bench = { ...b.run!.bench!, step: 'rerun', running: null, held: { step: 'rerun', why: '签字前的独立重跑没过', commands: [], at: 0 } }
    setApiRoutes({
      [`GET ${API}/board*`]: () => clone(b),
      [`POST ${API}/runs/r1006a/retry`]: () => ({ ok: true, run: 'r1006a', roles: ['bench'], status: 'running' }),
    })
    render(<TeamPage pollMs={60_000} />)
    const held = within(await screen.findByTestId('kt-bench-held'))
    await user.click(held.getByRole('button', { name: /^重试，从「.+」接着做$/ }))
    await waitFor(() => expect(apiCalls.filter((c) => c.method === 'POST').map((c) => [c.path, c.body])).toEqual([
      [`${API}/runs/r1006a/retry`, { by: '王工' }],
    ]))
  })

  test('a run a build or bench server held has a 重试 in the top bar that asks the servers again (D17)', async () => {
    const user = userEvent.setup()
    const b = robotBoard('flash')
    b.run!.status = 'failed'
    b.run!.servers_held = 'checks'
    setApiRoutes({
      [`GET ${API}/board*`]: () => clone(b),
      [`POST ${API}/runs/r1006a/retry`]: () => ({ ok: true, run: 'r1006a', roles: ['servers'], status: 'running' }),
    })
    render(<TeamPage pollMs={60_000} />)
    await user.click(await screen.findByTestId('kt-servers-retry'))
    await waitFor(() => expect(apiCalls.filter((c) => c.method === 'POST').map((c) => c.path))
      .toEqual([`${API}/runs/r1006a/retry`]))
  })
})
