// Software Factory: the app's page in the Kiro Crew dashboard.
//
// A plain ES module with no build step. React, the app SDK and the icons come from the
// dashboard's own modules (window.__kirocrew_modules), so the app ships no third-party code.
// The default export is the page component the dashboard mounts.
//
// Tabs: Overview, Lines, Measures, Line definitions, Knowledge, Runs. Organization data is
// synthetic and every view of it says so; runs started from the Runs tab are real and their
// records are labelled Measured.

const React = window.__kirocrew_modules.react
const { useAppApi } = window.__kirocrew_modules['@kirocrew/app-sdk']
const h = React.createElement
const { useState, useEffect, useCallback, useRef } = React

const API = '/api/apps/software-factory'
const TABS = ['Overview', 'Lines', 'Measures', 'Line definitions', 'Knowledge', 'Runs']
const ROLE_LABEL = {
  product_owner: 'Product owner', engineers: 'Engineers', release_owner: 'Release owner',
  domain_expert: 'Domain expert', line_owner: 'Line owner',
}

// ----- small pieces --------------------------------------------------------------------------

const cls = {
  card: 'border border-border bg-card rounded-lg p-4',
  h2: 'text-sm font-semibold text-text-strong mb-2',
  muted: 'text-muted text-[12px]',
  btn: 'px-2.5 py-1 rounded-md border border-border text-[13px] cursor-pointer hover:border-border-strong disabled:opacity-50',
  primary: 'px-2.5 py-1 rounded-md border border-border text-[13px] cursor-pointer bg-accent text-white disabled:opacity-50',
  th: 'text-left text-muted font-medium py-1 pr-3',
  td: 'py-1 pr-3 align-top',
}

function Tag({ kind }) {
  const synthetic = kind === 'synthetic'
  return h('span', {
    className: 'ml-2 px-1.5 py-0.5 rounded text-[11px] font-semibold border ' +
      (synthetic ? 'border-amber-500 text-amber-600' : 'border-emerald-500 text-emerald-600'),
    title: synthetic ? 'Invented data from a fixed-seed generator' : 'Recorded from runs on this machine',
  }, synthetic ? 'Synthetic' : 'Measured')
}

const pct = v => (v === null || v === undefined ? '—' : `${Math.round(v * 100)}%`)
const num = (v, d = 1) => (v === null || v === undefined ? '—' : Number(v).toFixed(d))
const arrow = t => (t === 'up' ? ' ↑' : t === 'down' ? ' ↓' : t === 'flat' ? ' →' : '')

function Stat({ label, value, note, greyed }) {
  return h('div', { className: cls.card + (greyed ? ' opacity-50' : '') },
    h('div', { className: cls.muted }, label),
    h('div', { className: 'text-2xl font-bold text-text-strong tabular-nums' }, value),
    note ? h('div', { className: cls.muted }, note) : null)
}

function useJson(path, deps = []) {
  const api = useAppApi()
  const [state, set] = useState({ data: null, error: null })
  const load = useCallback(() => {
    api.get(API + path).then(data => set({ data, error: null })).catch(e => set({ data: null, error: e.message }))
  }, [path])
  useEffect(load, [load, ...deps])
  return [state.data, state.error, load]
}

function ErrorLine({ error }) {
  return error ? h('div', { className: 'text-red-600 text-[13px] my-2' }, error) : null
}

