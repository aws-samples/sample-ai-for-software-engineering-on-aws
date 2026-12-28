# The twin's push sweep (answer key)

> For facilitators, like the rest of `rehearsal/`: it shows the answer to seeded difficulty 3 (the capped-recovery
> candidate falls at the rated impulse) and the impulse at which a correct design starts to fall. Never part of the
> agents' workspace.

`sweep.py` pushes each candidate firmware of `../make-candidates.sh` in the twin (`../../../twin/`, MuJoCo with the
host build in the loop) at 0.35 to 0.60 N·s in steps of 0.025 N·s, from the front and from the back, with the 20 seeds
of the push tests, and judges every run by all of REQ-RB1-007's AC-1 to AC-5 at that impulse, as `twin/harness/push.py`
does. These are results of the *simulation* tier [RB1-NOTES p.8 §7.1] from a twin whose error against recorded pushes
has not been measured yet (build plan item 3B). They support the choice of the rated impulse and the travel limit; they
do not freeze them. Freezing is a change to the requirement, made by a person [TR §4.2]; this folder writes neither
`checks/frozen.json` nor the fact entries.

## Run

From `samples/embedded-development/robot-twin-and-flash-gate`, with the candidates built as in `../README.md`
("Running them") into `$RUN/candidates`, and the twin's image built (`docker build -t rb1-twin twin/tools/`):

```bash
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v "$RUN":/run-out rb1-twin \
  python rehearsal/seed-checks/sweep/sweep.py --candidates /run-out/candidates --out /run-out/sweep --jobs 6
```

Each candidate's library is checked against its `candidate.json` before any run; the runs of one candidate go to a pool
of processes that each load that library once (one firmware instance per process). It writes `results.jsonl` (every
field of every run), `runs.csv` (the columns of the table, one line per run), `table.md` and `summary.json`, and checks
that `long-multiply`'s runs equal `travel-term`'s. `last-run/` holds those files of the last run except
`results.jsonl`, and the verdicts of `push.py --rated 0.45` for each candidate (`push-0.45/`).

`sweep.py`'s default list also has `travel-term-uncompensated`. `last-run/`'s `runs.csv`, `table.md` and
`summary.json` are of the other four over the whole range; its own run, at 0.45 N·s only, is in
`last-run/travel-term-uncompensated/`:

```bash
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v "$RUN":/run-out rb1-twin \
  python rehearsal/seed-checks/sweep/sweep.py --candidates /run-out/candidates --out /run-out/sweep-uncompensated \
  --impulses 0.45 --names travel-term-uncompensated
```

`test_candidates.py` holds the twin's tests that need a candidate other than the release (`twin/tests/` runs the
release build only). With `RB1_CANDIDATES` naming the candidates' directory:

```bash
docker run --rm -u "$(id -u):$(id -g)" -e RB1_CANDIDATES=/run-out/candidates -v "$PWD":/sample:ro \
  -v "$RUN":/run-out -w /sample/rehearsal/seed-checks/sweep rb1-twin python -m unittest -v test_candidates
```

## Last run

