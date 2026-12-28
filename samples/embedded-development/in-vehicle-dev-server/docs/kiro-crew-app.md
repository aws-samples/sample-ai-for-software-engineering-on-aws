# Design notes: the in-vehicle scenario as a Kiro Crew app

Working notes for turning this scenario into a Kiro Crew app modelled on the
[agent-team sample](../../../agent-team-on-kiro-crew/). Decisions are recorded as they are made; open questions are
listed at the end.

## Decisions

### D1. Scope: run vstatd first, keep the seams for a team's own project

The first version runs this scenario end to end on `vstatd`. The team file and the check adapter are written so that
a team can later point them at its own project, toolchain and checks, the way the agent-team app is a general
orchestrator with an example team.

### D2. Kiro Crew runs on the user's own machine; agents have a shell, sessions auto-approve

As in the agent-team sample: the app is installed into the Kiro Crew the user already runs, and the members'
templates allow file reads and writes and shell commands. The human gates are the orchestrator's: a role after a gate
gets no session until a person approves, and the app itself, not an agent, deploys and acts on the bench after the
gate.

What this does not enforce, and the README must say so:

- An agent's shell can reach the emulated target without the app: `docker exec` into the bench runner, whose volume
  `cc1-bench-secrets` holds the target's SSH key.
- An agent can write the bench state in `~/.cc1-bench`, including approval decisions.

So in this app the physical gate, the operator console and the action record show how the guardrails work; they are
not a boundary against the agents. The claim "only `bench` can reach the target" holds only in a set-up where the
agents' shell has no Docker access and no write access to the bench state, such as the containerised build server
below. The target is emulated, so a bypass damages no hardware.

Alternatives considered:

- No shell for the agents; the app builds, checks and deploys. Rejected for the first version: every fix round waits
  for the app's checks.
- Kiro Crew in a build-server container (official image, no Docker socket, no target key). Measured on 2026-11-02:
  the official image installs and enables the agent-team app; the inner sandbox works with the official seccomp
  profile; ThreadSanitizer's `setarch -R` needs one extra rule, `personality(0x40000)`. Rejected as the default: users
  would run a second Kiro Crew with its own sign-in, knowledge and memory. Kept as an option for a team's own build
  server.

Facts found on the way (2026-11-02, kiro-cli 2.37.1, Kiro Crew 0.12.0-rc.3 on macOS):

