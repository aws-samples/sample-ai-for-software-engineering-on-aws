/**
 * The rb1 team's flow from the change request to sign-off (team/team-rb1.json, docs/kiro-crew-app.md D4, D5): the
 * steps, who acts at each (an agent role, a person, the app itself, the robot with its operator console), and, for a
 * run, where it is and who must do what next. Pure: no React. flow.test.ts keeps the role keys and check names in step
 * with the team file. The step numbers are D4's (step 1, the change request, is starting the run).
 */
import { evText, signBlock } from '../i18n/events'
import type { Lane, RunDetail } from '../types'
import { FINISHED, LIVE } from './format'
import { t as tr } from '../i18n'

export type Who = 'agent' | 'person' | 'app' | 'bench'
export const WHO_LABEL: Record<Who, string> = { agent: tr('board.flow.1'), person: tr('board.flow.2'), app: tr('board.flow.3'), bench: tr('board.flow.4') }

export type FlowKey = 'analyst' | 'gate-freeze' | 'designer' | 'gate-start' | 'tests-first' | 'dev' | 'before' | 'twin' | 'review' | 'bench' | 'rerun' | 'signoff'

export interface FlowStepDef {
  key: FlowKey
  n: string // its number in D4; '' for none
  title: string
  who: Who[]
  does: string
  roles?: string[] // the team file's roles that act here (a gate: the role whose gate it is)
  checks?: string[] // the team file's checks the app runs here
}

export const FLOW: FlowStepDef[] = [
  { key: 'analyst', n: '2', title: tr('board.flow.rb.analyst'), who: ['agent'], roles: ['analyst'], does: tr('board.flow.rb.analyst.does') },
  { key: 'gate-freeze', n: '3', title: tr('board.flow.rb.freeze'), who: ['person', 'app'], roles: ['analyst'], checks: ['trace'], does: tr('board.flow.rb.freeze.does') },
  { key: 'designer', n: '4', title: tr('board.flow.rb.designer'), who: ['agent'], roles: ['designer'], does: tr('board.flow.rb.designer.does') },
  { key: 'gate-start', n: '5', title: tr('board.flow.11'), who: ['person'], roles: ['designer'], does: tr('board.flow.12') },
  { key: 'tests-first', n: '6', title: tr('board.flow.13'), who: ['agent', 'app'], roles: ['tester'], does: tr('board.flow.rb.tests.does') },
  { key: 'dev', n: '7', title: tr('board.flow.rb.dev'), who: ['agent'], roles: ['developer'], does: tr('board.flow.rb.dev.does') },
  { key: 'before', n: '8', title: tr('board.flow.rb.checks'), who: ['app'], checks: ['build', 'static', 'unit', 'size', 'trace', 'sbom'], does: tr('board.flow.rb.checks.does') },
  { key: 'twin', n: '9', title: tr('board.flow.rb.twin'), who: ['app'], checks: ['fidelity', 'twin'], does: tr('board.flow.rb.twin.does') },
  { key: 'review', n: '10', title: tr('board.flow.19'), who: ['agent'], roles: ['reviewer'], does: tr('board.flow.rb.review.does') },
  { key: 'bench', n: '11–14', title: tr('board.flow.rb.bench'), who: ['app', 'person', 'bench'], does: tr('board.flow.rb.bench.does') },
  { key: 'rerun', n: '15', title: tr('board.flow.25'), who: ['app'], does: tr('board.flow.rb.rerun.does') },
  { key: 'signoff', n: '16', title: tr('board.flow.27'), who: ['person'], does: tr('board.flow.rb.signoff.does') },
]

export type StepState = 'todo' | 'current' | 'done' | 'failed' | 'held'

export interface Flow {
  steps: { def: FlowStepDef; state: StepState }[]
  current: FlowKey | null // null: signed off, every step done
  now: string // 现在：who must do what next
}

const TWIN_CHECKS = new Set(['fidelity', 'twin'])

