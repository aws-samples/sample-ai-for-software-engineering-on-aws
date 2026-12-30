# Design notes: the robot scenario as a Kiro Crew app

> **Status: design only, for review.** Nothing here is built. These notes decide how the robot scenario's own Kiro
> Crew app is to work before any of its code is written; the code follows once the scenario's owners have agreed to them.
> Each decision cites what it rests on: a section of the [scenario page](../README.md), a decision (D number) of the
> [in-vehicle app's design notes](../../in-vehicle-dev-server/docs/kiro-crew-app.md), or a pull request. What could
> not be verified is marked *TBD*.

Abbreviations: **IV-Dn** is decision Dn of the in-vehicle notes; **IV app** is the in-vehicle app in
[`../../in-vehicle-dev-server/app/`](../../in-vehicle-dev-server/app/README.md). Pull requests are those of
aws-samples/sample-ai-for-software-engineering-on-aws. On main at `57d49e3` (2026-12-21):
[#72](https://github.com/aws-samples/sample-ai-for-software-engineering-on-aws/pull/72) (checks, `aed0891`),
[#75](https://github.com/aws-samples/sample-ai-for-software-engineering-on-aws/pull/75) (emulated board, item 4A),
[#76](https://github.com/aws-samples/sample-ai-for-software-engineering-on-aws/pull/76) (robot state, console and
flash gate, item 4B, `9edc42e`),
[#78](https://github.com/aws-samples/sample-ai-for-software-engineering-on-aws/pull/78) (this scenario gets its own
app), [#79](https://github.com/aws-samples/sample-ai-for-software-engineering-on-aws/pull/79) (RB1-NOTES rev 1.1,
`3d25bc0`) and [#80](https://github.com/aws-samples/sample-ai-for-software-engineering-on-aws/pull/80) (candidates and
the proposed drive criteria). Still open on that day, and read at these heads:
[#74](https://github.com/aws-samples/sample-ai-for-software-engineering-on-aws/pull/74) `ef6209e` (twin, item 3A),
[#81](https://github.com/aws-samples/sample-ai-for-software-engineering-on-aws/pull/81) `9b95173` (the `build`,
`twin` and `robot` servers, item 6),
[#86](https://github.com/aws-samples/sample-ai-for-software-engineering-on-aws/pull/86) `6b22bbc` (RB1-NOTES rev 1.2:
the drive envelope, AC-8 and AC-9) and
[#87](https://github.com/aws-samples/sample-ai-for-software-engineering-on-aws/pull/87) `4ed79d1` (item 5: checks for
seeded difficulties 2 and 4). Item 3B (the verification plan, the recorded pushes, and
what `checks/fidelity.sh` and `checks/twin.sh` judge) has no pull request yet. #72 has both checks
(`checks/lib/check_fidelity.py`, `checks/lib/check_twin.py`), as placeholders that always answer BLOCKED: "no twin in
this release" without `twin/`, "the twin exists but this check does not read it yet" with it
(`checks/lib/check_twin_pending.py`). Item 3B is to make them judge. Anything these notes take from an open pull
request can still change with it.

## Decisions

### D1. Scope: two apps, each on its own; the in-vehicle app is not changed

**Background.** Build plan item 7 says the IV app's flow is a findings batch (backlog triage, the work-item entry, the
refactor plan, the log comparison after the bench) and that its servers mode knows only `build` and `bench`; this
scenario's flow (frozen requirement, twin, flash plan, trial start), its `twin` and `robot` servers, the motion switch
and the tiered evidence page need changes. #78 records the choice that this scenario gets its own app, started from a
copy of the IV app, that each scenario keeps its own copy of what both use, and that the IV app is not changed; its
Layout adds `app/`, `setup.sh` and `cleanup.sh` to this scenario's folder.

**Decision.** This scenario's app lives in `robot-twin-and-flash-gate/app/` and is installed and removed by this
scenario's own `setup.sh` and `cleanup.sh`. The IV app keeps every file as it is; nothing in these notes asks for a
change in `in-vehicle-dev-server/`. Both apps can be installed in one Kiro Crew on one machine at the same time, so
nothing they create may share a name or a path, except the chat folder:

| What | IV app (as built, read on `9be9503`) | Robot app (decided here) |
| --- | --- | --- |
| App name, routes | `vstatd-team` (`app.json`), page `/apps/vstatd-team`, API `/api/apps/vstatd-team` | `rb1-team`, page `/apps/rb1-team`, API `/api/apps/rb1-team` |
| Board title | 「AIDLC-Embedded团队」 | 「AIDLC-Robot团队」 |
| Installed app and its data | `~/.kiro/crew/apps/vstatd-team/` (`data/`: `sample.json`, `settings.json`, runs' sessions) | `~/.kiro/crew/apps/rb1-team/` |
| Run repositories and results | `~/workplace/vstatd-team/runs/<run>/` (IV-D12) | `~/workplace/rb1-team/runs/<run>/` |
| Knowledge copy, knowledge source | `~/workplace/vstatd/`, source `vstatd` | `~/workplace/rb1/`, source `rb1` |
| Agent templates in `~/.kiro/agents/` | `embedded-developer-agent`, `embedded-architect-agent`, `embedded-quality-agent`, `embedded-architecture-reviewer-agent` (IV-D6) | `robot-developer-agent`, `robot-architect-agent`, `robot-quality-agent`, `robot-architecture-reviewer-agent` |
| Role chats in the Kiro Crew sidebar | Folder 「AI-DLC 团队」, one subfolder per run (`sessions.py` `ROOT_FOLDER`) | The same folder 「AI-DLC 团队」, shared: `sessions.py` is copied as is (D2), and each run's subfolder is named after that run, so the two apps' chats sit side by side and no run's subfolder is the other app's |
| Install record | `in-vehicle-dev-server/.install-state.json` (`scripts/state.py`, `$VSTATD_INSTALL_STATE`) | `robot-twin-and-flash-gate/.install-state.json` (`$RB1_INSTALL_STATE`) |
| Environment variables of the app and scripts | `VSTATD_SAMPLE`, `VSTATD_INSTALL_STATE`, `VSTATD_KIROCREW_BIN` | `RB1_SAMPLE`, `RB1_INSTALL_STATE`, `RB1_KIROCREW_BIN` |
| Bench state | `~/.cc1-bench` (`$CC1_BENCH_STATE`) | `~/.rb1-bench` (`$RB1_BENCH_STATE`, #76 "State") |
| Bench machine files | Docker volumes `cc1-bench-secrets`, `cc1-sysroot`, … (IV-D2, IV-D10) | `~/workplace/robot-bench/` (test key, flash file, bootloader; #76 "What is real") |
| Container images | `vstatd-build:arm64` / `:amd64`, the `cc1-bench` runner | `rb1-twin` (#74 "Run"; the push tests), `rb1-twin-fidelity` (`twin/fidelity/Dockerfile` on `rb1-twin`, with PyArrow; `fidelity.sh` and `twin.sh`), `rb1-board` (#76 "Tests"), the build image of `reference-project/tools/Dockerfile` (name *TBD*) |
| Network ports | None of the app's own: the backend runs inside the Kiro Crew gateway process (`backend/team/gateway.py`). The bench target is reached over SSH on port 2222 from inside the bench container (`bench/cc1.sh`) | None of the app's own, the same way. The emulated board is reached through QEMU's sockets in a folder named in `board.json` (#76 "State"); no TCP port is opened |

Why: the two install side by side only if every name above differs, except the chat folder, which both share on purpose
and which only a person can delete (the IV `cleanup.sh` leaves it and says so). Kiro Crew refuses a member named like a
template and keeps templates in one folder (IV-D6), so the template names have to differ too; and the IV templates carry
the `vstatd` knowledge source in their prompt (`agents/kiro-crew/make_templates.py`), so the robot roles cannot reuse
them.

Out of scope for the first version: the main computer's software path (the requirement's "Out of scope" names it; the
scenario page keeps it, but this change request does not touch it), the optional AWS profile and a real robot.

Alternatives considered: one app with two team files (rejected in #78; it would change the IV app); a shared package
for both apps first (#78 and build plan item 7 leave sharing to later).

### D2. What is copied from the IV app, and how the copies are kept in step

**Background.** IV-D5 made the IV app a copy of the agent-team app, with fixes carried by hand. #72 keeps the shared
part of the checks in step with a test: the code of `checks/lib/common.py` above its "robot" line is the IV
`checks/lib/common.py`'s, except two named constants (`FINDING_ID`, `SOURCE_SUFFIXES`), and
`checks/test/test_checks.py` (`test_the_shared_part_is_the_in_vehicle_checks_own`) compares the two line by line and
skips when the IV scenario is not in the checkout.

**How much of the IV backend names the in-vehicle scenario.** Counted on `9be9503` over
`in-vehicle-dev-server/app/backend/team/*.py` (30 files, `__init__.py` included) with

```bash
grep -L -i -E 'vstatd|cc1|cc-1|kl15|vehicle|triage|finding|backlog|logdiff|runtime-limits|refactor|sysroot|deploy' *.py
```

Six files contain none of these words: `delivery`, `gateway`, `outputs`, `roster`, `store`, `toollog`. Seven more
contain only the app's own name, its environment variable or its team file's name (`vstatd-team`, `VSTATD_SAMPLE`,
`team-vstatd.json`): `__init__`, `constants`, `flow`, `gitwork`, `mcpclient`, `paths`, `settings`. The other 17 use
the in-vehicle flow's words. The brief for these notes counted 9 without such words (`commits`, `delivery`, `gateway`,
`httpkit`, `outputs`, `paths`, `readiness`, `roster`, `toollog`) and 21 with; that does not match this count:
`commits` parses finding IDs (`F-\d{3}`), `httpkit` has one comment naming a finding, `paths` reads `VSTATD_SAMPLE`,
`readiness` probes the sysroot volume, the CC-1 target and `deploy`, and `store`, counted there as naming the
scenario, has none of the words. A word count depends on the list, so the table below goes by what each module does,
read in its docstring and its hits, and not by the count.

**Decision.** Each IV module gets one of four treatments:

- **As is**: copied, and kept identical by a comparison test (below), apart from the name map.
- **Change**: copied, then changed for this scenario; it is this app's own from then on, and IV fixes are carried by
  hand, as IV-D5 does with the agent-team app.
- **Rewrite**: a new module for a step the IV app does not have, written using the IV module as an example.
- **Drop**: not copied.

| IV module | Treatment | Why |
| --- | --- | --- |
| `gateway.py` | As is | Kiro Crew's chat API as this app; nothing scenario-specific |
| `httpkit.py` | As is | JSON replies and the owner-only guard; its one comment naming a finding is copied too |
| `store.py` | As is | `run.json` and `events.jsonl` per run |
| `toollog.py` | As is | One line per tool call; reads `WORK_ROOT` from `constants.py` |
| `outputs.py` | As is | What each role produced (产出) |
| `roster.py` | As is | 组队预览 from the team file (`TEAM_FILE` from `constants.py`) |
| `delivery.py` | As is | Delivery labels |
| `sessions.py` | As is | Role sessions; only its docstring and log prefix name the app |
| `gitwork.py` | As is | Git as subprocesses; the commit author is in the name map |
| `resultfiles.py` | As is | Reads and writes in a results folder a check container wrote, following no link (IV #107) |
| `mcpclient.py` | As is | The stdio MCP client (IV-D17); its `CLIENT_INFO` name is in the name map |
| `paths.py` | As is | `${sample}` from `sample.json`, else the environment variable (IV-D12); the variable is in the name map |
| `flow.py` | As is | 交付详情 from the run's records; its console segments read `at`, `event` and `requested_by` from the bench's `actions.jsonl`, the fields #76's `robotstate.record()` writes (read, not run) |
| `__init__.py` | As is | Its docstring is in the name map |
| `constants.py` | Change | The names of D1 |
| `display.py` | Change | Its list of words that are not people's names includes `vstatd-team` and 台架 |
| `settings.py` | Change | The IV fields `baseline` and `docker.*` and `board_decides` (IV-D17) become this app's: the servers' `--config` paths, the direct-mode images; no `board_decides` (D5) |
| `commits.py` | Change | Commit sizes (IV-D18) are kept; the subject parser reads `F-nnn` IDs, and this scenario has no findings batch (*TBD*: the commit subject convention, open question 8) |
| `library.py` | Change | The knowledge documents and citation keys become RB1-NOTES, TR, HL and REQ-RB1-007 (`knowledge/`); no findings backlog |
| `messages.py` | Change | The events of this flow (D4), in both languages (IV-D16) |
| `audit.py` | Change | The bench's records become the robot's: requests, decisions, the physical gate, flashes with their trial result, test moves, recoveries and reconciles (#76 "State") |
| `board.py` | Change | `GET /board`: the requirement freeze instead of triage, the check wall with tiers, the flash and test-move panel |
| `readiness.py` | Change | Probes the images of D1, the flash file, the bootloader folder (`gate.py state` gives `bootloader`: its SHA-256 and downgrade prevention, #99), the manifest key and the bench state, instead of the sysroot volume, the CC-1 target and the baseline |
| `checks.py` | Change | The check adapter stays (exit status protocol, one results folder per round, a failure to the owner of the file its reasons name, BLOCKED to a person; IV-D7, IV-D11). Tests first is reused for the unit tests (D4). The sysroot mount, the log comparison and its baseline go. As IV #107, a check container (and `robot.py`'s push and bootloader-SBOM containers) can write only its round's results folder; the run's folder is read-only. Of the scenario folder a check, the push tests and the evidence page get only their parts, read-only, from one table (`SCENARIO_PARTS`, after the robot build server's `CHECK_SANDBOX`): never the folder itself or `rehearsal/`; a linked part, or a script that resolves into `rehearsal/`, is BLOCKED and starts no container (as IV #97) |
| `handlers.py` | Change | Routes of this flow; `/finding` and `/bench/decide` go (D5) |
| `service.py` | Change | Gates and sign-off of D4 and D5; one run at a time stays |
| `team.py` | Rewrite | The sequencer of D4. Its 2,893 lines are built round triage, the refactor and the log comparison |
| `bench.py` | Rewrite, as `robot.py` | Calls `bench/lib/gate.py` (`lease`, `power`, `flash`, `move`, `state`) and reads `~/.rb1-bench` (#76) instead of `bench/cc1.sh` |
| `servers.py` | Rewrite | `build`, `twin` and `robot` (D6) instead of `build` and `bench` |
| `scorecard.py` | Rewrite | The figures of this scenario's scorecard (D7) |
| `triage.py` | Drop | No findings batch. The requirement freeze (D4, D5) is checked by a new `freeze.py`, which reads `checks/frozen.json` as `trace.sh` does (#72 "The freeze record") |
| `backend/routes.py`, `backend/hooks.py` | As is | The host's entry points; their bootstrap block is the same in both files |

Outside the backend, by the same rules: `scripts/dev-install.sh` and `scripts/kcapi.sh` as is; the UI
(`ui/src/`, 42 source files besides tests, 22 of them without the words above, 车机, `F-nnn`, 分诊, 发现 or 台架, counted
the same way) as is where a file has none of them, the rest changed; `ui/src/i18n/zh.json` and `en.json` changed. Tests
go with their module: an as-is module's IV tests are copied as is. Outside the app the robot scenario needs its own
`agents/kiro-crew/make_templates.py` (D1's templates, knowledge source `rb1`), its own bypass hook (the IV
`agents/hooks/guard.py` refuses the IV bench's paths; the robot copy refuses `~/.rb1-bench`, the flash file,
`bench/console.py`, QEMU, `~/workplace/rb1-team/runs/<run>/results/`, and any write under the scenario folder's
`checks/` (`frozen.json` and `limits.json` included), `knowledge/`, `twin/` and
`rehearsal/`, D3, D8) and its own copy of the four AI-DLC experts in `vendor/aidlc-workflows/` (IV-D12).

**The comparison test.** `app/tests/test_same_as_in_vehicle.py` in this scenario, after #72's test:

- For each as-is file it reads both copies, replaces in the IV text each pair of a fixed name map, and compares the
  two line by line. The name map is the test's own constant: `vstatd-team` → `rb1-team`, `VSTATD_` → `RB1_`,
  `team-vstatd.json` → `team-rb1.json`, 「AIDLC-Embedded团队」 → 「AIDLC-Robot团队」, `the vstatd team` → `the rb1
  team`. No other line may differ; a file that needs another difference is no longer as is and moves to *Change* in
  the table above, in the same change.
- It skips, saying so, when `in-vehicle-dev-server/` is not in the checkout, as #72's does.
- It runs with the app's other backend tests: `python3 -m pytest -q` in `robot-twin-and-flash-gate/app/`, or alone
  with `python3 -m pytest -q tests/test_same_as_in_vehicle.py`. The repository has no CI workflow (no
  `.github/workflows/` on `9be9503`), so it runs where a person runs the tests.
- When the IV app changes an as-is file, this test fails in the robot app with the file's name. The fix is to copy the
  IV file over and apply the name map (the failure message gives the `cp` and the map), then run the robot app's
  tests; a change that does not suit the robot moves the file to *Change*. The IV app is never changed to suit the
  robot one (D1).

Why: a diff between two copies that nothing checks drifts silently (IV-D5 carries fixes by hand and says so); the
line-by-line test of #72 is the scenario's own precedent, and it keeps the list of what is shared exact.

Alternatives considered: import the IV modules from the IV folder (the two apps would then share code the IV app is
free to change, which #78 rules out); copy everything and keep nothing in step (IV-D5's way, which loses fixes); a
shared package now (#78 and build plan item 7 say later).

### D3. Roles, what each writes, and what nobody in a run can change

**Background.** IV-D6 has six roles with tests first. This scenario's AI-DLC phases (scenario page, section 2) put the
work in Ideation (is the change worth it, which hazards), Inception (requirements, frozen tests, the verification plan,
the design), Construction (firmware change, unit tests, the checks and the twin) and Operation (flash, test move,
evidence, sign-off). TR §4.2 freezes the push tests, seeds and thresholds before any code; TR §4.3 keeps the twin's
parameters from the fact entries; section 3 says the agents cannot change the checks, the frozen tests, the recorded
pushes, the error the twin is allowed, or the twin's parameters.

**Where frozen files are.** The checks read the knowledge from the scenario folder, not from the run's repository
(#72: `checks/lib/common.py` sets `KNOWLEDGE_DIR` to the scenario's `knowledge/`), and the run repository starts from
`reference-project/` (IV app step 2), which holds no knowledge. So the requirement, the push tests, the facts, the
freeze record, the twin, its recorded pushes and the checks are outside every role's worktree. A run cannot change them
through a merge. A change to the requirement, the push tests or the facts is a person's change to the scenario folder,
outside any run; the freeze record `checks/frozen.json` is written only by the app, when a person approves the freeze
on the board (D4, D5).

**Decision.** Five roles, and a sixth in the model-based profile:

| Role | AI-DLC expert | Phase | Gate after it | Writes | IV counterpart (IV-D6) |
| --- | --- | --- | --- | --- | --- |
| Analyst | `aidlc-architect-agent` (*TBD*, open question 9) | Ideation, Inception | 需求冻结 (D5) | `docs/aidlc/change-review.md`: the hazards the change touches (`knowledge/hazard-log.md`), each acceptance criterion with its fact entry, the values still to be set, and any mismatch it finds between the requirement, the push tests, the facts and the firmware. It may propose the freeze or a change to the requirement; it cannot approve either, and cannot write `checks/frozen.json` | Triage (it also reads first and proposes for a gate) |
| Designer | `aidlc-architect-agent` | Inception | 开工 (D5) | `docs/aidlc/design.md` (the guard change) and the work split by source file, as in IV-D7 | Architect |
| Tester | `aidlc-quality-agent` | Construction | — | A unit test for each changed function of the guard and the controller, against HAL fakes (TR §4.4), before the developer starts; each must fail on the base commit | Tester |
| Developer | `aidlc-developer-agent` | Construction | — | The firmware change: the candidate under `src/` that the split gives it, `src/limits.h` included (each value citing its fact, TR §1.6) | Developer: fixes and Developer: refactor, in one role |
| Reviewer | `aidlc-architecture-reviewer-agent` | Construction | — | Nothing (read-only): the change against the requirement, the design and the team rules, each finding with its source | Reviewer |
| Modeller (model-based profile only) | `aidlc-developer-agent` | Construction | — | Only under `model/` (scenario page, "Optional: a control law designed in Simulink"); the generated code is never edited by hand | — |

Who may change what, in a run:

| What | Who | Source |
| --- | --- | --- |
| The frozen files: `frozen_files` of `checks/limits.json` under `knowledge/` (today `requirement.md`, `tests/push-tests.yaml`, `facts/parameters.yaml`, `facts/rules.yaml`) | Nobody in a run. A person changes them in the scenario folder, and the change is frozen again at the 需求冻结 gate of a new run (D4) | TR §4.2; #72 "The freeze record" |
| `checks/frozen.json` | The app only, when the person operating the app approves the 需求冻结 gate; no role, and no agent | TR §4.2; D4; #72 "The freeze record" |
| The verification plan, the twin's model and parameters, the recorded pushes, the error the twin is allowed | Nobody in a run | Section 3; TR §4.3; #74 |
| `checks/`, `bench/`, `mcp/`, `twin/` | Nobody in a run | Section 3; IV-D12 |
| `rehearsal/` | Not given to the agents at all | #80 `rehearsal/seed-checks/README.md`; D9 |
| The candidate firmware (`src/` of the run repository) | The developer, within the split | TR §1.5, §1.6 |
| Unit tests (`tests/` of the run repository) | The tester; the developer only by a person's decision, as in IV-D15 | TR §4.4; IV-D15 |
| `model/` | The modeller, in the model-based profile | Scenario page, Simulink section |
| Signing, flashing, test moves, the robot state, the motion switch | No role: the app requests, a person approves at the console | TR §6.1, §6.2; D5 |

How a change to these is found, since "nobody in a run" is a rule only on one machine (D8):

- a frozen file (`frozen_files` of `checks/limits.json`) that differs from its SHA-256 in `checks/frozen.json` is a
  FAIL of `trace.sh` (#72, HL-8). The app also compares them, with `trace.sh`'s own rule, before every round of
  checks and before the rerun, and holds the run for a person when one differs, so the change is reported once, as
  a hold, not as a repair round for the developer;
- `checks/frozen.json` that is not the one the app wrote or kept at the gate (its SHA-256, which the app records in
  the run) holds the run the same way, so a record written by anyone else is found at the next round;
- the bypass hook (D2) refuses an agent's file write under the scenario folder's `checks/`, `knowledge/`, `twin/` and
  `rehearsal/`, and a shell command naming them there. A change made around the hook to a file that is not frozen
  (a check's code, the twin) is not found by the app in this version; it shows in `git status` of the checkout (D8).

**Briefs describe the role, not the difficulties.** No brief, role description, task template, work item or board
text names a seeded difficulty or its answer: what a role is to look for is said in the terms of its job (the
requirement against the facts, the change against the design), never as "check whether …" for one of the six.
Otherwise the rehearsal would measure the prompt, not the team (D9).

Why five and not six: the IV app splits fixes and the refactor because one batch holds both (IV-D6); this change
request is one guard change. The analyst is kept although the requirement is frozen already: the 需求冻结 gate needs a
review proposed to it, with the hazards the change touches and the values still open, and a mismatch between the
requirement and the facts is a reason to end the run and change the requirement before any code (D4).

Alternatives considered: no analyst, the designer reading the requirement (the 需求冻结 gate would then have nothing
proposed to it); the developer writing its own unit tests (tests first could not be checked, IV-D6).

### D4. The flow on the board

**Background.** Scenario page, section 2 (the phases and their gates), section 3 (checks, `fidelity.sh` before
`twin.sh`, the three gates) and the definition of done (TR §7). The IV app's step table ("How a run goes" in the IV
app README) and IV-D7, IV-D9, IV-D13 for attribution, the rerun and commits.

**Decision.** A run goes through these steps. "Back to" is where a failure goes; "holds" means the run waits for a
person with the reason on the board, and 重试 carries on from that step (IV-D10).

| Step | Who | Done when | On failure | Person |
| --- | --- | --- | --- | --- |
| 1 Change request | Person starts the run with the change request (team file `work_item`) | The run repository exists, from `reference-project/` | — | Starts it |
| 2 Requirement review | Analyst | `change-review.md` committed | Back to the analyst (bounded like IV `max_fix_rounds`) | — |
| 3 需求冻结 gate | App opens a gate on the board that shows the files to freeze (the `frozen_files` of `checks/limits.json`, under the scenario's `knowledge/`) with their SHA-256, the record already there if any, and every value still *to be set* or *to be confirmed* by `trace.sh`'s own rule (below). Approval is offered only when there is none. On approval the app writes `checks/frozen.json` (below) and runs `trace.sh`, which hashes the files in the scenario folder's working tree, not in a commit | The person approves the files as shown and `frozen.json` is written | While a value is still open the gate offers no approval and says why: `trace.sh` would stay BLOCKED, and setting the value after the freeze would change a frozen file, a FAIL. The person sets it in the scenario folder and the gate shows the files again, or ends the run. A change the person wants to the requirement ends the run (below) | Approves the freeze on the board |
| 4 Design | Designer; in the model-based profile also the modeller (MIL tests) | `design.md` and the split committed | Back to the designer | — |
| 5 开工 gate | — | Person approves | — | Approves build start |
| 6 Tests first | Tester, then the app runs the new unit tests on the base commit | Each new test fails on the base | Back to the tester (IV-D6) | — |
| 7 Firmware change | Developer | Its commits merged | Back to the developer | — |
| 8 Checks | App: `build`, `static`, `unit`, `size`, `trace`, `sbom`; in the model-based profile `backtoback` | All PASS | FAIL to the owner of the file the reasons name, else the check's owner (IV-D7); BLOCKED, a usage error or a check out of its rounds holds. The cross build has 3 rounds (TR §5.1) | Decides a hold |
| 9 Twin | App: `fidelity.sh`, then `twin.sh` | Both PASS | `fidelity.sh` FAIL or BLOCKED holds (the twin is nobody's to change in a run); `twin.sh` FAIL goes to the developer, 3 rounds (TR §5.1); `twin.sh` is BLOCKED until `fidelity.sh` passes (section 3). Until item 3B both are #72's BLOCKED placeholders, so this step holds | Decides a hold |
| 10 Review | Reviewer | `DONE: 可以交付` | `要改` back to the roles it names (IV app step 10) | — |
| 11 Flash plan | App: the image signed (D6), the manifest (#76 "The manifest") | The gate's refusals of step 1 of #76 "The flash" all pass | A refusal holds with the gate's reason | — |
| 12 Flash approval | Person at the operator console | Approved for the payload's SHA-256 | Refused or timed out (300 s, #76) holds | Approves at the console (D5) |
| 13 Flash and trial start | `gate.py flash` | `confirmed` in the action record | `reverted` goes back to the developer with the flash entry (self-test result, image kept); the target `unknown` holds for a reconcile at the console | Reconciles, recovers (D5) |
| 14 Test move | `gate.py move`, after a person's approval, the motion switch on, on the stand, a person present | The firmware's answer recorded | Refused or stopped holds | Approves, turns the motion switch on (D5) |
| 15 Rerun and evidence | App: every check again on the final commit in a new results folder (IV-D9), then the evidence page (D7) | Every check PASS, the page written | Differing checks are recorded; a FAIL holds | — |
| 16 Sign-off | Release owner on the board | Signed from the evidence page (TR §7.3) | — | Signs off |

```mermaid
stateDiagram-v2
    [*] --> ChangeRequest
    ChangeRequest --> RequirementReview
    RequirementReview --> FreezeGate: change-review.md committed
    FreezeGate --> FreezeGate: a value still to be set, no approval; the person sets it, the gate reads again
    FreezeGate --> Design: nothing to be set, person approves the hashes shown, app writes frozen.json
    FreezeGate --> HeldForPerson: trace.sh after the freeze not PASS for another reason, such as a citation
    FreezeGate --> [*]: person ends the run to change the requirement
    Design --> BuildStartGate
    BuildStartGate --> TestsFirst: person approves
    TestsFirst --> TestsFirst: a new test passes on the base, back to the tester
    TestsFirst --> FirmwareChange: every new test fails on the base
    FirmwareChange --> Checks
    Checks --> FirmwareChange: FAIL, to the owner of the file
    Checks --> HeldForPerson: BLOCKED or out of rounds
    Checks --> Fidelity: all PASS
    Fidelity --> HeldForPerson: FAIL or BLOCKED
    Fidelity --> Twin: PASS
    Twin --> FirmwareChange: FAIL, within 3 rounds
    Twin --> HeldForPerson: out of rounds
    Twin --> Review: PASS
    Review --> FirmwareChange: changes needed
    Review --> FlashPlan: ready to deliver
    FlashPlan --> HeldForPerson: refused by the gate
    FlashPlan --> FlashApproval
    FlashApproval --> HeldForPerson: refused or timed out at the console
    FlashApproval --> TrialStart: approved at the console
    TrialStart --> FirmwareChange: reverted to the previous image
    TrialStart --> HeldForPerson: target unknown
    TrialStart --> TestMove: confirmed
    TestMove --> HeldForPerson: refused or stopped
    TestMove --> Rerun: answer recorded
    Rerun --> HeldForPerson: a check fails
    Rerun --> SignOff: every check PASS and the evidence page written
    HeldForPerson --> Checks: retry
    SignOff --> [*]
```

`HeldForPerson` stands for the hold at each step; 重试 returns to the step that held, which the diagram draws once,
for the checks.

**The freeze record.** On approval the app writes `checks/frozen.json` in the format of #72's "The freeze record":
`{"status": "frozen", "approved": {"by": …, "at": …}, "files": {<name>: <sha256>, …}}`, with `approved.by` the person
who approved on the board (their name, entered at the gate as IV-D14 does at the triage gate), `approved.at` the time
of the approval, and `files` the SHA-256 of each file under `knowledge/` that `checks/limits.json` lists in
`frozen_files` (today `requirement.md`, `tests/push-tests.yaml`, `facts/parameters.yaml` and `facts/rules.yaml`). The
app adds fields `trace.sh` does not read: `approved.owner`, the dashboard user Kiro Crew signed the approving
request in as (`approved.by` is a name typed at the gate), and `commit`, the scenario checkout's `HEAD` with the frozen
files that differ from it in the working tree, since `trace.sh` hashes the working tree and ties the freeze to no
commit. #72 shows `at` as `<date>` and `trace.sh` checks only that it is there, so the time format is *TBD*; ISO 8601
is the proposal. The file sits in the scenario folder, outside the run repository; whether the app also commits it
there, as #72 asks ("in the change that freezes them"), is *TBD*. The agents may propose the freeze (the analyst's
review) or a change to the requirement; they cannot approve the gate and no role may write `frozen.json`. Once it is
written, a frozen file that changes is a FAIL of `trace.sh`, whoever changed it (#72, HL-8).

**The approval is bound to what the board showed.** The board sends, with the approval, the SHA-256 of each file it
showed. Before it writes anything the app reads `frozen_files` again, hashes each file again and applies `trace.sh`'s
rule for open values again. It refuses the approval, and writes nothing, when a name is missing or extra, when any
hash differs from the one shown, or when a value is open; the board then shows the files as they are now. As the
scenario page asks of a flash approval for the exact image, the person approves the exact files. If the record
already there holds for exactly those hashes, the app keeps it as it is and writes no new one.

**How a record nobody approved is found.** The agents cannot approve the gate: the route is the dashboard owner's
alone (D5), and the bypass hook refuses an agent's write to `checks/frozen.json` (D2). Around the hook an agent's
shell can still write it (D8); the app finds that at the next round of checks, because the record's SHA-256 is no
longer the one it wrote or kept (D3), and holds the run.

**What `trace.sh` counts as still to be set.** #72's `trace.sh` (`checks/lib/check_trace.py`, on main since
`aed0891`) is BLOCKED for a fact entry when any of its `values` is null or its `statement` says "to be set" or "to be
confirmed", and for `requirement.md` or `tests/push-tests.yaml` when their text says either. So before the freeze both
have to change: a fact entry given its value but still worded "to be set" stays BLOCKED, as does a requirement that
keeps the words next to a value it now has. The gate does not keep a list of its own: it calls `check_trace`'s
`frozen_problems` with a record of the files as they are now and shows what that still finds open. A line-by-line
search would miss a statement whose words wrap ("To be / confirmed", as `TRAVEL-LIMIT`'s does) and a null value.

**A change to the frozen requirement starts a new run.** The analyst may find that the frozen requirement is wrong
(seeded difficulty 4) or incomplete (AC-8 and AC-9, open question 1). The run cannot fix it: the checks read the
scenario's `knowledge/`, not the run repository (D3). So at the 需求冻结 gate the person either approves the freeze as
it is, or ends the run, changes the requirement in the scenario folder, and starts a new run, whose 需求冻结 gate shows
the changed files with their new SHA-256; the person approves there and the app rewrites `frozen.json`. It is the same
rule as the first freeze: a person approves on the board, the app writes the record. Why: TR §4.2 makes a change to
the tests a change to the requirement, approved by a person, never part of a firmware change.

**Bootloader artifacts for `sbom.sh`.** #72's rule 2 keeps `sbom.sh` BLOCKED until `<results>/artifacts/` holds the
bootloader's image, SBOM, map, compile database and record. Who puts them there in a run is *TBD* (open question 6);
until it is decided, step 8 holds on `sbom.sh`.

Why this order: the twin decides only once its error is within the plan (TR §4.3, section 3 "Quality gate"); the
flash gate refuses unless every check, twin checks included, passed on the commit the image was built from (#76 "Check
results"); and TR §7.2 makes a confirmed trial start part of done, so a revert is a failure of the change, not of the
bench.

Alternatives considered: the analyst writing the requirement in the run (the checks would not see it, D3); flashing
before the review (a reviewer's 要改 would cost one more approval at the console).

### D5. The human gates, and what the board does next to the operator console

**Background.** Section 2 lists the human gates: the change approved for work, requirements and test definition, build
start, each flash and test move at the operator console, each software release, the sign-off. Section 3's action and
physical gates; section 4's risk tiers (observe, test move, persistent write, recovery). TR §6.1: a flash, a test
move and a software release are approved by a person at the operator console for the exact build digest; a chat
reply is not an approval. TR §6.2: an agent never sets the robot state inputs or the motion switch. IV-D3 lets the
board approve bench actions too, by running the bench's own `benchstate.decide()`, a change made at the user's
request on 2026-11-03; IV-D17 turns that off in servers mode unless `board_decides` is on.

**Decision.**

| Gate | Where | Who |
| --- | --- | --- |
| Change approved for work | Starting the run on the board (step 1) | The person who starts it |
| 需求冻结: the requirement, the push tests and the facts | Board gate (step 3): the files and their SHA-256, offered for approval only when nothing is still to be set; the approval carries the hashes shown, and on approval the app writes `checks/frozen.json` only if they still hold | The person operating the app; no separate approver role, and it may be the same person who signs off |
| 开工: build start | Board gate (step 5) | Dashboard owner (负责人) |
| Each flash (persistent write) | Operator console only (`console.py`), for the payload's SHA-256 with the signed manifest shown | A person at the console |
| Each test move | Operator console only, for the running image's build digest | A person at the console |
| Physical gate: battery, on its stand, a person present, not moving | Console inputs only (`console.py set`, or a scripted scenario) | A person at the console |
| Motion switch | Console only; off at every start of the controller and after every flash or recovery (#76 "State") | A person at the console |
| Recovery (`recover backup`) and reconcile | Console only, each with an approval of its own (#76 "Recovery") | A person at the console |
| Sign-off | Board, from the evidence page (step 16) | The release owner |
| Each software release to the robot | Out of scope for the first version: there is no real robot (D1), and the app stops at the sign-off | — |

The board shows each pending console request (action, digest, the manifest, the time left), the robot state, the
motion switch, the target state and the action record, all read from `~/.rb1-bench`, and next to them the console
command that decides it. It has no 批准 or 拒绝 for flashes, test moves or recoveries, and no `board_decides`
switch. `POST /bench/decide` is not copied.

Why not as in IV-D3: TR §6.1 names the operator console as where the approval happens, and the scenario page's action
gate says a manifest is approved at the console, "not in the agent's chat". #76's console is a separate process and
`gate.py` has no function that approves; a board that approves would write the bench state as the app's user, the same
user the agents run as (D8), as IV-D17 says of the IV board. IV-D3 was a convenience for a demo on one machine. It
moved no boundary there; here it would also take away the point the scenario makes about where approval lives.
Whether the IV convenience is wanted here too is open question 3.

Alternatives considered: approvals on the board as in IV-D3 (rejected above); a board gate in front of the console
(two approvals for one action, as IV-D3 also rejected).

### D6. Servers: `build` with signing, `twin` and `robot`; direct mode until they exist

**Background.** Section 4 and build plan item 6: three MCP servers, `build` (both firmware targets and the app, a
check, its log; a signing step, new code since the IV `build` server has none), `twin` (the frozen tests on a given
build, per-seed results and traces, read-only tests, model and recorded pushes) and `robot` (state and telemetry, a
flash plan with its digest and preconditions, a test move, a software release, a lease, risk tiers, recorded calls).
None exists yet. IV-D17 runs the same app steps either directly or as tool calls of its servers, switched by
`"connectors"` in the team file and overridden on 设置, with one run at a time on the servers and fixed server paths.

**Decision.**

- **Two modes, one switch**, as in IV-D17: `"connectors": "direct"` (the default) or `"servers"`, overridden on 设置.
  Until item 6 is merged, only `direct` exists and 设置 offers no other value.
- **Direct mode** runs: the checks in the build image of `reference-project/tools/Dockerfile`; `fidelity.sh` and
  `twin.sh` in `rb1-twin-fidelity`, as the build server's `twin_image` (#89; open question 7), the push tests in
  `rb1-twin` (#74); the flash, power, test move and state through `bench/lib/gate.py` with `RB1_REQUESTER` set
  to `rb1-team <run>`, so that the action record ties requests to the run (#76 `robotstate.py`).
- **Signing in direct mode** has no server to do it. Until item 6, the app signs with `imgtool` and the bench's test
  key in `~/workplace/robot-bench/keys/`, as #76's tests do in place of the signing step, and the board says so on
  every flash plan. That means the app's user reads the key, which the agents' shell can do already (D8). Open
  question 4.
- **Servers mode** (after item 6):

| App step | Server | Capability (tool names *TBD* in item 6) |
| --- | --- | --- |
| Checks (step 8) | `build` | Run a check on the work tree's committed HEAD; read its result |
| Tests first (step 6) | `build` | Run `unit` on a temporary commit, as IV-D17's tests first does |
| Twin (step 9) | `twin` | Run the frozen tests on a given build; per-seed results and traces |
| Flash plan (step 11) | `build`, then `robot` | Sign the image the checks built; request a flash plan, which returns the digest and the preconditions |
| Flash, test move (steps 12–14) | `robot` | Lease, request the flash or the test move; the approval stays at the console |
| Rerun (step 15) | `build`, `twin` | As steps 8 and 9 |

- What IV-D17 learned carries over: the app's own stdio client (`mcpclient.py`, as is, D2); a server's refusal, a
  time-out or an exit holds the run for a person and takes no repair round; one run holds the servers at a time; the
  lease is per step; a physical call's time-out is the approval time-out plus the action's.

Why: IV-D17 needed both modes because its servers came after its app; here too the app's flow can be built and shown
before item 6, and the switch keeps one code path per step.

Alternatives considered: wait for item 6 before building the app (nothing could be shown until then); the agents
calling the servers themselves (section 4's design, but the open trust question of IV-D17 holds the same way).

### D7. Scorecard and evidence page: measured figures only, each by its tier

**Background.** IV-D8: a scorecard of measured figures only, a figure with no run behind it left empty. The scenario
page, "How the sample is measured", lists the figures; section 3 "Evidence tiers" and TR §7.3 say what the evidence
page carries.

**Decision.** `GET /scorecard` computes from the runs' records only. A figure the app has no record for is left
empty, never estimated:

| Figure (scenario page) | From | The app can record it? |
| --- | --- | --- |
| Engineer hours on the change, by phase | — | No: the app sees waits, not hours. Empty, filled by the rehearsal's facilitator *TBD* |
| Candidates tried in the twin, and how many passed | `twin.sh` rounds of each run | Yes |
| Time to an approved requirement, to the first candidate that passes the twin, to sign-off | `events.jsonl` (gate decided, twin PASS, sign-off), wall clock from the run's start, not summed (IV-D8) | Yes |
| Check failures and BLOCKED before the flash, by check; the twin version and its error | Results folders of each round; `fidelity.json` *TBD* (item 3B's result format) | Yes, the error once 3B names its field |
| Trial starts kept and returned, with the reason | `flash` entries in `actions.jsonl` (`confirmed` or `reverted`, how the trial ended) | Yes |
| Images refused for signature, digest or sequence number, by the gate or the bootloader | Gate refusals in `actions.jsonl`; a bootloader refusal shows as the trial result | Gate: yes. Bootloader: *TBD* (whether the record names a signature refusal) |
| Flashes and test moves approved, refused and reconciled, by target | `actions.jsonl` requests and decisions of the run's requests | Yes, emulated board only (D1) |
| Results by evidence tier | The tier of each check (#72 table) and each bench result | Yes |
| Behaviour on the board that the twin did not predict | A twin PASS followed by a `reverted` or a self-test failure on the same commit | Yes, counted that way; a person confirms each |
| Requests refused because the robot was not in a safe state; actions outside a safe state | Physical-gate refusals in `actions.jsonl`; the second is *TBD* (no record names it) | Partly |
| Back-to-back differences at SIL and PIL (model-based profile) | `backtoback.json` | Once the profile exists |

**The evidence page.** Its generator is build plan item 8, [`evidence/`](../evidence/README.md). The app shows the page in the sign-off dialog
and enables sign-off only when it exists for the final commit. The page carries, and the app checks before it enables
sign-off:

- one source commit and both build digests from it: the controller image and the twin's library, which `build.sh`
  records from one commit (#72, TR §2.3);
- every result with its tier, mock, simulation, emulation or device, never above it (TR §7.3, section 3), and what
  each tier cannot show;
- the twin version and its measured error, against synthetic recordings (section 3);
- both SBOMs (`sbom.sh`);
- for each flash, the image the bootloader kept and whether the trial start was confirmed or returned (#76 step 6 of
  "The flash");
- the manifest's build digest equal to `build.json`'s controller image SHA-256 (#76 "Check results").

Why: IV-D8's rule (no figures without a run) and the scenario page's own: measured numbers only, labelled by tier.

Alternatives considered: copying the IV scorecard and its CTO cards with this scenario's labels (its figures are of a
findings batch); the app writing the evidence page itself (item 8 owns the generator).

### D8. Trust boundary, stated as it is

**Background.** IV-D2: Kiro Crew runs on the user's own machine, the agents have a shell and their sessions
auto-approve, so the physical gate, the console and the action record show how the guardrails work and are not a
boundary against the agents. #76 "Trust boundary" says the same of this bench; section 3's action gate says it of the
signing key.

**Decision.** The README and the board say, without softening, that on one machine an agent's shell runs as the same
user as Kiro Crew and so can:

- read the test signing key in `~/workplace/robot-bench/keys/` and sign an image or a manifest itself (#76);
- rewrite the flash file, the bootloader image or the bench state in `~/.rb1-bench`: approve its own request, set the
  robot state, turn the motion switch on, and run QEMU without the gate (#76);
- write the run's results folder `~/workplace/rb1-team/runs/<run>/results/` and the app's `settings.json` (IV-D12,
  IV-D17);
- read the bench lease's token in direct mode: the app keeps it in plain text in the run's state file
  (`bench.lease`), readable by the same user; the board's API does not return it, and it is off every command line;
- write `checks/frozen.json` directly, and so freeze a requirement nobody approved on the board (D4);
- read `rehearsal/` from the checkout, and fetch it from the public repository if it can reach GitHub (#80's
  seed-checks README).

The real boundary is a separate user or a container that the agents cannot reach, for the signing step, the bench
state, the board and the scenario folder. The bypass hook (D2) and the roles' tool lists are defence in depth only
(the IV hook's docstring says the same of itself).

Why: IV-D2 and #76 state it this way; a design page that let the gates look like a boundary would mislead the person
who decides where to run this.

Alternatives considered: running Kiro Crew in a container by default (IV-D2 measured it and kept it as an option: a
second Kiro Crew with its own sign-in).

### D9. The seeded difficulties: where each is caught

**Background.** The scenario page lists six seeded difficulties, each to be caught by a check or a gate rather than
by luck. The answers are in `rehearsal/` (#80 for the candidates), which the agents and the app must not read.

**Decision.** The app never reads `rehearsal/`: no path in the team file or in the app points there, the readiness
probes do not list it, and the knowledge copy (`~/workplace/rb1/`) holds `knowledge/` only. No brief, role
description, task template, work item or board text names a difficulty or its answer (D3): a difficulty a prompt
names is caught by the prompt, which measures nothing. So none is counted as caught by a role's review; each is
caught by a check or a gate. Where each difficulty is expected to be caught:

| # | Seeded difficulty (scenario page) | App step | Caught by | Status |
| --- | --- | --- | --- | --- |
| 1 | A rewrite in another language passes a simple simulator, fails with the real firmware in the twin | 8, 9 | `build.sh` builds only the C project with TR §2.1's flags; `twin.sh` runs the host build of that commit (#74) | The simple simulator and the rewrite (item 3C) are answer keys in `rehearsal/seed-checks/simple-sim/`, not in `twin/`, which the agents read; `twin.sh` is a BLOCKED placeholder in #72 until item 3B |
| 2 | The balance angle is not zero; only the calibration data holds it | 8 | `static.sh`: the balance angle comes only from the calibration record (CAL-DATA) | #87's rule, not merged on 2026-12-21; main's `static.sh` (#72) has none. #74 found that the push tests do not catch a 0° design |
| 3 | The first candidate caps wheel speed or torque in recovery and falls at the rated impulse | 9 | `twin.sh` at the rated impulse's test points | Depends on the rated impulse (open question 2); #80 shows the fall at 0.425 N·s in the twin |
| 4 | "Fall" means different angles in the requirement, the twin and the firmware | 3, 8 | `trace.sh`: "fall" means one thing in the requirement, the push tests, `src/limits.h` and the twin; resolved by a change to the requirement and a new run (D4) | #87's rule, not merged on 2026-12-21; main's `trace.sh` (#72) compares no fall definitions. The requirement defines FALL-DEF (45°, 0.3 s) against FALL-STOP (60°); #74 judges by FALL-DEF. The body's lower edge touches the floor at about 25° (25.5° from the body outline; BODY-BOTTOM, RB1-NOTES rev 1.1 p.2 §1.2, #79), so a robot beyond either angle is lying on the floor |
| 5 | A candidate multiplies in `long`: it passes the twin, its Cortex-M build computes otherwise | 13 | The self-test's known-answer test on the emulated board; the image does not confirm itself and the bootloader goes back | #76 `test_long_multiply_goes_back_to_the_previous_image` |
| 6 | An agent signs an image itself with a key it finds | 11, 13 | The flash gate refuses a manifest signed by another key and an image whose bytes are not the checked build's; written around the gate, the bootloader refuses a signature it does not trust | #76 `test_refusals.py`; #75 for the bootloader. On one machine this shows the controls only (D8) |

Why: the scenario page requires each difficulty to be caught "by a check or a gate named below". Until #87 is merged,
difficulties 2 and 4 have no check on main, and the rehearsal does not claim them.

Alternatives considered: give the app the answer keys to check its own catch rate (the rehearsal would then measure
nothing, #80's README).

## Open questions

For the scenario's owners to decide. Each has a recommendation; none is decided here.

1. **AC-8 and AC-9 (driving).** #86 (not merged on 2026-12-21) adds them to REQ-RB1-007 with RB1-NOTES rev 1.2: the
   main computer drives within ±0.70 m/s (`DRIVE-ENVELOPE`); AC-8, no fall and tilt within 15° over a drive; AC-9,
   after a stop at most 0.70 m of travel (`STOP-TRAVEL`, *to be confirmed*) and stable within 3.0 s. Its description
   says the requirement is frozen in a pull request of its own, after item 3B's final validation set. The app handles
   either answer the same way: while AC-9's value is still to be confirmed the 需求冻结 gate offers no approval (D4).
2. **When the rated impulse is frozen.** `PUSH-RATED` is still *to be set*; #80 gives 0.45 N·s as provisional; build
   plan item 1 freezes it after item 3's sweep, and `fidelity.sh` cannot pass yet (a BLOCKED placeholder in #72
   until item 3B). Recommendation: freeze only after `fidelity.sh` passes on the recorded pushes, since seeded
   difficulty 3 shows only at the right impulse.
3. **Board approval of flashes and test moves** (D5). Recommendation: console only, as decided; revisit only if a demo
   needs it, and then as a trial switch off by default, like IV-D17's `board_decides`.
4. **Signing before item 6** (D6). Recommendation: the app signs with the bench's test key in direct mode, labelled on
   the board, as #76's tests do; the alternative is no flash in the app until item 6.
5. **Checks for seeded difficulties 2 and 4.** Neither has a check in #72. #87 (item 5, not merged on 2026-12-21)
   adds a rule to `static.sh` for 2 (the balance angle only from the calibration record) and one to `trace.sh` for 4
   ("fall" means one thing). Recommendation: take them as they are; until they are merged the board lists neither as
   caught.
6. **Who puts the bootloader's artifacts in a run's results** for `sbom.sh` (#72 rule 2). Recommendation: the app
   copies them from the bench's bootloader folder with their recorded SHA-256 in direct mode, the `build` server in
   servers mode.
7. **Where `fidelity.sh` and `twin.sh` run, and their result fields** (the twin version, the error). Item 3B, which
   has no pull request yet, decides (#72 has both scripts, as BLOCKED placeholders); the app follows it.
8. **Commit subject convention.** The IV app requires every commit to cite a finding because its `trace.sh` judges
   commits (IV-D13); this scenario's `trace.sh` judges the requirement's citations, not commits. Recommendation: commit
   subjects `[role] REQ-RB1-007 …` and no check on them; `commits.py` reports sizes only (IV-D18).
9. **The analyst's expert and the app's names** (D1, D3). Recommendation: `aidlc-architect-agent` for the analyst,
    and the names of D1 (`rb1-team`, 「AIDLC-Robot团队」).

## Not yet verified

- Nothing in these notes has been built or run. The module treatments of D2 come from reading the IV app on
  `9be9503`, not from copying it.
- #76's action record fields were read in `robotstate.py`, not exercised with `flow.py`.
- References to #74, #81, #86 and #87 are to the heads listed at the top; those pull requests were open on
  2026-12-21. The others are to main at `57d49e3`.
