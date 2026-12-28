/**
 * The robot scenario's own parts of the board (D4, D5): the 需求冻结 gate a person approves with their name, and the
 * robot panel that shows each flash or test move waiting at the operator console with the console command, and has no
 * button that approves it.
 */
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, test, vi } from 'vitest'
import { apiCalls, setApiRoutes } from '../test/stubs/app-sdk'
import { clone, PAYLOAD, robotBoard } from '../test/fixtures'
import { TeamPage } from '../main'
import { BenchPanel } from './Bench'
import { FreezePanel } from './Freeze'
import { GateDialog } from './Header'

const API = '/api/apps/rb1-team'

describe('需求冻结 (D4, D5)', () => {
  test('the gate shows each file and its SHA-256; approving needs the approver\'s name, which is sent with it', async () => {
    const user = userEvent.setup()
    localStorage.removeItem('rb1-team:signer')
    const freeze = robotBoard('freeze').run!.freeze!
    const onConfirm = vi.fn(async () => {})
    render(<GateDialog label="需求冻结" decision="approve" freeze={freeze} onConfirm={onConfirm} onCancel={() => {}} />)
    const files = screen.getByTestId('kt-freeze-files')
    expect(within(files).getAllByRole('listitem').map((li) => li.textContent?.split(' ')[0]))
      .toEqual(['knowledge/requirement.md', 'knowledge/tests/push-tests.yaml', 'knowledge/facts/parameters.yaml', 'knowledge/facts/rules.yaml'])
    expect(files).toHaveTextContent('a1a1a1a1a1a1a1a1…')
    await user.click(screen.getByRole('button', { name: '批准冻结' }))
    expect(onConfirm).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toHaveTextContent('写上批准人的名字')
    await user.type(screen.getByLabelText('批准人'), 'alice')
    await user.click(screen.getByRole('button', { name: '批准冻结' }))
    // with the SHA-256 of each file it showed: the app refuses the approval if any differs (D4)
    expect(onConfirm).toHaveBeenCalledWith('', undefined, undefined, undefined, 'alice',
      Object.fromEntries(freeze.files.map((f) => [f.name, f.sha256])))
  })

  test('while trace.sh still finds a value to be set the gate offers no approval and says why', async () => {
    const user = userEvent.setup()
    localStorage.setItem('rb1-team:signer', 'alice')
    const freeze = { ...robotBoard('freeze').run!.freeze!, approvable: false,
      to_be_set: ['fact PUSH-RATED is still to be set or to be confirmed', 'fact TRAVEL-LIMIT is still to be set or to be confirmed'] }
    const onConfirm = vi.fn(async () => {})
    render(<GateDialog label="需求冻结" decision="approve" freeze={freeze} onConfirm={onConfirm} onCancel={() => {}} />)
    const why = screen.getByTestId('kt-freeze-tbs')
    expect(why).toHaveTextContent('关卡现在不提供批准')
    expect(why).toHaveTextContent('冻结以后再填值就是改了冻结的文件，trace.sh 判 FAIL')
    expect(why).toHaveTextContent('fact TRAVEL-LIMIT is still to be set or to be confirmed')
    const button = screen.getByRole('button', { name: '批准冻结' })
    expect(button).toBeDisabled()
    await user.click(button)
    expect(onConfirm).not.toHaveBeenCalled()
    // 退回 (end the run to change the requirement) is still there
    render(<GateDialog label="需求冻结" decision="revise" freeze={freeze} onConfirm={onConfirm} onCancel={() => {}} />)
    expect(screen.getByRole('button', { name: '结束运行，去改需求' })).toBeEnabled()
  })

  test('a record that still holds is shown with the approver it names, before and after the gate keeps it (S4)', () => {
    const b = robotBoard('freeze')
    const existing = { status: 'frozen', approved: { by: 'bob', at: '2026-12-01T09:00:00Z' }, files: {} }
    const freeze = { ...b.run!.freeze!, existing, existing_holds: true }
    render(<GateDialog label="需求冻结" decision="approve" freeze={freeze} onConfirm={async () => {}} onCancel={() => {}} />)
    expect(screen.getByTestId('kt-freeze-existing')).toHaveTextContent('bob 在 2026-12-01T09:00:00Z 批准')
    const run = { ...b.run!, freeze: { ...freeze, kept: true, trace: 'PASS' as const,
      approved: { by: 'alice', at: '2026-12-14T10:20:00Z' }, record_approved: existing.approved } }
    render(<FreezePanel run={run} />)
    expect(screen.getByTestId('kt-freeze-record')).toHaveTextContent('记录里的批准人是 bob（2026-12-01T09:00:00Z）')
  })

  test('退回 at the freeze gate is changing the requirement: the board sends decision change, which ends the run', async () => {
    const user = userEvent.setup()
    const b = robotBoard('freeze')
    setApiRoutes({ [`GET ${API}/board*`]: () => clone(b), [`POST ${API}/runs/${b.run!.id}/gate`]: () => ({ ok: true }) })
    render(<TeamPage pollMs={60_000} />)
    await user.click(await screen.findByRole('button', { name: /退回/ }))
    const dialog = await screen.findByTestId('kt-gate-dialog')
    expect(dialog).toHaveTextContent('要改需求：结束这次运行')
    await user.type(within(dialog).getByLabelText('意见'), 'AC-8 要先定')
    await user.click(within(dialog).getByRole('button', { name: '结束运行，去改需求' }))
    await waitFor(() => expect(apiCalls.find((c) => c.path === `${API}/runs/${b.run!.id}/gate`)?.body)
      .toEqual({ role: 'analyst', decision: 'change', note: 'AC-8 要先定' }))
  })

  test('approving on the board posts the name and the SHA-256 of each file it showed', async () => {
    const user = userEvent.setup()
    localStorage.setItem('rb1-team:signer', 'alice')
    const b = robotBoard('freeze')
    setApiRoutes({ [`GET ${API}/board*`]: () => clone(b), [`POST ${API}/runs/${b.run!.id}/gate`]: () => ({ ok: true }) })
    render(<TeamPage pollMs={60_000} />)
    await user.click(await screen.findByRole('button', { name: /✓ 批准/ }))
    const dialog = await screen.findByTestId('kt-gate-dialog')
    await user.click(within(dialog).getByRole('button', { name: '批准冻结' }))
    await waitFor(() => expect(apiCalls.find((c) => c.path === `${API}/runs/${b.run!.id}/gate`)?.body)
      .toEqual({ role: 'analyst', decision: 'approve', note: '', by: 'alice',
        files: Object.fromEntries(b.run!.freeze!.files.map((f) => [f.name, f.sha256])) }))
  })

  test('the dialog keeps the SHA-256 it showed when it opened: a file changed by a later poll turns approval off (S2)', async () => {
    const user = userEvent.setup()
    localStorage.setItem('rb1-team:signer', 'alice')
    const b = robotBoard('freeze')
    const opened = Object.fromEntries(b.run!.freeze!.files.map((f) => [f.name, f.sha256]))
    const changed = clone(b)
    changed.run!.freeze!.files[1].sha256 = 'e5'.repeat(32) // tests/push-tests.yaml edited while the dialog is open
    let board = b
    setApiRoutes({ [`GET ${API}/board*`]: () => clone(board), [`POST ${API}/runs/${b.run!.id}/gate`]: () => ({ ok: true }) })
    render(<TeamPage pollMs={25} />)
    await user.click(await screen.findByRole('button', { name: /✓ 批准/ }))
    const dialog = await screen.findByTestId('kt-gate-dialog')
    const button = within(dialog).getByRole('button', { name: '批准冻结' })
    expect(button).toBeEnabled()
    board = changed
    expect(await within(dialog).findByTestId('kt-freeze-stale')).toHaveTextContent('关掉对话框重新打开')
    expect(button).toBeDisabled()
    expect(within(dialog).getByTestId('kt-freeze-files')).toHaveTextContent('b2b2b2b2b2b2b2b2…') // still what it showed
    expect(within(dialog).getByTestId('kt-freeze-files')).not.toHaveTextContent('e5e5e5e5')
    await user.click(button)
    expect(apiCalls.some((c) => c.path === `${API}/runs/${b.run!.id}/gate`)).toBe(false)
    board = b // the file put back: the hashes are again the ones shown, and those are what is posted
    await waitFor(() => expect(within(dialog).queryByTestId('kt-freeze-stale')).toBeNull())
    await user.click(button)
    await waitFor(() => expect(apiCalls.find((c) => c.path === `${API}/runs/${b.run!.id}/gate`)?.body)
      .toEqual({ role: 'analyst', decision: 'approve', note: '', by: 'alice', files: opened }))
  })

  test('polls with other hashes after the dialog opened: approval stays off and nothing of theirs is posted (S2)', async () => {
    // Qiang's approval of #83, suggestion 3: the click happens while the latest poll differs from what the dialog showed
    const user = userEvent.setup()
    localStorage.setItem('rb1-team:signer', 'alice')
    const b = robotBoard('freeze')
    const changed = clone(b)
    changed.run!.freeze!.files[1].sha256 = 'e5'.repeat(32)
    let board = b
    setApiRoutes({ [`GET ${API}/board*`]: () => clone(board), [`POST ${API}/runs/${b.run!.id}/gate`]: () => ({ ok: true }) })
    render(<TeamPage pollMs={25} />)
    await user.click(await screen.findByRole('button', { name: /✓ 批准/ }))
    const dialog = await screen.findByTestId('kt-gate-dialog')
    const button = within(dialog).getByRole('button', { name: '批准冻结' })
    expect(button).toBeEnabled() // so it is the new poll that turns approval off
    board = changed
    const polls = () => apiCalls.filter((c) => c.method === 'GET' && c.path.startsWith(`${API}/board`)).length
    const seen = polls()
    await waitFor(() => expect(polls()).toBeGreaterThan(seen + 2)) // the dialog has had the new hashes several times
    expect(within(dialog).getByTestId('kt-freeze-stale')).toHaveTextContent('关掉对话框重新打开') // board.Freeze.stale
    expect(button).toBeDisabled()
    const files = within(dialog).getByTestId('kt-freeze-files')
    expect(files).toHaveTextContent('b2b2b2b2b2b2b2b2…')
    expect(files).not.toHaveTextContent('e5e5e5e5')
    // The button is disabled, and React runs no onClick on a disabled button, so this click does not reach the
    // handler: the guard in Header.tsx's confirm is not tested here, only the disabled attribute; behind both, the
    // server refuses hashes that are not those shown (test_freeze.py)
    await user.click(button)
    await new Promise((r) => setTimeout(r, 100))
    const posts = apiCalls.filter((c) => c.method === 'POST')
    expect(posts.map((c) => JSON.stringify(c.body)).join('\n')).not.toContain('e5e5e5e5') // not the poll's hashes
    expect(posts).toEqual([]) // nor anything else
  })

  test('a reopened dialog shows and posts the files as they are then', async () => {
    const user = userEvent.setup()
    localStorage.setItem('rb1-team:signer', 'alice')
    const b = robotBoard('freeze')
    const changed = clone(b)
    changed.run!.freeze!.files[1].sha256 = 'e5'.repeat(32)
    let board = b
    setApiRoutes({ [`GET ${API}/board*`]: () => clone(board), [`POST ${API}/runs/${b.run!.id}/gate`]: () => ({ ok: true }) })
    render(<TeamPage pollMs={25} />)
    await user.click(await screen.findByRole('button', { name: /✓ 批准/ }))
    let dialog = await screen.findByTestId('kt-gate-dialog')
    board = changed
    await within(dialog).findByTestId('kt-freeze-stale')
    await user.click(within(dialog).getByRole('button', { name: '取消' }))
    await user.click(await screen.findByRole('button', { name: /✓ 批准/ }))
    dialog = await screen.findByTestId('kt-gate-dialog')
    expect(within(dialog).queryByTestId('kt-freeze-stale')).toBeNull()
    expect(within(dialog).getByTestId('kt-freeze-files')).toHaveTextContent('e5e5e5e5e5e5e5e5…')
    await user.click(within(dialog).getByRole('button', { name: '批准冻结' }))
    await waitFor(() => expect((apiCalls.find((c) => c.path === `${API}/runs/${b.run!.id}/gate`)?.body as { files?: unknown })?.files)
      .toEqual(Object.fromEntries(changed.run!.freeze!.files.map((f) => [f.name, f.sha256]))))
  })
})

