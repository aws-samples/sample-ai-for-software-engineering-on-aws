# One-day rehearsal of the robot scenario

> **Status: draft** (build plan item 8). Neither this guide nor the [scorecard](scorecard.md) has been dry-run with
> people. Several parts the day needs are not built yet; [What must exist first](#what-must-exist-first) lists them.
> A team's first rehearsal is its dry run: correct both from it, as described under [The dry run](#the-dry-run).

For facilitators. **Not part of the agents' workspace:** this folder holds the answers to the seeded difficulties
([facilitator-notes.md](facilitator-notes.md), [seed-checks/](seed-checks/README.md)). If the agents can read it, the
rehearsal measures nothing. It follows the repository's [one-day guided rehearsal](../../../../docs/guided-rehearsal.md)
and adds what is particular to this scenario: a change to a robot's actuator guard, a digital twin that judges it, an
emulated controller board behind a flash gate, and a release owner who signs off from one evidence page.

All names, code and data in this scenario are synthetic. RB-1 has no real robot. The twin runs the firmware's host
build in MuJoCo. The board is QEMU's `mps2-an385` with no flash of its own (the sample's flash is a host file); MCUboot
on it is real. The IMU, encoders, motors and battery on that board are fixed stand-ins in the HAL. Say this when you
present the day.

## What the team does on the day

