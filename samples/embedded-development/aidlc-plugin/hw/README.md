# hw: hardware steps for AI-DLC

An [AI-DLC plugin](https://github.com/awslabs/aidlc-workflows/blob/a278ff752ef08068e491adaebd191767e4e203d9/docs/harness-engineering/10-authoring-a-plugin.md)
that adds the hardware steps of the [embedded framework](../../README.md#2-ai-dlc-phases-with-people-deciding-at-the-gates)
to AI-DLC Workflows 2.0, without changing its five phases. Install it in a project whose work runs on embedded
hardware. Written against AI-DLC Workflows 2.11.2 (commit `9863ec8`) and tested again against 2.12.0 (commit
`a278ff7`, see [Verify](#verify)); the plugin mechanism is still evolving, so check the plugin guide of the version
you run.
A [recording](../../demos/README.md#the-hw-plugin-in-kiro-cli) shows it in Kiro CLI, up to its first hardware approval
gate.

## What it adds, and how each step relates to the core stages

A plugin cannot override or remove anything in a core stage; it can only add to it. It adds new stages, and
contributions that add steps and inputs to core stages. In 2.11.2, AI-DLC marks the Initialization stages complete
when it sets up a workflow, so a plugin stage there would never run; and a plugin's stages are ordered after the core
stages of their phase, with no way yet for a core stage of the same phase to wait for them (RFC #1100). The steps that
must come earlier therefore extend a core stage at the right place.

| Step | Phase | Form | Relation to the core stage |
| --- | --- | --- | --- |
| `hw-environment-detection` | Inception | Contribution to `requirements-analysis`: after its Step 1 it finds toolchains, licences, targets and reachable evidence tiers, kept in the questions file's context; after its Step 10 it writes them into `requirements.md` | New; **not a rewrite of `workspace-detection`**, which is unchanged. That stage is AI-DLC's own workspace scan at set-up |
| `hw-knowledge` | Inception | Contribution to `requirements-analysis`: after Step 1 it reads the hardware sources through the stage's `document-input` and collects fact entries with their sources; after Step 10 the requirements cite them | New |
| `hw-verification-planning` | Inception | New stage, after the core Inception stages | New |
| `hw-model-design` | Construction | Contribution to `code-generation`, for units built from a model: the plan names the model change (before Step 3), the delegation prompt carries the rules for changing the model (after Step 3), and the change is recorded after Step 5 | New |
| `hw-simulation-verification` | Construction | New stage at the end of Construction, after `build-and-test` and `ci-pipeline` | New; **not a rewrite of `build-and-test`**. The plugin also adds steps to `build-and-test`: the cross build and the checks before hardware become targets of its inventory (after Step 1) and commands of its build instructions (after Step 2), so its own failure handling applies to them, and they are summarised in `test-results.md` (after Step 9). The core build and tests are unchanged |
| `hw-bench-deployment` | Operation | New stage | New; **not a rewrite of `deployment-execution`**, which is unchanged and not used for this: it deploys through a CD pipeline and needs its artifacts, while every action on an emulated or real target is approved one at a time at an operator console |
| `hw-evidence-signoff` | Operation | New stage | New |

Two more contributions, to `nfr-requirements` and `nfr-design`, keep limits that need a tier above `build-and-test`
(simulation, twin, emulated or real target) out of the measurable targets of those stages: `build-and-test` must
verify every such target itself and fails on one it cannot, so those limits stay in the verification plan, where the
hardware stages check them.

The contributions add no outputs to the core stages: the hardware sections go into `requirements.md`,
`test-results.md` and `code-summary.md`, which those stages write anyway, and they are skipped when the project has
no embedded target. When summary confirmation is on, `requirements-analysis` asks the person to confirm its summary
before it writes `requirements.md`; the hardware findings are part of that summary and go into `requirements.md` only
after it.

The four new stages are `CONDITIONAL`. Each one first checks whether it applies (an embedded target in
`requirements.md`, checks assigned to its tier in the verification plan) and reports itself skipped when it does not.
They join the core scopes in which `build-and-test` runs, except that the two Operation stages stay out of `classic`,
`mvp` and `poc`, which have no Operation stages in core. In the other scopes, all core Operation stages of the scope
run before the two hardware stages. The stages reuse core personas (`aidlc-quality-agent`, `aidlc-architect-agent`, `aidlc-developer-agent`,
`aidlc-pipeline-deploy-agent`, `aidlc-compliance-agent`), so the plugin ships no agents.

Simulation and twin runs on the build server belong to `hw-simulation-verification`; anything that needs a deploy or
a flash to a target, emulated or real, goes through `hw-bench-deployment` and its guarded tools.

| File | Contents |
| --- | --- |
| `.aidlc-plugin/plugin.json` | The manifest |
| `stages/` | The four new stages |
| `contributions/` | The steps added to `requirements-analysis`, `nfr-requirements`, `nfr-design`, `code-generation` and `build-and-test` |
| `tests/` | `verify.sh` and `check_compose.py` |

## The checks stay the team's

The plugin says when checks run and how their verdicts are read. The checks themselves are the team's command-line
scripts and MCP servers, for example the
[in-vehicle sample's checks](../../in-vehicle-dev-server/README.md#3-checks-and-gates-before-the-bench). Unless the
team's checks document another convention, the plugin reads exit status 0 as pass (`Met` in `build-and-test`), 3 as
could not judge (`Unverified`) and any other non-zero status as fail (`Not Met`). The plugin ships no AI-DLC sensors of its own. An AI-DLC sensor
always exits 0 and reports its verdict in JSON (`pass`), so turning these checks into blocking sensors needs a small
wrapper; that is a later step. The stages import the core `required-sections` sensor, which checks headings only where
a template exists; a team that wants the stages' section names enforced adds templates as the sensor's documentation
describes.

## Prerequisites

- An AI-DLC Workflows 2.12.0 install in the project (Kiro, Kiro CLI, Claude Code, Codex or another supported harness),
  which brings the plugin tools under its `tools/` directory, and [Bun](https://bun.sh) (MIT), which AI-DLC uses;
  a copy install of 2.12.0 needs Bun 1.4.4 or newer. Since AI-DLC 2.11.4 the Kiro harnesses are named `kiro` (Kiro IDE
  and Kiro CLI v3, built into a `kiro-ide/` folder; `kiro-ide` is still accepted) and `kiro-v2` (Kiro CLI V2, built
  into a `kiro/` folder). Up to 2.11.3, `kiro` meant Kiro CLI V2.
- The team's MCP servers (build, simulator or twin, bench or flash, modelling tool) configured for the agents. On
  Kiro CLI V2 (`kiro-v2`), the agent files in `.kiro/agents/` set `includeMcpJson`, which starts the servers in the
  project's `.kiro/settings/mcp.json`, but the `tools` list of the agent file a session runs from decides what it may
  call. In 2.12.0 `aidlc.json` lists no MCP server, and the 14 `aidlc-*-agent.json` personas list only `@context7`,
  `@aws-mcp`, `@aws-pricing`, `@aws-iac` and `@aws-serverless`. The four hardware stages are `mode: inline`, and so
  are `requirements-analysis`, `nfr-requirements`, `nfr-design` and `build-and-test`, which the plugin adds steps to:
  they run in the `/aidlc` session, which runs from `.kiro/agents/aidlc.json`, and only adopt the persona's voice. Of
  the stages the plugin touches, only `code-generation` (`mode: subagent`) runs from a persona file. So add
  `@<server>` to `tools` in `.kiro/agents/aidlc.json`, for the hardware stages and the other inline stages, and in the
  persona file of each delegated stage that needs the server (`aidlc-developer-agent.json` for `code-generation`).
  Do both again after each AI-DLC upgrade, which rewrites those files. In Kiro CLI 3.14.0 (`kiro-cli chat --v2`), a
  project server with one tool showed as running in `/mcp`, but its tool was missing from `/tools` until `@<server>`
  was added to the agent file of that session. The `kiro` harness needs no such change.
- To run `tests/verify.sh`: a packaged harness of that version, either `runtime/<harness>` from the release's
  `aidlc-copy-runtime-<version>.tar.gz` or a checkout of [aidlc-workflows](https://github.com/awslabs/aidlc-workflows)
  packaged with `bun scripts/package.ts`, and Python 3 (PSF-2.0).

## Install

Build the projection for your harness and install it the way the
[plugin guide](https://github.com/awslabs/aidlc-workflows/blob/a278ff752ef08068e491adaebd191767e4e203d9/docs/harness-engineering/10-authoring-a-plugin.md#5-distribution--install)
describes for that harness. From this folder, for Kiro IDE or Kiro CLI v3 (`kiro`; use `kiro-v2` for Kiro CLI V2):

```bash
bun <project>/.kiro/tools/aidlc-plugin-build.ts . kiro build/
cp -R build/.kiro/. <project>/.kiro/
AIDLC_PLUGIN_ROOT=<project>/.kiro/aidlc-plugins/hw AIDLC_PROJECT_DIR=<project> AIDLC_HARNESS_DIR=.kiro \
  bun <project>/.kiro/aidlc-plugins/hw/hooks/compose.ts
```

The `kiro` projection also registers a session-start hook, `.kiro/hooks/aidlc-hw-compose.json`, that composes the
plugin again at the start of each session: it runs `aidlc engine plugin sync` and, where `aidlc` is not on the PATH
or that sync fails, the plugin's own Bun launcher. Keep an `aidlc` on the PATH at the project's release. With the
native 2.11.0 first on the PATH and a 2.12.0 install (macOS, 2026-12-29, and on Linux x64), its `engine plugin sync`
exited 1; the launcher then ran the same `aidlc`, which refused the plugin ("owned plugin name must start with
"aidlc-""), and fell back to the plugin's `compose.ts`, which composed it: the hook command exited 0 and
`tests/check_compose.py` passed. The `kiro-v2` projection has no hook, so run the compose command after every AI-DLC
upgrade. Kiro has no trust prompt for a plugin dropped into the project folder, and the hook composes the plugin each
session: review the plugin before you install it.

## Cost

The plugin is Markdown and runs no service of its own. It adds steps that the agent carries out, so a workflow uses
more model requests than without it.

## Cleanup

Deleting `.kiro/aidlc-plugins/hw` alone does not undo what compose merged into the install. First disable the plugin
with the project selection command of the plugin guide, naming the plugins you keep:
`bun .kiro/tools/aidlc.ts engine plugin select aidlc` (or `aidlc engine plugin select aidlc` with the `aidlc` command
on the PATH) keeps core only. It strips the plugin's steps from the core stages and disables its four stages, and it
refuses while an active workflow still needs the plugin. Then delete `.kiro/aidlc-plugins/hw` and, for the
`kiro` projection, the session-start hook `.kiro/hooks/aidlc-hw-compose.json`, which would otherwise fail at every
session. The disabled stage files stay in the install and do not run: `.kiro/aidlc-common/stages/*/hw-*.md`,
`.kiro/skills/hw-*/`, and `.kiro/tools/data/plugin-files-hw.json` and `plugin-owned-hw.json`.

## Verify

```bash
tests/verify.sh <runtime>/kiro-ide kiro      # <runtime>: runtime/ of aidlc-copy-runtime-<version>.tar.gz,
tests/verify.sh <runtime>/kiro kiro-v2       # or dist/ of a packaged aidlc-workflows checkout
```

runs the official `aidlc-plugin-validate` and `aidlc-plugin-test` on the plugin. On the Kiro harnesses it then
composes the plugin into a copy of the install and checks the stages, their edges, scopes and order, where each step
is spliced into a core stage, and that every core stage reads as before outside the plugin's blocks. Name the harness
that matches the folder: `verify.sh` compares the name with the harness id in the folder's `tools/data/harness.json`
and exits 2 when they disagree, for example on `kiro` with the `kiro/` folder or `kiro-v2` with `kiro-ide/`.

Last run on 2026-12-29 with AI-DLC Workflows 2.12.0 (`aidlc-copy-runtime-2.12.0.tar.gz`, Bun 1.5.0): clean on `kiro`
(and `kiro-ide`) on `kiro-ide/`, `kiro-v2` on `kiro/`, `claude` and `codex`, with 195 placement checks passing on each
Kiro harness, and exit 2 on the two mismatches above. The only change 2.12.0 needed was in `verify.sh`, which did not
take the `kiro-v2` name. The new stages compile as on 2.11.2: `hw-verification-planning` 2.10 (after
`delivery-planning`), `hw-simulation-verification` 3.8 (after `ci-pipeline`), `hw-bench-deployment` 4.8 (after
`feedback-optimization`) and `hw-evidence-signoff` 4.9. The earlier run, on 2026-10-28 with 2.11.2, was clean on the
same harnesses (`kiro` then meant Kiro CLI V2).

First workflow with the plugin: 2026-11-05, on 2.11.2, Kiro CLI 2.34.0 with the `kiro` projection, now `kiro-v2`
(with `kiro-ide`, Kiro CLI 2.34 did not find the `aidlc` agent and used its default agent), on a copy of the in-vehicle
[reference project](../../in-vehicle-dev-server/reference-project/) with its hardware sources. AI-DLC set up a
refactor workflow of 11 stages; it ran `reverse-engineering`, `requirements-analysis` and `hw-verification-planning`
and stopped at that stage's approval gate. The `requirements-analysis` contribution added the
`Hardware environment (hw)` and `Hardware facts (hw)` sections to `requirements.md`; `hw-verification-planning` wrote
a plan that gives every requirement a tier and a check, with the recorded-drive comparison, the memory and thread
limits and the size check at the emulation tier, reported as blocked until the bench has run them. The session used
88.73 Kiro credits and reached the gate after 77 minutes. The Construction and Operation stages have not run with
the plugin yet.

Install on 2.12.0: 2026-12-28, on copies of the in-vehicle and the
[robot](../../robot-twin-and-flash-gate/reference-project/) reference projects, each with `kiro` and with `kiro-v2`.
Each copy got AI-DLC 2.12.0 by the guide's versioned manual copy (`bun .kiro/tools/aidlc.ts config --from <runtime>
--harness <kiro|kiro-v2> --yes`), then the plugin by the [Install](#install) steps above. In all four, compose added
the four stages at the numbers above, `tests/check_compose.py` passed its 195 checks against the same project before
the plugin, and `aidlc doctor` reported 0 problems. With `kiro`, the session-start hook's command, run from the
project folder, composed the plugin again (`plugin sync complete: 1 plugin(s)`) both through 2.12.0's own
`engine plugin sync` and through the Bun launcher. No model-backed `/aidlc` workflow was run on 2.12.0, so the
first-workflow results above are from 2.11.2. For the Kiro CLI 2.34 problem above, the AI-DLC 2.11.3 changelog gives
the cause: Kiro CLI 2.33.0 and later open the V2 engine unless started with `kiro-cli --v3`, which AI-DLC's start
lines now name. That start was not tried again here.
