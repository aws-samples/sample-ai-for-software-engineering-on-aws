/**
 * Board fixtures for the tests and the standalone preview, all derived from the realistic mid-run
 * snapshot board-running.json:
 *
 * - runningBoard: the snapshot as is (architect/designer/tester merged, backend on fix round 2,
 *   frontend running with a violation and a merge conflict, ops done, reviewer waiting, tests 6/12);
 * - scenario(): the same run played forward, one snapshot per poll (tool calls, backend's fix merged
 *   and tests flipping green, frontend undoing its violation, ops merged, a bounce, frontend's second
 *   round, 12/12, the handoffs to the reviewer, the review, done); finishedBoard is its last step;
 * - startedBoard (just started), troubleBoard (stalled, awaiting approval, queued), failedBoard
 *   (frontend failed after two fix rounds), emptyBoard (no runs), multiRunBoard (three runs);
 * - robotBoard: the rb1 team (team-rb1.json) at its 需求冻结 gate, with a flash waiting at the operator console
 *   (the check wall green, the plan signed with the bench's test key), or ended after the rerun (held: no evidence page);
 * - readinessOf: GET /readiness on a Mac with the build image but no twin image or bench state yet;
 * - knowledgeOf, knowledgeTextOf: GET /knowledge and /knowledge/file; backlogOf: GET /backlog; teamOf: GET /team;
 *   flowOf: GET /runs/<id>/flow (交付详情) of the rb1 run that ended after the rerun;
 * - auditOf: GET /runs/<id>/audit of that run; benchAuditOf: GET /audit/bench (a flash no run made, approved at the console).
 */
import raw from './fixtures/board-running.json'
import type { AuditActor, AuditEntry, AuditTrail, BacklogIndex, Board, EventData, FileChange, KnowledgeDoc, KnowledgeIndex, KnowledgeText, Lane, Readiness, RunDetail, ScoreRun, Scorecard, TeamEvent, TeamPreview, RunFlow, FlowResult, FlowSegment, Msg, MsgParams, TeamEventKind, TestCase } from '../types'

export const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T

export function runningBoard(): Board {
  return clone(raw) as unknown as Board
}

export function emptyBoard(at: number = raw.at): Board {
  return { at, runs: [], run: null }
}

const LIVE_STATUSES = new Set(['running', 'fixing', 'stalled', 'awaiting_approval'])

export function lane(b: Board, key: string): Lane {
  const l = b.run?.roles.find((r) => r.key === key)
  if (!l) throw new Error(`no lane ${key}`)
  return l
}

export function caseOf(b: Board, id: string): TestCase {
  const c = b.run?.tests.cases.find((x) => x.id === id || x.ac === id)
  if (!c) throw new Error(`no test case ${id}`)
  return c
}

/** Recount passed / failed / total from the cases. */
export function recount(b: Board): Board {
  const t = b.run!.tests
  t.passed = t.cases.filter((c) => c.status === 'pass').length
  t.failed = t.cases.filter((c) => c.status === 'fail').length
  t.total = t.cases.length
  return b
}

/** One case to *status* (an id like `api-signup.test.js#AC-6`, or just `AC-6`). */
export function setCase(b: Board, id: string, status: TestCase['status'], message: string | null = null): Board {
  const c = caseOf(b, id)
  c.status = status
  c.message = status === 'fail' ? (message ?? c.message ?? 'failed') : null
  return recount(b)
}

/** Append an event (next seq, at the snapshot's time unless given). */
export function withEvent(b: Board, e: Partial<TeamEvent> & { kind: TeamEventKind }): Board {
  const r = b.run!
  const seq = r.events.reduce((m, x) => Math.max(m, x.seq), 0) + 1
  r.events.push({ seq, at: e.at ?? b.at, kind: e.kind, role: e.role ?? null, text: e.text ?? e.kind, code: e.code ?? null, params: e.params ?? null, from: e.from ?? null, to: e.to ?? null, data: e.data ?? null })
  return b
}

/** Move every timestamp in the board by *dt* seconds. */
export function shiftTimes(b: Board, dt: number): Board {
  const s = (v: number | null) => (v === null ? null : v + dt)
  b.at += dt
  for (const c of b.runs) {
    c.started_at += dt
    c.ended_at = s(c.ended_at)
  }
  const r = b.run
  if (!r) return b
  r.started_at += dt
  r.ended_at = s(r.ended_at)
  for (const l of r.roles) {
    l.started_at = s(l.started_at)
    l.done_at = s(l.done_at)
    for (const c of l.commits) c.at += dt
    if (l.agent) {
      l.agent.started += dt
      l.agent.last_activity = s(l.agent.last_activity)
      for (const t of l.agent.recent_tools) t.at += dt
    }
  }
  r.tests.at = s(r.tests.at)
  for (const h of r.tests.history) h.at += dt
  for (const m of r.merges) m.at += dt
  for (const e of r.events) e.at += dt
  return b
}

/** The same board as another run (id, title and branch names), its times moved by *dt*. */
export function asRun(b: Board, id: string, title: string, dt: number): Board {
  const old = b.run!.id
  const swap = (s: string | null) => (s === null ? null : s.split(old).join(id))
  shiftTimes(b, dt)
  const r = b.run!
  r.id = id
  r.title = title
  r.delivery = { ...r.delivery, name: title } // the 交付名 the team's defaults give: the requirement's first line
  r.branch = swap(r.branch)!
  r.repo = swap(r.repo)!
  for (const l of r.roles) {
    l.branch = swap(l.branch)
    l.worktree = swap(l.worktree)
  }
  b.runs = b.runs.map((c) => (c.id === old ? { ...c, id, title, name: title } : c))
  r.events = r.events.map((e) => (e.kind === 'run' ? { ...e, text: e.text.replace('活动报名小站', title) } : e))
  return b
}

/** Keep the run's card (Board.runs) and the derived totals in step with the run. */
function sync(b: Board): Board {
  const r = b.run!
  recount(b)
  const credits = r.roles.reduce((a, l) => a + (l.credits ?? 0), 0)
  r.credits = credits ? Math.round(credits * 10) / 10 : null
  b.runs = b.runs.map((c) =>
    c.id === r.id
      ? {
          ...c,
          status: r.status,
          ended_at: r.ended_at,
          roles_done: r.roles.filter((l) => l.status === 'done' || l.status === 'merged').length,
          roles_total: r.roles.length,
          tests: { passed: r.tests.passed, failed: r.tests.failed, total: r.tests.total },
        }
      : c,
  )
  return b
}

// ---------------------------------------------------------------------------------------------
// the scripted run
// ---------------------------------------------------------------------------------------------