describe('机器人 (D5): approved at the operator console only', () => {
  test('a flash waiting at the console has its digest and the console command, and no 批准 or 拒绝 button', () => {
    const bench = robotBoard('flash').run!.bench!
    render(<BenchPanel bench={bench} />)
    const panel = screen.getByTestId('kt-bench')
    const pending = within(panel).getByTestId('kt-bench-pending')
    expect(pending).toHaveTextContent('只在操作台 bench/console.py 上批')
    expect(pending).toHaveTextContent(PAYLOAD.slice(0, 12))
    const cmds = Array.from(pending.querySelectorAll('code.kt-ready-cmd')).map((c) => c.getAttribute('title'))
    expect(cmds).toEqual([`${bench.state.pending![0].command}`])
    expect(cmds[0]).toMatch(/console\.py approve 20261214T102500-flash-3fa1 --digest c0ffee012345$/)
    for (const name of ['批准', '拒绝', '拒绝…', '确认拒绝']) expect(within(panel).queryByRole('button', { name })).toBeNull()
    expect(panel.querySelector('input')).toBeNull() // no digest field to type into
    expect(within(panel).getByTestId('kt-bench-signed')).toHaveTextContent('台架测试密钥')
  })

  test('the panel says the gates are no boundary against the agents, and what their shell can do (D8)', () => {
    render(<BenchPanel bench={robotBoard('flash').run!.bench!} />)
    const trust = screen.getByTestId('kt-bench-trust')
    expect(trust).toHaveTextContent('这些关卡不是对 agent 的边界（D8）')
    expect(trust).toHaveTextContent('agent 的 shell 和 Kiro Crew 是同一个用户')
    for (const what of ['~/workplace/robot-bench/keys/', '~/.rb1-bench', '~/workplace/rb1-team/runs/<run>/results/',
      'settings.json', 'checks/frozen.json', 'rehearsal/']) expect(trust).toHaveTextContent(what)
    expect(within(trust).getAllByRole('listitem')).toHaveLength(5)
    expect(trust).toHaveTextContent('真正的边界是 agent 碰不到的单独用户或容器')
  })

  test('on the board the whole page offers no way to approve a flash, and posts nothing to approve one', async () => {
    const b = robotBoard('flash')
    setApiRoutes({ [`GET ${API}/board*`]: () => clone(b) })
    render(<TeamPage pollMs={60_000} />)
    await screen.findByTestId('kt-bench')
    expect(screen.queryAllByRole('button', { name: /^批准$|^拒绝/ })).toHaveLength(0)
    expect(screen.getByTestId('kt-flow-now')).toHaveTextContent('到操作台批准')
    expect(apiCalls.some((c) => c.method === 'POST')).toBe(false)
  })
})
