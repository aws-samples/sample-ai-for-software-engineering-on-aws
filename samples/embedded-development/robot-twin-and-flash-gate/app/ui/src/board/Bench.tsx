/**
 * 机器人: the robot's steps of a run (D4 steps 11–15), read only: the flash plan (the image signed, with which key), the
 * flash and its trial start, the test move, the rerun; what holds a step for a person with the commands they run; the
 * emulated board, the robot's inputs and the motion switch; each request waiting at the operator console with its
 * digest and the console command that decides it; what an agent's shell can do around these gates on one machine (D8);
 * and the end of the action record.
 *
 * The board approves nothing here: flashes, test moves and recoveries are approved at the operator console only
 * (bench/console.py, D5). There is no 批准 or 拒绝 button in this file, and no call to a decide route.
 */
import { evText, person } from '../i18n/events'
import { useState } from 'react'
import type { BenchView, RobotRequest } from '../types'
import { t as tr } from '../i18n'

/** A command with the scenario folder's absolute path cut (bench/…, reference-project/…, checks/…); the full one is
 * what gets copied. */
export const shortCmd = (cmd: string) => cmd.replace(/(?:\/[^\s/]+)+\/((?:bench|reference-project|checks)\/)/g, '$1')

function useCopy(): [string, (text: string) => void] {
  const [msg, setMsg] = useState('')
  const copy = (text: string) => {
    const fail = () => setMsg(tr('board.Bench.12'))
    if (!navigator.clipboard) return fail()
    navigator.clipboard.writeText(text).then(() => setMsg(tr('board.Bench.13')), fail)
  }
  return [msg, copy]
}

/** One command, shortened, with 复制命令 (the full command). */
export function Cmd({ cmd }: { cmd: string }) {
  const [msg, copy] = useCopy()
  return (
    <span className="kt-cli" data-testid="kt-cli">
      <code className="kt-ready-cmd" title={cmd}>{shortCmd(cmd)}</code>
      <button type="button" className="kt-btn is-small" onClick={() => copy(cmd)}>{tr('board.Bench.14')}</button>
      {msg && <small className="kt-dim" role="status">{msg}</small>}
    </span>
  )
}

/** A digest: its first 12 characters, the full one in the title and copied. */
export function Digest({ digest }: { digest: string }) {
  const [msg, copy] = useCopy()
  return (
    <span data-testid="kt-digest">
      <code className="kt-bench-digest" title={digest}>{digest.slice(0, 12)}</code>{' '}
      <button type="button" className="kt-btn is-small" onClick={() => copy(digest)} title={tr('board.Bench.15')}>{tr('board.Bench.16')}</button>
      {msg && <small className="kt-dim" role="status">{msg}</small>}
    </span>
  )
}

const STEP: Record<string, string> = {
  plan: tr('board.Robot.step.plan'),
  flash: tr('board.Robot.step.flash'),
  move: tr('board.Robot.step.move'),
  rerun: tr('board.Robot.step.rerun'),
  done: tr('board.Robot.step.done'),
}
const TARGET: Record<string, string> = { known: tr('board.Bench.23'), off: tr('board.Bench.24'), busy: tr('board.Bench.25'), unknown: tr('board.Bench.26') }
const ACTION_SHOWN = 8
/** What an agent's shell can do on one machine (D8), in the design page's order. */
const TRUST = ['key', 'bench', 'results', 'frozen', 'rehearsal']

const str = (x: unknown) => (x === null || x === undefined ? '' : String(x))
const yes = (x: unknown) => (x ? tr('board.Robot.yes') : tr('board.Robot.no'))

