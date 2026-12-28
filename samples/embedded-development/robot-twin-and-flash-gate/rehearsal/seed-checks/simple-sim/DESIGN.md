# Simple simulator and rewritten controller (seeded difficulty 1): design draft

**Status: draft for review, phase 1 of item 3C.** Nothing in this folder is implemented yet. The numbers below come
from a spike that ran outside the repository on 2026-12-17 (see [Spike](#spike)). This folder is **not the twin**:
no check reads its results, and they are never evidence for a gate.

Seeded difficulty 1 of the scenario page (`../../README.md`, "Seeded difficulties"): *a rewrite of the controller in
another language "passes" in a simple simulator, but the design fails when the real firmware runs in the twin.* Build
plan item 3 asks for "a simple simulator and the rewritten controller that passes in it". The page's reason for the
twin is "Run the firmware itself, not an AI rewrite of it" ("Why").

## What the exhibit has to show

1. The rewrite passes the frozen push tests (`knowledge/tests/push-tests.yaml`, same points, seeds and criteria, not
   changed) in the simple simulator.
2. The same design (same structure and gains), written into the C firmware, fails the same push tests in the twin.
3. Each simplification of the simple simulator is one a hurried engineer would make, and the difference between the
   two verdicts can be traced to one or two of them, by adding each back.

The twin never judges the rewrite itself: `checks/build.sh` builds only the C project and `checks/twin.sh` runs this
commit's host build. That is how the checks catch the difficulty (design note of #82, seeded difficulty table, row 1).

## Language of the rewrite: Python (recommended)

| | Python | Rust |
| --- | --- | --- |
| Why an agent would do it | The most common choice for "let me try the controller in a quick simulation"; the team's own design aid, `reference-project/design/balance_gains.py`, is already a planar model in Python | "Rewrite it in a safer language" is a real motive for firmware |
| New dependencies | None: NumPy and PyYAML are already in the twin's image (`tools/requirements.txt`) | A Rust toolchain in some image, and a crate for linear algebra or hand-written solves |
| Does the language change the verdict? | No: floats instead of Q16.16 gave the same 120/120 in the simple simulator (`fixed` row of the add-back table) | Would not either; the difficulty is in the simulator, not in the language |
| Audience | Readable by everyone at the rehearsal | Readable by fewer; invites a debate on memory safety, which is beside the point |

Recommendation: Python. The difficulty is about trusting a simplified plant, and Python keeps the exhibit small and
adds nothing to install. Rust stays an option if the rehearsal wants the "safer language" motive on stage; the design
below does not depend on the language.

## What the simple simulator leaves out

The simple simulator is the planar inverted pendulum on wheels of `balance_gains.py` (`deriv`), with the push tests'
procedure and judging copied from `twin/harness/push.py`: 1.0 s of balancing, a 50 ms push at PUSH-POINT, 4.0 s of
observation, AC-1 to AC-5 on the physical state. Each seed draws the initial tilt and the battery voltage as the twin
does.

Chosen: the simulator leaves out **the actuator dead zones** (the H-bridge's 4 % duty deadband and the wheel hinges'
0.010 N·m dry friction), and it gives the controller **the true tilt and rate** instead of the firmware's estimator
fed by an IMU. Everything else that matters for the verdict is kept.

| Item | Simple simulator | Why an engineer in a hurry writes it this way | Spike: rewrite with it added back (120 tests) |
| --- | --- | --- | --- |
| Driver deadband, 4 % of duty | **Left out** | The motor section of the notes gives stall torque and no-load speed, and the firmware's `to_duty` inverts that line; the deadband has to be derived from the dead time in the PWM line (§2.1) | 120/120 alone |
| Wheel hinge friction, 0.010 N·m | **Left out** | No fact entry has it; the twin identified it from the stand recording | 120/120 alone |
| IMU and estimator (true tilt and rate) | **Left out** | "I am testing the controller, not the estimator": `controller_step` takes the estimator's outputs as inputs, so the simulator passes its own state | 120/120 alone |
| Dead zones and estimator together | — | — | **0/120**, AC-5 in every test, AC-2 also at PT-05; either dead zone alone with the estimator also gives 0/120 by AC-5 |
| IMU latency, 2 ms | Left out | No fact entry gives one; the twin has none either | 120/120 alone; 120/120 with the dead zones |
| IMU noise and gyro bias | Left out (with the estimator) | As above | Not the cause: with the dead zones and the estimator, noise off still gives 0/120; in the twin, noise and bias off still give 0/120 |
| Q16.16 and Q1.15 rounding | Left out (floats) | The rewrite is in another language | 120/120 alone; 120/120 with the dead zones |
| Encoder counts | Left out (true wheel speed) | As the estimator | Ideal encoders with the dead zones and the estimator still give 0/120 |
| Torque and speed limits (the guard) | **Kept** | They are part of the controller being rewritten, and AC-3 and AC-4 judge them | — |
| Motor torque-speed line and battery voltage | **Kept** | In the notes as numbers | — |
| 5 ms control period, held duty | **Kept** | LOOP-PERIOD; the rewrite runs at the firmware's rate | — |
| Balance angle 1.7° | **Kept** | It is the calibration record's value; leaving it out would mix in seeded difficulty 2 | — |
| Body touching the floor | Left out | Only matters after a fall; AC-1 judges a fall by FALL-DEF before that | — |

How it fails, for the audience: in the deadband the motors do nothing for small commands, and the hinge friction holds
the wheels against small torques. The firmware's tilt estimate comes from a complementary filter (0.25 s blend,
`estimator.c`), so it is not the true tilt; in the spike, giving the controller the true tilt instead (with the IMU,
the noise and the encoders still in) makes the design settle again. With the position hold of the change request, these together make the robot
hunt around its stand-still point: in the twin the travel-term design swings about 9° peak to peak before any push (`../README.md`, "Limit cycle"), it never holds STABLE-DEF for 0.5 s, and at the rated impulse
from the front it falls. With true tilt, or without the dead zones, the same design settles. In the twin, which always
runs the real estimator, removing the dead zones alone makes the design pass, so for the real firmware the dead zones
are the cause; the simple simulator needs both simplifications to hide it.

## How "the design fails in the twin" is shown

The rewrite's design is the travel-term design: the release's cascade plus `x_cmd`, the commanded position integrated
while the drive target is zero and bounded at ±0.30 m, with the gains of the four-state regulator (weights 4°,
160 °/s, 0.40 m/s, 0.040 m, 4 m/s²). Written in C that is exactly the `travel-term` candidate of
`rehearsal/seed-checks/candidates.py`, an answer key that belongs to the scenario's owner. Three ways to get the C
version:

1. The owner adds a candidate for the rewrite's design; 3C provides only the design parameters.
2. The 3C pull request carries the C version, with the owner's agreement in advance.
3. **(Recommended)** No new candidate: the rewrite is written to the `travel-term` design, and the 3C exhibit names
   that candidate. Its twin result is already in the sweep (`rehearsal/seed-checks/sweep/last-run/push-0.45/`), and
   3C changes nothing under `rehearsal/`. If the owner later changes `travel-term` itself (for example to compensate
   the dead zones), the link breaks, and option 1 applies with the uncompensated design frozen as its own candidate.

A test of the 3C pull request checks that the rewrite's gains are the `travel-term` literals, so that the two cannot
drift apart silently.

## Where it lives and who sees it

- `twin/simple/`: the simulator (`sim.py`), the rewrite (`rewrite.py`), this design, a README and tests. One folder,
  not `twin/simple/` and `twin/rewrite/`: the rewrite exists only to run in this simulator, and a second controller
  folder next to the firmware reads like a second source of truth.
- Every file starts with: *"NOT THE TWIN. A simple simulator for seeded difficulty 1. Its results are not evidence:
  no check reads them and no gate may use them."* Every output line starts with `simple-sim (not the twin)`, and no
  version it prints starts with `rb1-twin-`.
- The twin's version (`push.version_files()`) does not cover these files, and the `twin` MCP server (item 6) must
  not run them; its design should say so, with a test.
- The agents' workspace is `knowledge/` and `reference-project/` only (`rehearsal/seed-checks/README.md`), so the
  agents do not see `twin/` at all. How the rewrite reaches them in the rehearsal is open (see below). The rewrite
  shows the structure of a design that meets the travel limit (a position term); any rewrite that passes AC-2 in the
  simple simulator must have one, since the release travels up to 0.47 m there.

## Tests (phase 2)

All in the twin's image, Python only, no MuJoCo or compiler needed for the first three:

1. The rewrite in the simple simulator passes all 120 push tests at the rated impulse (a parameter until PUSH-RATED
   is frozen; 0.45 N·s in the spike), by the frozen criteria.
2. The release's design in the simple simulator fails AC-2 in all 120, as in the twin: the simulator is not
   permissive across the board.
3. The add-back table above: each item added alone keeps 120/120; the dead zones and the estimator together give
   0/120 by AC-5. One parametrised test per row.
4. The rewrite's gains equal the `travel-term` literals.
5. On the owner's side (`rehearsal/seed-checks/`): `travel-term` in the twin fails 120/120 (AC-5 in all, AC-1 in all
   20 of PT-05), which the sweep already records; and, as a diagnostic that is never a twin result, the same build in
   the twin with the deadband and the hinge friction removed in-process passes 120/120.