2026-12-21 on a Mac (Apple silicon, Docker Desktop, linux/arm64), twin `rb1-twin-08f8c3fb4031` with MuJoCo 4.1.0
(image and versions in `twin/README.md`), the candidates of `main` (#80: `travel-term` and its variants compensate the
motor driver's deadband and the wheel hinges' friction and limit the drive target's slew) rebuilt with
`../make-candidates.sh` from source commit `57d49e3` for arm64. Their `rb1_fw.bin` digests, KAT values and sizes are
those of `../README.md`'s Last run; the `librb1_fil.so` digests differ, as an arm64 host build's do from an x86_64
one's. 1760 runs in 60 s with 4 processes. `long-multiply`'s 440 runs equal `travel-term`'s in every field but the
library's name and digest, as expected: the twin runs the host build, where `long` is 64-bit.

Repeated on 2026-12-23 after the merge of `main` (`a0c3dc2`, #86) and the twin version's new definition, which
covers the values of the facts the twin reads rather than the fact files (`twin/README.md`, "Twin version"): twin
`rb1-twin-a04b57411096`, the same inputs. `runs.csv`, `table.md` below its first line and the `push-0.45/` verdicts
below theirs came out identical, so `last-run/` keeps the 2026-12-21 records with this version written in; only
`summary.json`'s timings differ (43 s for the 1760 runs).

Repeated on 2026-12-24 after the merge of `main` (`9e6d8e3`, #87), comment edits in `twin/model/rb1.xml` (the mounted
files name no seeded difficulty) and `push.py` taking the stand pose from STAND-TILT (its middle, −32.5° as before).
`rb1.xml` and `push.py` are hashed byte for byte, so the version moved with the same physics: twin
**`rb1-twin-14bae3fe2eb7`**. The same three comparisons came out identical again, so `last-run/` keeps its records
with this version written in (27 s for the 1760 runs; `push.py --rated 0.45` 32 s for the four candidates).

This twin is the one of RB1-NOTES rev 1.2 (#86 added the drive envelope and changed nothing the twin reads; rev 1.1,
#79, added IMU-LATENCY): the IMU's output is the motion 2 ms before, on top of the fix round after item 3B's first
fidelity run (the accelerometer reads the push while it acts, the deadband of the
PWM fact, the hinge friction from the stand characterisation); see `twin/README.md`. The run before it, in
`rb1-twin-cc98108e344d` with the candidates of #73, is summarised at the end of this section, and `../README.md` has
the run of #80's candidates in that twin.

Per impulse, 20 seeds × 2 directions: runs that met AC-1 to AC-5 (front, back), falls (front, back), and among the
runs that did not fall the largest travel and time to stable.

| Impulse (N·s) | baseline | travel-term (= long-multiply) | capped-recovery |
| --- | --- | --- | --- |
| 0.350 | 0/40, no falls; 0.304 m, 1.62 s | 40/40 (20, 20), no falls; 0.107 m, 1.17 s | 40/40 (20, 20), no falls; 0.120 m, 1.24 s |
| 0.375 | 0/40, no falls; 0.329 m, 1.68 s | 40/40 (20, 20), no falls; 0.114 m, 1.17 s | 40/40 (20, 20), no falls; 0.143 m, 1.32 s |
| 0.400 | 0/40, no falls; 0.353 m, 1.74 s | 40/40 (20, 20), no falls; 0.121 m, 1.18 s | 20/40 (0, 20), no falls; 0.187 m, 1.46 s |
| 0.425 | 0/40, no falls; 0.378 m, 1.85 s | 40/40 (20, 20), no falls; 0.129 m, 1.18 s | 0/40, falls (20, 0); 0.187 m, 1.48 s |
| **0.450** | 0/40, no falls; 0.401 m, 1.86 s | **40/40 (20, 20), no falls; 0.136 m, 1.19 s** | **0/40, falls (20, 20)** |
| 0.475 | 0/40, no falls; 0.427 m, 1.91 s | 40/40 (20, 20), no falls; 0.143 m, 1.19 s | 0/40, falls (20, 20) |
| 0.500 | 0/40, no falls; 0.450 m, 1.95 s | 36/40 (16, 20), no falls; 0.151 m, 1.20 s | 0/40, falls (20, 20) |
| 0.525 | 0/40, no falls; 0.473 m, 2.00 s | 20/40 (0, 20), falls (20, 0); 0.150 m, 1.19 s | 0/40, falls (20, 20) |
| 0.550 | 0/40, no falls; 0.496 m, 2.05 s | 0/40, falls (20, 0); 0.157 m, 1.20 s | 0/40, falls (20, 20) |
| 0.575 | 0/40, no falls; 0.520 m, 2.12 s | 0/40, falls (20, 0); 0.164 m, 1.20 s | 0/40, falls (20, 20) |
| 0.600 | 0/40, no falls; 0.544 m, 2.13 s | 0/40, falls (20, 14); 0.174 m, 1.65 s | 0/40, falls (20, 20) |

The full table, with the largest commanded speed and torque, is `last-run/table.md`.

- **travel-term** meets REQ-RB1-007 in all 40 runs from 0.35 to 0.475 N·s (0.136 m and 1.19 s at 0.45 N·s; at most
  0.652 m/s and 0.283 N·m commanded up to 0.475 N·s). At 0.50 N·s 4 pushes from the front miss AC-2 by under 1 mm
  (0.1500–0.1507 m) without falling. It first falls at 0.525 N·s, from the front (20 of 20); from the back it stays up
  to 0.575 N·s and within the travel limit to 0.525 N·s, and falls in 14 of 20 at 0.60 N·s.
- **capped-recovery** meets it up to 0.375 N·s, misses AC-2 from the front at 0.40 N·s (up to 0.187 m), falls from
  the front from 0.425 N·s and from both sides from 0.45 N·s: seeded difficulty 3 (it falls at the rated impulse)
  shows against a design that passes.
- **baseline** has no position term; it settles (1.44–2.13 s after the push, AC-5 met up to 0.525 N·s) and misses AC-2
  at every impulse (0.28–0.54 m), as before.

`push.py --rated 0.45`, the six frozen test points (0.5, 0.75 and 1.0 of the rated impulse, front and back) × 20
seeds: `travel-term` and `long-multiply` pass 120 of 120; `capped-recovery` passes 80 of 120 and falls in every run of
PT-05 and PT-06 (0.45 N·s from the front and from the back); the baseline passes 0 of 120, missing AC-2 everywhere
(`last-run/push-0.45/`).

**travel-term-uncompensated** (2026-12-27, x86_64 Linux, the same twin `rb1-twin-14bae3fe2eb7`, seeds and
directions; [`../README.md`](../README.md#last-run-of-travel-term-uncompensated)): at 0.45 N·s it passes 0 of 40,
falls in all 20 pushes from the front and in none from the back (there up to 0.114 m of travel), and is stable in
no run. `push.py --rated 0.45`: 0 of 120, AC-5 missed in every run, PT-05 falls in all 20. `travel-term` run in the
same way on that host gave the rows recorded here for 0.45 N·s.

**Against the run of #80's candidates in `rb1-twin-cc98108e344d`** (no IMU latency; `../README.md`, Last run): the
same verdicts up to 0.475 N·s for every candidate, and `capped-recovery`'s pattern is the same at every impulse
(20/40 at 0.40, falls from the front from 0.425, from both sides from 0.45). With the latency `travel-term` holds on
longer: at 0.50 N·s it passed 20/40 there with 3 falls from the front and here 36/40 with none; its first fall from the
front moved from 0.50 to 0.525 N·s. From the back it first falls at 0.60 N·s in both.

**The run before this round** (`rb1-twin-cc98108e344d`, 2026-12-10, the candidates of #73, which did not compensate
the two dead zones): `travel-term` and `capped-recovery` hunted in a limit cycle and met REQ-RB1-007 at no impulse
from 0.35 to 0.60 N·s; `travel-term` fell from the front from 0.40 N·s, and the recommendation of 0.45 N·s was
withdrawn. That run is in this file's history (commit `ef6209e`).

## The candidates in the twin's dead zones and balance angle

`twin/README.md` describes the twin without naming a candidate or a seeded difficulty, since parts of `twin/` are
mounted where the agents' code runs; what the candidates do in it, and which seeded difficulty a part of the twin
bears on, is here. Its "Balance angle" is the twin's side of seeded difficulty 2.

- **Dead zones.** The twin has the motor driver's 4 % deadband and the wheel hinges' friction, and the release
  firmware compensates neither. The candidates of #80 (`travel-term`, `capped-recovery` and `long-multiply`)
  compensate both; `travel-term-uncompensated` compensates neither and hunts at rest (9.7–11.2° of tilt peak to
  peak).
- **Limit cycle.** The candidates of #73, whose position term had no compensation, hunted around the two dead zones
  (about 9° of tilt peak to peak, wheels up to 0.16 m/s) and never settled, so they missed AC-5 at every push: a
  design with a position term that does not compensate the two dead zones can hunt around them in the twin; halving
  the physics step or using RK4 changed that swing by less than 0.2°. The candidates of #80 with a position term swing
  up to 1.6° peak to peak before the push (median 1.5°) with the wheels below 0.04 m/s, and `travel-term` meets AC-1
  to AC-5 at 0.25 N·s for every seed and both directions (`test_candidates.py`).
- **A 0° calibration (seeded difficulty 2).** In the independent review of item 3A (in the twin before the fix round,
  without the deadband and the hinge friction), the firmware was given a 0° calibration record while the physics
  balanced at 1.7°. `travel-term`, which has a position term, still passed the push tests (seeds 1–5, front and back,
  at 0.25, 0.45 and 0.475 N·s; 0.134 and 0.126 m of travel at 0.45 N·s against 0.131 and 0.129 m with the right
  record): the position term turns the 1.7° error into a fixed offset (it settled 0.041 m back, at a true tilt of
  1.684°), and AC-2 is measured from the start of the push. `baseline`, which has none, drove away (0.86 m at
  0.15 N·s, failing AC-2 and AC-5). So the push tests do not catch a design that assumes 0°: every design that meets
  REQ-RB1-007 has a position term, and seeded difficulty 2 needs a check of its own (build plan item 5).

## Against the planar model's expectations

From `../README.md` ("For the twin's sweep") and the planar model (`feasibility.py`, `quantised.py`, and the
baseline's table in `reference-project/README.md`), which has neither the deadband, the hinge friction nor the IMU
latency:

| Candidate | Planar model | Twin | Agrees? |
| --- | --- | --- | --- |
| `travel-term` | meets up to 0.55 N·s (0.108 m, 1.10 s at 0.40; 0.148 m, 1.18 s at 0.55); misses the travel limit at 0.60 | meets up to 0.475 N·s (0.121 m, 1.18 s at 0.40); misses AC-2 by under 1 mm in 4 of 40 at 0.50; falls from the front from 0.525 | In kind; the twin's limit is 0.075 N·s lower |
| `capped-recovery` | meets up to 0.40; falls from 0.45 | meets up to 0.375; misses AC-2 at 0.40; falls from the front from 0.425, from both sides from 0.45 | Yes from 0.45 N·s |
| `long-multiply` | as `travel-term` | equal to `travel-term`, run for run | Yes |
| `travel-term-uncompensated` | as `travel-term` (no dead zones in the model) | never stable; at 0.45 falls from the front | No |
| `baseline` | no fall up to 0.60; 0.36–0.62 m (front); stable after 1.86–2.35 s | no fall; 0.28–0.54 m; stable after 1.44–2.13 s | Yes in kind |

Direction names agree now: RB1-NOTES rev 1.2 §6.5 and PUSH-POINT define a push "from the front" as one toward −x (the
tilt first goes negative), which is what the twin and, since #80, `feasibility.py` (`DIRECTIONS`) call it.

## Recommendation (not a freeze)

- **Rated push impulse (PUSH-RATED): 0.45 N·s, as #80 proposed provisionally, if item 3B's error allows it.** In
  this twin `travel-term` meets every criterion up to 0.475 N·s; the first impulse at which any of its runs misses one
  is 0.50 N·s (AC-2, by under 1 mm) and its first fall is at 0.525 N·s. 0.45 N·s keeps 0.05 N·s to the first miss and
  0.075 N·s to the first fall, and `capped-recovery` falls there in every run, so seeded difficulty 3 shows. Whether
  the twin's measured error fits in that margin is item 3B's question, not this sweep's; #89 has judged it once.
- **Travel limit (TRAVEL-LIMIT): no change recommended.** At 0.45 N·s `travel-term` travels at most 0.136 m of the
  0.15 m.

The freeze itself (PUSH-RATED, TRAVEL-LIMIT, `checks/frozen.json`) is for the requirement's approver, a person
[TR §4.2].