/** One line of the action record (bench/lib/robotstate.py: event and its fields). */
export function actionLine(a: Record<string, unknown>): string {
  const ev = str(a.event)
  const who = a.by ? tr('board.Bench.27', { p0: person(str(a.by)) }) : ''
  switch (ev) {
    case 'request':
      return tr('board.Bench.28', { p0: str(a.action), p1: str(a.digest).slice(0, 12), p2: person(str(a.requested_by)) })
    case 'decision':
      return `${a.verdict === 'approved' ? tr('board.Robot.approved') : tr('board.Robot.refused')} ${str(a.action)} ${str(a.digest).slice(0, 12)}${who}${a.reason ? tr('board.Bench.30', { p0: str(a.reason) }) : ''}`
    case 'flash':
    case 'move':
    case 'recover':
      return tr('board.Robot.result', { p0: ev, p1: str(a.result), p2: a.trial ? tr('common.detail', { p0: str(a.trial) }) : a.why ? tr('common.detail', { p0: str(a.why) }) : '' })
    case 'gate':
      return tr('board.Bench.32', { p0: str(a.action), p1: a.passed ? tr('board.Bench.passed') : tr('board.Bench.notPassed'), p2: a.why ? tr('common.detail', { p0: str(a.why) }) : '' })
    case 'robot':
      return tr('board.Robot.inputs', { p0: who })
    case 'target':
      return tr('board.Bench.34', { p0: str(a.state), p1: a.why ? tr('common.detail', { p0: str(a.why) }) : '' })
    case 'reconcile':
      return tr('board.Bench.35', { p0: who })
    default:
      return ev || JSON.stringify(a)
  }
}

/** The requests waiting at the operator console, each with the console command that decides it. */
function Waiting({ pending, testid }: { pending: RobotRequest[]; testid: string }) {
  const waiting = pending.filter((r) => !r.expired)
  const timedOut = pending.filter((r) => r.expired)
  return (
    <div className="kt-bench-pending" data-testid={testid}>
      <b>{tr('board.Bench.50')}</b> <span className="kt-dim">{tr('board.Robot.consoleOnly')}</span>
      {waiting.length === 0 ? <p className="kt-dim">{tr('board.Bench.51')}</p> : (
        <ul>
          {waiting.map((r) => (
            <li key={r.id}>
              <span><b>{r.what || r.action}</b> · <code>{r.id}</code> · {person(String(r.requested_by ?? ''))}</span>
              <span>{tr('board.Robot.digest')} <Digest digest={r.digest} /></span>
              {r.left_s > 0 && <span className="kt-dim">{tr('board.Bench.left', { s: r.left_s })}</span>}
              {r.command && <Cmd cmd={r.command} />}
            </li>
          ))}
        </ul>
      )}
      {timedOut.length > 0 && (
        <p className="kt-dim" data-testid="kt-bench-expired">
          {tr('board.Bench.expired', { n: timedOut.length, ids: timedOut.map((r) => r.id).join(tr('common.sep')) })}
        </p>
      )}
    </div>
  )
}