/** Where *run* is in the flow, which steps are done, failed or held for a person, and what comes next. */
export function flowOf(run: RunDetail): Flow {
  const lane = (k: string): Lane | undefined => run.roles.find((l) => l.key === k)
  const busy = (l?: Lane) => !!l && (LIVE.has(l.status) || l.status === 'queued')
  const finished = (l?: Lane) => !l || l.status === 'skipped' || (FINISHED.has(l.status) && !busy(l))
  const gateOpen = (l?: Lane) => l?.gate === 'pending' || l?.gate === 'discussing'
  const lastKind = (l?: Lane) => (l && l.kinds.length ? l.kinds[l.kinds.length - 1] : '')
  const analyst = lane('analyst'), designer = lane('designer'), tester = lane('tester'), reviewer = lane('reviewer')
  const devs = ['developer'].map(lane).filter((l): l is Lane => !!l)
  const t = run.tests, bench = run.bench, rel = run.release, fr = run.freeze
  const step = bench?.step ?? null
  // the checks of step 8 can be done while the twin's still hold (held lists the checks that hold)
  const passed = (twin: boolean) => t.total > 0 && !t.running && !(t.held?.checks ?? []).some((n) => TWIN_CHECKS.has(n) === twin)
    && t.cases.filter((c) => TWIN_CHECKS.has(c.ac ?? '') === twin).every((c) => c.status === 'pass')
    && t.cases.some((c) => TWIN_CHECKS.has(c.ac ?? '') === twin)

  const done: Record<FlowKey, boolean> = {
    analyst: !busy(analyst) && (finished(analyst) || gateOpen(analyst) || analyst?.gate === 'approved'),
    'gate-freeze': !analyst || (analyst.gate === 'approved' && (!fr || fr.trace === 'PASS')),
    designer: !busy(designer) && (finished(designer) || gateOpen(designer) || designer?.gate === 'approved'),
    'gate-start': !designer || designer.gate === 'approved',
    'tests-first': finished(tester) && (tester?.tests_first === 'passed' || (tester?.tests_first == null && devs.some((l) => l.status !== 'waiting'))),
    dev: devs.every(finished),
    before: passed(false),
    twin: passed(true),
    review: finished(reviewer),
    bench: step === 'rerun' || step === 'done',
    rerun: step === 'done' && (!rel || rel.release.verdict === 'PASS'),
    signoff: !!run.signoff,
  }
  const at = FLOW.findIndex((s) => !done[s.key])
  if (at < 0) return { steps: FLOW.map((def) => ({ def, state: 'done' })), current: null, now: tr('board.flow.31', { p0: run.signoff?.by ?? tr('board.flow.releaseOwner') }) }
  const cur = FLOW[at].key
  const marks: Partial<Record<FlowKey, StepState>> = {}
  let state: StepState = 'current'
  let now = ''

  const freezeHeld = cur === 'gate-freeze' && fr && fr.trace && fr.trace !== 'PASS' && fr.trace !== 'pending'
  const held = ((cur === 'before' || cur === 'twin') && t.held) || (['bench', 'rerun', 'signoff'].includes(cur) && bench?.held) || (run.status === 'failed' && (t.held || bench?.held)) || null
  const failedLane = run.roles.find((l) => l.status === 'failed')
  const asking = run.roles.find((l) => l.status === 'awaiting_approval')
  const titles = (ls: Lane[]) => ls.map((l) => l.title).join(tr('board.flow.32'))
  if (freezeHeld) {
    state = 'held'
    now = tr('board.flow.rb.freezeHeld', { p0: fr.trace ?? '', p1: fr.trace_reasons[0] ?? '' })
  } else if (held) {
    state = 'held'
    now = tr('board.flow.33', { p0: evText({ text: held.why, ...('code' in held && held.code ? { code: held.code, params: held.params } : {}) }, run.roles) })
  } else if (run.status === 'stopped') {
    state = 'failed'
    now = tr('board.flow.34')
  } else if (failedLane) {
    state = 'failed'
    now = tr('board.flow.35', { p0: failedLane.title })
  } else if (asking) {
    now = tr('board.flow.36', { p0: asking.title })
  } else if (cur === 'analyst') {
    now = tr('board.flow.rb.analyst.now')
  } else if (cur === 'gate-freeze') {
    now = analyst?.gate === 'discussing' ? tr('board.flow.39') : fr?.trace === 'pending' ? tr('board.flow.rb.freezeTrace') : tr('board.flow.rb.freeze.now')
  } else if (cur === 'designer') {
    now = tr('board.flow.rb.designer.now')
  } else if (cur === 'gate-start') {
    now = designer?.gate === 'discussing' ? tr('board.flow.42') : tr('board.flow.43')
  } else if (cur === 'tests-first') {
    if (busy(tester) && tester?.tests_first === 'sent_back') now = tr('board.flow.44')
    else now = busy(tester) || !finished(tester) ? tr('board.flow.45') : tr('board.flow.46')
  } else if (cur === 'dev') {
    const working = devs.filter(busy)
    const fixing = working.filter((l) => lastKind(l) === 'fix')
    const reviewed = working.filter((l) => lastKind(l) === 'review')
    if (fixing.length) {
      marks.before = 'failed'
      now = tr('board.flow.47', { p0: titles(fixing), p1: Math.max(1, t.round || 0) })
    } else if (reviewed.length) {
      marks.review = 'failed'
      now = tr('board.flow.48', { p0: titles(reviewed) })
    } else now = working.length ? tr('board.flow.49', { p0: titles(working) }) : tr('board.flow.50')
  } else if (cur === 'before' || cur === 'twin') {
    now = t.running || t.at === null ? tr('board.flow.51', { p0: Math.max(1, t.round || 0) }) : tr('board.flow.52')
  } else if (cur === 'review') {
    now = tr('board.flow.53')
  } else if (cur === 'bench') {
    const req = bench?.state.pending?.find((r) => !r.expired && (r.action === step))
    if (req) now = tr('board.flow.rb.console', { p0: req.what || req.action, p1: req.digest.slice(0, 6) })
    else now = step === 'plan' ? tr('board.flow.rb.plan') : step === 'flash' ? tr('board.flow.rb.flash') : step === 'move' ? tr('board.flow.rb.move') : tr('board.flow.rb.bench.now')
  } else if (cur === 'rerun') {
    now = tr('board.flow.59')
  } else {
    now = run.sign_block ? tr('board.flow.60', { p0: signBlock(run) }) : tr('board.flow.61')
  }

  return {
    steps: FLOW.map((def, i) => ({ def, state: i < at ? marks[def.key] ?? 'done' : i === at ? state : marks[def.key] ?? 'todo' })),
    current: cur,
    now,
  }
}