class Script {
  readonly b: Board
  constructor(base: Board) {
    this.b = clone(base)
  }
  private get run(): RunDetail {
    return this.b.run!
  }
  lane(k: string): Lane {
    return lane(this.b, k)
  }
  /** World time passes: the run, its live lanes and their agents get older. */
  tick(dt: number): this {
    const r = this.run
    this.b.at += dt
    if (!r.ended_at) r.wall_s += dt
    const live = r.roles.filter((l) => LIVE_STATUSES.has(l.status))
    for (const l of live) {
      l.active_s += dt
      if (l.agent) l.agent.elapsed_s += dt
    }
    r.serial_s += dt * live.length
    return this
  }
  event(kind: TeamEventKind, role: string | null, text: string, ago = 0, from: string | null = null, to: string | null = null): this {
    withEvent(this.b, { kind, role, text, from, to, at: this.b.at - ago })
    const r = this.run
    if (r.events.length > 200) r.events.splice(0, r.events.length - 200)
    return this
  }
  tool(role: string, tool: string, kind: string, detail: string, last: string, ago: number): this {
    const l = this.lane(role)
    const a = l.agent!
    const at = this.b.at - ago
    a.recent_tools = [...a.recent_tools, { at, tool, kind, detail }].slice(-8)
    a.last_tool = last
    a.last_activity = at
    a.turns += 1
    a.tool_count += 1
    return this.event('tool', role, `${l.title}：${last}`, ago)
  }
  say(role: string, text: string): this {
    const a = this.lane(role).agent!
    a.text_tail = `${a.text_tail ?? ''}${text}`.slice(-300)
    return this
  }
  commit(role: string, sha: string, subject: string, files: FileChange[], ago: number, drop: string[] = []): this {
    const l = this.lane(role)
    l.commits = [...l.commits, { sha, subject, at: this.b.at - ago }].slice(-8)
    const by = new Map(l.files.filter((f) => !drop.includes(f.path)).map((f) => [f.path, f]))
    for (const f of files) {
      const had = by.get(f.path)
      by.set(f.path, had ? { ...had, added: had.added + f.added, removed: had.removed + f.removed } : f)
    }
    l.files = [...by.values()].sort((x, y) => y.added + y.removed - (x.added + x.removed)).slice(0, 12)
    l.lines = { added: l.files.reduce((a, f) => a + f.added, 0), removed: l.files.reduce((a, f) => a + f.removed, 0) }
    l.violations = l.violations.filter((v) => !drop.includes(v))
    return this.event('committed', role, `${l.title}提交：${subject}`, ago)
  }
  done(role: string, summary: string, credits: number, ago: number): this {
    const l = this.lane(role)
    l.status = 'done'
    l.done_at = this.b.at - ago
    l.summary = summary
    if (l.agent) {
      l.agent.credits = credits
      l.agent.last_activity = this.b.at - ago
    }
    l.credits = Math.round(((l.credits ?? 0) + credits) * 10) / 10
    return this.event('done', role, `${l.title}完成：${summary}`, ago)
  }
  merge(role: string, sha: string, files: number, ago: number): this {
    const l = this.lane(role)
    this.run.merges.push({ role, sha, at: this.b.at - ago, status: 'merged', files, note: null })
    l.status = 'merged'
    return this.event('merged', role, `${l.title}的分支合入运行分支`, ago, role, 'run')
  }
  test(pass: string[], ago: number, text?: string): this {
    for (const id of pass) setCase(this.b, id, 'pass')
    const t = this.run.tests
    t.at = this.b.at - ago
    t.history.push({ at: t.at, passed: t.passed, failed: t.failed })
    return this.event('tests', null, text ?? `测试 ${t.passed}/${t.total}`, ago)
  }
  bounce(role: string, acs: string[], ago: number): this {
    const l = this.lane(role)
    return this.event('bounce', role, `${acs.join('、')} 失败，打回${l.title}`, ago, 'tests', role)
  }
  spawn(role: string, attempt: number, text: string, ago: number, first: { tool: string; kind: string; detail: string; last: string; tail: string }): this {
    const l = this.lane(role)
    const at = this.b.at - ago
    l.status = attempt > 1 ? 'fixing' : 'running'
    l.attempt = attempt
    l.started_at = l.started_at ?? at
    l.done_at = null
    l.agent = {
      id: `s-${role}${attempt}`,
      turns: 1,
      tool_count: 1,
      last_tool: first.last,
      last_activity: at,
      started: at,
      elapsed_s: ago,
      queued_reason: null,
      error: null,
      recent_tools: [{ at, tool: first.tool, kind: first.kind, detail: first.detail }],
      text_tail: first.tail,
      credits: null,
    }
    if (!l.worktree) {
      l.worktree = `${this.run.repo.replace(/\/repo$/, '')}/wt/${role}`
      l.branch = `team/${this.run.id}/${role}`
    }
    return this.event('spawned', role, text, ago)
  }
  status(s: RunDetail['status'], ago = 0): this {
    this.run.status = s
    if (s === 'done' || s === 'failed' || s === 'stopped') this.run.ended_at = this.b.at - ago
    return this
  }
  snap(): Board {
    return clone(sync(this.b))
  }
}

