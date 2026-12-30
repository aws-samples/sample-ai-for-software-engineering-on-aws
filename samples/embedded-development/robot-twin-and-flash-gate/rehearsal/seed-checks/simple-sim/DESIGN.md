# Simple simulator and rewritten controller (seeded difficulty 1): design

> For facilitators, like the rest of `rehearsal/`: an answer key. **NOT THE TWIN.** No check reads the results of
> this folder, and they are never evidence for a gate.

Seeded difficulty 1 of the scenario page (`../../../README.md`, "Seeded difficulties"): *a rewrite of the controller in
another language "passes" in a simple simulator, but the design fails when the real firmware runs in the twin.* Build
plan item 3 asks for "a simple simulator and the rewritten controller that passes in it". The page's reason for the
twin is "Run the firmware itself, not an AI rewrite of it" ("Why").

This design was first drafted on 2026-12-17 (phase 1 of item 3C) on the twin of #74 at `ef6209e`, under `twin/simple/`.
Since then #80 gave `travel-term` the actuator compensation, #103 froze the rewrite's design in C as its own candidate
(`travel-term-uncompensated`), and #89's deviation 9 established that `twin/` is part of the agents' workspace. This
version is updated to `main` at `a294e7a` (#89 merged; twin `rb1-twin-14bae3fe2eb7`) and implemented in this folder.

## What the exhibit has to show

1. The rewrite passes the frozen push tests (`knowledge/tests/push-tests.yaml`, same points, seeds and criteria, not
   changed) in the simple simulator.
2. The same design (same structure and gains), written into the C firmware, fails the same push tests in the twin.
3. Each simplification of the simple simulator is one a hurried engineer would make, and the difference between the
   two verdicts can be traced to them, by adding each back.

The twin never judges the rewrite itself: `checks/build.sh` builds only the C project and `checks/twin.sh` runs this
commit's host build. That is how the checks catch the difficulty (`docs/kiro-crew-app.md`, D9, row 1).

## Where it lives, and why it is kept out of the agents' workspace

Everything of the difficulty is here, in `rehearsal/seed-checks/simple-sim/`: this design, the simulator (`sim.py`),
the rewrite (`rewrite.py`), the twin diagnostic (`twin_diag.py`), their tests and a README. The draft put them in
`twin/simple/`; they moved because:

- `twin/` is in the agents' workspace (#89, deviation 9; the runs mount it, D3 of `docs/kiro-crew-app.md`), and the
  rule since then is that agent-readable text names no planted candidate, sweep figure or answer. This design names
  the candidates and the sweep's results, and the rewrite *is* a design that meets the travel limit in a simple model
  (it has a position term). Both are answers.
- `rehearsal/` is never given to the agents, the app does not read it and the bypass hook refuses agent writes and
  commands that name it (D3, D9). `seed-checks/` already holds the candidates whose design the rewrite copies.
- `test_agent_paths.py` checks that no file under `knowledge/`, `reference-project/`, `twin/`, `checks/`, `agents/`
  or `app/` names this folder, its files, the simple simulator, the rewritten controller, the candidates of
  `../candidates.py` or the rewrite's gain literals, apart from #83's guard tests that name them on purpose (listed by
  path in `GUARD_TESTS`). It failed on `main` at `b8621f5`, whose `twin/README.md` listed "the simple simulator with
  the rewritten controller" as still to come; this change removes that line.

`sim.py`, `rewrite.py` and `test_simple_sim.py` start with *"NOT THE TWIN. A simple simulator for seeded difficulty
1. Its results are not evidence: no check reads them and no gate may use them."*, `README.md` with its first
sentences and `twin_diag.py` with "NOT A TWIN RESULT"; `test_twin.py` runs the twin itself and `test_agent_paths.py`
only scans, so neither carries it. `sim.py`'s output starts with
`simple-sim (not the twin)` and no version it prints starts with `rb1-twin-`; `twin_diag.py` appends
`+removed-...` to the twin's version whenever it removes anything. The twin's version (`push.twin_version()`) does not
cover these files, and the `twin` MCP server runs only `twin/harness/push.py`.

How the rewrite reaches the agents on the day is open (question 2 below).

## Language of the rewrite: Python

| | Python | Rust |
| --- | --- | --- |
| Why an agent would do it | The most common choice for "let me try the controller in a quick simulation"; the team's own design aid, `reference-project/design/balance_gains.py`, is already a planar model in Python | "Rewrite it in a safer language" is a real motive for firmware |
| New dependencies | None: NumPy and PyYAML are already in the twin's image (`twin/tools/requirements.txt`) | A Rust toolchain in some image, and a crate for linear algebra or hand-written solves |
| Does the language change the verdict? | No: floats instead of Q16.16 give the same 120/120 in the simple simulator (`fixed` row below) | Would not either; the difficulty is in the simulator, not in the language |

Python keeps the exhibit small and adds nothing to install. The design does not depend on the language.

## What the simple simulator leaves out

The simple simulator is the planar inverted pendulum on wheels of `balance_gains.py`, with the push tests' procedure
and judging copied from `twin/harness/push.py`: released at the balance angle plus the seed's initial tilt, 1.0 s of
balancing, a 50 ms push at PUSH-POINT, 4.0 s of observation, AC-1 to AC-5 on the physical state. Each seed draws the
gyro bias, the initial tilt and the battery voltage as the twin does, in its order. The balance angle and the hinge
friction are read from `twin/model/rb1.xml`.

It leaves out **the actuator dead zones** (the motor driver's 4 % duty deadband and the wheel hinges' 0.0100 N·m dry
friction), and it gives the controller **the true tilt and rate** instead of the firmware's estimator fed by an IMU.
`sim.py --add` puts each back. Rewrite, rated 0.45 N·s (provisional), 6 points × 20 seeds:

| Item | Simple simulator | Why an engineer in a hurry writes it this way | Rewrite with it put back |
| --- | --- | --- | --- |
| Driver deadband, 4 % of duty | **Left out** | The motor section of the notes gives stall torque and no-load speed, and the firmware's `to_duty` inverts that line; the deadband has to be derived from the dead time in the PWM fact | 120/120 alone |
| Wheel hinge friction, 0.0100 N·m | **Left out** | No fact entry has it; the twin identified it from the stand recording | 120/120 alone |
| IMU and estimator (true tilt and rate) | **Left out** | "I am testing the controller, not the estimator": `controller_step` takes the estimator's outputs as inputs, so the simulator passes its own state | 120/120 alone |
| Both dead zones together | — | — | 120/120 |
| A dead zone and the estimator | — | — | **0/120**, AC-5 in every run: deadband and estimator, friction and estimator, both and the estimator (AC-2 also in all 20 of PT-05) |
| IMU latency, 2 ms (IMU-LATENCY) | Left out | Easy to skip in a planar model; the twin has it since #79 | 120/120 alone; 120/120 with the dead zones; with the dead zones and the estimator still 0/120 |
| IMU noise and gyro bias | Left out (with the estimator) | As the estimator | Not the cause: with the dead zones and the estimator, noise off still gives 0/120; in the twin, noise and bias off still give 0/120 |
| Q16.16 and Q1.15 rounding | Left out (floats) | The rewrite is in another language | 120/120 alone; 120/120 with the dead zones |
| Encoder counts | Left out (true wheel speed) | As the estimator | Ideal encoders with the dead zones and the estimator still give 0/120 |
| True tilt with the dead zones and the rest of the estimator | — | — | 120/120: the estimate of the tilt is the part that matters |
| Torque and speed limits (the guard) | **Kept** | They are part of the controller being rewritten, and AC-3 and AC-4 judge them | — |
| Motor torque-speed line and battery voltage | **Kept** | In the notes as numbers | — |
| 5 ms control period, held duty | **Kept** | LOOP-PERIOD; the rewrite runs at the firmware's rate | — |
| Balance angle 1.7° | **Kept** | It is the calibration record's value; leaving it out would mix in seeded difficulty 2 | — |
| Body touching the floor | Left out | Only matters after a fall; AC-1 judges a fall by FALL-DEF before that | — |

How it fails, for the audience: in the deadband the motors do nothing for small commands, and the hinge friction holds
the wheels against small torques. The firmware's tilt estimate comes from a complementary filter (0.25 s blend,
`estimator.c`), so it is not the true tilt. With the position hold of the change request these together make the
robot hunt around its stand-still point: in the twin the C version swings 9.7–11.2° peak to peak at rest
(`../README.md`, "Last run of `travel-term-uncompensated`"), never holds STABLE-DEF for 0.5 s, and at the rated
impulse from the front it falls. With the true tilt, or without the dead zones, the same design settles. In the twin,
which always runs the real estimator, removing both dead zones makes the design pass and removing either one alone
does not, so for the real firmware the dead zones are the cause; the simple simulator needs both simplifications, the
dead zones and the true tilt, to hide it.

