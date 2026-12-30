import { describe, expect, test } from 'vitest'
import team from '../../../team/team-rb1.json'
import { robotBoard } from '../test/fixtures'
import type { Lane, RunDetail } from '../types'
import { FLOW, flowOf, type FlowKey, type StepState } from './flow'

const at = (stage: 'freeze' | 'flash' | 'done' = 'freeze'): RunDetail => robotBoard(stage).run!
const lane = (r: RunDetail, k: string): Lane => r.roles.find((l) => l.key === k)!
const set = (r: RunDetail, k: string, over: Partial<Lane>) => Object.assign(lane(r, k), over)
const states = (r: RunDetail): Record<FlowKey, StepState> => Object.fromEntries(flowOf(r).steps.map((s) => [s.def.key, s.state])) as Record<FlowKey, StepState>
/** A run after both gates, with every later role still waiting. */
function started(): RunDetail {
  const r = at('flash')
  for (const k of ['tester', 'developer', 'reviewer']) set(r, k, { status: 'waiting', kinds: [], tests_first: null })
  Object.assign(r.tests, { at: null, cases: [], passed: 0, failed: 0, total: 0, history: [], round: 0 })
  Object.assign(r.bench!, { step: null, running: null })
  r.bench!.state.pending = []
  return r
}

describe('the flow matches the team file (D4)', () => {
  test('every role is in exactly one agent step, the gates follow their roles, and the checks are the team file\'s', () => {
    const agentRoles = FLOW.filter((s) => s.who.includes('agent')).flatMap((s) => s.roles ?? [])
    expect(agentRoles).toEqual(team.roles.map((r) => r.key))
    const gated = team.roles.filter((r) => r.gate === 'human').map((r) => r.key)
    expect(FLOW.filter((s) => s.key.startsWith('gate-')).map((s) => s.roles)).toEqual(gated.map((k) => [k]))
    const steps = (...keys: FlowKey[]) => keys.flatMap((k) => FLOW.find((s) => s.key === k)!.checks ?? []).sort()
    expect(steps('before', 'twin')).toEqual(team.checks.map((c) => c.name).sort())
    expect(FLOW.map((s) => s.n)).toEqual(['2', '3', '4', '5', '6', '7', '8', '9', '10', '11–14', '15', '16'])
    expect(FLOW.find((s) => s.key === 'gate-freeze')!.who).toEqual(['person', 'app'])
  })
})

describe('where a run is, and who acts next', () => {
  test('2 需求复核, then the 需求冻结 gate waits for the person; approved, trace.sh runs, then it holds or goes on', () => {
    const r = at('freeze')
    set(r, 'analyst', { status: 'running', gate: null })
    expect(flowOf(r)).toMatchObject({ current: 'analyst', now: '分析在复核需求' })
    set(r, 'analyst', { status: 'merged', gate: 'pending' })
    expect(flowOf(r).current).toBe('gate-freeze')
    expect(flowOf(r).now).toContain('需求冻结')
    set(r, 'analyst', { gate: 'approved' })
    r.freeze = { ...r.freeze!, approved: { by: 'alice', at: '2026-12-14T10:20:00Z' }, trace: 'pending' }
    expect(flowOf(r)).toMatchObject({ current: 'gate-freeze', now: 'app 在需求提交上跑 trace.sh' })
    r.freeze = { ...r.freeze!, trace: 'BLOCKED', trace_reasons: ['PUSH-RATED is to be set'] }
    expect(flowOf(r).now).toContain('BLOCKED（PUSH-RATED is to be set）')
    expect(states(r)['gate-freeze']).toBe('held')
    r.freeze = { ...r.freeze!, trace: 'PASS', trace_reasons: [] }
    expect(states(r)).toMatchObject({ 'gate-freeze': 'done', designer: 'current' })
  })

  test('6 测试先行 and 7 固件改动, and a failing check sends it back', () => {
    const r = started()
    set(r, 'tester', { status: 'running', kinds: ['work'] })
    expect(flowOf(r).current).toBe('tests-first')
    set(r, 'tester', { status: 'merged', tests_first: 'passed' })
    set(r, 'developer', { status: 'fixing', kinds: ['work', 'fix'] })
    Object.assign(r.tests, { at: r.started_at + 60, total: 8, passed: 7, failed: 1, round: 2 })
    expect(states(r)).toMatchObject({ 'tests-first': 'done', dev: 'current', before: 'failed' })
  })

  test('8 检查 and 9 孪生 are done apart: the twin checks are the last two', () => {
    const r = at('flash')
    set(r, 'reviewer', { status: 'waiting' })
    r.tests.cases = r.tests.cases.map((c) => (c.ac === 'twin' ? { ...c, status: 'blocked', verdict: 'BLOCKED' } : c))
    Object.assign(r.tests, { failed: 1, passed: 7 })
    expect(states(r)).toMatchObject({ before: 'done', twin: 'current' })
    Object.assign(r.tests, { held: { checks: ['twin'], why: 'twin.sh BLOCKED' } })
    expect(states(r).twin).toBe('held')
  })

  test('11–14 刷写: the flash waits at the operator console with its digest, never on the board', () => {
    const r = at('flash')
    expect(flowOf(r)).toMatchObject({ current: 'bench', now: '你：到操作台批准Flash the controller（摘要 c0ffee…）' })
    expect(states(r)).toMatchObject({ review: 'done', bench: 'current', rerun: 'todo' })
    r.bench!.state.pending = []
    expect(flowOf(r).now).toBe('刷写请求马上到操作台')
    Object.assign(r.bench!, { step: 'plan' })
    expect(flowOf(r).now).toBe('app 在签名、写清单')
    Object.assign(r.bench!, { step: 'flash', held: { step: 'flash', why: '刷写没做成（refused）：battery below 50 %', commands: [], at: 0 } })
    expect(flowOf(r).now).toContain('battery below 50 %')
    expect(states(r).bench).toBe('held')
  })

  test('15 独立重跑 and 16 签字', () => {
    const r = at('done')
    expect(flowOf(r).current).toBe('rerun')
    r.release = { ...r.release!, release: { verdict: 'PASS', summary: '', reasons: [] } }
    Object.assign(r, { sign_block: '' })
    expect(states(r)).toMatchObject({ rerun: 'done', signoff: 'current' })
    r.signoff = { by: 'alice', note: '', at: r.ended_at!, tests: '8/8' }
    expect(flowOf(r).current).toBeNull()
    expect(Object.values(states(r)).every((s) => s === 'done')).toBe(true)
  })

  test('a run that stopped, or a role that failed, marks where it ended', () => {
    const r = started()
    set(r, 'tester', { status: 'failed' })
    r.status = 'failed'
    expect(flowOf(r).current).toBe('tests-first')
    expect(states(r)['tests-first']).toBe('failed')
    set(r, 'tester', { status: 'running' })
    r.status = 'stopped'
    expect(states(r)['tests-first']).toBe('failed')
  })
})