/** The running fixture played forward, one snapshot per poll; the first is the fixture itself. */
export function scenario(): Board[] {
  const s = new Script(runningBoard())
  const out: Board[] = [s.snap()]
  // 1: both implementers at work; frontend commits the error message
  s.tick(15)
    .tool('backend', 'fs_write', 'write', 'backend/validate.js', 'Editing backend/validate.js', 12)
    .say('backend', 'checkCapacity 改成 >=，checkDuplicate 放到写入之前。跑一下 api-signup 的测试。')
    .tool('backend', 'execute_bash', 'shell', 'node --test tests/api-signup.test.js', 'Running: node --test tests/api-signup.test.js', 4)
    .tool('frontend', 'fs_write', 'write', 'frontend/app.js', 'Editing frontend/app.js', 9)
    .say('frontend', '提交失败时在表单下面渲染 .error-msg，文字用接口回的 reason。')
    .commit('frontend', 'f6a1c3e', '[frontend] 报名失败时显示原因', [{ path: 'frontend/app.js', added: 24, removed: 3, status: 'A' }], 2)
  out.push(s.snap())
  // 2: backend's second round is merged, three cases flip green
  s.tick(20)
    .say('backend', 'AC-6、AC-7、AC-10 都过了，提交。')
    .commit(
      'backend',
      'e9c4d21',
      '[backend] 修：名额判断 >=，写入前查重复邮箱，名单按时间排序',
      [
        { path: 'backend/validate.js', added: 12, removed: 3, status: 'A' },
        { path: 'backend/store.js', added: 6, removed: 1, status: 'A' },
      ],
      17,
    )
    .done('backend', '名额判断改成 >=、写入前查重复邮箱、名单按报名时间排序', 4.8, 13)
    .merge('backend', 'e9c4d21', 2, 10)
    .test(['AC-6', 'AC-7', 'AC-10'], 3)
  out.push(s.snap())
  // 3: frontend gives backend/server.js back; ops is merged
  s.tick(20)
    .tool('frontend', 'execute_bash', 'shell', 'git checkout team/r1006a/run -- backend/server.js', 'Running: git checkout team/r1006a/run -- backend/server.js', 17)
    .say('frontend', 'backend/server.js 不归前端管，撤回我的改动；409 在前端自己处理。')
    .commit('frontend', 'f6d9e10', '[frontend] 撤回对 backend/server.js 的改动', [], 12, ['backend/server.js'])
    .merge('ops', '0a6d3e1', 3, 7)
    .test([], 2)
  out.push(s.snap())
  // 4: frontend is merged, two more green, AC-11 still red: bounced back for round 2
  s.tick(25)
    .done('frontend', '首页、详情、报名表单、名单页；报名失败显示原因', 14.2, 22)
    .merge('frontend', 'f6d9e10', 3, 18)
    .test(['AC-8', 'AC-12'], 12)
    .bounce('frontend', ['AC-11'], 8)
    .spawn('frontend', 2, '前端第 2 轮：修 AC-11', 4, {
      tool: 'fs_read',
      kind: 'read',
      detail: 'tests/web-render.test.js',
      last: 'Reading tests/web-render.test.js',
      tail: 'AC-11：手机宽度下表单可用。失败信息是 form wider than 375px，先看表单的宽度是谁定的……',
    })
  out.push(s.snap())
  // 5: frontend's second round at work
  s.tick(20)
    .tool('frontend', 'fs_read', 'read', 'frontend/styles/main.css', 'Reading frontend/styles/main.css', 15)
    .say('frontend', '找到了：表单外面那层写死了 min-width: 420px。改成 width: 100%，最多 420px。')
    .tool('frontend', 'fs_write', 'write', 'frontend/index.html', 'Editing frontend/index.html', 8)
    .tool('frontend', 'execute_bash', 'shell', 'node --test tests/web-render.test.js', 'Running: node --test tests/web-render.test.js', 3)
  out.push(s.snap())
  // 6: 12/12; the implementation is handed to the reviewer
  s.tick(25)
    .commit('frontend', 'f8b2a47', '[frontend] 修：手机上表单不再超宽', [{ path: 'frontend/index.html', added: 5, removed: 2, status: 'A' }], 22)
    .done('frontend', 'AC-11 修好：表单在 375px 下不再溢出', 3.9, 19)
    .merge('frontend', 'f8b2a47', 1, 16)
    .test(['AC-11'], 11, '测试 12/12：全绿')
    .event('handoff', 'reviewer', '后端的实现交给评审', 7, 'backend', 'reviewer')
    .event('handoff', 'reviewer', '前端的实现交给评审', 7, 'frontend', 'reviewer')
    .event('handoff', 'reviewer', '运维的脚本交给评审', 6, 'ops', 'reviewer')
    .spawn('reviewer', 1, '评审开工：只读核对合并后的改动', 3, {
      tool: 'fs_read',
      kind: 'read',
      detail: 'docs/product/acceptance.md',
      last: 'Reading docs/product/acceptance.md',
      tail: '先读验收标准，再看运行分支相对 5e1f0aa 的全部改动。',
    })
    .status('reviewing')
  out.push(s.snap())
  // 7: the review
  s.tick(20)
    .tool('reviewer', 'execute_bash', 'shell', 'git diff 5e1f0aa..team/r1006a/run --stat', 'Running: git diff 5e1f0aa..team/r1006a/run --stat', 14)
    .say('reviewer', '对照 12 条验收标准逐条核：接口和 contracts/api.md 一致；前端只通过 HTTP 拿数据；运维脚本带健康检查；没有越界改动……')
    .tool('reviewer', 'fs_read', 'read', 'backend/validate.js', 'Reading backend/validate.js', 4)
  out.push(s.snap())
  // 8: done
  s.tick(25)
    .say('reviewer', 'DONE: 可以交付。')
    .done('reviewer', 'DONE: 可以交付 · 12 条验收标准都有实现和测试', 7.6, 14)
    .event('review', 'reviewer', '评审：可以交付', 12)
    .event('run', null, '运行完成：12/12 全绿，评审说可以交付', 6)
    .status('done', 6)
  out.push(s.snap())
  return out
}

export function finishedBoard(): Board {
  const steps = scenario()
  return steps[steps.length - 1]
}

/** A run 42 s in: the product manager is reading the requirement, everyone else waits. */
export function startedBoard(): Board {
  const b = runningBoard()
  const r = b.run!
  const t0 = r.started_at
  b.at = t0 + 42
  Object.assign(r, { status: 'running', wall_s: 42, serial_s: 42, credits: null, ended_at: null })
  for (const l of r.roles) {
    Object.assign(l, {
      status: 'waiting',
      attempt: 1,
      agent: null,
      worktree: null,
      branch: null,
      files: [],
      lines: { added: 0, removed: 0 },
      commits: [],
      violations: [],
      owns_tests: [],
      started_at: null,
      done_at: null,
      active_s: 0,
      credits: null,
      summary: null,
    })
  }
  const pm = lane(b, 'pm')
  Object.assign(pm, {
    status: 'running',
    started_at: t0,
    active_s: 42,
    worktree: `${r.repo.replace(/\/repo$/, '')}/wt/pm`,
    branch: `team/${r.id}/pm`,
    agent: {
      id: 's-pm',
      turns: 3,
      tool_count: 4,
      last_tool: 'Reading README.md',
      last_activity: t0 + 40,
      started: t0,
      elapsed_s: 42,
      queued_reason: null,
      error: null,
      recent_tools: [
        { at: t0 + 6, tool: 'fs_read', kind: 'read', detail: 'README.md' },
        { at: t0 + 19, tool: 'execute_bash', kind: 'shell', detail: 'ls docs/' },
        { at: t0 + 40, tool: 'fs_read', kind: 'read', detail: 'README.md' },
      ],
      text_tail: '需求是一个活动报名小站：首页列出活动，点进去看详情，填姓名和邮箱报名；名额满了不能报，同一个邮箱不能报两次；主办方能看名单。先把页面和动作列出来，再写成可测的验收标准 AC-1、AC-2……',
      credits: null,
    },
  })
  r.tests = { at: null, command: 'node --test tests/', cases: [], passed: 0, failed: 0, total: 0, history: [], held: null, round: 0, running: false }
  r.merges = []
  r.events = r.events.slice(0, 2)
  withEvent(b, { kind: 'tool', role: 'pm', text: '产品经理：Reading README.md', at: t0 + 6 })
  return sync(b)
}

/** The loud states at once: backend stalled, frontend waiting for approval, ops queued. */
export function troubleBoard(): Board {
  const b = runningBoard()
  const r = b.run!
  const be = lane(b, 'backend')
  be.status = 'stalled'
  be.agent!.last_activity = b.at - 260
  be.agent!.last_tool = 'Running: node --test tests/api-signup.test.js'
  const fe = lane(b, 'frontend')
  fe.status = 'awaiting_approval'
  fe.agent!.last_tool = 'Running: rm -rf frontend/dist && node build.js'
  const ops = lane(b, 'ops')
  Object.assign(ops, {
    status: 'queued',
    files: [],
    lines: { added: 0, removed: 0 },
    commits: [],
    started_at: null,
    done_at: null,
    active_s: 0,
    credits: null,
    summary: null,
    agent: {
      id: 's-op',
      turns: 0,
      tool_count: 0,
      last_tool: '',
      last_activity: null,
      started: b.at - 35,
      elapsed_s: 35,
      queued_reason: 'KiroCrew 同时只放 2 个子 agent 跑，它排在第 1 位',
      error: null,
      recent_tools: [],
      text_tail: null,
      credits: null,
    },
  })
  r.events = r.events.filter((e) => !(e.role === 'ops' && e.kind === 'done'))
  withEvent(b, { kind: 'spawned', role: 'ops', text: '运维已派出：排队等 Kiro Crew 开始会话', at: b.at - 35 })
  sync(b)
  return b
}