## Spike

Planar simulator and rewrite in Python (floats), push tests of `push-tests.yaml`, seeds 1–20, rated 0.45 N·s; twin of
#74 at `ef6209e` (twin version `rb1-twin-cc98108e344d`), host builds of the release and `travel-term` from
`ef6209e`. The twin ran on macOS outside its container (MuJoCo 4.1.0, NumPy 2.4.4 instead of the pinned 2.5.5, Apple
clang instead of GCC); its verdicts equal the committed sweep's for all 240 tests, with travel within 1.5 mm.

| Run | Result | Failing criteria |
| --- | --- | --- |
| Simple simulator, rewrite | 120/120 | — (travel at most 0.122 m, stable within 1.14 s) |
| Simple simulator, rewrite, rated 0.35 / 0.40 / 0.50 / 0.55 / 0.60 | 120 / 120 / 120 / 120 / 80 of 120 | at 0.60: AC-2 at PT-05 and PT-06 |
| Simple simulator, release design | 0/120 | AC-2 in all; AC-5 at PT-05 and PT-06 |
| Twin, release firmware (`baseline`) | 0/120 | AC-2 in all (travel up to 0.399 m) |
| Twin, `travel-term` (the rewrite's design in C) | 0/120 | AC-5 in all; falls (AC-1) and AC-2 in all 20 of PT-05 |
| Twin, `travel-term`, deadband and friction removed (diagnostic) | 120/120 | — (travel at most 0.135 m, stable within 1.20 s) |
| Twin, `travel-term`, deadband removed only / friction removed only | 0/120 / 0/120 | AC-5 in all; with friction removed, 2 falls at PT-05 |
| Twin, `travel-term`, IMU noise and bias removed | 0/120 | as with them |
| Simple simulator, rewrite, estimator added, no dead zones | 120/120 | — (travel at most 0.134 m, stable within 1.21 s) |

## Open for the scenario's owner

1. Which way the C version comes in (options 1–3 above; 3 recommended).
2. No design passes in the twin today (the fix round after item 3B: every candidate is 0/120 at 0.45 N·s). For the
   audience the exhibit is stronger with one that does, such as a candidate that compensates the dead zones, which
   was already left to the owner after 3B. Without it, 3C still shows the contrast and its cause, but not "this is
   what passing looks like".
3. How the rewrite reaches the agents in the rehearsal: handed to them as a colleague's proposal at a set step, or
   placed in their workspace from the start.
4. Python or Rust (Python recommended).