/** *live*: on an ended run, the requests waiting at the console now (shown under 台架现在). */
export function BenchPanel({ bench, live, onRetry }: {
  bench: BenchView; live?: RobotRequest[]; onRetry?: () => Promise<void>
}) {
  const st = bench.state
  const robot = st.robot ?? {}
  const image = (robot.image ?? null) as Record<string, unknown> | null
  const target = str(st.target?.state)
  const actions = st.actions ?? []
  const recent = actions.slice(-ACTION_SHOWN).reverse()
  const plan = bench.plan
  const flash = bench.flash
  return (
    <section className="kt-card kt-bench" aria-label={tr('board.Robot.title')} data-testid="kt-bench">
      <header className="kt-card-head">
        <h2>{tr('board.Robot.title')}</h2>
        <span className="kt-dim" data-testid="kt-bench-step">
          {bench.step ? `${STEP[bench.step] ?? bench.step}${bench.running ? tr('board.Bench.37') : ''}` : tr('board.Robot.before')}
        </span>
      </header>
      {bench.held && (
        <div className="kt-bench-held" role="status" data-testid="kt-bench-held">
          <b>{tr('board.Bench.39')}</b>{evText({ text: bench.held.why, code: bench.held.code, params: bench.held.params })}
          {bench.held.commands.length > 0 && (
            <ul>
              {bench.held.commands.map((c) => <li key={c}><Cmd cmd={c} /></li>)}
            </ul>
          )}
          <span className="kt-dim">{tr('board.Bench.40')}{STEP[bench.held.step] ?? bench.held.step}{tr('board.Bench.41')}</span>
          {onRetry && <span><button type="button" className="kt-btn is-solid is-primary" onClick={() => void onRetry()}>{tr('board.Bench.42')}{STEP[bench.held.step] ?? bench.held.step}{tr('board.Bench.43')}</button></span>}
        </div>
      )}
      {plan && (
        <p className="kt-bench-plan" data-testid="kt-bench-plan">
          <b>{tr('board.Robot.plan', { p0: plan.sequence })}</b> {tr('board.Robot.payload')} <Digest digest={plan.payload_digest} />{' '}
          {tr('board.Robot.build')} <Digest digest={plan.build_digest} />
          <br /><span className="kt-warn" data-testid="kt-bench-signed">{tr('board.Robot.signed', { p0: plan.signed_with })}</span>
        </p>
      )}
      {flash && (
        <p data-testid="kt-bench-flash">
          <b className={flash.result === 'confirmed' ? 'kt-ok' : 'kt-bad'}>{tr('board.Robot.trial', { p0: str(flash.result) })}</b>
          {flash.trial ? <span className="kt-dim"> · {str(flash.trial)}</span> : null}
        </p>
      )}
      <dl className="kt-bench-grid">
        <div>
          <dt>{tr('board.Robot.board')}</dt>
          <dd className={target === 'known' ? 'kt-ok' : target === 'unknown' ? 'kt-bad' : ''}>
            {st.present ? (TARGET[target] ?? target) : tr('board.Robot.noState', { p0: str(st.dir) })}
            {st.target?.why ? <span className="kt-dim"> · {str(st.target.why)}</span> : null}
          </dd>
        </div>
        <div>
          <dt>{tr('board.Robot.robot')}</dt>
          <dd data-testid="kt-bench-robot">
            {st.present ? tr('board.Robot.inputsNow', {
              v: str(robot.voltage_v) || '—', stand: yes(robot.on_stand), person: yes(robot.person_present),
              moving: yes(robot.moving), motion: yes(robot.motion_switch),
            }) : '—'}
          </dd>
        </div>
        <div>
          <dt>{tr('board.Robot.image')}</dt>
          <dd>{image ? tr('board.Robot.imageNow', { p0: str(image.sequence), p1: str(image.build_digest).slice(0, 12), p2: yes(image.confirmed) }) : '—'}</dd>
        </div>
      </dl>
      <Waiting pending={st.pending ?? []} testid="kt-bench-pending" />
      <details className="kt-ready-cli">
        <summary>{tr('board.Robot.openConsole')}</summary>
        <Cmd cmd={bench.console} />
      </details>
      <div className="kt-bench-trust" data-testid="kt-bench-trust">
        <b className="kt-warn">{tr('board.Robot.trust.title')}</b>
        <p className="kt-dim">{tr('board.Robot.trust.intro')}</p>
        <ul className="kt-dim">
          {TRUST.map((k) => <li key={k}>{tr(`board.Robot.trust.${k}`)}</li>)}
        </ul>
        <p>{tr('board.Robot.trust.boundary')}</p>
      </div>
      {live && (
        <div data-testid="kt-bench-live">
          <b>{tr('board.Bench.live')}</b> <span className="kt-dim">{tr('board.Bench.liveNote')}</span>
          <Waiting pending={live} testid="kt-bench-live-pending" />
        </div>
      )}
      <div className="kt-bench-record">
        <b>{tr('board.Bench.recent', { n: Math.min(ACTION_SHOWN, actions.length) })}</b>
        {recent.length === 0 ? <p className="kt-dim">{tr('board.Bench.emptyRecord', { dir: str(st.dir) })}</p> : (
          <ol data-testid="kt-bench-record">
            {recent.map((a, i) => (
              <li key={`${str(a.at)}-${i}`}>
                <span className="kt-dim kt-mono">{str(a.at).replace('T', ' ').replace(/(\.\d+)?Z$/, '')}</span> {actionLine(a)}
              </li>
            ))}
          </ol>
        )}
      </div>
    </section>
  )
}