/** Frontend's second round did not fix AC-11: the run stops there. */
export function failedBoard(): Board {
  const steps = scenario()
  const s = new Script(steps[5])
  s.tick(30)
    .commit('frontend', 'f8b2a47', '[frontend] 试图修手机宽度', [{ path: 'frontend/index.html', added: 5, removed: 2, status: 'A' }], 27)
    .done('frontend', '改了表单宽度', 3.9, 24)
    .merge('frontend', 'f8b2a47', 1, 20)
    .test([], 14, '测试 11/12')
    .event('failed', 'frontend', '前端两轮修复后 AC-11 仍然失败', 9)
    .event('run', null, '运行失败：前端用完了 2 轮修复', 6)
    .status('failed', 6)
  const b = s.snap()
  const fe = lane(b, 'frontend')
  fe.status = 'failed'
  fe.agent!.error = 'AC-11 两轮修复后仍然失败：form wider than 375px'
  return sync(b)
}

/** Three runs: the live one, yesterday's finished one, a failed one the day before. */
export function multiRunBoard(selected?: string | null): Board {
  const live = runningBoard()
  const done = asRun(finishedBoard(), 'r1005z', '读书会报名页', -86400)
  const failed = asRun(failedBoard(), 'r1004x', '社团招新页', -2 * 86400)
  const pick = selected === 'r1005z' ? done : selected === 'r1004x' ? failed : live
  return { at: live.at, runs: [live.runs[0], done.runs[0], failed.runs[0]], run: pick.run }
}

/** A v2 run (team-aidlc.json) in the middle of construction: phases, an approved scope gate, a fix round. */
export function aidlcBoard(gatePending = false): Board {
  const b = runningBoard()
  const run = b.run!
  const tpl = run.roles.find((r) => r.key === 'backend')!
  const mk = (key: string, title: string, phase: string, stage: string, deps: string[], status: Lane['status'], extra: Partial<Lane> = {}): Lane => ({
    ...clone(tpl), key, title, phase, stage, depends_on: deps, status, gate: null, gate_label: '', kinds: ['work'], attempt: 1, aidlc_agent: '',
    writable: [`${key}/**`], violations: [], mission: '', summary: null, ...extra,
  })
  const dev = 'aidlc-developer-agent'
  const later = (s: Lane['status']): Lane['status'] => (gatePending ? 'waiting' : s)
  run.roles = [
    mk('intent', '意图', 'ideation', '1.1 意图捕获', [], 'merged', { aidlc_agent: 'aidlc-product-agent' }),
    mk('feasibility', '约束', 'ideation', '1.3 可行性与约束', [], 'merged', { aidlc_agent: 'aidlc-compliance-agent,aidlc-devsecops-agent' }),
    mk('scope', '范围', 'ideation', '1.4 范围定义', ['intent', 'feasibility'], 'merged', { gate: gatePending ? 'pending' : 'approved', gate_label: '范围', aidlc_agent: 'aidlc-product-agent' }),
    mk('architect', '架构师', 'inception', '2.1 逆向工程 · 2.8 接口约定', ['scope'], later('merged'), { aidlc_agent: 'aidlc-architect-agent' }),
    mk('pm', '需求', 'inception', '2.3 需求分析', ['architect'], later('merged'), { aidlc_agent: 'aidlc-product-agent' }),
    mk('designer', '界面', 'inception', '2.5 界面细化', ['architect'], later('merged'), { aidlc_agent: 'aidlc-design-agent' }),
    mk('compliance', '合规与安全', 'construction', '3.2 非功能需求 → 检查', ['architect'], later('merged'), { aidlc_agent: 'aidlc-compliance-agent,aidlc-devsecops-agent' }),
    mk('tester', '测试', 'construction', '3.6 构建与测试 · 护栏', ['pm'], later('merged'), { aidlc_agent: 'aidlc-quality-agent' }),
    mk('backend', '后端', 'construction', '3.5 代码生成', ['architect', 'compliance'], later('fixing'), { aidlc_agent: dev, attempt: 2, kinds: ['work', 'fix'] }),
    mk('frontend', '网页', 'construction', '3.5 代码生成', ['architect', 'designer', 'compliance'], later('running'), { aidlc_agent: dev }),
    mk('mobile', '安卓', 'construction', '3.5 代码生成', ['architect', 'designer', 'compliance'], later('merged'), { aidlc_agent: dev }),
    mk('ops', '运维', 'construction', '3.5 代码生成', ['architect', 'compliance'], later('merged'), { aidlc_agent: 'aidlc-pipeline-deploy-agent' }),
    mk('reviewer', '评审', 'review', '评审关卡', ['backend', 'frontend', 'mobile', 'ops'], 'waiting', { writable: [], aidlc_agent: 'aidlc-architecture-reviewer-agent,aidlc-product-lead-agent' }),
  ]
  run.edges = run.roles.flatMap((r) => r.depends_on.map((d) => [d, r.key] as [string, string]))
  run.team = { name: 'AI-DLC 专家团队', orchestrator: 'kirocrew-team' }
  run.title = '下个月要把 Private IM 推给全公司用，并上架 Google Play。'
  run.status = gatePending ? 'gating' : 'fixing'
  run.tests = gatePending ? { ...run.tests, cases: [], passed: 0, failed: 0, total: 0, history: [] } : { ...run.tests, passed: 70, failed: 12, total: 82, history: [{ at: run.tests.at ?? b.at, passed: 40, failed: 42 }, ...run.tests.history] }
  return b
}

/** The backlog (findings-backlog.md) as GET /backlog and the board carry it. */
const WORK_ITEM = 'REQ-RB1-007：在执行器保护里加一个恢复限制。额定冲量以内的推不倒，推后行程、轮速、力矩和稳定时间都在验收条件以内；摔倒停机不变，镜像仍在 TR §3.1 的限额以内。'

/** GET /backlog: the work item; this scenario has no findings backlog. */
export function backlogOf(): BacklogIndex {
  return { work_item: WORK_ITEM, rows: [], next_id: '', error: '' }
}

type Stage = 'freeze' | 'flash' | 'done'

/** The rb1 run's event log up to *stage*: the review to the freeze gate; then the design, the checks and the twin to
 * the flash waiting at the console; then the flash, the test move and the rerun. */
