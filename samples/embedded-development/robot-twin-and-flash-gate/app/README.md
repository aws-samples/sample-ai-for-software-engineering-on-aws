# rb1-team: the Kiro Crew app

The app takes the scenario's change request (REQ-RB1-007, a recovery limit in the actuator guard) through an agent
team defined by a team file ([team/team-rb1.json](team/team-rb1.json)). Every role is a Kiro Crew chat session running
a Kiro agent template, working in its own git worktree and branch. The app dispatches the roles by their dependencies,
merges their work, stops at the two board gates (需求冻结 and 开工), runs the scenario's checks and the twin itself,
sends failures back to the role that owns the file, plans the flash, asks for the flash and the test move through
`bench/lib/gate.py` (each one approved by a person at the operator console, never on the board), reruns every check
before sign-off, and draws all of it on a live board. A finished run can be replayed and signed off.

It started as a copy of the [in-vehicle scenario's app](../../in-vehicle-dev-server/app/README.md) and is this
scenario's own from then on: [docs/kiro-crew-app.md](../docs/kiro-crew-app.md) decides what was kept, changed, rewritten
and dropped (D2), and `tests/test_same_as_in_vehicle.py` keeps the files kept as they are in step with the in-vehicle
copies. The two apps install side by side; nothing they create shares a name or a path (D1). The page has three views
that share one app bar: the **team board** (团队看板, one run), the **scorecard** (评分卡, the measured figures of every
run) and **设置** (the mode, the three servers' configuration files, the twin version and Docker). Installing and
removing it: the scenario's [setup.sh](../setup.sh) and [cleanup.sh](../cleanup.sh).

## How a run goes

The 16 steps of D4 in the design notes. "Holds" means the run waits for a person with the reason and the command on
the board; 重试 carries on from that step.

| Step | What happens | Code |
| --- | --- | --- |
| 1 Change request | One run at a time. The team file is read and validated, and `${sample}` in it becomes the scenario's folder: `sample.json` in the app's data directory (written by `setup.sh`), else `$RB1_SAMPLE`, else the app's parent folder in a checkout. `~/workplace/rb1-team/runs/<run>/repo` starts from `reference-project/`; the change request goes into its README | `service.create_run`, `team.check_team`, `team._setup`, `paths.py` |
| 2 Requirement review | The analyst reads the requirement, the push tests, the facts and the hazard log from the knowledge source and writes `docs/aidlc/change-review.md`: the hazards the change touches, each acceptance criterion with its fact entry, and every mismatch it finds. It may propose the freeze or a change; it cannot approve either | `team._start`, `team._work_task` |
| 3 需求冻结 gate | The gate shows each file `trace.sh` freezes, under the scenario's `knowledge/`, with its SHA-256: those `checks/limits.json` lists in `frozen_files` and, with checks that have `frozen_folders` (`check_trace.frozen_names`), every file under those folders at any depth; the approval, the record and every later check cover that whole list. It also shows the record already there, and what `trace.sh` would still find *to be set* or *to be confirmed*, judged by the scenario's own `checks/lib/check_trace.py` (`frozen_problems`). While anything is open the gate offers no approval and says why (setting a value after the freeze changes a frozen file, a FAIL); it reads the files again while it waits. The approval carries the approver's name and the SHA-256 of each file shown; the app hashes them again and refuses, writing nothing, if any differs. Then it writes `checks/frozen.json` in #72's format, with `approved.owner` (the dashboard user) and `commit` (the checkout's HEAD and the frozen files not committed there), or keeps the record already there when it holds for exactly those files, and runs `trace.sh` on the base commit: anything but PASS holds the run. 结束运行，去改需求 (`decision: change`) ends the run: the requirement is changed in the scenario folder, outside any run, and frozen again at the gate of a new run | `freeze.py`, `team._freeze_proposal`, `team.freeze_now`, `team._approve_freeze`, `team._freeze_trace` |
| 4 Design | The designer writes `docs/aidlc/design.md`, the work split `docs/aidlc/work-split.json` (the developer's source files) and `docs/aidlc/plan.json` | `team._resolve_ownership` |
| 5 开工 gate | The person approves build start; the run branch's head becomes the build base the tests first are judged on | `team.gate` |
| 6 Tests first | The tester writes a Unity test for each function that changes; the app builds the new tests on the build base, and each must fail there, or the tests go back to the tester | `checks.tests_first`, `team._tests_first` |
| 7 Firmware change | The developer changes the files the work split gives it; the app commits its leftovers and merges it into the run branch | `team._integrate` |
| 8 Checks | `build`, `static`, `unit`, `size`, `trace`, `sbom` in the build container (`rb1-build`), each round in `runs/<run>/results/<n>/`. Before `sbom` the app copies the bootloader's files from the bench's bootloader folder with their recorded SHA-256. A FAIL goes to the role whose write scope covers a file its reasons name, else to the check's owner; BLOCKED, a usage error, or a check out of its rounds (`build` and `twin` have 3) holds | `checks.run_checks`, `team._check_bounce`, `robot.hand_over_bootloader` |
| 9 Twin | `fidelity.sh`, then `twin.sh`, in `rb1-twin-fidelity` (the twin's image with PyArrow for the recorded pushes, `twin/fidelity/Dockerfile`, as the build server's `twin_image`; in `rb1-twin` the fidelity module cannot be imported and both are BLOCKED), on the twin library `build.sh` recorded, after the push tests (`twin/harness/push.py`) at the rated impulse: `PUSH-RATED` of the facts, or while it is null the team file's `twin.rated_n_s`, which the board then calls provisional and not frozen, never the rated impulse. `fidelity` has no owner, so its FAIL or BLOCKED holds; a `twin` FAIL goes to the developer | `robot.stage_twin`, `robot.push_tests` |
| 10 Review | The read-only reviewer answers `DONE: 可以交付` or `DONE: 要改：…` with the roles to send back to | `team._review_done` |
| 11 Flash plan | The image the checks built is signed with `imgtool` and the bench's test key, and its manifest written; the board says it was signed with the test key (no signing server in direct mode, open question 4) | `robot.flash_plan`, `team._bench_step` |
| 12 Flash approval | `gate.py flash` under the run's lease, with `RB1_REQUESTER=rb1-team <run>`; it waits for a person at `bench/console.py`. The board shows the request and the console command, and has no approve button. Refused or timed out holds. The lease (`gate.py lease acquire`, the token in `RB1_LEASE`) expires after `RB1_LEASE_S` and the gate cannot renew it: before each flash and test move the app reads `gate.py state` and takes the lease again when it is no longer the run's or has less than `robot.LEASE_MARGIN_S` left; another holder's lease holds the step with their name. When no robot step comes next (the run ends, is cancelled or signed off, or goes back to the developer) the app gives it back with `gate.py lease release`; a failed release is an event only | `team._robot_action`, `team.release_lease`, `robot.console_command` |
| 13 Flash and trial start | `confirmed` in the action record goes on; `reverted` or a failed self-test sends the developer a fix round with the flash entry; the target `unknown` holds with the console's `reconcile` command | `team._bench_done` |
| 14 Test move | `gate.py move` with the team file's `robot.move`, again approved at the console with the motion switch on; refused or stopped holds | `team._robot_action` |
| 15 Rerun and evidence | Every check again on the final commit in `runs/<run>/results/rerun/`, `repair-rounds.json`, and the run's action entries (`robot.actions_of`) in `bench-actions.jsonl`, written as the app's other result files (a link a check left there is replaced, not written through). Then the team file's `evidence_page` with `--results` in the check runner, its parts of the scenario (below) and the run's folder read-only and only `results/rerun/` writable: exit 0 means `evidence.md` is there; any other exit status holds with 没有证据页 and the generator's message. Last, what the app checks of the evidence (the flash entry, the plan, one commit among the results that record one: `fidelity` and `twin` record none). The checks whose verdict differs from the run's last are recorded. Anything not PASS holds | `team._rerun`, `team._evidence_page`, `checks.evidence_page`, `robot.evidence_problems` |
| 16 Sign-off | Possible only when the rerun passed; signing merges the run branch into the run repository's `main` and writes `results/audit.md` and `audit.json` | `team.sign_block`, `service.signoff` |

Once `trace.sh` passed on the freeze, the app checks the freeze record again at every step of the run (each tick, before
anything else moves) and once more at sign-off, with `trace.sh`'s rule and against the SHA-256 of the record it wrote
or kept: a frozen file changed, or a record somebody else wrote, holds the run, and refuses the sign-off
(`team._freeze_holds`, `service.signoff`).

What a container of direct mode sees of the scenario folder (`checks.direct_mounts`, `checks.SCENARIO_PARTS`): only the
parts the robot build server gives the same program (`mcp/build/rb1build/core.py`, `CHECK_SANDBOX`), read-only, beside
the run's folder (read-only) and the round's results (the only writable mount). `build`, `static`, `unit`, `size` and
`sbom` get `checks/` and `knowledge/`; `trace` also the twin's text files and code core.py gives it; the push tests
also `twin/model`, `twin/harness`, `twin/identify` and `reference-project/tools`; `twin` those and `twin/fidelity` (its
module is the fidelity layer's); `fidelity` those and, of `twin/data/`, only `recorded-pushes/`. The evidence page gets
`checks/`, `evidence/` and the scenario page `README.md`. Never the scenario folder itself, a folder above it, or
`rehearsal/`: a check runs the project's code, and `fidelity`, `twin` and the push tests load the candidate's library
in their own process. A part (or a folder on the way to it) that is a link, a part that is a file with another name,
a script that resolves into `rehearsal/`, or a run folder above the scenario holds that check BLOCKED (or the push
tests, or the page) and starts no container.

Not run end to end on a real bench yet: the tests reach step 16 with the real generator (`evidence/`) in a stand-in
check runner. On main's knowledge `PUSH-RATED` is null and `TRAVEL-LIMIT` is still to be confirmed, so the 需求冻结
gate offers no approval until a person sets them.

The board's robot panel shows the console's pending requests (action, digest, the time left), the robot state, the
motion switch, the target state and the run's action records, read from `~/.rb1-bench` and never written, each with
the console command that decides it (D5). Under it the panel says what D8 says: on one machine an agent's shell runs
as the same user as Kiro Crew, so it can read the test signing key, rewrite the flash file, the bootloader image or
the bench state, write the results folder, `settings.json` and `checks/frozen.json`, and read `rehearsal/`. The real
boundary is a separate user or a container; the bypass hook (`agents/hooks/guard.py`) and the roles' tool lists are
defence in depth only.

`GET /runs/{rid}/flow` is the run's 交付详情 (`?view=item&run=<id>`): measured segments on one timeline (each role's
attempts, the gates, the waits at the operator console from the bench's action record, each check round, the rerun)
and the moments between them; [backend/team/flow.py](backend/team/flow.py) says where each one comes from.

`GET /runs/{rid}/audit` is the run's 审计记录: who (人 / AI / app / 台架) did what at which step, with its evidence,
from the run's events and the bench's records for the run's requests; `?format=md` or `?format=json` downloads it.
`GET /audit/bench` lists the bench's requests no run made. [backend/team/audit.py](backend/team/audit.py).

The scorecard (`GET /scorecard`) is computed from each run's records only; a figure with no record behind it stays
empty. [backend/team/scorecard.py](backend/team/scorecard.py) says how each figure is taken (D7): candidates tried in
the twin, the times to the freeze, to the first twin PASS and to sign-off, check FAIL and BLOCKED rounds by check, the
evidence tiers, the twin version, refusals by the gate, the console's decisions and the trial results. Commit sizes
(`backend/team/commits.py`) are reported only.

With no run yet, the board shows the work item, the flow as a 人机分工 grid (`ui/src/board/division.ts`) and a
checklist from `GET /readiness`: the knowledge source, the checks, the build and twin images, the bench's Python and
`imgtool`, the bootloader folder and its record, the signing and manifest keys, the flash file, the bench state, the
target, the twin version and the operator console (which the app cannot see), each with the command for it when it is
not ready. `rehearsal/` is never listed (D9).

`POST /runs/{rid}/gate` takes `role`, `decision` (`approve`, `revise`, `discuss`; at 需求冻结 also `change`), `note`
and `by` (the approver's name, written into `frozen.json`), and at 需求冻结 `files` (each file and the SHA-256 the
board showed; a refusal is `409 freeze_refused`). `POST /runs/{rid}/retry` takes `note` and `by`.
`POST /runs/{rid}/signoff` takes `by` and `note`. There is no `/bench/decide` and no `/finding` (D2, D5).

`GET /knowledge` lists the scenario's knowledge documents (`knowledge/` only) with Kiro Crew's source state, and
`GET /knowledge/file?path=` returns one as text for a read-only viewer. `GET /team` is the start form's 组队预览.

## Settings

`GET /settings` and `POST /settings` are 设置 (`?view=settings`), the app's own settings in `settings.json` in its
data directory ([backend/team/settings.py](backend/team/settings.py), [ui/src/settings/](ui/src/settings/)). Every
default is read from the team file, so an install that never opens the page behaves as the team file says. A save is
validated first and written in one step; a field that does not hold up is refused with every problem named and
nothing written. Only fields that differ from the team file are stored, except `docker`, which is stored once saved.
A stored field that no longer passes when the file is loaded gets the team file's value and is listed on the page
(`dropped`). A save takes effect for the next run.

| Field | Default (team file) | What it changes |
| --- | --- | --- |
| `mode` | `connectors` (`direct`) | `direct` or `servers` (D6) |
| `server_configs.build` / `.twin` / `.robot` | the `--config` in `servers.build` / `.twin` / `.robot` | which configuration file each MCP server is started with |
| `twin_version` | `robot.twin_version` (`""`) | the twin version the flash gate compares the twin checks' with (`RB1_TWIN_VERSION`), `rb1-twin-` and 12 hex digits; a person sets it from the fidelity result |
| `docker.runner` | `""`: the docker found on this machine | security-relevant: an executable that speaks Docker's command line, run with every check |
| `docker.host` | `""`: the local daemon | a daemon address (`unix://`, `tcp://`, `ssh://`, `npipe://`, `fd://`), passed as `docker -H`; `tcp://` sends the checks and their mounts unencrypted |

There is no `board_decides`: flashes, test moves and recoveries are approved at the operator console only (D5).

Both routes are the dashboard owner's alone, as every route of this app is but `/health`
([backend/team/httpkit.py](backend/team/httpkit.py)). The guard covers the routes only: an agent's shell runs as the
same user and can edit `settings.json` directly (D8).

## Code map

| Path | What it is |
| --- | --- |
| `app.json` | Kiro Crew app manifest (`rb1-team`) |
| `backend/` | `routes.py` and `hooks.py` (the host's entry points); `team/team.py` (one run's 16 steps), `team/service.py` (all runs, the tick, gates, sign-off), `team/freeze.py` (需求冻结 and `frozen.json`), `team/checks.py` (the check adapter and tests first), `team/robot.py` (direct mode's signing, flash plan, `gate.py`, the twin's staging and push tests, the bootloader hand-over), `team/settings.py`, `team/scorecard.py`, `team/commits.py`, `team/board.py` (`GET /board`), `team/readiness.py`, `team/library.py` (`GET /knowledge`), `team/roster.py` (`GET /team`), `team/flow.py`, `team/audit.py`, `team/messages.py` (the events in both languages), `team/display.py`, `team/gitwork.py`, `team/sessions.py`, `team/handlers.py` |
| `backend/team/servers.py`, `mcpclient.py` | Servers mode (D6): the steps as tool calls of the `build`, `twin` and `robot` servers, and the stdio MCP client |
| `ui/src/` | The page: `main.tsx`, `AppBar.tsx`, `nav.ts`, `board/` (team board: flow strip and readiness, `Freeze.tsx` (需求冻结), `Bench.tsx` (the robot panel and the D8 text), audit trail, 人机分工, graph, lanes, check wall, gates, sign-off, replay), `scorecard/`, `settings/`, `item/` (交付详情), `i18n/` (`zh.json`, `en.json`), `types.ts` (the contract with the backend) |
| `ui/preview/` | A preview page on test data, without Kiro Crew (`npm run preview:build`): `?fixture=robot` (the default: a flash waiting at the console), `robot-freeze` (at the 需求冻结 gate), `robot-done` (after the rerun), `empty`, `?view=score`, `?view=item&run=<id>`. The other fixtures (`running`, `finished`, `multi`, `gate`, …) are the web team of the tests and a recorded run of another team, kept from the copy |
| `team/` | `team-rb1.json` and its task template |
| `scripts/dev-install.sh` | Builds the board and installs or updates the app in the local Kiro Crew; `scripts/kcapi.sh` calls Kiro Crew's local API as the dashboard owner |
| `tests/` | Backend tests with a fake session manager, real git, stand-in checks and a stand-in bench (`robotkit.py`); `test_same_as_in_vehicle.py` compares the files kept as they are with the in-vehicle app's |

## Team file keys

Team level:

| Key | Meaning |
| --- | --- |
| `roles` | The roles; a role comes after the roles it depends on |
| `source` | The project the team changes (`${sample}/reference-project`) |
| `knowledge` `{source, data_dir}` | The Kiro Crew knowledge source name (`rb1`); where its files are on disk (`~/workplace/rb1`, a copy of `knowledge/` only) |
| `work_item` | The change request, the start form's default |
| `task_template` | Task template in `team/` |
| `ownership` `{file, from}` | The work split file and the role that writes it; a role with `writable_from` gets its write scope from it |
| `freeze` `{role, knowledge, record, limits}` | The role whose gate is 需求冻结, the scenario's `knowledge/`, `checks/frozen.json` and `checks/limits.json` |
| `check_runner` `{docker, image}` | The build container the checks run in: the `docker run` command line and the image |
| `checks` | Each `{name, command, args, when, owner, max_rounds, image, after}`. `args` of `project` and `run` (besides `--results`); `owner` gets a failure that names no file (`null`: a failure holds); `max_rounds` defaults to 2; `image` another container than `check_runner`'s; `after` a check that must pass first. A check keeps #72's protocol: exit 0 PASS, 1 FAIL, 2 usage error, 3 BLOCKED, and `<results>/<name>.json` |
| `evidence_page` | The evidence page generator's command (`${sample}/evidence/evidence-page.sh`), run after the rerun with `--results <results>` in `check_runner`, mounted as a check; without it the rerun holds with 没有证据页 |
| `twin` `{push, rated_n_s, image}` | The push tests' command, the impulse they run at while `PUSH-RATED` is null (provisional), and the twin's image |
| `robot` | Direct mode's bench: `python`, `imgtool`, `gate`, `console`, `state`, `flash`, `bootloader`, `key`, `manifest_key`, `twin_version`, and `move` (`speed_mm_s`, `turn_decideg_s`, `seconds`) |
| `connectors` | `direct` (default) or `servers`; 设置 overrides it |
| `servers` `{build, twin, robot}` | The command line that starts each server, each with its `--config` (设置 overrides each `--config`) |
| `test_owners` | For a team without `checks` (the tests' web team) |
| `defaults` | `model`, `max_fix_rounds` (2), `max_review_rounds` (1), `gate_discuss`, `max_discuss_rounds` (5) |

Role level:

| Key | Meaning |
| --- | --- |
| `key`, `title`, `title_en`, `icon`, `phase`, `stage`, `stage_en`, `mission`, `mission_en` | Name and place on the board (`phase` is the AI-DLC phase) |
| `template`, `aidlc_agent` | The Kiro agent template the session runs (`robot-*-agent`, written by `setup.sh`); the AI-DLC expert it stands for |
| `depends_on`, `writable`, `writable_from`, `outputs` | Whom it waits for; paths it may write, or `ownership` for the work split's; outputs handed downstream |
| `brief` | The task |
| `gate: "human"`, `gate_label`, `gate_label_en` | A human gate after this role and its label |
| `plan` | The file on the run branch with the proposed assignments, shown at the gate |
| `model` | The role's own model |

## Servers mode

With `mode` `servers` (设置, or `"connectors": "servers"` in the team file) the checks and tests first go to the
[`build`](../mcp/build/README.md) server, `fidelity` to the [`twin`](../mcp/twin/README.md) server, and the flash plan
(signing included), the flash and the test move to `build` and then the [`robot`](../mcp/robot/README.md) server
(D6). The app starts a server for each round or robot step, reads the servers' configuration files and never writes
them, keeps each session in `runs/<run>/servers.jsonl`, and lets one run use the servers at a time. What a server
refuses, a call that times out and a server that exits hold the run for a person. Every flash and test move still
waits at the operator console: the robot server's requests only ask.

Set-up, once (the paths the shipped team file names): install the three servers into
`~/workplace/rb1-team/server/venv` (`pip install ../mcp/build ../mcp/twin ../mcp/robot`), and copy each server's
`config.example.toml` to `~/workplace/rb1-team/server/build.toml`, `twin.toml` and `robot.toml`, filled in as each
server's README says. Run as the current user, as here, this is a trial: the agents' shell can still write the
servers' state (each server's README, "Trust boundary").

## Test

```bash
python3 -m pytest -q                 # backend tests, in app/: Python 3.10+ and pytest; git
(cd ui && npm ci && npm run check)   # UI: type check, component tests, build
(cd ui && npm run preview:build)     # the preview page, into ui/preview-dist/
```

The freeze tests use the scenario's own `checks/lib/` and `checks/limits.json` (main's #72) on a copy of its
knowledge; none stands in for `trace.sh`'s verdict, and none skips. The tests of `setup.sh` and `cleanup.sh` are in
the scenario's `scripts/tests/`, and those of the bypass hook in `agents/hooks/` (`python3 -m pytest -q scripts/tests
agents/hooks` in the scenario's folder).

`tests/test_servers.py` drives servers mode with stand-in servers; `tests/test_servers_robot.py` drives the flash and
the test move through the real `robot` server of `../mcp/robot` on a bench made as its own tests make one (no board,
no QEMU). It needs those tests' inputs, `RB1_KEY` and `RB1_CANDIDATES` (and `IMGTOOL` or `imgtool` on `PATH`), and
`RB1_MCP_PYTHON`, a Python with the MCP SDK the server pins; without them its two tests are skipped.