- Write-scope rules in an agent's own configuration did not stop writes outside the allowed paths, with or without
  `--trust-all-tools`: neither `permissions.rules` with `deny`, nor `toolsSettings.fs_write.deniedPaths`, nor leaving
  `fs_write` out of `allowedTools`. The user-level `~/.kiro/settings/permissions.yaml` on that machine allowed all
  capabilities; its own `deny` rules did apply. Not re-tested on a clean machine. See also
  [kirodotdev/Kiro#7799](https://github.com/kirodotdev/Kiro/issues/7799).
- Kiro Crew's macOS sandbox (Seatbelt, `standard` level) hides `~/.docker` but does not stop connections to the
  Docker socket, and does not hide `~/.cc1-bench`.

### D3. Bench actions are approved by a person, at the operator console or on the board

The app calls `bench/cc1.sh` for deploy, restart and replay; each call waits until a person approves that action and
build digest, as the bench already does. The board adds no gate of its own: it shows each pending request with its
digest, the time left before the console's timeout refuses it, and the action record, and offers 批准 and 拒绝 next
to it (home page 准备情况 and the run's bench panel). The board does not decide: `POST /bench/decide` runs the bench's
own `benchstate.decide()`, with its rules unchanged: approving needs the first six characters of the digest typed by
the person, a request is decided once and not after its timeout, a refusal needs a reason, and the physical gate is
checked again after the approval. The decision is recorded as made on the Kiro Crew board. `bench/console.py` works as
before; the release owner signs off on the board.

Changed on 2026-11-03 at the user's request (the first version approved at the console only). It moves no boundary in
this app: per D2 an agent's shell can already write the bench state. It does remove "the approval happens outside the
agents' tools" from what the app shows; that holds only where the agents cannot reach the app's API or the bench state,
as in the containerised set-up of D2.

Alternatives considered: approvals at the console only, the board showing the commands (the first version); a board gate
in front of the console (two approvals for one action).

### D4. The triage gate asks only about the findings that need judgement

At the triage gate, a question is put to the person for each finding that the triage role proposes to justify or
defer, and for each finding where its proposal differs from the decision marked in the backlog. A question about a
justification carries the specification page it cites. The other findings are listed in the gate's document and
approved with it.

Why: a justification is where an agent can leave a real defect in place or "fix" correct code, and the scorecard
counts the justifications a reviewer overturned. Thirty questions would be approved without being read.

Alternatives considered: a question for every finding in the backlog; no questions, the triage file approved as a
whole.

How an answer is applied (step 5): each question's option A takes the proposal as it is. When every answer is A, the
app writes the triage with `approved: {by, at}` and its record `triage.json.sha256` beside the run's repository. An
answer that changes a decision (another option, or the person's own words) sends the triage back to the triage role
with the person's decisions, and the gate comes again: a fix needs its evidence and behaviour, and a deferral its
condition, which only the role that read the code can give. Before the gate, the app checks `triage.json` by the rules
of `checks/lib/common.py` (mirrored, not imported) and sends a malformed one back. Since every finding labelled
`later` is refused by those rules, "a proposal that differs from the backlog" is in practice a justification or a
deferral of a finding labelled `fix`; its question says so.

### D5. The app is a copy of the agent-team app, kept in this scenario's folder

The app lives in `app/` of this scenario, with its own name, setup and cleanup, and is changed there. The agent-team
sample stays as it is. Fixes made in one copy are carried to the other by hand. Which parts are general is decided
once this app runs end to end; a shared package for both samples can follow then.

Alternatives considered: extending the agent-team app with an embedded team and pluggable checks and deployment (one
code base, but every change here would have to keep an available sample green); a shared orchestration package first
(a refactor of the agent-team sample before anything runs here).

### D6. Six roles, tests first

| Role | Expert | Gate after it | Writes |
| --- | --- | --- | --- |
| Triage | `aidlc-developer-agent` | Triage (D4) | `triage.json` and the gate's questions |
| Architect | `aidlc-architect-agent` | Build start | The refactor plan of `Service::run()` and the work split by source file |
| Tester | `aidlc-quality-agent` | — | A failing test for each fix that needs one, before the developers start |
| Developer: fixes | `aidlc-developer-agent` | — | The fixes, in the files the split gives it |
| Developer: refactor | `aidlc-developer-agent` | — | The refactor, in the files the split gives it |
| Reviewer | `aidlc-architecture-reviewer-agent` | — | Nothing (read-only); looks hardest at justifications and at behaviour kept by the refactor |

No role deploys: the app runs the bench actions (D3), and the release owner signs off.

The roles run as Kiro agent templates, not as Kiro Crew members: `embedded-developer-agent`,
`embedded-architect-agent`, `embedded-quality-agent` and `embedded-architecture-reviewer-agent` (descriptions 「Embedded
开发」 and so on), each built from the expert's definition; a role's session boots its template. Kiro Crew 0.12 builds a
new member from its own worker and refuses one built from a template (`mate_template_unsupported`), and refuses a member
named like any template (`template_name_in_use`). The agent-team sample's templates carry the experts' own names, so the
two samples install side by side.

Why tests first: TR §4.1 asks that a test fails before its fix, which `unit.sh` cannot see. With the tester's tests
written first, the app can run them on the base commit and require that they fail before the developers start.

Alternatives considered: four roles, with triage and architecture in one role and one gate; three roles (triage, one
developer, reviewer).

### D7. Check results: who a failure goes back to, and when a person decides

- **A failure goes to the owner of the file it names.** The check adapter takes the file paths from the check's
  result (the file of a compiler error, the location of a static analysis finding, the finding of a failing test) and
  sends the failure to the developer whose write scope from the work split covers that file. A failure that names no
  file (for example `logdiff` or `runtime-limits`) goes to the default owner the team file sets for that check.
- **BLOCKED goes to a person.** A check that cannot judge (exit status 3) is not sent back to a role.
- **Repair rounds are bounded per check,** as the scenario says: three for a failing cross build, two for a failing
  log comparison. After that the unit stops and a person decides.

Checked on 2026-11-02 in `checks/lib/`: the file paths are in `reasons`, not in `details`, so the adapter takes
them from there and keeps the paths that are files of the judged project:

- `build`: compiler errors, flag problems and hidden code start with `src/<file>[:<line>]`. A link error or a
  missing libsystemd names no file.
- `static`: new findings, findings still reported and suppression problems give `<file>:<line>`. A finding that is
  gone against its triage, and triage problems, give only the finding ID.
- `unit`: only sanitizer reports name a file; a path into the check's copy of the tree (`…/work/unit/tree/src/…`)
  is taken relative to it. Failing tests, missing tests for a fix and base tests that no longer run name none.
- `size`, `trace` (commits, not files), `runtime-limits`, `logdiff` and `release` name no file.

A reason that names no file goes to the check's default owner. On the reference project as shipped, `build` FAILs
on `src/main.cpp:12:10` (the toolchain seed) and goes to the owner of `src/main.cpp`; `static` is BLOCKED by the
same header.

Alternatives considered: sending every failure to every developer who changed code; one fixed owner per check.

### D8. A scorecard view with measured figures only, in place of the CTO view

The agent-team app opens on a CTO view of a simulated organization. This app replaces it with the rehearsal
scorecard of the scenario page ("How the sample is measured"), filled in from the records of the runs: findings
fixed, justified and deferred, and justifications overturned; the times from the backlog to an approved triage, to
the first passing check run and to sign-off; build repair rounds; check failures caught before the bench, by check;
log differences and how many were real behaviour changes; bench actions approved, refused and reconciled; checks
whose result changed on the independent rerun. A figure with no run behind it stays empty. The cards and charts of
the CTO view are reused.

The scorecard's "tool calls by permission class" comes from the audit log of the `build` and `bench` MCP servers. In
this app the agents use no such server (D2, D3), so the view leaves that figure out rather than showing zero. In
`servers` mode (D17) it counts the app's own calls.

How (step 8): `GET /scorecard` reads each run's `run.json`, `events.jsonl`, approved triage and results directories,
and the bench's `actions.jsonl` (entries tied to the run by the requester the app passes to `cc1.sh`). A
justification counts as overturned when a person answers other than A to its question at the triage gate (the
send-back event names it) or a reviewer's 要改 reply names a finding the approved triage justifies on a line of its
own, `推翻说明：F-007` (naming it elsewhere, to confirm it, does not count). Findings leave
out the entries the triage added (the refactor, D13). Times are wall clock from the run's start and are not summed
over runs. Log differences are `logdiff`'s over the after-bench rounds, with how many no approved difference
explained; whether a difference was a real change of behaviour is not recorded by the app, so that figure is left
out. Reconciles count for the run whose request came last before them.

Why: the scenario publishes measured numbers only, and reports no productivity figures until a rehearsal has produced
them.

Alternatives considered: the CTO view with simulated figures for an embedded team; no summary view at all.

### D9. The app reruns every check independently before sign-off

When every role has merged and the replay on the bench has ended, the app reruns every check on the final commit in a
new results directory, from a clean build with no build cache, and then runs `release.sh`. Checks whose result
differs from the run's last result are counted on the scorecard. The sign-off button is enabled only when
`release.sh` passes, and the sign-off dialog shows the evidence page.

Why: the rerun has to be independent of any earlier cache or state; a new directory with no cache, run by the check
scripts and not by an agent, gives that without a manual step.

How (step 7): the rerun goes into `runs/<run>/results/rerun/`, emptied first. Every check removes and rebuilds its own
`<results>/work/<check>/` from `git archive HEAD` and none uses a compiler cache (checked in `checks/lib/`), so a new
results directory is a clean build. The rerun judges the commit the bench deployed, and `logdiff` and `runtime-limits`
judge the run directory of the last replay: `checks/README.md` does not ask for a fresh replay, and `release.sh`
requires that the after-deploy checks judged the build it checked, which another replay would only give after another
deploy approval. The app writes `repair-rounds.json` (rounds used and limits, TR §5.2) into the rerun's results, runs
`release.sh` there, then `evidence-page.sh` (in `servers` mode both run on the build server, D17). Checks whose
verdict differs from the run's last round are recorded with
the rerun for the scorecard. A failing `release.sh` holds the run for a person; 重试 reruns everything. The board's
`release` carries `release.sh`'s verdict, the differing checks and the evidence page's text. In `servers` mode the
page exists only after a release that passed (the build server publishes it then, D17 open question 1): when the
release did not pass the board has no page, and the person reads the release's reasons and the server's
`release.run.log` instead. A page the server says it published but the app cannot read back or check holds the run
instead, with the release's own PASS named (D17 open question 1).

Alternatives considered: a person reruns the checks and hands the results to the app; no rerun.

### D10. Setup installs the app; the bench images are built by a separate command

`setup.sh` installs the app, the knowledge source and the agent templates, in about the time the agent-team setup takes. The
build environment, the CC-1 image and sysroot, and the QEMU runner are built by a separate command. The board shows
the result of `bench/doctor.sh` and, while the bench is not ready, what is missing and the command that builds it.
Until then a run goes on with triage, architecture, tests, development and the checks that do not need the bench; it
stops before the first bench action, with the reason on the board.

Why: the Buildroot build of the target image takes long (not yet measured), and the images are not published because
the target's Linux image is used as a tool and not redistributed.

How (step 6): the team file's `bench` has, besides deploy, restart and replay, `doctor` (run by the app),
`build` and `start` (the bench owner's commands, shown on the board, never run by the app) and `baseline`, the
baseline directory; for `vstatd` it is `${sample}/bench/baseline`, the baseline committed with the bench (2026-11-18,
[bench/baseline/](../bench/baseline/README.md)). A bench owner whose correct release does not pass `logdiff` against it
records one of their own with `cc1.sh replay --kind baseline` and points `baseline` at it; the command the board shows
for that never records into the scenario folder, it records into `~/workplace/vstatd-team/baseline`. When the
before-bench checks pass on what is merged and the reviewer has let it through, the app runs `doctor.sh`; it holds
the run for a person when doctor fails, the target is off or not known, or the baseline is missing, with the command
for each. Then deploy (the artifact of `build.sh` from that round's results), replay into
`runs/<run>/bench/run-<n>/`, and the after-bench checks on that run directory. A refusal, a timeout at the console, a
target left unknown, or an app restart in the middle of an action holds the run; 重试 carries on from that step. A
failing after-bench check goes to its owner as in D7; the reviewer looks again, and the bench starts over with the new
build.

How (step 10): `setup.sh` checks Docker, git, Python, Node 22 and Kiro Crew, builds the board and installs the app
with `app/scripts/dev-install.sh`, writes `sample.json` into the app's data directory, and runs
`scripts/install-team.sh` (knowledge copy, the four templates, the knowledge source
`vstatd`); it ends with the commands for the build container (`vstatd-build:arm64` on Apple Silicon,
`vstatd-build:amd64` on x86_64: the team file's check runner names one image per architecture and the app picks this
machine's each time a check container starts, also for a run made before) and the bench. The app's data directory is `~/.kiro/crew/apps/<app>/data/`: on this machine the
installed agent-team app keeps its `runs/` and `sessions.json` there (2026-11-02). `setup.sh --dry-run` changes
nothing. Neither script has been run against a real Kiro Crew yet.

Alternatives considered: one `setup.sh` that builds everything; published prebuilt images.

### D11. A team's own project plugs in through the team file

The team file declares three things, so that a team can point the app at its own work without changing the app's
code:

- **The project:** `source`, the team's own repository, and the knowledge source with the team's own documents.
- **The checks:** a list, each with a name, its command, whether it runs before or after the bench actions, its
  default owner (D7) and its repair-round limit. A team's own check plugs in when it keeps the existing protocol:
  exit status 0 PASS, 1 FAIL, 2 usage error, 3 BLOCKED, and `<results>/<check>.json`.
- **The bench actions:** the commands for deploy, restart and replay, `bench/cc1.sh` by default. A team that swaps in
  its own bench takes on the physical gate, the approval and the action record in its own commands.

Writing `work_item`: a work item that refactors a function must not leave findings labelled `later` (or triaged
`defer`) in that function, because the refactor removes them and `static` then fails on a decision nothing can
reach. Relabel the `later` ones `fix` in `findings-backlog.md` before the run starts, and decide the deferred ones
`fix` at the triage gate. The gate warns about the ones it can see in the run's requirement and the triage's TR §4.4
entry for the work item (`plan.triage_refactor`, `plan.triage_refactor_defer`).

Alternatives considered: documentation only, with the team changing the app's code; loadable adapter modules with a
plugin API.

### D12. The app refers to the scenario's folders by path; names

Kiro Crew installs an app by copying its folder, and the agent-team orchestrator accepts a `starter` only inside the
app. The checks find the knowledge as their sibling folder (`checks/lib/common.py`), and `bench/cc1.sh` mounts its own
folder. So the app does not copy `checks/`, `knowledge/`, `bench/` or `reference-project/`: `setup.sh` records the
absolute path of this scenario's folder in the app's data, and the team file writes `${sample}/...`, which the app
replaces with that path (`"source": "${sample}/reference-project"`, `${sample}/checks/build.sh`). The checks and the
bench run from this folder, as their own READMEs describe, and the same files serve Kiro and Kiro Crew. The
container a check or the evidence page runs in has only `checks/` and `knowledge/` of this folder, read-only
(`checks.check_dirs`; `knowledge/` when it is a folder), as the build server's since #92: never the folder itself,
whose `rehearsal/` holds the answer keys that a check, which runs the project's code, could read and return in its
log. A `checks/` that is itself a symbolic link is not followed: the check is BLOCKED and the evidence page not
made. The baseline is also kept out of the `rehearsal/` beside the `checks/` the container mounts, wherever that
is. As in the
agent-team sample, the folder stays where it is after setup; after a move, `setup.sh` runs again.

Names: the app `vstatd-team`, its board titled 「AIDLC-Embedded团队」, run repositories under
`~/workplace/vstatd-team/runs/<run>/`, the knowledge copy under `~/workplace/vstatd/`.

Left out of the copy: team routing and the standards index (one team; the rules are in the knowledge and enforced by
the checks), `starters/`, `packs/`, `demo/` and the simulated CTO history.

The four AI-DLC experts this team uses are copied unmodified into `vendor/aidlc-workflows/`, so that this sample does
not depend on the agent-team sample's folder.

**A third path around the guardrails (D2):** the check results of each round are written under
`~/workplace/vstatd-team/runs/<run>/results/`, outside the worktrees so that they are never merged, but an agent's
shell can write there too. The README lists it with the other two.

### D13. Every commit after the triage's base cites a finding, the refactor included

`trace.sh` judges every commit from the triage's `base` to `HEAD` and requires each to cite a finding (TR §7.2). Two
things follow, and neither changes a check:

- **The refactor is a triage entry.** No backlog finding covers the split of `Service::run()`, so the triage role
  adds it under TR §4.4 as the next free ID (F-031 on the shipped backlog), with `added.found_by` naming the work
  item, decision `fix`, evidence `build`, `behaviour: false`; the log comparison shows that behaviour is kept. TR §4.4
  and `checks/README.md` say that a change the work item asks for is added this way.
- **The app's own commits cite what they carry.** The triage's `base` is the run branch's head once the build-start
  gate is approved and its decisions are committed; the roles commit their own work with the finding IDs (and, for a
  fix that touches behaviour, a fact entry) in the message; the app's merge commit lists the finding and fact IDs of
  the commits it merges.

How (step 5): the build-start gate is the last human gate of the team file. From the base on, the app does not commit
a role's leftovers: a role with uncommitted work, or a commit that `trace.sh` would refuse (no finding, a finding the
triage defers, a behaviour fix without one of its fact entries), is sent back before its merge, in a round of its own.
Carrying the IDs of the role's other commits into an app commit was not chosen: it would tie files to findings the role
never tied them to, and `trace.sh` would pass on that guess. The merge commit ends with `Findings: …` and, when the
merged commits cite fact entries, `Facts: …`.

Alternatives considered: `trace.sh` accepting work-item IDs (a change to a check the agents cannot change); leaving
the refactor out of this version.

### D14. Audit trail

Every decision and action of a run leaves a record a person can read on the board and download, as AI-DLC keeps
`aidlc-docs/audit.md`. `backend/team/audit.py` builds it from what is already recorded, and nothing else: the run's
`events.jsonl` (run start, each role's work and replies, gates opened and decided with the person's answer to each
question, merges with their commit, every check round with its verdicts, tests first, the bench steps, the rerun,
sign-off) and the bench's `actions.jsonl` records of the run's own requests (`requested_by == "vstatd-team <rid>"`):
request, decision (who decided, on the board or at the console, from `by`), the physical gate, the action's result and
the target state. Each entry names its actor (人, AI, app, 台架), who, the flow step, what happened and the evidence;
what has no record is shown as —. A person's name is recorded where the board asks for it (the triage gate, sign-off);
other gate decisions are the dashboard owner's and read 负责人.

`GET /runs/{rid}/audit` (JSON, `?format=md`, `?format=json`), and the 审计记录 panel on the board; `GET /audit/bench`
for the bench requests no run made, on the home page under 准备情况. At sign-off the app writes `results/audit.md` and
`results/audit.json` next to the run's repository (not inside it, so `trace.sh` and `release.sh` see the same tree)
and the sign-off record carries their sha256. The files are written after the sign-off event, so they include it; the
record cannot include its own hash.

Alternatives considered: a separate audit log the app appends to (a second record that can drift from the events);
writing the audit into the run repository (a commit `trace.sh` would judge).

### D15. A person registers what a check found and hands it to a role

A check can find a defect that is not in the backlog (TR §4.4), or one whose fix lies outside every role's write
scope; the run is then held for a person (交给人决定, D7) with nothing for 重试 to change. On a run held after the
checks, 「补登发现并交给角色」 (on the check wall's held box and the flow strip) opens a dialog filled in from the held
check: the tool, `file:line` from its first reason, that file as a path, and the next free ID. `POST /runs/{rid}/finding`
appends the finding to the approved triage with `added: {found_by: "checks/<check>.sh", tool, location}` and the
person's decision, checks the whole triage by the checks' rules (400 with the problems; nothing changes), and writes
`triage.json` and its `.sha256` again, `base` unchanged: the person is the one approving it. The role named may write
the paths given from then on (a path its scope covers already, such as `tests/test_a.cpp` under `tests/**`, is not
added again; kept in the run's team, so the merge and the attribution of failures see them; a test
file given this way does not make the role the test writer), and the audit shows the registration as the person's
action. A finding added already may also go to the tester (再加路径): the test a unit-test finding still lacks
(TR §4.1) is the tester's to write, so the developer is never given `tests/**`. With 「接着运行」 the hold ends, the
check gets one more round (`granted` in `repair-rounds.json`), the role
one more attempt, and its session continues with the check's reasons, the findings registered since the hold, the
paths added and the rule to cite them. Without it the run stays held, so several findings can be registered before
the run goes on.

Alternatives considered: the person editing `triage.json` and its record by hand (the app would not know the scope or
send the round); widening the work split at the start gate (the defect is found later).

### D16. The board in Chinese or English; the agents keep working in Chinese

The board's fixed text is in two dictionaries, `ui/src/i18n/zh.json` and `en.json`, one key per string, read with
`t(key, params)`. 「中文 / English」 in the app bar picks the language; the choice is kept in this browser's
storage (Chinese until someone picks English) and switching reloads the page. Dates, times and numbers follow it.

What the app says carries a `code` and its `params` beside its Chinese `text`: every event, why a run cannot be
signed off yet, why the bench is held, and the segments of 交付详情 (`backend/team/messages.py` holds the templates
in both languages; the board has the same ones as `ev.<code>`, and a test keeps them equal). In Chinese the board
shows `text` as the app wrote it; in English it renders the code. An event with no code (a run recorded before this)
shows its `text`; `events.jsonl` is not rewritten. `GET /runs/{rid}/audit?lang=en` gives the audit trail in English;
the `audit.md` written at sign-off stays Chinese, because its sha256 is on the sign-off record. The team file gives
its roles' names, stages and gate labels in English (`title_en`, `stage_en`, `gate_label_en`) and its working
language (`"language": "zh"`).

The params go out through the same redaction as the text (`/events`, `/flow` and the board), since the English board
says an event from them. Sending work back at a review gate takes `打回：` or `Send back:`, with a role's key, its
name or its English name. The board's counts in the work-split grid come from `flags` on the audit entries, not from
their words, so the English trail counts the same. The English audit downloads as `audit-<run>.en.md`, so it is not
taken for the signed `audit.md`. The status lines (why a run cannot be signed, why the checks or the bench hold it)
go out redacted like the events, and the redaction marker is `[REDACTED]` in both languages. An error is said by its
code (`err.<code>`, one for every code the app answers with), with the app's own message where it carries a reason
passed on. A reviewer's `DONE:` line is read in either language (可以交付 or "Ready to deliver", 要改 or "Changes
needed"), so a reviewer writing English is understood once the agents' working language becomes a switch.

Not translated: finding IDs, check names, file paths, commits and commands; what people and agents write (notes,
summaries, replies, the agents' documents); the reasons the app passes on from the checks and the bench; the roles'
briefs, the task template and the default request, which are what the agents read.

The agents' working language is a separate switch, not made here: their briefs, the task template, the triage
questions and the documents they write are Chinese whichever language the board shows. `"language"` in the team file
records it; making it switchable means a second set of briefs and templates, and checking that what the agents write
in the other language still passes the checks that read it (the triage, the commit messages).

Alternatives considered: translating `text` in the backend for each request (it would have to parse every wording
an older run's events have); one language per installation (the person at the board and the one reviewing the audit
may not read the same one).

### D17. App 通过 build / bench 服务器跑检查和台架

Decided on 2026-11-16 and implemented in `backend/team/servers.py`; one delivery ran end to end in `servers` mode
on 2026-11-17 (run `r11170658`, at the end of this section). The release check and the evidence page of the
independent rerun went through the build server afterwards (#42 and #45, merged on main); that part has run on
stand-in servers only, never on a real server or a real run.

**Two modes, one switch.** The team file's `"connectors"` picks one, `"direct"` by default, and 设置
(`GET` / `POST /settings`, `backend/team/settings.py`) overrides it without an edit of the team file or a reinstall:

- `direct` is what D7, D9 and D10 describe: the app runs the checks in its own containers and calls `bench/cc1.sh`.
- `servers` makes the same steps tool calls of the [`build`](../mcp/build/README.md) and
  [`bench`](../mcp/bench/README.md) MCP servers, through the app's own stdio client (`backend/team/mcpclient.py`,
  no MCP SDK in Kiro Crew's Python). Both servers run as the current user, which `mcp/build/README.md` (Running)
  says suits a trial only. The team file's `servers` gives the two command lines, each with the server's
  `--config` and `--role developer`; the app reads the work tree, the triage file, the state folders and the bench
  timeouts from those configuration files. The same command lines with `sudo -n -u buildsrv` and `-u benchsrv` are
  the separate-user set-up. Set-up steps are in `app/README.md` (Servers mode).

**设置 holds the app's own settings, never a server's.** `settings.json` in the app's data directory carries the
mode, each server's `--config` path, the direct-mode baseline, the Docker the direct-mode checks run
(`check_runner.docker`'s first word and a `-H <host>`) and `board_decides`. Every default is read from the team file,
so an install with no settings file behaves exactly as this section describes; a save is validated first and written
in one step (`board_decides` and the Docker runner and host every time, the other fields only where they differ from
the team file), and both routes are the dashboard owner's alone
(`httpkit.Kit.deny`). A stored field that no longer passes when it is loaded is listed on 设置 and the team file's
value is used. That guard covers the routes
only: an agent's shell runs as the same user and can edit `settings.json` directly (turn `board_decides` on, swap
`docker.runner`), as it can the bench state
([D2](#d2-kiro-crew-runs-on-the-users-own-machine-agents-have-a-shell-sessions-auto-approve)); the boundary against
that is running Kiro Crew as another user or in a container. The two servers' configuration
files stay the servers': the app keeps their paths, reads them, and writes neither. In servers mode 设置 and
`GET /readiness` both report whether the build server's `[paths]` has `bench_results`, `bench_runs` and
`bench_baseline` — the inputs `run_check release` needs, all three or none in `mcp/build/config.example.toml` — and,
when they are missing, 设置 gives the three lines to paste, derived from the bench server's own `state` and
`baseline`. A person pastes them in the server's own file; the app cannot, and the server would refuse a file it does
not own (`check_trusted()`). Those lines spell the home folder out rather than `~` — the one exception to `display.py`
— because that server expands no `~`. The baseline is the one path the checks' container sees (bind-mounted
read-only), so it is kept an existing folder below `${sample}/` (not in its `rehearsal/`) or
`~/workplace/vstatd-team/` (not a folder holding a `rehearsal/`, such as the scenario folder in it), or at or below
the app's data directory's `baseline/` (not its `runs/` or `sample.json`), resolved with `realpath`, never the home
folder and with no dot folder below that root. A link above a root is followed (`~/workplace` on another disk,
`$HOME` itself a link, `${sample}` set through a link); a root that is itself a link (a `~/workplace/vstatd-team`
that links to `~`, to `~/.ssh` or to another user's home) or resolves to the home folder or above it allows nothing,
and so does one that a link on its way moved into a dot folder of the home folder or into a folder beside it
(`~/workplace` linked to `~/.ssh` or to another user's `workplace`; beside is judged by the folder above `~` both
as `$HOME` writes it and as it resolves, so with `/home/alice -> /data/alice` both `/home` and `/data` count; the
home folder is found by `stat`, so another spelling of it counts too); 设置 and the check before `docker run` name
the root and say why. A `baseline/` that links out of the data directory allows nothing either. A baseline saved in
设置 before these rules that is outside them is dropped when the settings are loaded, and runs use the team file's
value instead. The checks mount and give the
baseline as it resolves when the container starts, and check it again on that path by the same rules, with the app's
data directory (the service hands it to the checks; a run's work tree is under `~/workplace/vstatd-team/runs/`, not
in it): one that no longer holds (a link swapped since 设置 saved it) starts no container and is BLOCKED for a person
with the reason. Between that check and Docker resolving the mount source itself there is a short window, which is
accepted: swapping a folder on that path needs write access above the baseline, and anyone with that access, an
agent's shell included (it runs as the same user, D2), can already read those files directly; a check container can
write only its round's results folder, the rest of `runs/<run>` is mounted read-only. A run in progress keeps who approves its bench requests: `POST /bench/decide`
reads that run's own team, and a restart does not rewrite it from 设置.

The agents do not get the servers: as before, only the app runs checks and bench actions. What a person approves,
and the D7 rules (attribution to a file's owner, BLOCKED to a person, the repair-round bounds), stay as they are. A
server's refusal (`ToolRefused`), a call that times out (`McpTimeout`, the client then ends the server) and a server
that exits (`McpExited`) hold the run for a person like BLOCKED, with the server's own message. Such a check takes no
repair round and goes to no role; 重试 asks the server again (the round of checks, tests first, or the bench step).
For the rerun's release check that is the bench panel's button 「重试，从「独立重跑全部检查和 release.sh」接着做」
(English board: "Retry, carrying on from …"): the run ends held at the rerun step, and 重试 runs the whole rerun
again, the release on the build server included; the header's servers 重试 (`servers_held`) is not used for it.

**Each step and its tool.**

| App step | Server and tool |
| --- | --- |
| Before-bench checks (D7) | build `run_check` `build`, `static`, `unit`, `size`, `trace`, one call each |
| Tests first (D6) | build `run_check unit` on a temporary commit (below) |
| Deploy | bench `lease_acquire`, `request_deploy`, `lease_release` |
| Replay | bench `lease_acquire`, `request_replay`, `lease_release` |
| After-bench checks | bench `lease_acquire`, `run_check` `runtime-limits` and `logdiff`, `lease_release` |
| Independent rerun (D9) | build `run_check` for each before-bench check, bench `run_check` for each after-bench one |
| Release and the evidence page (D9) | build `run_check release`, then build `read_result release` for the page |

- Each build `run_check` judges a clean clone of the work tree's committed HEAD with no cache, which is also what
  D9's rerun needs.
- `bench/doctor.sh` stays as the bench step's readiness read (D10); `bench_status` is not called.
- `request_deploy` deploys the build that `build` published last; the app checks that it is the round's commit.
- `request_replay` writes into the bench server's `runs/run-<n>`, not the run's `bench/` folder; the after-bench
  checks judge that replay, and a `run_check` answer naming another run (another session replayed between the
  steps) is BLOCKED for a person. In tests first, a result for another commit than the temporary one is too.

The app keeps each call's `result` (the check's own result file) as `results/<round>/<check>.json` beside the run's
repository, so attribution, the board, the audit trail and the scorecard read the same files as in `direct` mode.

```mermaid
sequenceDiagram
    participant A as App
    participant B as build server
    participant C as bench server
    participant P as Person at bench/console.py
    A->>A: move the work tree to the round's commit
    A->>B: workspace_status (HEAD is that commit, no changes)
    loop build, static, unit, size, trace
        A->>B: run_check
        B-->>A: verdict and result
    end
    A->>C: lease_acquire, request_deploy
    C->>P: request with the build's digest
    P-->>C: approve
    C-->>A: deployed, digest read back
    A->>C: lease_release
    A->>C: lease_acquire, request_replay
    C->>P: request
    P-->>C: approve
    C-->>A: run-n
    A->>C: lease_release
    A->>C: lease_acquire, run_check runtime-limits and logdiff, lease_release
    Note over A,C: independent rerun on the final commit
    A->>B: run_check for each before-bench check
    A->>C: lease_acquire, run_check runtime-limits and logdiff, lease_release
    A->>B: run_check release (reads the bench's published results)
    B-->>A: verdict, and the page it published when it passed
    A->>B: read_result release
    B-->>A: the evidence page and its SHA-256
    Note over A,P: sign-off enabled when release passed; the person reads the page
```

**Fixed paths, and one run at a time.** The build server's `paths.workspace`, `paths.triage` and `paths.state` are
fixed in its configuration (`mcp/build/buildserver/core.py`), and before every call it checks that each mounted
folder is still the one it saw at start, by device and inode (`check_mounts()`). So:

- **Work tree:** `~/workplace/vstatd-team/server/worktree`, a repository of its own (`git init` by the app the
  first time, marked by a file in its `.git`). A repository without the mark is refused: `checkout --force` and
  `clean -fdx` would lose its untracked files, so a `paths.workspace` pointing at a project is caught. A `git worktree`
  does not work: its `.git` points outside the folder the server mounts. Before each
  round the app fetches the run's branches into it, runs `git checkout --detach <commit>` and `git clean -fdx`
  there, and requires `workspace_status` to name that commit with no changes. The folder is moved
  in place and never removed or recreated.
- **Triage folder:** `~/workplace/vstatd-team/server/triage/`, the folder of `paths.triage` in both servers.
  Before each server session the app copies the run's approved `triage.json` and `triage.json.sha256` (the ones
  beside the run's repository, which D4 and D15 write) there when they differ, so a triage D15 changed is the one
  the next check judges. The files are replaced, the folder is kept.
- **One run at a time:** the servers' state is one per installation: `build`'s published results, its repair count
  and its HEAD, and `bench`'s runs and published results. So a run takes the servers at its first server call and
  keeps them until it is done, stopped or hidden, or until it fails for a reason that does not wait for a person; a
  run held for a person (the servers, its checks or its bench step) keeps them (`server/holder.json`, beside the
  work tree, names the run). Another run in `servers` mode is held before its first server call, with the run
  that holds them in the reason.
- **Bench state:** in the trial the bench server's `paths.bench_state` is the user's `~/.cc1-bench`, the same as
  `bench/cc1.sh` uses in `direct` mode.

The app starts the `build` server for each check round and the `bench` server for each bench step (deploy, replay,
the after-bench checks), and ends each session afterwards; each start checks the folders again. The bench steps are
separate ticks of the run, and a session does not outlive an app restart, so the lease is held per step, not across
the whole bench: acquired, used and released in each one. Between two steps nothing of the app holds the target;
another session could take the lease then, and the replay would run on what that session left. The one-run rule
keeps other runs out; the bench owner keeps other sessions out. A physical call waits for the person, so its client
timeout is the server's approval timeout plus the action's (300 s plus 600 s for a deploy, plus 900 s for a replay,
by default) and a minute more.

**Tests first.** `run_check unit` judges HEAD only, so the app makes HEAD the code to test: in the work tree it makes
a detached commit with the base commit's code and the tests of the round's commit (what `tests_first()` builds
today), runs `run_check unit`, reads the `FAILED Suite.Name` lines of its `reasons`, and moves the work tree back to
the round's commit. The commit is on no branch and never reaches the run's repository. Two differences from
`direct`:

- `unit.sh` builds plain, ThreadSanitizer and AddressSanitizer, where `direct` builds plain only, so it takes longer.
- `unit.sh` lists at most ten failed tests per build. With more new tests than that, the app cannot tell which ones
  passed on the base and holds the run for a person.

The unit result `build` publishes for the temporary commit is replaced by the next round's unit check; the rerun
runs every check again before release.

**Bench.** The lease belongs to the bench server's session; a session that ends gives it back. While `request_deploy` or
`request_replay` waits, the board shows the pending request read from the bench state (as today, D3): the action,
the digest, the time left, and that it is approved at `bench/console.py`. The bench server names itself and its
session as the requester (`bench MCP server (role developer, session …)`), not `vstatd-team <rid>`. So the app takes
the session from the session's lines in the bench server's audit log and keeps it in `runs/<run>/servers.jsonl`
before the physical call (the board ties the waiting request to the run by it), with the request ID each call
returns in the bench step's actions. The audit trail (D14), the flow strip and the scorecard count a request as the
run's when it names the app or one of those sessions. A refusal at the console,
the physical gate, an approval timeout or a failed action reaches the app as a refusal. The run is held with the
server's message and nothing is retried. After an interrupted action the bench marks the target `unknown` until a
person reconciles it at the console.

**Approvals stay at the console.** In `servers` mode the requests are written to the bench state as before, but the
board shows them without 批准 and 拒绝, as the scenario README advises for a demo on one machine. With the servers
as their own users the board could not approve anyway. It approves by writing the bench state as the app's user
(`benchstate.decide()`, D3), and the bench server requires every folder down to that state to belong to root or its
own user and to be writable by no other user (`check_trusted()`). If the app's user could write it, so could the
agents, who run as the same user. In the trial the buttons would still work, so they are turned off by design and not
by permissions. `POST /bench/decide` answers 409 (`decide_off`) in this mode. For a trial where a person presents
from the board, `servers.board_decides: true` in the team file — or `board_decides` on 设置, which overrides it —
turns the buttons on again for the next run (a run in progress keeps its own), as in direct mode: it
takes no protection away while the servers run as the current user, and does nothing once they run as their own
users (the board cannot write the bench state then). Added on 2026-11-17 at the user's request. It is the dashboard
owner's switch either way: 设置 refuses a request that is not theirs, as every route of this app but `/health` does.

**Scorecard.** "Tool calls by permission class" (D8) comes from both servers' `audit.jsonl`: the lines each of the
run's sessions wrote (`servers.jsonl` keeps the file's size when the session started and ended). Each call
writes a `started` line and a line with its outcome; a call refused before it starts writes only the second, so the
count is of outcome lines, with those the servers refused. The `lease_release` a bench session writes for itself
when it ends is not counted. The figure counts the app's calls; the agents make none.

**Open questions.**

1. **The evidence page.** *Answered on 2026-11-20 for a release that passed; open for one that did not.* Neither
   server has a tool of its own for `checks/evidence-page.sh`, but the page needs none: `mcp/build` runs the script
   itself after a `run_check release` that passed and publishes the page beside its results (`core.py`
   `evidence_page`, #45). That answer carries the page's outcome and SHA-256, never the page, and `read_result
   release` returns its text and digest (`core.py` `_read_result`). So the app calls the two tools it already has:
   the release round reads the page back and keeps it as `results/rerun/evidence.md`, where `direct` mode's own
   `evidence-page.sh` leaves it and where the sign-off dialog reads it. The app does not import the server's code.
   A page the server did not publish is left out: the release verdict stands, the dialog shows no page, and a person
   decides. A page the server says it published but the app cannot have whole and checked is not kept, and the
   release is BLOCKED for a person with its own PASS named in the reason (the release check did pass; the page is
   what is missing): a `read_result` the server refuses or exits during, no page read back, a `run_check` answer
   with no SHA-256, and a page whose own SHA-256 is not the one `run_check` reported (another call published over
   it in between, or bytes the server could only read with `errors="replace"`). The digest judged is of the text
   read back, so it is of the bytes the app keeps. The team file's `evidence_page` still says whether the team wants
   a page, and nothing is read back without it; in `servers` mode the command itself is the build server's to run.
   Still open: the server publishes a page only after a release that passed, and `run_check release` drops the
   last one first, so when the release did not pass the board has no page, while `direct` mode's page has a section
   on why. The person then reads the release's reasons and the server's `release.run.log`. A page on a failure too
   needs a change in `mcp/build`, for its owner to decide.
2. **The log comparison's repair rounds.** `build` counts the cross build's (its `repair.json`, reset by a person
   with `buildserver.admin reset-repair`) and writes `repair-rounds.json` with that count only. Who counts
   `logdiff`'s two rounds for `release.sh` is asked on #42 too; until then the app counts both, as now, and a
   refusal of `build`'s own bound goes to a person. Seen in `r11170658`: the seeded toolchain defect was fixed only
   after the fourth failing build, once a person had registered it (D15), so the server refused the next build
   (`cross attempts failed 4 times in a row`) while the app still allowed rounds. A person reset the count with
   `buildserver.admin reset-repair` and 重试 ran the round again. The two counts disagree whenever a fix needs a
   person first. What the app does about it (2026-11-18, after `r1117e6af` stopped on the bare refusal): mcp/build
   has no read-only tool for the count, but every `run_check build` answer carries `repair` (`failures_in_a_row`,
   `limit_retries`), and the app keeps the last one with the run. Before a round of the checks before the bench,
   when one more failure reaches the bound (`failures_in_a_row >= limit_retries`), it calls nothing and holds the
   round for a person: the board says how many cross attempts failed in a row and the bound. mcp/build refuses only
   past the bound, so at `failures_in_a_row == limit_retries` the board says that one more failure makes the server
   refuse and that 重试 uses the last attempt, with no reset command (a reset there would wipe the server's count
   early). Past the bound, the board gives the `buildserver.admin reset-repair` command with the build server's
   config file from the team file. The app never resets the count. A person's 重试 there lets that one round run. A
   refusal at the bound (a new run that finds the count past it) is worded the same, with the same command. The app
   does not read the server's state folder, and a reset by hand is seen only in the next answer. The hold before
   the call is a convenience only: the roles' own `run_check build` calls move the server's count too, between the
   app's rounds, so the count the app keeps can be behind. What holds is mapping the server's refusal to the same
   hold and command.
3. **Handing over the approved triage under separate users.** The app's user cannot write a folder of `buildsrv`.
   Not decided: a triage tool of the server, or a person copying the approved file into place.
4. **Release.** *Answered on 2026-11-20.* #42 (merged) lets `run_check release` read the bench server's published
   results, so `servers` mode now runs the rerun's release check on the build server, in the same session as the
   page above: the work tree at the final commit, `workspace_status` first, then `run_check release`. The result
   lands where `direct` mode leaves it (`results/rerun/release.json` and `release.run.log`), so the board, the
   audit trail and the scorecard read the same files. The app no longer mounts the input files into a container of
   its own: the build server finds the bench's results through its `paths.bench_results` and re-checks each input's
   sha256 itself. A refusal, a timeout or a server that exits is BLOCKED and sign-off stays shut (D7), with no
   retry of its own. Left open: the server's results folder holds the last result of each check, not of each round.
   The rerun's own before-bench round is the last thing the build server ran, so release judges that round, but a
   role's own `run_check` in between would be what it sees instead. `judge()` on the server refuses a result for
   another commit, and `release.sh` re-checks the recorded sha256, so a mismatch shows up as FAIL or ERROR, not as a
   quiet pass. A results folder per round on the server would close it; that is the server owner's to decide.
   Not run yet on a real build server or a real run: the whole path above is covered by the app's stand-in servers
   only.

**Trust boundary.** `servers` mode connects the app to the servers' interface, and no more. With both servers
running as the current user, an agent's shell can still write their state, audit logs, published results, the
triage folder and the bench state, and can reach Docker. The three paths of D2 and D12 stay open. Only separate
server users (`buildsrv`, `benchsrv`), with the agents unable to reach Docker, close them.

Measured in the read-only trial (2026-11-16, Apple Silicon Mac, both servers as the current user, MCP SDK 2.3.0
servers, protocol 2025-11-25): `build` with role `developer` on a clone of `r11032637`'s final commit and its approved
triage, `bench` with role `reviewer` (read-only only):

| Server | Call | Time | Answer |
| --- | --- | --- | --- |
| `build` | start and `initialize` | 837 ms | protocol 2025-11-25 |
| `build` | `workspace_status` | 458 ms | the commit, no changes |
| `build` | `run_check build` | 3,529 ms | PASS, the same digest as the first delivery's round 4 and rerun |
| `build` | `run_check static` | 19,933 ms | PASS, 9 findings, consistent with the triage |
| `build` | `read_result build`, `read_result static` | 35 ms, 28 ms | the published results |
| `build` | `run_check nope` | 28 ms | refused: the check is not one of the six |
| `bench` | start and `initialize` | 585 ms | protocol 2025-11-25 |
| `bench` | `bench_status`, `read_actions` | 339 ms, 2 ms | the target's state, the action record |
| `bench` | `request_deploy` | 1 ms | refused: role `reviewer` is not granted `physical` |

Each audit line held `t`, `role`, `tool`, `class`, `args` and `outcome`, and on the outcome line `duration_ms`,
`exit_status`, and where there is one, `verdict`, `digest` or the refusal's `detail`; `bench`'s lines also name the
session.

**Seen in the servers-mode delivery.** Run `r11170658` (2026-11-17, Apple Silicon Mac, both servers as the
current user, the same work item as `r11032637`). It reached sign-off: `release.sh` PASS on the rerun (`every check
passed on 8d790aa6e812; vstatd 8bf5b6b7df95`), no check differed on the rerun, 141.2 credits. Bench actions were
approved on the board (`servers.board_decides`, added during the run).

| What | Figure |
| --- | --- |
| Tool calls by permission class | read-only 9, controlled-write 52, physical 3 (deploy timed out, deploy, replay) |
| Server sessions | 17 (build 10, bench 7); 48 build and 17 bench outcome lines in the audit logs |
| Tests first | one `run_check unit`, 50.2 s (plain, ThreadSanitizer and AddressSanitizer builds) |
| A round of the before-bench checks | 61 to 91 s when all five ran; seven rounds |
| One check, over the rounds | build 4.2–7.4 s, static 19.4–35.4 s, unit 26.0–43.0 s, size 1.2–2.5 s, trace 1.5–2.7 s |
| Deploy, replay | 26.5 s and 26.6 s each, from the request to the result, approval included |
| After-bench checks | 1.2 s (runtime-limits 0.8 s, logdiff 0.4 s) |
| Independent rerun | 72.9 s on the servers, then `release.sh` direct (at the time of that run) |

The times are the servers' `duration_ms` and leave out the app's tick. The run's wall clock, 09:54 to 16:31, holds
four and a half hours of waiting for a person and is not a measure of the work.

The run found these in the app, each fixed with a test and installed during the run; none was in the servers:

- **The servers did not find `docker`.** Kiro Crew's gateway runs the app with PATH `/usr/bin:/bin:/usr/sbin:/sbin`;
  the app now starts the servers with docker's folder first on PATH.
- **No role session opened.** An app update removed the folder's `.app_secret`; the app asks the gateway's
  `AppContext.app_token()` when there is none.
- **A 要改 review read as no verdict** (an earlier run, `r1116064b`): the reviewer's reply quoted `` `DONE:` `` in its
  prose and that line was taken as the summary, so the run ended done with failing checks. A `DONE:` right after a
  backtick is no longer one, and a run whose last round still fails is looked at again before it can end.
- **A new defect used up a role's rounds.** A developer fixed what the checks found and cited an ID the triage did
  not have (F-032); `trace.sh` sent it back until its rounds ran out and the fix was never merged. The run is held
  for a person to register it (D15) instead; the same commit is then merged.
- **重试 did nothing after the build server refused.** The refused build left size BLOCKED and the hold was not taken
  as the servers'; and with no failed role the board showed no 重试. Such a hold is the servers' now, with a 重试
  button of its own (`servers_held` on the board).
- **The board offered no way to approve.** At the user's request, `servers.board_decides` (above).

Not fixed: when a person's decision at a review gate ran `git reset --hard` in a role's work tree, the app recorded
three files of the run branch as written outside the role's scope; the merge was not affected.

Alternatives considered: the agents calling the servers themselves (the open trust-boundary question of
`mcp/bench/README.md`, for after this); keeping tests first in `direct` mode (no temporary commit, but one check
outside the servers); a `git worktree` as the server's work tree (its `.git` lies outside the mounted folder).

### D18. The app reports how big each commit is; the refactor commits a move and a change separately

In `r11170658` (D17) the fix commits had 1 to 49 changed lines, but the refactor's first commit, `c6579f9`, had 796:
448 moved and 348 not, and `754eaaa` had 156: 73 moved and 83 not. The reviewer got `git diff base HEAD` as plain
text and had to find the 348 lines that really changed among the 796.

Decided on 2026-11-23:

- **The prompts** (`app/team/team-vstatd.json`). The architect writes each step of `refactor-plan.md` as two commits:
  a move (code moved, the new function's signature and its call added, its body unchanged), then a change, and names
  the findings the change fixes, only those the triage decided to fix. The refactor developer commits them in that
  order, `[dev-refactor] F-031 搬移：…` citing only the work item, then `[dev-refactor] F-031、F-023 修改：…` citing
  every finding it fixes: each finding the triage decided to fix (F-022, F-024 and F-026 always; F-023 and F-025 as
  the triage decides) has to be cited by some commit, or `trace` fails (D13), and one the triage did not decide to fix
  or justify must not be cited, or `trace` fails too. A finding the move itself removes is cited in the move commit,
  after F-031, which says the move removed it. The fix developer makes one commit
  per finding, an inline suppression for a justification included. The reviewer also gets the table below and reads
  commit by commit (`git show <sha>`): a move only for whether its content stayed the same, the changes and fixes
  closely. TR §7.2 and the task template are unchanged.
- **The figures** (`app/backend/team/commits.py`). For each non-merge commit of `base..HEAD` on the run branch: its
  role and findings (from the `[role] F-nnn …` its subject starts with), files, lines (added + removed), moved and
  not moved. The app's own commits are listed apart and not counted: `[run] …` (gate decisions, merges) and the
  subject `[role] （app 代提交）` exactly, which also starts with a role's tag and so is recognised first. Each run is
  measured once into `results/commit-sizes.json` with the HEAD it was taken at, and again when HEAD has moved since:
  it is looked at before a reviewer's round, in the tick that ends the run, and before the scorecard is read. Once the
  run has ended, HEAD is compared one last time and the file is marked `final`; from then on it is read as it is
  while HEAD stays at the commit it was measured at, and measured again if a resumed run (a retry) has merged more.
  A measurement that fails is not tried again, and not warned about again, until HEAD moves. An imported run has none.
- **Where they show.** The reviewer's task (a table, oldest first), the scorecard (each run's not-moved lines per
  commit, the most and the median, and which commit was the biggest: measured figures only, D8) and the sign-off
  card (every commit, most not-moved lines first). The commits are counted from the run's base, the requirement
  commit, so the triage's, the architect's and the tester's are listed too; trace counts from the triage's base, so
  the two lists can differ by a few commits.

How moved lines are counted, fixed so that the same git gives the same numbers:

```
git -c color.diff.oldMoved=blue -c color.diff.newMoved=yellow -c color.diff.oldMovedAlternative=blue \
    -c color.diff.newMovedAlternative=yellow show --format= --color=always --color-moved=zebra \
    --color-moved-ws=allow-indentation-change <sha>
```

Each `+` or `-` line is counted by the colour it starts with: blue or yellow is moved, red or green is not. The app
also sets those two colours and the bold of the headers, so no colour setting in a repository changes the count.
git marks a block as moved only when it has at least 20 letters or digits, so a shorter move counts as not moved
and the not-moved figure is usually high. A block copied to several places counts every copy as moved, though: a
6-line block removed from one file and added to two others is 18 lines, 18 moved, 0 not moved, although 6 of them
are new code. The user's global and system git configuration is not read, but the
repository's own `.git/config` and `.gitattributes` still are, so a setting there (for example `diff.renames`, or a
`textconv`) can change the count. A binary file and a pure rename count as 0 lines, as in `git diff --numstat`. Read only on the `r11170658` work tree, this gives `c6579f9`
796 / 448 / 348 and `754eaaa` 156 / 73 / 83.

Why reported only: nothing has measured yet what size a reviewer can read well, so no check fails on it, nothing is
sent back, and the merge is unchanged. No limit goes into `checks/limits.json` for now either: every value there
cites its source in the knowledge, and none states one. Once rehearsals have produced figures, TR or CC1-PN can
state a limit and a check can cite it.

Alternatives considered: a size limit that fails a commit (no source for the number); the reviewer computing the
moves itself (each review would do it differently); counting moves with a diff of our own (git's is already there
and its minimum block is documented).

## Implementation plan

Each step ends with its verification; a step is done when that verification passes. Steps 1 to 11 run without the
bench images; step 12 needs them.

1. **Copy the app.** Copy `agent-team-on-kiro-crew/app/` to `app/`; rename it `vstatd-team` (manifest, namespace,
   data paths); remove what D12 leaves out with their tests; keep the minimal built-in team for the tests.
   *Verify:* the remaining backend tests pass; `npm run check` in `ui/` passes.
2. **Paths and the team file.** `paths.py` and the `${sample}` substitution; `team-vstatd.json` with the six roles
   and two gates of D6 and the declarations of D11; the task template. *Verify:* tests for the team file's
   validation and the substitution; a test run repository is created from `reference-project/`.
3. **Check adapter.** First read every check's result file for the file paths D7 needs. Then: run the team file's
   check list in the build container, in the background so that the tick is not held; the exit status protocol; one
   results directory per round outside the worktrees; failures to the owner of the file, else the check's default
   owner; BLOCKED and exhausted repair rounds to a person. *Verify:* tests with stand-in check scripts for each exit
   status and each routing case; `build.sh` and `static.sh` run once through the adapter on `reference-project/`.
4. **Tests first.** After the tester merges, the app runs the new tests on the base commit and sends them back to
   the tester when any of them passes there. A send-back round that changes nothing or fails, or a tester out of its
   rounds, fails that role and ends the run for a person; 重试 gives it that round again. *Verify:* a test with a new
   test that passes on the base commit.
5. **Triage gate.** `triage.py` turns `triage.json` and the backlog into the gate's questions (D4). *Verify:* tests
   on a triage file with fixes, justifications, deferrals and a disagreement with the backlog.
6. **Bench.** `bench.py` calls `cc1.sh` for deploy, restart and replay, and reads the pending requests, the action
   record and the result of `doctor.sh`; a run stops before its first bench action while the bench is not ready.
   *Verify:* tests with a stand-in `cc1.sh` and bench state directory.
7. **Rerun and sign-off.** The independent rerun of D9, `release.sh`, the evidence page in the sign-off dialog, and
   sign-off only after `release.sh` passes. *Verify:* tests where the rerun differs and where `release.sh` fails.
8. **Scorecard.** `scorecard.py` and the scorecard view of D8. *Verify:* tests on recorded run events; with no runs,
   every figure is empty.
9. **Board.** The check wall (PASS, FAIL, BLOCKED, evidence tier), the bench panel, the triage questions with their
   citations, the evidence page at sign-off. *Verify:* `npm run check`; the preview page builds.
10. **Members, setup and cleanup.** `agents/kiro-crew/make_templates.py`, `vendor/aidlc-workflows/`, `setup.sh`,
    `cleanup.sh`, `scripts/`. *Verify:* setup runs twice without change the second time; `cleanup.sh --dry-run`
    lists exactly what setup recorded; a template with the same name is backed up and put back.
11. **Documentation.** The scenario README (the app, the three paths around the guardrails, prerequisites) and
    `app/README.md`. *Verify:* links resolve; the README's claims match these notes.
12. **One delivery end to end.** With the bench images built: from the triage gate to sign-off, approving bench
    actions at the console. Record the time and credits it used and how long the checks, the rerun and the image
    build took. *Verify:* `release.sh` passes on the rerun and the scorecard shows the run. *Done* 2026-11-03 (run
    `r11032637`, bench actions approved on the board, D3); the image build was not timed, the rest is in the
    scenario README's [Cost](../README.md#cost) and in the next section.
13. **The servers mode (D17).** The stdio client, then each step of D17's table behind `"connectors": "servers"`,
    `direct` unchanged. *Verify:* the client's tests (an answer, a server error, a timeout, a server that exits); a
    whole round with stand-in servers, a failing check going to its owner and a refusal going to a person; every
    existing test still passing; one delivery end to end with the bench actions approved at the console. *Done so
    far* (2026-11-16): the client and its tests, the read-only trial in D17, and servers mode with its tests
    (`tests/test_mcpclient.py`, `tests/test_servers.py`). *Done* 2026-11-17: run `r11170658` signed off, bench
    actions approved on the board (`servers.board_decides`); figures in D17.

## Seen in the first delivery

Run `r11032637` (2026-11-03, Apple Silicon Mac, native `vstatd-build:arm64`, stand-in sysroot). The run reached
sign-off; on the way it held for a person five times where the app gave the person no good way on. Each was fixed in
the app during the run, with a test, and installed; the run went on from where it was held. Its audit trail and
evidence page, redacted, are in [rehearsal/first-delivery/](../rehearsal/first-delivery/README.md) (facilitator side).

- **The cross build and the data race (the two seeded difficulties).** Both were held after the checks (D7) as
  intended. The 补登 dialog (D15) prefilled the path of the file the check named, `src/main.cpp`, but the cross
  build's cause is the toolchain file; the developer said so and committed nothing, three times. The dialog now
  starts on a held check not yet registered at that place and says when the same check and place are registered
  already.
- **More paths for a finding added already.** Registering the same failure again only added duplicate IDs (F-033 and
  F-034 are F-032's). `POST /runs/{rid}/finding` takes `extend` (an ID added by a check): no new finding, the triage
  unchanged, the paths added to the role and one more round of that check. When the role said in its reply that the
  cause is in a file outside its scope, or a unit-test finding has no test naming it (TR §4.1), the board proposes
  the paths (`tests.held.suggest`) and the person agrees with one click; each is recorded as the person's action.
  Seen again in `r1117e6af`: the developer named the toolchain file under a heading with F-032, in other sentences,
  as "不在我能改的文件里" and "加进我的可改范围", so nothing was proposed and the role went round with `src/main.cpp`
  only. The app now reads a reply by block (fenced code left out; a blank line, a heading or a bold-only line starts
  a block), and a sentence that says where the cause is or that the file is not the role's gives a path to the
  finding (or, for a new finding, the check) named nearest before it in the block, unless the path follows 不在 or
  不是. It quotes that sentence as the note and fills in 再加路径 and the note of a new finding the same way
  (`tests.held.prefill`), at most 10 paths. A path is filled in only when it is a file of the project outside the
  role's scope, not under `checks/`, `mcp/`, `bench/` or `.kiro/`, not `docs/aidlc/decisions.md` (by what the path
  says and by what it resolves to, so a committed symlink cannot stand in for one of them), and not in
  another role's scope. The test file a unit-test finding still needs (`tests.held.suggest` only) is proposed on
  its own, to the role whose scope has it, the tester: one click gives the tester a round to write it, and the
  developer is never given `tests/**`. It is proposed only when the project has that test file already:
  `reference-project` names its test sources one by one in `tests/CMakeLists.txt`, so a new file would not be
  compiled or run, and a module without a test file still gets nothing proposed. Every other path in another
  role's scope is still the person's to type.
  The person checks it and sends it. `POST /runs/{rid}/finding` refuses a path or glob that
  can reach the first five (400): one click must not hand a role what judges it. A glob is judged by what it says
  and by what each path of the work tree it matches resolves to, so `src/*` cannot reach a committed link to
  `mcp/`; a link in its own literal part counts by where it leads, so `src/lroot/**` with `src/lroot -> ..` is
  refused too. Another role's file it accepts,
  since a person may type it on purpose (TR §4.1: a unit-test finding is the developer's, `tests/**` the tester's).
- **A review still 要改 after its rounds.** The review asked for the citations in the commit of F-028's
  justification; the developer would not rewrite a merged commit. The run ended with no button for the person: the
  board now offers 按评审意见再改一轮 (`review_redo`) with a decision prefilled for a justification the review names
  (an empty commit citing the triage's pages, no history rewritten), sent as 重试 with `note` and `by`.
- **`release.sh` read inputs the container could not see.** The independent rerun passed every check, then
  `release.sh` reported the baseline as changed or missing: its container did not mount the baseline directory. A
  release check now gets every input the other checks were given. The bench panel also had no 重试 button for a held
  step; it has one now.
- **What it confirmed.** The arm64 image runs ThreadSanitizer, `unit.sh` reported the seeded race in
  `SignalTable::get` with the absolute path of the check's copy, and with the stand-in sysroot every check passed
  on the final commit: 53 tests in each of plain, ThreadSanitizer and AddressSanitizer builds, peak RSS 5896 of
  8192 KiB (the limit then; 6,400 KiB since 2026-11-04) on the emulated CC-1, 328 of 328 log entries paired with no
  unexplained difference.
- **Justifications overturned.** The scorecard first counted F-007, F-008, F-021 and F-028 as overturned by the
  reviewer: it counted every justification a 要改 review named, and that review named them to confirm them. The
  reviewer now writes an overturn on a line of its own, `推翻说明：F-007` (team file brief), and only that line
  counts; for this run the figure is 0, which is what happened.

## Not yet verified

- Whether the build container's ThreadSanitizer reports give the absolute path of the check's copy, as the adapter
  expects, or a relative one (D7): the absolute path, in the first delivery's runs of the adapter (2026-11-03); a
  relative one is handled too and has not been seen.
- ThreadSanitizer needs the build container native to the machine (2026-11-03, Apple Silicon, Docker Desktop): in
  `vstatd-build:amd64` under Rosetta even an empty `int main(){}` built with `-fsanitize=thread` stops with
  `FATAL: ThreadSanitizer: unexpected memory mapping` (exit 66), also under `setarch -R`, so `checks/unit.sh` always
  failed and `release.sh` could not pass. The Dockerfile now builds `vstatd-build:arm64` natively, where it works;
  the first delivery ran all the app's checks on it (2026-11-03).
- The Buildroot sysroot in the volume `cc1-sysroot` now carries the C++ headers (2026-11-04, `bench/build-target.sh`
  exports them from the toolchain, see bench/README.md). Before, `checks/static.sh` was BLOCKED with it (clang-tidy:
  `'array' file not found`). With the new one, `rehearsal/check-examples/` is 23 of 23 in the native arm64 image, as
  with the stand-in sysroot of `tools/make-standin-sysroot.py`; the amd64 image was not tried. The app's checks still
  mount the stand-in from `vstatd-standin-sysroot` (team file `check_runner.sysroot`), with which the first delivery
  passed every check. Not decided: whether to switch them to `cc1-sysroot`. A difference to weigh: clang-tidy then
  reads the GCC 14.3 headers of the target's toolchain, while the build still compiles with the build container's
  GCC 12; with the stand-in both are GCC 12. No app run has been made with `cc1-sysroot`.
- How long a first Buildroot image build (D10) takes on a Mac; a rebuild on an existing build took 61 s (2026-11-04).
  A check round took 47 to 120 s and the independent rerun 75 s in the first delivery.
- Whether write-scope rules in an agent's own configuration are enforced on a machine whose user-level
  `permissions.yaml` does not allow everything (D2).