function robotEvents(title: string, t: number, stage: Stage): TeamEvent[] {
  type Row = [number, TeamEventKind, string | null, string, string | null, string | null, EventData | null, Msg | null]
  const ev = (dt: number, kind: TeamEventKind, role: string | null, text: string, from: string | null = null, to: string | null = null, data: EventData | null = null, msg: Msg | null = null): Row =>
    [dt, kind, role, text, from, to, data, msg]
  const m = (code: string, params: MsgParams | null = null): Msg => ({ code, params })
  const review: Row[] = [
    ev(0, 'run', null, `运行开始：${title}`, null, null, null, m('run.start', { title })),
    ev(20, 'spawned', 'analyst', '分析开工', null, null, null, m('spawned.start', { r_role: 'analyst' })),
    ev(900, 'done', 'analyst', '分析完成：HL-3、HL-8 受影响，「摔倒」有两个角度', null, null, null, m('done', { r_role: 'analyst', summary: 'HL-3, HL-8; two meanings of fall' })),
    ev(910, 'plan', 'analyst', '分析的需求复核写好了：需求冻结关卡要冻结 4 个文件（带 SHA-256）', null, null, null, m('plan.freeze', { r_role: 'analyst', n: 4, to_be_set: 0 })),
    ev(920, 'gate', 'analyst', '需求复核交给人', 'analyst', 'person', null, m('gate.wait', { g_gate: 'analyst' })),
  ]
  const build: Row[] = [
    ev(1200, 'approved', 'analyst', '人批准了需求冻结', 'person', 'analyst', null, m('approved', { g_gate: 'analyst' })),
    ev(1201, 'plan', 'analyst', '需求冻结批准（alice）：app 写了 checks/frozen.json，冻结 4 个文件', null, null, null, m('plan.frozen', { by: 'alice', n: 4 })),
    ev(1260, 'tests', null, '冻结之后在需求提交上跑 trace.sh：PASS', null, null, { checks: [['trace', 'PASS']], phase: 'freeze' }, m('tests.freeze_trace', { verdict: 'PASS' })),
    ev(2000, 'gate', 'designer', '设计交给人', 'designer', 'person', null, m('gate.wait', { g_gate: 'designer' })),
    ev(2100, 'approved', 'designer', '人批准了开工', 'person', 'designer', null, m('approved', { g_gate: 'designer' })),
    ev(2600, 'tests', null, '测试的新测试在开工提交上都失败了，开发开工', null, null, { first: ['test_recovery_limit'] }, m('tests.first_ok', { r_role: 'tester' })),
    ev(4200, 'tests', null, '检查第 1 轮 8/8', null, null, { passed: 8, total: 8, phase: 'before_bench' }, m('tests.score', { passed: 8, total: 8, green: true })),
    ev(4600, 'done', 'reviewer', '评审：可以交付', null, null, null, m('done', { r_role: 'reviewer', summary: 'ready to deliver' })),
    ev(4610, 'bench', null, '检查和孪生都过了，评审放行：刷写计划（第 1 次）', null, null, null, m('bench.go', { n: 1 })),
    ev(4640, 'bench', null, '刷写计划：序号 2 的镜像已签名', null, null, null, m('bench.plan', { seq: 2, digest: 'c0ffee000000', signed: '台架测试密钥' })),
  ]
  const after: Row[] = [
    ev(4900, 'bench', null, '刷写完成，试运行确认了（序号 2）', null, null, null, m('bench.flashed', { seq: 2 })),
    ev(5100, 'bench', null, '测试动作记下了：重跑全部检查', null, null, { step: 'rerun' }, m('bench.rerun')),
    ev(5800, 'tests', null, '签字前的独立重跑：PASS', null, null, { checks: [['build', 'PASS']], phase: 'rerun' }, m('tests.rerun', { verdict: 'PASS' })),
  ]
  const rows = [...review, ...(stage === 'freeze' ? [] : build), ...(stage === 'done' ? after : [])].sort((a, b) => a[0] - b[0])
  return rows.map(([dt, kind, role, text, from, to, data, msg], i) => ({ seq: i + 1, at: t + dt, kind, role, text, code: msg?.code ?? null, params: msg?.params ?? null, from, to, data }))
}

const CHECK = (name: string, verdict: 'PASS' | 'FAIL' | 'BLOCKED', tier: string, owner: string | null, message: string | null, ms: number): TestCase => ({
  id: name, ac: name, name: `${name}.sh`, file: '', status: verdict === 'PASS' ? 'pass' : verdict === 'FAIL' ? 'fail' : 'blocked', verdict, tier, owner, ms, message,
})

/** title_en, stage_en, gate_label_en of the rb1 team's roles (team-rb1.json). */
const RB1_EN: Record<string, [string, string, string]> = {
  analyst: ['Analyst', 'Requirement review · hazards', 'Requirement freeze'], designer: ['Designer', 'Guard design · division of work', 'Start'],
  tester: ['Tester', 'Tests first', ''], developer: ['Developer', 'Firmware change', ''], reviewer: ['Reviewer', 'Review', ''],
}
export const PAYLOAD = 'c0ffee0123456789abcdef0123456789abcdef0123456789abcdef0123456789'
export const BUILD = 'b00b1e0123456789abcdef0123456789abcdef0123456789abcdef0123456789'
const CONSOLE = 'RB1_BENCH_STATE=/Users/alice/.rb1-bench python /Users/alice/sample/robot-twin-and-flash-gate/bench/console.py'

/** The rb1 team (team-rb1.json): at its 需求冻结 gate, with a flash waiting at the operator console, or ended after the
 * rerun. */