// A weekly line chart in plain SVG.
function WeeklyChart({ weekly, field, label }) {
  const w = 520, hgt = 120, pad = 24
  const pts = weekly.map((x, i) => [pad + i * ((w - 2 * pad) / Math.max(1, weekly.length - 1)), x[field]])
  const y = v => hgt - pad - (v || 0) * (hgt - 2 * pad)
  const d = pts.filter(p => p[1] !== null).map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)},${y(p[1]).toFixed(1)}`).join(' ')
  return h('svg', { viewBox: `0 0 ${w} ${hgt}`, className: 'w-full max-w-[560px]', role: 'img', 'aria-label': label },
    h('line', { x1: pad, x2: w - pad, y1: y(0.9), y2: y(0.9), stroke: 'currentColor', strokeOpacity: 0.15, strokeDasharray: '4 4' }),
    h('path', { d, fill: 'none', stroke: 'currentColor', strokeWidth: 2 }),
    pts.map((p, i) => p[1] === null ? null : h('circle', { key: i, cx: p[0], cy: y(p[1]), r: 2.5, fill: 'currentColor' })),
    h('text', { x: pad, y: 12, fontSize: 10, fill: 'currentColor', opacity: 0.6 }, `${label} by week (dashed line: 90%)`))
}

// ----- tabs ---------------------------------------------------------------------------------

function Overview({ go }) {
  const [status, err] = useJson('/status')
  const parts = [
    ['A line definition drives the work', 'Each production line has one short file: what it accepts, who decides where, which knowledge its agents read, and its limits.', 'Line definitions'],
    ['A judge checks every stage', 'Each stage is checked by a judge in a session of its own that cannot see the builder\'s conversation. The engine runs the tests itself.', 'Runs'],
    ['People decide at declared review points', 'The run stops and shows who it is waiting on. Anything else a person has to do is counted as an unplanned intervention.', 'Runs'],
    ['An approved correction becomes knowledge', 'The retro stage proposes an entry from a person\'s correction. A domain expert approves it, and the next run reads and cites it.', 'Knowledge'],
    ['Measures come from run records', 'Autonomy, human on the loop, knowledge use, cost, cycle time, throughput and rework, with the same definitions for every line.', 'Measures'],
  ]
  return h('div', { className: 'grid gap-3' },
    h('div', { className: cls.card },
      h('div', { className: cls.h2 }, 'What this sample shows'),
      h('p', { className: 'text-[13px]' },
        'AnyCompany Engineering runs its delivery as production lines. Organization views use a synthetic company ',
        h(Tag, { kind: 'synthetic' }), ' . The AnyCompany storefront line also runs for real on this machine ',
        h(Tag, { kind: 'measured' }), ' .')),
    h('div', { className: 'grid gap-3 grid-cols-[repeat(auto-fit,minmax(240px,1fr))]' },
      parts.map(([t, body, tab]) => h('div', { key: t, className: cls.card },
        h('div', { className: cls.h2 }, t),
        h('p', { className: 'text-[13px] mb-2' }, body),
        h('button', { className: cls.btn, onClick: () => go(tab) }, `See it: ${tab}`)))),
    h('div', { className: cls.card },
      h('div', { className: cls.h2 }, 'Guardrails in this sample'),
      h('ul', { className: 'list-disc pl-5 text-[13px]' },
        h('li', null, 'No agent has tools. The engine gives each step its files, and checks and applies the files a builder returns.'),
        h('li', null, 'The engine runs the tests itself, in Kiro Crew\'s sandbox, with the original tests restored. A judge never takes the builder\'s word for it.'),
        h('li', null, 'Approved knowledge and run records are read-only to agents. Only the app writes them.'),
        h('li', null, 'Release is always a review point. In this sample, release merges into a local example repository and tags it; nothing is deployed.'),
        h('li', null, 'In an organization, the models, MCP servers and tools agents may use are set centrally, for example with Kiro enterprise management. This sample does not configure that.'))),
    h(ErrorLine, { error: err }),
    status ? h('div', { className: cls.muted }, `Agent tasks: ${status.agent_tasks} · Example repository: ${status.example_repository} · Line definitions: ${status.valid_line_definitions} of ${status.line_definitions} valid`) : null)
}

function Lines() {
  const [org, err] = useJson('/org')
  if (!org) return h(ErrorLine, { error: err })
  return h('div', { className: 'grid gap-3' },
    h('div', { className: cls.card },
      h('div', { className: cls.h2 }, 'Station view', h(Tag, { kind: 'synthetic' })),
      h('p', { className: cls.muted + ' mb-2' }, 'Tasks at each stage of each line, and how many wait for a person. Lines and roles only, never people.'),
      h('div', { className: 'overflow-x-auto' },
        h('table', { className: 'text-[12px] w-full' },
          h('thead', null, h('tr', null, h('th', { className: cls.th }, 'Line'), h('th', { className: cls.th }, 'Team'),
            org.lines[0].stations.map(s => h('th', { key: s.stage, className: cls.th }, s.stage)))),
          h('tbody', null, org.lines.map(ln => h('tr', { key: ln.id, className: 'border-t border-border' },
            h('td', { className: cls.td }, ln.name, ln.has_yaml ? h('span', { className: cls.muted }, ' (YAML)') : null),
            h('td', { className: cls.td }, ln.team),
            ln.stations.map(s => h('td', { key: s.stage, className: cls.td + ' tabular-nums', title: s.waiting_on_role ? `waiting on ${ROLE_LABEL[s.waiting_on_role]}` : '' },
              s.tasks, s.waiting_on_person ? h('span', { className: 'text-fuchsia-600' }, ` · ${s.waiting_on_person} waiting ${s.oldest_wait_hours}h`) : null)))))))))
}

function MeasureCards({ m }) {
  const greyed = m.autonomy_greyed
  return h('div', { className: 'grid gap-3 grid-cols-[repeat(auto-fit,minmax(160px,1fr))]' },
    h(Stat, { label: 'Autonomy rate', value: pct(m.autonomy_rate) + (m.few_tasks ? '' : arrow(m.autonomy_trend)), greyed,
      note: greyed ? 'Greyed: run record coverage under 90%' : `n = ${m.released} released` }),
    h(Stat, { label: 'Run record coverage', value: pct(m.coverage), note: `${m.records_released} of ${m.released} released tasks` }),
    h(Stat, { label: 'Unplanned interventions per task', value: num(m.unplanned_per_task, 2) }),
    h(Stat, { label: 'Waiting for a person, hours per task', value: num(m.wait_hours_per_task) }),
    h(Stat, { label: 'Knowledge loaded / cited per task', value: `${num(m.knowledge_per_task.loaded)} / ${num(m.knowledge_per_task.cited)}` }),
    h(Stat, { label: 'Credits per task', value: num(m.credits_per_task) }),
    h(Stat, { label: 'Cycle time, median days', value: num(m.cycle_days_median) }),
    h(Stat, { label: 'Throughput per week', value: num(m.throughput_per_week) }),
    h(Stat, { label: 'Rework', value: pct(m.rework_rate) }))
}

function Measures() {
  const [org, err] = useJson('/org')
  const [measured] = useJson('/measured')
  const [view, setView] = useState('organization')
  if (!org) return h(ErrorLine, { error: err })
  const line = org.lines.find(l => l.id === view)
  const team = org.teams.find(t => t.team === view)
  const m = view === 'organization' ? org.organization : line ? line.measures : team.measures
  return h('div', { className: 'grid gap-3' },
    h('div', { className: 'flex items-center gap-2 flex-wrap' },
      h('label', { className: cls.muted, htmlFor: 'sf-view' }, 'View'),
      h('select', { id: 'sf-view', className: 'border border-border rounded px-2 py-1 bg-card text-[13px]', value: view, onChange: e => setView(e.target.value) },
        h('option', { value: 'organization' }, 'Organization'),
        org.teams.map(t => h('option', { key: t.team, value: t.team }, `Team: ${t.team}`)),
        org.lines.map(l => h('option', { key: l.id, value: l.id }, `Line: ${l.name}`))),
      h(Tag, { kind: 'synthetic' }),
      h('span', { className: cls.muted }, `${org.weeks} weeks from ${org.first_week}, seed ${org.seed}`)),
    h(MeasureCards, { m }),
    m.weekly ? h('div', { className: cls.card }, h(WeeklyChart, { weekly: m.weekly, field: 'autonomy_rate', label: 'Autonomy rate' })) : null,
    m.few_tasks ? h('div', { className: cls.muted }, 'Fewer than 10 tasks in a recent week: numbers only, no trend arrows.') : null,
    h('div', { className: cls.card },
      h('div', { className: cls.h2 }, 'By task type', h(Tag, { kind: 'synthetic' })),
      h('table', { className: 'text-[12px]' },
        h('thead', null, h('tr', null, ['Type', 'Released', 'Autonomy', 'Unplanned / task', 'Cycle days'].map(x => h('th', { key: x, className: cls.th }, x)))),
        h('tbody', null, Object.entries(org.by_task_type).map(([tt, x]) => h('tr', { key: tt },
          h('td', { className: cls.td }, tt), h('td', { className: cls.td }, x.released), h('td', { className: cls.td }, pct(x.autonomy_rate)),
          h('td', { className: cls.td }, num(x.unplanned_per_task, 2)), h('td', { className: cls.td }, num(x.cycle_days_median))))))),
    h('div', { className: cls.card },
      h('div', { className: cls.h2 }, 'Runs on this machine', h(Tag, { kind: 'measured' })),
      measured && measured.count
        ? h('table', { className: 'text-[12px]' },
            h('thead', null, h('tr', null, ['Run', 'Task', 'End state', 'Unplanned', 'Loaded', 'Cited', 'Proposed', 'Credits'].map(x => h('th', { key: x, className: cls.th }, x)))),
            h('tbody', null, measured.records.map(r => h('tr', { key: r.run_id },
              h('td', { className: cls.td }, r.run_id), h('td', { className: cls.td }, r.task_id), h('td', { className: cls.td }, r.end_state),
              h('td', { className: cls.td }, r.human_actions.filter(a => a.kind === 'unplanned').length),
              h('td', { className: cls.td }, r.knowledge.loaded.join(', ')), h('td', { className: cls.td }, r.knowledge.cited.join(', ') || '—'),
              h('td', { className: cls.td }, r.knowledge.proposed.join(', ') || '—'), h('td', { className: cls.td }, num(r.cost.credits, 2))))))
        : h('div', { className: cls.muted }, 'No runs yet. Start one on the Runs tab.')))
}

function LineDefinitions() {
  const [data, err] = useJson('/lines')
  const [open, setOpen] = useState(null)
  if (!data) return h(ErrorLine, { error: err })
  return h('div', { className: 'grid gap-3' }, data.lines.map(ln => h('div', { key: ln.id, className: cls.card },
    h('div', { className: 'flex items-center justify-between' },
      h('div', { className: cls.h2 }, ln.name, h('span', { className: cls.muted }, ` · ${ln.file}`)),
      h('span', { className: ln.valid ? 'text-emerald-600 text-[12px]' : 'text-red-600 text-[12px]' }, ln.valid ? 'Valid' : 'Not valid: runs cannot start')),
    h('p', { className: 'text-[13px] mb-2' }, ln.description),
    h('div', { className: 'grid gap-2 grid-cols-[repeat(auto-fit,minmax(220px,1fr))] text-[12px]' },
      h('div', null, h('div', { className: cls.muted }, 'Owners by role'),
        Object.entries(ln.owners).map(([k, v]) => h('div', { key: k }, `${ROLE_LABEL[k] || k}: ${Array.isArray(v) ? v.join(', ') : v}`))),
      h('div', null, h('div', { className: cls.muted }, 'Review points'),
        Object.entries(ln.review_points).map(([k, v]) => h('div', { key: k }, `${k}: ${ROLE_LABEL[v.decided_by] || v.decided_by}`)),
        h('div', { className: cls.muted + ' mt-1' }, `End state: ${ln.end_state}`)),
      h('div', null, h('div', { className: cls.muted }, 'Always asks a person'),
        (ln.guardrails.always_ask || []).map(a => h('div', { key: a }, a)),
        h('div', { className: cls.muted + ' mt-1' }, `Policy profile: ${ln.guardrails.policy_profile}`))),
    h('div', { className: 'mt-2 text-[12px]' }, h('div', { className: cls.muted }, 'Validation'),
      ln.checks.map(c => h('div', { key: c.rule }, `${c.ok ? '✓' : '✗'} Rule ${c.rule}: ${c.title}${c.detail ? ` (${c.detail})` : ''}`))),
    h('button', { className: cls.btn + ' mt-2', onClick: () => setOpen(open === ln.id ? null : ln.id), 'aria-expanded': open === ln.id }, open === ln.id ? 'Hide YAML' : 'Show YAML'),
    open === ln.id ? h('pre', { className: 'mt-2 text-[11px] overflow-auto max-h-[360px] p-2 border border-border rounded' }, ln.yaml) : null)))
}

function Knowledge() {
  const api = useAppApi()
  const [data, err, reload] = useJson('/knowledge')
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState('')
  const decide = (id, decision) => {
    setBusy(id)
    api.post(`${API}/knowledge/${id}/decision`, { decision, role: 'domain_expert' })
      .then(() => { setMsg(`${id} ${decision === 'approve' ? 'approved: the next run reads it' : 'rejected'}`); reload() })
      .catch(e => setMsg(e.message)).finally(() => setBusy(''))
  }
  if (!data) return h(ErrorLine, { error: err })
  const entry = (e, actions) => h('div', { key: e.id, className: 'border-t border-border py-2 text-[13px]' },
    h('div', null, h('b', null, e.id), ' ', e.title, e.source_run ? h('span', { className: cls.muted }, ` · written back from ${e.source_run}`) : null),
    h('div', { className: 'whitespace-pre-wrap' }, e.rule),
    e.source_correction ? h('div', { className: cls.muted }, `From the correction: "${e.source_correction}"`) : null,
    e.measured_runs ? h('div', { className: cls.muted }, `Runs on this machine: loaded ${e.measured_runs.loaded}, cited ${e.measured_runs.cited}`) : null,
    actions)
  return h('div', { className: 'grid gap-3' },
    h('div', { className: cls.card },
      h('div', { className: cls.h2 }, 'New this period: waiting for the domain expert'),
      data.proposed.length ? data.proposed.map(e => entry(e, h('div', { className: 'flex gap-2 mt-1' },
        h('button', { className: cls.primary, disabled: !!busy, onClick: () => decide(e.id, 'approve') }, 'Approve as domain expert'),
        h('button', { className: cls.btn, disabled: !!busy, onClick: () => decide(e.id, 'reject') }, 'Reject'))))
        : h('div', { className: cls.muted }, 'Nothing waiting. A run\'s retro stage proposes entries here.'),
      msg ? h('div', { className: 'text-[12px] mt-2', role: 'status' }, msg) : null),
    h('div', { className: cls.card }, h('div', { className: cls.h2 }, `Approved knowledge (${data.approved.length})`), data.approved.map(e => entry(e))),
    h('div', { className: 'grid gap-3 grid-cols-[repeat(auto-fit,minmax(260px,1fr))]' },
      h('div', { className: cls.card }, h('div', { className: cls.h2 }, 'Most used', h(Tag, { kind: 'synthetic' })),
        data.synthetic_tables.most_used.map(x => h('div', { key: x.id, className: 'text-[12px]' }, `${x.id}: loaded by ${x.runs} runs`))),
      h('div', { className: cls.card }, h('div', { className: cls.h2 }, 'To review', h(Tag, { kind: 'synthetic' })),
        h('div', { className: cls.muted }, 'Cited by runs that later had an unplanned intervention or rework.'),
        data.synthetic_tables.to_review.map(x => h('div', { key: x.id, className: 'text-[12px]' }, `${x.id}: ${x.runs_with_intervention_or_rework} runs`)))),
    data.retired.length ? h('div', { className: cls.card }, h('div', { className: cls.h2 }, 'Rejected or retired'), data.retired.map(e => entry(e))) : null)
}

function RunDetail({ run, tasks, onDecided }) {
  const api = useAppApi()
  const task = tasks.find(t => t.key === run.task_key) || {}
  const w = run.waiting_on
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const lastWait = useRef('')
  useEffect(() => {
    const key = w ? `${run.id}:${w.since}` : ''
    if (key && key !== lastWait.current) {
      lastWait.current = key
      setNote(w.kind === 'review_point' ? (task.suggested_release_note || '') : '')
    }
  }, [w && w.since])
  const decide = decision => {
    setBusy(true)
    api.post(`${API}/runs/${run.id}/decision`, { decision, role: w.role, note })
      .then(() => { setMsg(''); onDecided() }).catch(e => setMsg(e.message)).finally(() => setBusy(false))
  }
  return h('div', { className: cls.card },
    h('div', { className: cls.h2 }, `${run.task_id}: ${run.title}`, h(Tag, { kind: 'measured' })),
    h('div', { className: cls.muted }, `${run.id} · line ${run.line_name} · ${run.state}${run.release ? ` · released ${run.release.commit} (${run.release.tag})` : ''}`),
    h('div', { className: 'flex gap-1 my-2 flex-wrap' }, run.plan.map(p => {
      const done = run.stages.some(s => s.name === p.name && ['passed', 'done'].includes(s.status)) && run.current !== p.name
      const now = run.current === p.name
      return h('span', { key: p.name, className: 'px-2 py-0.5 rounded border text-[12px] ' + (now ? 'border-blue-500 text-blue-600' : done ? 'border-emerald-500 text-emerald-600' : 'border-border text-muted') },
        p.name, p.judge ? ` · ${p.judge}` : '', p.review_point ? ` · review point` : '')
    })),
    w ? h('div', { className: 'border border-fuchsia-500 rounded p-3 my-2' },
      h('div', { className: 'text-[13px] font-semibold' }, `Waiting on: ${ROLE_LABEL[w.role] || w.role}`, w.kind === 'review_point' ? ` (${w.review_point} review point)` : ' (stopped: needs a person)'),
      w.reason ? h('div', { className: 'text-[12px]' }, w.reason) : null,
      h('label', { className: cls.muted, htmlFor: `note-${run.id}` }, 'Note (a correction here is what the retro stage learns from)'),
      h('textarea', { id: `note-${run.id}`, className: 'w-full border border-border rounded p-2 text-[13px] bg-card', rows: 3, value: note, onChange: e => setNote(e.target.value) }),
      h('div', { className: 'flex gap-2 mt-1' },
        w.kind === 'review_point'
          ? [h('button', { key: 'a', className: cls.primary, disabled: busy, onClick: () => decide('approve') }, `Approve as ${ROLE_LABEL[w.role] || w.role}`),
             h('button', { key: 's', className: cls.btn, disabled: busy || !note.trim(), onClick: () => decide('send_back') }, 'Send back with this note')]
          : [h('button', { key: 'r', className: cls.primary, disabled: busy, onClick: () => decide('retry') }, 'Retry the stage'),
             h('button', { key: 'x', className: cls.btn, disabled: busy, onClick: () => decide('stop') }, 'Stop the run')]),
      msg ? h('div', { className: 'text-red-600 text-[12px]', role: 'status' }, msg) : null) : null,
    h('table', { className: 'text-[12px] w-full' },
      h('thead', null, h('tr', null, ['Stage', 'Step', 'Try', 'Status', 'Credits', 'Result'].map(x => h('th', { key: x, className: cls.th }, x)))),
      h('tbody', null, run.stages.map((s, i) => h('tr', { key: i, className: 'border-t border-border' },
        h('td', { className: cls.td }, s.name),
        h('td', { className: cls.td }, s.kind === 'judge' ? s.judge : s.kind === 'agent' ? s.agent : s.kind === 'check' ? 'engine tests' : 'review point'),
        h('td', { className: cls.td }, s.attempt), h('td', { className: cls.td }, s.status), h('td', { className: cls.td }, num(s.credits, 2)),
        h('td', { className: cls.td + ' whitespace-pre-wrap' },
          s.verdict ? [h('div', { key: 'v' }, `${s.verdict.result}: ${s.verdict.criteria.map(c => `${c.id} ${c.met ? '✓' : '✗'}`).join(' ')}`),
            s.verdict.knowledge_cited.length ? h('div', { key: 'k', className: 'text-emerald-600' }, `cites ${s.verdict.knowledge_cited.join(', ')}`) : null,
            s.verdict.feedback ? h('div', { key: 'f', className: cls.muted }, s.verdict.feedback) : null] : s.summary))))),
    h('div', { className: 'text-[12px] mt-2' },
      `Knowledge loaded: ${run.knowledge.loaded.join(', ') || '—'} · cited by judges: ${run.knowledge.cited.join(', ') || '—'} · proposed: ${run.knowledge.proposed.join(', ') || '—'}`),
    run.knowledge.proposed.length ? h('div', { className: 'text-[12px] text-fuchsia-600' }, 'A proposed entry is waiting for the domain expert on the Knowledge tab.') : null)
}

function Runs() {
  const api = useAppApi()
  const [tasksData] = useJson('/tasks')
  const [tick, setTick] = useState(0)
  const [runsData, err, reload] = useJson('/runs', [tick])
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const anyRunning = runsData && runsData.runs.some(r => r.state === 'running')
  useEffect(() => {
    if (!anyRunning) return undefined
    const t = setInterval(() => setTick(x => x + 1), 3000)
    return () => clearInterval(t)
  }, [anyRunning])
  const start = key => {
    setBusy(true)
    api.post(`${API}/runs`, { task: key }).then(() => { setMsg(''); reload() }).catch(e => setMsg(e.message)).finally(() => setBusy(false))
  }
  const tasks = tasksData ? tasksData.tasks : []
  return h('div', { className: 'grid gap-3' },
    h('div', { className: cls.card },
      h('div', { className: cls.h2 }, 'Example tasks for the AnyCompany storefront line'),
      tasks.map(t => h('div', { key: t.key, className: 'flex items-center justify-between gap-2 border-t border-border py-2' },
        h('div', { className: 'text-[13px]' }, h('b', null, `${t.id} `), t.title, h('div', { className: cls.muted }, t.body)),
        h('button', { className: cls.primary, disabled: busy, onClick: () => start(t.key) }, 'Run'))),
      h('div', { className: cls.muted + ' mt-1' }, 'Run STO-T101 first. Its release note becomes a knowledge entry once the domain expert approves it; STO-T102 then depends on that entry.'),
      msg ? h('div', { className: 'text-red-600 text-[12px]', role: 'status' }, msg) : null),
    h(ErrorLine, { error: err }),
    runsData ? runsData.runs.map(r => h(RunDetail, { key: r.id, run: r, tasks, onDecided: reload })) : null)
}

export default function SoftwareFactory() {
  const [tab, setTab] = useState('Overview')
  const page = { Overview: h(Overview, { go: setTab }), Lines: h(Lines), Measures: h(Measures), 'Line definitions': h(LineDefinitions), Knowledge: h(Knowledge), Runs: h(Runs) }[tab]
  return h('div', { className: 'px-6 pt-4 pb-8' },
    h('div', { className: 'text-2xl font-bold tracking-tight text-text-strong' }, 'Software Factory'),
    h('div', { className: cls.muted + ' mb-3' }, 'AnyCompany Engineering · every company, team and task here is invented'),
    h('div', { role: 'tablist', className: 'flex gap-1 mb-3 flex-wrap' }, TABS.map(t => h('button', {
      key: t, role: 'tab', 'aria-selected': tab === t,
      className: 'px-3 py-1 rounded-md text-[13px] cursor-pointer border ' + (tab === t ? 'border-border-strong text-text-strong' : 'border-transparent text-muted'),
      onClick: () => setTab(t),
    }, t))),
    h('div', { role: 'tabpanel' }, page))
}