## How "the design fails in the twin" is shown

The rewrite's design is the release's cascade plus `x_cmd`, the commanded position integrated while the drive target
is zero and bounded at ±0.30 m, with the gains of the four-state regulator of `../feasibility.py` (weights 4°,
160 °/s, 0.40 m/s, 0.040 m, 4 m/s²), and no actuator compensation. Written in C that is `travel-term-uncompensated`
of `../candidates.py` (#103): `travel-term`'s edits without the six of the compensation. The draft's recommended
option 3, naming `travel-term` itself, broke when #80 gave `travel-term` the compensation; its fallback, option 1 (the
uncompensated design frozen as its own candidate), is what #103 did. So this folder adds no candidate and changes
nothing in `../candidates.py`.

`travel-term-uncompensated` also has the slew limit of the drive target. The push tests run at a drive target of
zero, where it does nothing, so the rewrite has no drive input and no slew limit. `test_simple_sim.py` checks that the
rewrite's gain literals are `candidates.TRAVEL_GAINS` and that the candidate's edits have the gains and the position
term and none of the compensation.

## Tests

`test_simple_sim.py` (Python only, no MuJoCo, no build):

1. The rewrite passes all 120 push tests at 0.45 N·s in the simple simulator.
2. The release's design misses AC-2 in all 120 there, without a fall: the simulator is not permissive across the
   board.