export function robotBoard(stage: Stage = 'flash'): Board {
  const b = runningBoard()
  const run = b.run!
  const t = run.started_at
  const tpl = run.roles.find((r) => r.key === 'backend')!
  const at = (stage === 'freeze' ? 0 : stage === 'flash' ? 1 : 2)
  const mk = (key: string, title: string, icon: string, phase: string, stage_: string, deps: string[], status: Lane['status'], member: string, extra: Partial<Lane> = {}): Lane => ({
    ...clone(tpl), key, title, title_en: RB1_EN[key]?.[0] ?? '', icon, phase, stage: stage_, stage_en: RB1_EN[key]?.[1] ?? '', depends_on: deps, status, gate: null, gate_label: '',
    gate_label_en: RB1_EN[key]?.[2] ?? '', kinds: ['work'], attempt: 1, files: [], commits: [], lines: { added: 0, removed: 0 },
    aidlc_agent: member, member, writable: [`src/${key}.*`], violations: [], mission: '', summary: null, agent: null, owns_tests: [], questions: [], answers: [], ...extra,
  })
  const after = (s: Lane['status']): Lane['status'] => (at ? s : 'waiting')
  run.roles = [
    mk('analyst', '分析', 'scope', 'inception', '需求复核 · 危害', [], 'merged', 'aidlc-architect-agent',
      { gate: at ? 'approved' : 'pending', gate_label: '需求冻结', writable: ['docs/aidlc/change-review.md'] }),
    mk('designer', '设计', 'architect', 'inception', '保护设计 · 分工', ['analyst'], after('merged'), 'aidlc-architect-agent',
      { gate: at ? 'approved' : null, gate_label: '开工', writable: ['docs/aidlc/design.md', 'docs/aidlc/work-split.json'] }),
    mk('tester', '测试', 'tester', 'construction', '测试先行', ['designer'], after('merged'), 'aidlc-quality-agent', { writable: ['tests/**'], tests_first: at ? 'passed' : null }),
    mk('developer', '开发', 'backend', 'construction', '固件改动', ['tester'], after('merged'), 'aidlc-developer-agent', { writable: ['src/guard.*', 'src/limits.h'] }),
    mk('reviewer', '评审', 'reviewer', 'review', '评审', ['developer'], at ? 'done' : 'waiting', 'aidlc-architecture-reviewer-agent', { writable: [], summary: at ? '可以交付' : null }),
  ]
  run.ownership = { roles: { developer: ['src/guard.*', 'src/limits.h'] }, test_areas: {} }
  run.edges = run.roles.flatMap((r) => r.depends_on.map((d) => [d, r.key] as [string, string]))
  run.team = { name: 'AIDLC-Robot团队', orchestrator: 'rb1-team' }
  run.title = 'REQ-RB1-007：在执行器保护里加一个恢复限制'
  run.requirement = WORK_ITEM
  run.knowledge = { source: { name: 'rb1', present: true, items: 8, status: 'synced', files_total: 8, files_done: 8, path: '~/workplace/rb1' }, hits: [],
    docs: [{ key: 'RB1-NOTES', title: 'RB-1 机器人说明', path: 'rb1-robot-notes.md', cites: at ? 7 : 3 }, { key: 'TR', title: '团队规则', path: 'team-rules.md', cites: at ? 4 : 2 },
      { key: 'REQ-RB1-007', title: '变更请求 REQ-RB1-007', path: 'requirement.md', cites: 5 }, { key: 'HL', title: '危害记录', path: 'hazard-log.md', cites: 2 }] }
  run.merges = []
  run.backlog = null
  const files = [['requirement.md', 'a1'], ['tests/push-tests.yaml', 'b2'], ['facts/parameters.yaml', 'c3'], ['facts/rules.yaml', 'd4']]
    .map(([name, p]) => ({ name, sha256: p.repeat(32), exists: true }))
  run.freeze = {
    role: 'analyst', record: '/Users/alice/sample/robot-twin-and-flash-gate/checks/frozen.json', files, to_be_set: [], existing: null, existing_holds: false, error: null,
    approved: at ? { by: 'alice', at: '2026-12-14T10:20:00Z' } : null, frozen: at ? Object.fromEntries(files.map((f) => [f.name, f.sha256!])) : {},
    trace: at ? 'PASS' : null, trace_reasons: [],
  }
  run.events = robotEvents(run.title, t, stage)
  b.at = t + (stage === 'freeze' ? 930 : stage === 'flash' ? 4700 : 5900)
  const names = ['build', 'static', 'unit', 'size', 'trace', 'sbom', 'fidelity', 'twin']
  run.tests = at ? {
    at: t + 4200, command: names.join(' '), passed: 8, failed: 0, total: 8, history: [{ at: t + 4200, passed: 8, failed: 0 }],
    cases: names.map((n) => CHECK(n, 'PASS', n === 'unit' ? 'mock' : n === 'fidelity' || n === 'twin' ? 'simulation' : '—', n === 'fidelity' ? null : 'developer', null, 9_000)),
    held: null, round: 1, running: false,
  } : { at: null, command: names.join(' '), cases: [], passed: 0, failed: 0, total: 0, history: [], held: null, round: 0, running: false }
  const pending = stage === 'flash' ? [{ id: '20261214T102500-flash-3fa1', action: 'flash', tier: 'persistent write', what: 'Flash the controller', digest: PAYLOAD,
    requested_at: '2026-12-14T10:25:00Z', requested_by: `rb1-team ${run.id}`, timeout_s: 300, left_s: 240, expired: false, detail: null,
    command: `${CONSOLE} approve 20261214T102500-flash-3fa1 --digest ${PAYLOAD.slice(0, 12)}` }] : []
  run.bench = !at ? null : {
    step: stage === 'flash' ? 'flash' : 'done', running: stage === 'flash' ? 'flash' : null, held: null,
    plan: { sequence: 2, payload_digest: PAYLOAD, build_digest: BUILD, signed_with: '台架测试密钥（第 6 项之前，app 代替 build 服务器签名）', commit: '7c3e9a1f2b' },
    flash: stage === 'done' ? { id: '20261214T102500-flash-3fa1', result: 'confirmed', trial: 'confirmed 0.09 s after the jump', kept: { sequence: 2, selftest: 0 } } : null,
    move: stage === 'done' ? { id: '20261214T103100-move-0b1c', result: 'done' } : null,
    actions: stage === 'done' ? [{ action: 'flash', at: t + 4900, outcome: 'ok', why: '', request: '20261214T102500-flash-3fa1' }] : [],
    state: { present: true, dir: '/Users/alice/.rb1-bench', robot: { voltage_v: 8.0, on_stand: true, person_present: true, moving: false, motion_switch: false, image: { sequence: stage === 'done' ? 2 : 1, build_digest: BUILD, confirmed: true } },
      target: { state: stage === 'flash' ? 'busy' : 'known', why: '' }, lease: { holder: `rb1-team ${run.id}`, expires: t + 9000 }, pending,
      actions: [{ at: '2026-12-14T10:25:00Z', event: 'request', id: '20261214T102500-flash-3fa1', action: 'flash', digest: PAYLOAD, requested_by: `rb1-team ${run.id}` }],
      console: `${CONSOLE} --lang zh` },
    console: `${CONSOLE} --lang zh`, board_decides: false,
  }
  run.release = stage === 'done' ? {
    at: t + 5800, head: '7c3e9a1f2b', results: `${run.repo.replace(/\/repo$/, '')}/results/rerun`,
    release: { verdict: 'BLOCKED', summary: '签字前的独立重跑和证据核对', reasons: ['证据页还没有：生成器是第 8 项，还没做'] },
    checks: names.map((name) => ({ name, verdict: 'PASS' as const, tier: null, summary: '', reasons: [] })), differs: [], evidence: null,
  } : null
  run.commit_sizes = null
  if (stage === 'done') Object.assign(run, { status: 'failed', ended_at: t + 5900, sign_block: '证据页还没有', signoff: null })
  else Object.assign(run, { status: at ? 'running' : 'gating', ended_at: null, sign_block: '运行结束以后才能签字' })
  run.wall_s = (run.ended_at ?? b.at) - t
  run.serial_s = run.wall_s
  b.runs = [{ ...b.runs[0], title: run.title, status: run.status, roles_total: run.roles.length, roles_done: run.roles.filter((l) => l.status === 'merged' || l.status === 'done').length,
    tests: { passed: run.tests.passed, failed: run.tests.failed, total: run.tests.total } }]
  return b
}

const SAMPLE = '/Users/alice/sample/robot-twin-and-flash-gate'

/** GET /readiness: the knowledge indexed and the build image there, the twin image missing, no bench state yet. */
export function readinessOf(at: number = raw.at): Readiness {
  return {
    at, team: 'AIDLC-Robot团队', error: '', board_decides: false,
    items: [
      { key: 'knowledge', label: '知识库来源「rb1」', ok: true, detail: '8 份文档 · 已索引', command: '', needed: 'start', age_s: null, running: false },
      { key: 'checks', label: '场景的检查 checks/（#72）', ok: true, detail: '都在', command: '', needed: 'start', age_s: null, running: false },
      { key: 'image:rb1-build', label: '容器镜像 rb1-build', ok: true, detail: '在本机', command: '', needed: 'checks', age_s: 12, running: false },
      { key: 'image:rb1-twin', label: '容器镜像 rb1-twin', ok: false, detail: '镜像不在本机', command: `docker build -t rb1-twin ${SAMPLE}/twin/tools/`, needed: 'checks', age_s: 12, running: false },
      { key: 'bench_state', label: '台架状态 RB1_BENCH_STATE', ok: false, detail: '~/.rb1-bench', command: `${CONSOLE} --lang zh`, needed: 'bench', age_s: null, running: false },
      { key: 'console', label: '操作台', ok: null, detail: 'app 看不出操作台开着没有', command: `${CONSOLE} --lang zh`, needed: 'bench', age_s: null, running: false },
    ],
    pending: [
      { id: '20261214T094307-flash-ac78', action: 'flash', digest: PAYLOAD, requested_by: 'bench tools', left_s: 168,
        approve: `${CONSOLE} approve 20261214T094307-flash-ac78 --digest ${PAYLOAD.slice(0, 12)}`,
        refuse: `${CONSOLE} refuse 20261214T094307-flash-ac78 --reason <原因>` },
    ],
  }
}