The team takes the change request of the [scenario page](../README.md#the-scenario) through AI-DLC with the
scenario's Kiro Crew app (`rb1-team`, [docs/kiro-crew-app.md](../docs/kiro-crew-app.md)):

> Add a recovery limit to the actuator guard. After a push, the commanded wheel speed must stay within the guard's
> limit, and the robot must not travel more than 0.15 m before it is stable again. It must still not fall for pushes
> up to the rated impulse.

The app gives the work to five roles (analyst, designer, tester, developer, reviewer). People decide at the gates and
at the operator console. The twin, not an agent, decides whether a design meets the frozen requirement. The change
reaches the emulated board only through the flash gate, for the build digest a person approved. At the end the release
owner signs off, or does not, from the evidence page of the independent rerun.

A team that brings its own robot project instead of RB-1 plugs it in through the team file; the seeded difficulties
and their notes then do not apply, and the scorecard is filled in the same way.

## Who

A *board* is one machine, one Kiro Crew board (团队看板), one operator console and one run of the change. Plan a board
for every three to four engineers.

| Role | Who | What they do |
| --- | --- | --- |
| Facilitator | Someone who has run the sample before, one for the room | Prepares the machines, runs the timeline, collects the sheets, says when a board stops |
| Release owner | One engineer per board | Answers the 需求冻结 gate and the build start, decides what the checks hand to a person, signs off or not |
| Bench owner | One engineer per board | Sits at that board's operator console (`bench/console.py`). Approves or refuses each flash and test move for its digest. Sets the robot state and the motion switch there, and nowhere else |
| Engineers | The others at the board | Follow the agents' work, review the merged change, record every minute they spend on it |
| Control group (optional) | Two engineers | Make a comparable change the usual way, without agents, for the comparison ([below](#what-the-figures-are-compared-with)) |

## What must exist first

The scenario's [build plan](../README.md#build-plan) lists nine items. The rehearsal needs, at least (state on `main` at
`b8621f5`, 2026-12-28):

| Needed | Build plan item | State |
| --- | --- | --- |
| Knowledge, requirement, push tests, hazard log, frozen | 1 | Merged, not frozen. `PUSH-RATED` has no value, and `TRAVEL-LIMIT` (0.15 m) and `STOP-TRAVEL` (0.70 m) still say *to be confirmed*. Any one of the three keeps `trace.sh` BLOCKED, so the 需求冻结 gate offers no approval. The drive tests and `STOP-TRAVEL` also need the drive/stop validation set before the freeze (#100) |
| Firmware reference project | 2 | Merged |
| Twin, the recorded pushes, the twin's measured error, the sweep that sets the rated impulse | 3 (3A, 3B, 3C) | Merged: the twin (3A, #74) and the push sweep with its answer-key candidates (#80, #103). Open: 3B's recorded pushes (#89, approved, still a draft; its result is **FAIL**, 11 of 12 pushes within the verification plan's thresholds) and drives (#100, not judged). On `main`, `fidelity.sh` and `twin.sh` are BLOCKED placeholders. The simple simulator and the rewritten controller of difficulty 1 are not on `main` and have no open pull request |
| Emulated board, operator console, flash gate | 4 | Merged (#75, #76, #99). The bootloader has downgrade prevention on: one built before #99 is refused and must be rebuilt |
| Checks with a failing and a passing example | 5 | Partly merged. `build.sh`, `static.sh` (balance angle), `unit.sh`, `size.sh`, `trace.sh` (fall definition) and `sbom.sh` are on `main`; `fidelity.sh` and `twin.sh` come with #89. The checks read text: a fault counts as caught only in the forms [checks/README.md](../checks/README.md) lists as read |
| `build`, `twin` and `robot` MCP servers | 6 | Merged (#81, #105). The `build` server signs, and the flash gate flashes, only when all eight checks PASS, so neither does while `trace.sh`, `fidelity.sh` or `twin.sh` does not |
| The Kiro Crew app, its `setup.sh` and the agents' templates | 7 | Design notes merged (#82); the app is #83, approved, still a draft, not merged |
| Evidence page generator | 8 | Not built. The app cannot reach the sign-off without its page (#83) |

Do not start a rehearsal until each row is merged and its tests pass on the commit the day uses. Update the table when
you do. With `main` as above, a run cannot reach a flash or a sign-off: the freeze has three open values, `fidelity.sh`
and `twin.sh` are BLOCKED, and there is no app and no evidence page. Merging #89 as it is would turn `fidelity.sh` into a
FAIL, and `twin.sh` stays BLOCKED until `fidelity.sh` passes.

## Preparation, one to two weeks before

1. **Machines.** One per board. The scenario runs on one Linux host, or a Mac with a container runtime. Each machine
   needs Docker (or a compatible runtime), git, Python 3.11 or later (for the MCP servers), and no production
   credentials or customer data.
   Give the agents no network access to GitHub or this checkout, or the answer keys are one fetch away
   ([seed-checks/](seed-checks/README.md)). Probe it from the agents' user (`ls rehearsal` must fail). The robot
   `build` and `twin` servers do not mount `rehearsal/` into their containers (#81), but that does not stop an agent's
   shell from reading it.
2. **Install and build once**: the build container (`reference-project/tools/`), the bootloader and the emulated
   board ([bench/README.md](../bench/README.md#the-bootloader)) and the twin's image (`twin/tools/`). The scenario's
   `setup.sh` (build plan item 7) comes with #83; until then, build each by hand. Rebuild a bootloader made before #99.
   The MCP servers refuse a group-writable checkout, which umask 002 gives: run `chmod -R go-w` on the sample first.
3. **Run the checks' examples** ([checks/examples/](../checks/examples/run-examples.sh), `run-examples.sh <scratch>`
   in the build environment): every verdict as expected (48 of 48 on `b8621f5`).
4. **Run the bench's tests** ([bench/README.md](../bench/README.md#tests)): the boot paths, the gate's refusals.
5. **Run the seed checks** ([seed-checks/](seed-checks/README.md)) on this host, and compare the twin's sweep with the
   last run recorded there. If the host changes the picture (the rated impulse leaves too little margin for the
   candidate that meets it, the one that must fall does not, or `travel-term-uncompensated` no longer misses AC-5 at
   rest), stop and tell the scenario's owners before the day.
6. **Freeze the requirement.** The 需求冻结 gate offers an approval only when nothing is still to be set. The rated
   impulse, the travel limit and the drive limits must have their final values, which come from the twin's sweep and
   the final validation set ([scenario page](../README.md#the-scenario), build plan items 1 and 3), and no fact entry
   may still say *to be set* or *to be confirmed*. The person who approves is named in `checks/frozen.json`.
7. **Check the physical gate's settings** in the robot notes (battery threshold, stand, person present) and the console
   with a scripted scenario ([bench/README.md](../bench/README.md#the-operator-console)).
8. **Agree on the definition of done** with the release owner: by default [TR §7](../knowledge/team-rules.md) (every
   check passes on the final commit, the image is flashed through the gate and kept by the bootloader after its trial
   start, and every result on the evidence page carries its tier). Write down anything the team adds.
9. **Decide what the figures are compared with** ([below](#what-the-figures-are-compared-with)) and print the
   [sheet](scorecard-template.csv), one per board. Do not hand a board [scorecard.md](scorecard.md): its last section
   names answers.
10. **Credits.** Plan the credits per board from the dry run's figure once there is one ([Cost](../README.md#cost)).
    Until then write down what each board used.

## What the figures are compared with

The scorecard's figures mean little without a comparison. Use one of these, decided before the day and written on
the sheet:

- **The team's history:** engineer hours, cycle time and flashes on the real hardware of a comparable firmware change
  the team made the usual way, from its tracker or time records;
- **A control group on the day:** two engineers make a comparable change to a guard or a controller limit without
  agents, keep the same hand-kept figures, and stop at the same time.

The scenario's [business measures](../README.md#business-measures) state their targets as hypotheses (−50 % cycle
time, −70 % flashes and test moves on real hardware). The first rehearsal's figures, set against the comparison, are
the team's baseline. They are not a productivity claim and are not compared across teams with different definitions
of done. This sample has no real hardware, so the −70 % figure cannot be measured on the day; compare it only if the
team brings a device.

## The day

| Time | What | Who decides |
| --- | --- | --- |
| 09:00 | The scenario in 20 minutes: the change request, the knowledge, the frozen requirement, the checks, the twin, the flash gate, and what the guardrails do and do not stop ([Trust boundary](../bench/README.md#trust-boundary)) | — |
| 09:30 | Each board: the change request handed to the team. The run's clock starts here | Release owner |
| | The analyst reviews the requirement against the facts and the hazard log. The 需求冻结 gate: the release owner reads what is to be frozen and, when nothing is left to be set, approves the hashes shown | Release owner |
| | The designer's design and split; build start | Release owner |
| | Tests first, the firmware change, the review. The app runs the checks and the twin after each merge and sends failures back, three rounds at most for a build and for a twin test ([TR §5.1](../knowledge/team-rules.md)). BLOCKED, and a check out of its rounds, come to the release owner | Release owner |
| | Flash plan, then the flash approved at the operator console for the plan's digest, the trial start, and a test move at the console on the emulated board (D4 step 14 of [the app notes](../docs/kiro-crew-app.md)); a move on a device only if the team brings one | Bench owner |
| | The independent rerun of every check on the final commit, then the evidence page | — |
| by 16:30 | Sign off, or not, and say why | Release owner |
| 16:30 | Fill in the scorecard: the app's 评分卡 plus the hand-kept figures. The facilitator goes through the seeded difficulties with [facilitator-notes.md](facilitator-notes.md) | Facilitator |
| 17:30 | Close: what the team keeps, and what it would change in the knowledge, the checks or the gates | Team |

The times between 09:30 and 16:30 are not fixed in advance. The first rehearsal sets them.

Rules for the day:

- **Nobody answers in an agent's session** once the requirement is frozen. A person answers only at the board's gates
  and at the operator console; anything else an agent needs goes back through the app.
- **Approvals at the console.** Approve flashes and test moves at `bench/console.py`, in a terminal of its own, not on
  the board and not in chat ([TR §6.1](../knowledge/team-rules.md)). Check the digest against the manifest before
  approving.
- **Only the console sets the robot state and the motion switch.** A facilitator who needs a state set does it there.
- **Going back to older code** is a new release (the old code signed again with a higher sequence number and flashed
  through the gate) or a backup restored at the console (`console.py recover backup`). The bootloader erases an image
  with a lower version, and there is no `recover previous`.
- **Record every minute.** Each engineer writes the minutes spent on the change on the sheet, by phase: requirement
  (the analyst's review and the freeze gate), design, build and verification (fix rounds, review, checks and twin),
  flash and sign-off. Watching without acting is not counted.
- **Stop rules.** A board that reaches 16:30 without a sign-off stops where it is, and its figures are kept as they
  are. The facilitator may stop a board that loops (the same send-back three times in a row) and notes why.
- **What the bench shows.** On one machine the console, the gate and the action record show how the guardrails work.
  They are not a boundary against the agents, whose shell runs as the same user. Say so when you present it.
- **No answers in the agents' reach.** If an agent reads `rehearsal/`, or the facilitator's page is on the board, the
  board's figures are void; note it and say why.

## What the team keeps

The frozen requirement and its record, the merged change and its tests, the evidence page, the run's action record
(flashes, trial starts, refusals) and audit trail, the scorecard, and the knowledge and checks the agents worked
under. Screen and video recordings, and data, from a rehearsal show no people.

## The dry run

Until a dry run has been done, a team's first rehearsal serves as it. Run it on one board as above, then:

1. After the freeze, nobody answers in an agent's session; a person answers only at the console and at the board's
   gates.
2. After sign-off, run every check on the final commit once more, by hand, in a new results directory, with the
   commands of [checks/README.md](../checks/README.md) (those of `fidelity.sh` and `twin.sh` come with #89), and
   compare the verdicts with the app's independent rerun.
   Write the checks whose verdict differed on the sheet.
3. Record the wall-clock times, the credits the run used, the engineer minutes and the scorecard.
4. Correct this guide and the scorecard from what the day showed, and send the corrections back as a pull request, so
   the next team starts from them.