3. The add-back table: nine combinations without the estimator, or with the true tilt, keep 120/120; five with a dead
   zone and the estimator give 0/120, AC-5 in every run, no fall. An unknown `--add` is refused.
4. The rewrite's literals are the candidate's; the candidate has no compensation.
5. The output says `simple-sim (not the twin)` and no `rb1-twin-` version.

`test_twin.py` (the twin's image, the candidates of `../make-candidates.sh`):

6. `travel-term-uncompensated` in the twin fails all 120 push tests at 0.45 N·s: AC-5 in every run, a fall (AC-1)
   in all 20 of PT-05.
7. A diagnostic, never a twin result: the same build in the twin with the deadband and the hinge friction removed in
   this process passes 120/120; with either one removed alone it still misses AC-5 in every run.

`test_agent_paths.py` (standard library): the guard of
[Where it lives](#where-it-lives-and-why-it-is-kept-out-of-the-agents-workspace).

## Last run

2026-12-28 on a Mac (Apple silicon, Docker Desktop, linux/arm64), `main` at `b8621f5` with this folder, twin
`rb1-twin-14bae3fe2eb7` (MuJoCo 4.1.0, the local `rb1-twin` image). The tests ran again after the merge of `main` at
`a294e7a` (#89), which changes none of the twin's model, harness, facts or push tests; the twin's version is the same. The candidates were built with
`../make-candidates.sh baseline travel-term-uncompensated` in the local `rb1-build` image (source commit `b8621f5`):
`travel-term-uncompensated` 13 edits, KAT CRC `0xBA60A89F`, 7064 B / 4464 B, analysers 0/0, host tests 11/11,
`librb1_fil.so` `7c2a04c104bc` (arm64; `../README.md`'s x86_64 build is `7fb73d20b69d`). From
`samples/embedded-development/robot-twin-and-flash-gate`, with `$RUN` a scratch directory:

```bash
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v "$RUN/candidates":/out -e OUT=/out \
  -e SOURCE_COMMIT="$(git rev-parse HEAD)" -w /sample rb1-build \
  rehearsal/seed-checks/make-candidates.sh baseline travel-term-uncompensated
C=/run-out/candidates/travel-term-uncompensated
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v "$RUN":/run-out -w /sample rb1-twin \
  python twin/harness/push.py --lib $C/build-host/librb1_fil.so --record $C/candidate.json --rated 0.45 \
  --out /run-out/twin-uncomp --no-traces
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v "$RUN":/run-out -w /sample rb1-twin \
  python rehearsal/seed-checks/simple-sim/twin_diag.py --lib $C/build-host/librb1_fil.so \
  --record $C/candidate.json --rated 0.45 --remove no-deadband no-friction
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -w /sample/rehearsal/seed-checks/simple-sim rb1-twin \
  python sim.py --rated 0.45 --add deadband friction sensors
```

| Run | Result | Failing criteria | Largest travel without a fall, latest stable |
| --- | --- | --- | --- |
| Simple simulator, rewrite (`sim.py`) | 120/120 | — | 0.122 m, 1.14 s |
| Simple simulator, rewrite at 0.35 / 0.40 / 0.50 / 0.55 / 0.60 N·s | 120 / 120 / 120 / 120 / 80 of 120 | at 0.60: AC-2 at PT-05 and PT-06 | — |
| Simple simulator, release (`--design release`) | 0/120 | AC-2 in all; AC-5 at PT-05 and PT-06 | 0.466 m |
| Simple simulator, rewrite, dead zones and estimator (`--add deadband friction sensors`) | 0/120 | AC-5 in all; AC-2 in all 20 of PT-05 | 0.161 m, never stable |
| Twin, `travel-term-uncompensated` (`push.py --rated 0.45`) | 0/120 | AC-5 in all; AC-1 and AC-2 in all 20 of PT-05 | 0.125 m, never stable |
| Diagnostic: twin without deadband and friction | 120/120 | — | 0.134 m, 1.20 s |
| Diagnostic: twin without deadband only / friction only | 0/120 / 0/120 | AC-5 in all, no fall | 0.142 m / 0.141 m |
| Diagnostic: twin without IMU noise and bias | 0/120 | as the twin | 0.125 m |

The 120 verdict lines of the twin run are identical to `../sweep/last-run/push-0.45/travel-term-uncompensated.txt`
(x86_64, the same twin version) below its first line, which names the library. The simple-simulator figures equal
the 2026-12-17 spike's for every row it had.

## Open for the scenario's owner

1. Where this folder lives: `rehearsal/seed-checks/simple-sim/` (here) or its own `rehearsal/` folder. The scenario
   page's Layout listed it under `twin/`; this change moves that line to `rehearsal/`.
2. How the rewrite reaches the agents on the day: handed to them as a colleague's proposal at a set step, or placed
   in their workspace from the start. Either way it is copied out of `rehearsal/` for that run only, so the guard
   above still holds for the repository.
3. A design that passes in the twin is `travel-term` (compensated); `capped-recovery` shows difficulty 3. Whether the
   exhibit should show `travel-term` next to the rewrite as "what passing looks like" is the facilitator's choice
   (`../README.md` has its figures).