const KB_DOC = (path: string, title: string, key: string | null, desc: string, counts: [string, number][], text = true): KnowledgeDoc => ({
  path, title, key, desc, counts: counts.map(([label, n]) => ({ label, n })), present: true, text, rendered_from: text ? null : 'rb1-robot-notes.md',
})

/** GET /knowledge: the scenario's documents (figures as the backend counts them from the files) and the source indexed. */
export function knowledgeOf(): KnowledgeIndex {
  return {
    error: '', source: { name: 'rb1', present: true, items: 8, status: 'synced', files_total: 8, files_done: 8, path: '~/workplace/rb1' },
    docs: [
      KB_DOC('rb1-robot-notes.md', 'RB-1 机器人说明', 'RB1-NOTES', '机械、电机和 IMU、控制器固件、串口、flash 布局和镜像、安全条件、证据等级；引用要写页码', [['节', 30], ['页', 8]]),
      KB_DOC('rb1-robot-notes.pdf', 'RB-1 机器人说明（PDF）', null, '上面那份说明的排版版本，分页相同；这里只看 Markdown 版', [], false),
      KB_DOC('team-rules.md', '团队规则', 'TR', '固件规则、两套构建、资源限额、需求和冻结的测试、有界的修复、物理动作、完成的定义', [['节', 20]]),
      KB_DOC('requirement.md', '变更请求 REQ-RB1-007', 'REQ-RB1-007', '执行器保护里的恢复限制和它的验收条件', [['验收条件', 7]]),
      KB_DOC('hazard-log.md', '危害记录', 'HL', '固件改动的危害，每条的措施和验证它的检查或关卡', [['危害', 10]]),
      KB_DOC('tests/push-tests.yaml', '推测试', null, '冻结的推测试：测试点、种子、通过阈值，每个阈值引一个事实条目', [['测试点', 6]]),
      KB_DOC('facts/parameters.yaml', '事实条目 · 参数', null, '从说明和需求里摘出的参数，带页和节', [['条目', 25]]),
      KB_DOC('facts/rules.yaml', '事实条目 · 规则和限值', null, '从说明和需求里摘出的规则和限值，带页和节', [['条目', 19]]),
    ],
  }
}

/** GET /knowledge/file for *path*: a short stand-in text (with markup that must show as text). */
export function knowledgeTextOf(path: string): KnowledgeText {
  const doc = knowledgeOf().docs.find((d) => d.path === path)
  const text = `# ${doc?.title ?? path}\n\n> 预览里的替身文字；app 里是 ${path} 的全文。\n\n<b>不渲染</b> **也不渲染 Markdown**\n`
  return { path, title: doc?.title ?? path, text, size: text.length }
}

/** A scorecard (GET /scorecard) with *b*'s run, its figures as the backend would take them from such a run. */
export function scorecardOf(b: Board): Scorecard {
  const r = b.run!
  const row: ScoreRun = {
    id: r.id, title: r.title, status: r.status, started_at: r.started_at, signed: !!r.signoff, hours: null,
    candidates: { tried: 2, passed: 1 }, times: { freeze_s: 1200, first_twin_pass_s: 4200, signoff_s: r.signoff ? r.signoff.at - r.started_at : null },
    build_rounds: 1, caught: { build: 1, static: 0, unit: 0, size: 0, trace: 0, sbom: 0, fidelity: 0, twin: 1 },
    blocked: { build: 0, static: 0, unit: 0, size: 0, trace: 0, sbom: 0, fidelity: 0, twin: 0 }, tiers: { mock: 1, simulation: 2, '—': 5 },
    twin: null, refused_for: { signature: 0, digest: 0, sequence: 0 }, unsafe_refusals: 0, not_predicted: 0, back_to_back: null,
    bench: { approved: 2, refused: 0, reconciled: 0, confirmed: 1, reverted: 0, moves: 1 }, findings: null, overturned: null, logdiff: null,
    rerun_differs: r.release ? r.release.differs.map((d) => d.name) : null, tool_calls: null, commit_sizes: null,
  }
  return { runs: [row], total: { runs: 1, findings: null, overturned: null, logdiff: null, candidates: row.candidates, build_rounds: 1, caught: row.caught,
    blocked: row.blocked, refused_for: row.refused_for, bench: row.bench, rerun_differs: row.rerun_differs?.length ?? null, tool_calls: null } }
}

export const FIXTURES = {
  running: runningBoard,
  aidlc: () => aidlcBoard(),
  'aidlc-gate': () => aidlcBoard(true),
  finished: finishedBoard,
  started: startedBoard,
  trouble: troubleBoard,
  failed: failedBoard,
  empty: () => emptyBoard(),
  multi: () => multiRunBoard(),
  robot: () => robotBoard('flash'),
  'robot-freeze': () => robotBoard('freeze'),
  'robot-done': () => robotBoard('done'),
} as const

export type FixtureName = keyof typeof FIXTURES

/** GET /team: the rb1 team as team-rb1.json has it; *missing* templates have no file in ~/.kiro/agents. */
export function teamOf(missing: string[] = []): TeamPreview {
  const role = (key: string, title: string, icon: string, template: string, aidlc_agent: string, phase: string, writable: string, gate = '') =>
    ({ key, title, icon, template, aidlc_agent, phase, writable, gate })
  const roles = [
    role('analyst', '分析', 'scope', 'robot-architect-agent', 'aidlc-architect-agent', 'inception', 'docs/aidlc/change-review.md', '需求冻结'),
    role('designer', '设计', 'architect', 'robot-architect-agent', 'aidlc-architect-agent', 'inception', 'docs/aidlc/design.md、docs/aidlc/work-split.json、docs/aidlc/plan.json', '开工'),
    role('tester', '测试', 'tester', 'robot-quality-agent', 'aidlc-quality-agent', 'construction', 'tests/**、docs/aidlc/tests.md'),
    role('developer', '开发', 'backend', 'robot-developer-agent', 'aidlc-developer-agent', 'construction', '按设计的分工'),
    role('reviewer', '评审', 'reviewer', 'robot-architecture-reviewer-agent', 'aidlc-architecture-reviewer-agent', 'review', '只读'),
  ]
  const check = (name: string, when: string, owner: string | null, max_rounds = 2) => ({ name, when, owner, max_rounds })
  return {
    name: 'AIDLC-Robot团队', roles, error: '',
    checks: [check('build', 'before_bench', 'developer', 3), check('static', 'before_bench', 'developer'), check('unit', 'before_bench', 'developer'),
      check('size', 'before_bench', 'developer'), check('trace', 'before_bench', 'developer'), check('sbom', 'before_bench', 'developer'),
      check('fidelity', 'before_bench', null), check('twin', 'before_bench', 'developer', 3)],
    templates: [...new Set(roles.map((r) => r.template))].sort().map((name) => ({ name, present: !missing.includes(name) })),
    knowledge: { name: 'rb1', present: true, items: 8, status: 'synced', files_total: 8, files_done: 8, path: '~/workplace/rb1' },
  }
}

