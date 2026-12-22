/**
 * 需求冻结 (D4 step 3, D5): the files the gate freezes with their SHA-256, what trace.sh's own rule still finds *to be
 * set* (the gate offers no approval while there is any), the record already there, and once a person approved on the
 * board, who and when, the record the app wrote or kept (checks/frozen.json) and trace.sh on the request commit. Read only: approving is the gate dialog's (Header.tsx FreezeFields); an agent can
 * propose the freeze, it cannot approve it or write the record.
 */
import type { FreezeView, RunDetail } from '../types'
import { t as tr } from '../i18n'

/** Who a freeze record says approved it (its approved.by and .at; '—' where it does not say). */
function approver(approved: unknown): { by: string; at: string } {
  const a = (approved && typeof approved === 'object' ? approved : {}) as { by?: unknown; at?: unknown }
  return { by: typeof a.by === 'string' && a.by ? a.by : '—', at: typeof a.at === 'string' && a.at ? a.at : '—' }
}

/** The files and their SHA-256 as the gate shows them (also inside the gate dialog). */
export function FreezeFiles({ freeze }: { freeze: FreezeView }) {
  return (
    <>
      {freeze.error && <p className="kt-error" role="alert">{freeze.error}</p>}
      <ul className="kt-freeze-files" data-testid="kt-freeze-files">
        {freeze.files.map((f) => (
          <li key={f.name}>
            <code>knowledge/{f.name}</code>{' '}
            {f.sha256 ? <code className="kt-bench-digest" title={f.sha256}>{f.sha256.slice(0, 16)}…</code> : <b className="kt-bad">{tr('board.Freeze.missing')}</b>}
          </li>
        ))}
      </ul>
      {freeze.to_be_set.length > 0 && (
        <div className="kt-warn" data-testid="kt-freeze-tbs">
          {tr('board.Freeze.tbs', { n: freeze.to_be_set.length })}
          <ul>{freeze.to_be_set.slice(0, 6).map((x) => <li key={x}><code>{x}</code></li>)}</ul>
        </div>
      )}
      {freeze.existing && !freeze.approved && (
        <p className="kt-dim" data-testid="kt-freeze-existing">
          {freeze.existing_holds ? tr('board.Freeze.existingHolds', approver(freeze.existing.approved)) : tr('board.Freeze.existingStale')}
        </p>
      )}
    </>
  )
}

export function FreezePanel({ run }: { run: RunDetail }) {
  const fr = run.freeze
  if (!fr || (!fr.files.length && !fr.approved)) return null
  const tone = fr.trace === 'PASS' ? 'kt-ok' : fr.trace && fr.trace !== 'pending' ? 'kt-bad' : ''
  return (
    <section className="kt-card kt-freeze" aria-label={tr('board.Freeze.title')} data-testid="kt-freeze">
      <header className="kt-card-head">
        <h2>{tr('board.Freeze.title')}</h2>
        <span className="kt-dim">{fr.approved ? tr('board.Freeze.approved', { by: fr.approved.by, at: fr.approved.at }) : tr('board.Freeze.waiting')}</span>
      </header>
      <FreezeFiles freeze={fr} />
      {fr.approved && (
        <p data-testid="kt-freeze-record">
          {tr(fr.kept ? 'board.Freeze.recordKept' : 'board.Freeze.record', { p0: fr.record, ...approver(fr.record_approved) })}{' '}
          <b className={tone}>{tr('board.Freeze.trace', { p0: fr.trace ?? '—' })}</b>
          {fr.trace_reasons.length > 0 && <span className="kt-dim"> · {fr.trace_reasons[0]}</span>}
        </p>
      )}
      <p className="kt-dim">{tr('board.Freeze.who')}</p>
    </section>
  )
}