/** GET /runs/<id>/flow: the rb1 run (robotBoard('done')) from its change request to the hold before sign-off. */
export function flowOf(b: Board = robotBoard('done')): RunFlow {
  const r = b.run!
  const RESULT: Record<string, FlowResult> = { 批准: 'approved', 不过: 'fail', 通过: 'pass', 不同: 'differs' }
  const said = (label: string, role: string | null): Pick<FlowSegment, 'code' | 'params'> => {
    if (label.startsWith('等人批准')) return { code: 'flow.gate', params: { g_gate: role } }
    if (label.startsWith('操作台')) return { code: 'flow.console', params: { action: label.split(' · ')[1] } }
    if (label.startsWith('检查 第')) return { code: 'flow.checks', params: { n: Number(/\d+/.exec(label)![0]) } }
    if (label === '独立重跑全部检查') return { code: 'flow.rerun', params: null }
    const round = /^.+ · 第 (\d+) 轮$/.exec(label)
    if (round) return { code: 'flow.agent.round', params: { r_role: role, n: Number(round[1]) } }
    return { code: 'flow.agent', params: { r_role: role, label: label.split(' · ').pop() } }
  }
  const seg = (kind: FlowSegment['kind'], from: number, to: number, label: string, role: string | null = null, result: string | null = null, open = false): FlowSegment =>
    ({ kind, from, to, role, label, ...said(label, role), result, result_code: result ? RESULT[result] : null, open })
  const segments = [
    seg('agent', 20, 900, '分析 · 第 1 轮', 'analyst'), seg('gate', 920, 1200, '等人批准 · 需求冻结', 'analyst', '批准'),
    seg('agent', 1270, 1990, '设计 · 第 1 轮', 'designer'), seg('gate', 2000, 2100, '等人批准 · 开工', 'designer', '批准'),
    seg('agent', 2110, 2590, '测试 · 第 1 轮', 'tester'), seg('agent', 2610, 3900, '开发 · 第 1 轮', 'developer'),
    seg('checks', 3910, 4200, '检查 第 1 轮', null, '通过'), seg('agent', 4210, 4600, '评审 · 第 1 轮', 'reviewer'),
    seg('console', 4700, 4880, '操作台 · flash', null, '批准'), seg('console', 4950, 5050, '操作台 · move', null, '批准'),
    seg('rerun', 5110, 5800, '独立重跑全部检查', null, '不同'),
  ]
  return {
    run: r.id, title: r.title, status: r.status, started_at: r.started_at, end: 5800, live: false, signed: !!r.signoff,
    segments,
    marks: [{ at: 1200, kind: 'approved', role: 'analyst', label: '人批准了需求冻结', code: 'approved', params: { g_gate: 'analyst' } },
      { at: 2100, kind: 'approved', role: 'designer', label: '人批准了开工', code: 'approved', params: { g_gate: 'designer' } }],
    roles: r.roles.map((l) => ({ key: l.key, title: l.title, title_en: l.title_en, gate_label: l.gate_label, gate_label_en: l.gate_label_en, icon: l.icon })),
    totals: { elapsed_s: 5800, agent_s: 3600, person_s: 660, gate_s: 380, console_s: 280, check_s: 980, credits: 12.1, check_rounds: 1, send_backs: 0 },
  }
}

// the flags audit.py gives these entries: where a bench decision was made, an action's result
const flagsOf = (actor: AuditActor, who: string, step: string, what: string, evidence: string): AuditEntry['flags'] => {
  const differs = evidence.split('与建议不同').length - 1
  const result = /结果 (\w+)/.exec(what)?.[1]
  return { ...(differs ? { differs } : {}), ...(actor === 'person' && step === 'bench' ? { where: 'console' as const } : {}),
    ...(result ? { result } : {}) }
}
const audit = (t0: number, rows: [number, AuditActor, string, string, string, string?][]): AuditEntry[] =>
  rows.map(([dt, actor, who, step, what, evidence = '']) => ({ at: t0 + dt, iso: new Date((t0 + dt) * 1000).toISOString().slice(0, 19) + 'Z', seq: null, actor, who, step, what, evidence,
    flags: flagsOf(actor, who, step, what, evidence) }))

/** GET /runs/<id>/audit: the rb1 run (robotBoard('done')), every decision and action as audit.py records them. */
export function auditOf(b: Board = robotBoard('done')): AuditTrail {
  const r = b.run!
  return {
    run: r.id, title: r.title, requirement: r.requirement, team: r.team.name, base: r.base, status: r.status,
    entries: audit(r.started_at, [
      [0, 'person', '负责人', '', `运行开始：${r.title}`],
      [20, 'agent', '分析', 'analyst', '分析开工'],
      [900, 'agent', '分析', 'analyst', '分析完成：HL-3、HL-8 受影响', 'HL-3 HL-8 REQ-RB1-007 AC-1'],
      [920, 'app', 'app', 'gate-freeze', '关卡打开，等人批准：需求冻结'],
      [1201, 'person', 'alice', 'gate-freeze', '需求冻结批准（alice）：app 写了 checks/frozen.json，冻结 4 个文件', 'checks/frozen.json requirement.md=a1a1a1a1a1a1'],
      [1260, 'app', 'app', 'gate-freeze', '冻结之后在需求提交上跑 trace.sh：PASS', 'trace=PASS'],
      [2100, 'person', '负责人', 'gate-start', '人批准了开工'],
      [2600, 'app', 'app', 'tests-first', '测试的新测试在开工提交上都失败了，开发开工', 'test_recovery_limit'],
      [4200, 'app', 'app', 'before', '测试 8/8：全绿', 'build=PASS static=PASS unit=PASS size=PASS trace=PASS sbom=PASS fidelity=PASS twin=PASS'],
      [4600, 'agent', '评审', 'review', '审查：可以交付'],
      [4700, 'app', 'app', 'bench', '向操作台请求刷写', `请求 20261214T102500-flash-3fa1 摘要 ${PAYLOAD.slice(0, 12)}`],
      [4880, 'person', 'alice@mac (/dev/ttys003)', 'bench', '操作台批准刷写', `请求 20261214T102500-flash-3fa1 摘要 ${PAYLOAD.slice(0, 12)}`],
      [4900, 'bench', '台架', 'bench', '刷写结果 confirmed：confirmed 0.09 s after the jump', `请求 20261214T102500-flash-3fa1 摘要 ${PAYLOAD.slice(0, 12)}`],
      [5800, 'app', 'app', 'rerun', '签字前的独立重跑：BLOCKED', 'build=PASS'],
    ]),
  }
}

/** GET /audit/bench: a flash requested by a person's own tools at the console, and its decision there. */
export function benchAuditOf(at: number = raw.at): AuditTrail {
  return {
    run: '', title: '台架动作（不属于任何运行）', requirement: '', team: '', base: '', status: '',
    entries: audit(at - 3600, [
      [0, 'bench', 'bench tools', 'bench', '向操作台请求刷写', `请求 20261214T094307-flash-ac78 摘要 ${PAYLOAD.slice(0, 12)}`],
      [76, 'person', 'alice@mac (/dev/ttys003)', 'bench', '操作台批准刷写', `请求 20261214T094307-flash-ac78 摘要 ${PAYLOAD.slice(0, 12)}`],
    ]),
  }
}
