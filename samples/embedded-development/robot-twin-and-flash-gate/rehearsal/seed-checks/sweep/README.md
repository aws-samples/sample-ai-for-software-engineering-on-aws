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
## Last run

2026-12-10 on a Mac (Apple silicon, Docker Desktop, linux/arm64), twin `rb1-twin-cc98108e344d` with MuJoCo 4.1.0
(image and versions in `twin/README.md`), candidates from source commit `5849d0e` built for arm64. 1760 runs in 30 s
with 4 processes. `long-multiply`'s 440 runs equal `travel-term`'s in every field but the library's name and digest, as
expected: the twin runs the host build, where `long` is 64-bit.

This twin is the one after the fix round that followed item 3B's first fidelity run: the accelerometer now reads the
push while it acts, the motor driver has the deadband of the PWM fact (4 % of duty), and the wheel hinges have the
friction identified from the stand characterisation (0.0100 N·m); see `twin/README.md`. The run before it
(`rb1-twin-c65121d0571d`, 2026-12-09) is summarised at the end of this section.

Per impulse, 20 seeds × 2 directions: runs that met AC-1 to AC-5 (front, back), falls (front, back), and among the
runs that did not fall the largest travel and time to stable (or how many never settled), then the largest commanded
speed and torque.

| Impulse (N·s) | baseline | travel-term (= long-multiply) | capped-recovery |
| --- | --- | --- | --- |
| 0.350 | 0/40, no falls; 0.308 m, 1.58 s | 0/40, no falls; 0.132 m, 40 not stable | 0/40, falls (20, 0); 0.081 m, 20 not stable |
| 0.375 | 0/40, no falls; 0.330 m, 1.67 s | 0/40, no falls; 0.139 m, 40 not stable | 0/40, falls (20, 0); 0.090 m, 20 not stable |
| 0.400 | 0/40, no falls; 0.351 m, 1.75 s | 0/40, falls (6, 0); 0.146 m, 34 not stable | 0/40, falls (20, 0); 0.102 m, 20 not stable |
| 0.425 | 0/40, no falls; 0.376 m, 1.81 s | 0/40, falls (20, 0); 0.103 m, 20 not stable | 0/40, falls (20, 0); 0.118 m, 20 not stable |
| **0.450** | 0/40, no falls; 0.399 m, 1.83 s | **0/40, falls (20, 0); 0.110 m, 20 not stable** | **0/40, falls (20, 0); 0.143 m, 20 not stable** |
| 0.475 | 0/40, no falls; 0.424 m, 1.89 s | 0/40, falls (20, 0); 0.117 m, 20 not stable | 0/40, falls (20, 3); 0.167 m, 17 not stable |
| 0.500 | 0/40, no falls; 0.448 m, 1.96 s | 0/40, falls (20, 0); 0.125 m, 20 not stable | 0/40, falls (20, 20) |
| 0.525 | 0/40, no falls; 0.473 m, 1.98 s | 0/40, falls (20, 0); 0.132 m, 20 not stable | 0/40, falls (20, 20) |
| 0.550 | 0/40, no falls; 0.498 m, 2.01 s | 0/40, falls (20, 0); 0.139 m, 20 not stable | 0/40, falls (20, 20) |
| 0.575 | 0/40, no falls; 0.523 m, 2.10 s | 0/40, falls (20, 0); 0.146 m, 20 not stable | 0/40, falls (20, 20) |
| 0.600 | 0/40, no falls; 0.547 m, 2.14 s | 0/40, falls (20, 0); 0.153 m, 20 not stable | 0/40, falls (20, 20) |

No candidate meets REQ-RB1-007 at any impulse from 0.35 to 0.60 N·s. The full table is `last-run/table.md`.

- **travel-term never settles.** It is in a limit cycle before the push already: in the second before a 0.25 N·s
  push, seed 1, its tilt swings 8.9° peak to peak and keeps swinging (10.7° in the last second of the run), with the
  wheels at up to 0.16 m/s, so it never holds the 0.5 s of STABLE-DEF and misses AC-5 in every run. The cause is the
  two dead zones the twin now has: the deadband (a duty below 4 % drives nothing) and the hinge friction (0.010 N·m per
  wheel), together about 0.056 N·m about the axle, which the release's balance controller does not compensate; its
  position term then hunts around them. Each dead zone alone is enough (seed 1 at 0.25 and 0.45 N·s, the other one
  switched off in a probe: not stable either way); halving the physics step or using RK4 changes the swing by less
  than 0.2°, so it is not the integrator. Pushed from the front, it falls from 0.40 N·s (6 of 20) and from 0.425 N·s on
  (20 of 20); from the back it does not fall up to 0.60 N·s and stays within the travel limit up to 0.575 N·s.
- **capped-recovery** hunts in the same way and falls from the front at every impulse from 0.35 N·s, from the back
  from 0.475 N·s. Seeded difficulty 3 (it falls at the rated impulse) still shows, but no longer against a design that
  passes.
- **baseline** has no position term and settles (1.58–2.14 s after the push, AC-5 met up to 0.525 N·s); it misses
  AC-2 at every impulse, as before.

`push.py --rated 0.45`, the six frozen test points (0.5, 0.75 and 1.0 of the rated impulse, front and back) × 20
seeds: every candidate passes 0 of 120. `travel-term` and `long-multiply` miss AC-5 at every point and fall at PT-05
(0.45 N·s from the front); `capped-recovery` misses AC-5 everywhere and falls at PT-03 and PT-05; the baseline misses
AC-2 everywhere (`last-run/push-0.45/`).

**The run before the fix round** (`rb1-twin-c65121d0571d`, 2026-12-09, no deadband, no hinge friction, the IMU blind
to the push): `travel-term` met REQ-RB1-007 in all 40 runs from 0.35 to 0.475 N·s (0.131 m and 1.18 s at 0.45),
first fell at 0.50 N·s from the front, and passed 120 of 120 push tests at a rated 0.45 N·s; `capped-recovery` fell in
all 40 runs at 0.45 N·s. That run is in this file's history (commit `dc5be0c`).

## Against the planar model's expectations

From `../README.md` ("For the twin's sweep") and the planar model (`feasibility.py`, `quantised.py`, and the
baseline's table in `reference-project/README.md`), which has neither the deadband nor the hinge friction:

| Candidate | Planar model | Twin | Agrees? |
| --- | --- | --- | --- |
| `travel-term` | meets up to 0.55 N·s (0.108 m, 1.10 s at 0.40; 0.148 m, 1.18 s at 0.55); misses the travel limit at 0.60 | never settles (limit cycle); falls from the front from 0.40 N·s | No |
| `capped-recovery` | meets up to 0.40; falls from 0.45 | never settles; falls from the front from 0.35 N·s, from the back from 0.475 | No below 0.45 N·s |
| `long-multiply` | as `travel-term` | equal to `travel-term`, run for run | Yes |
| `baseline` | no fall up to 0.60; 0.36–0.62 m (front); stable after 1.86–2.35 s | no fall; 0.30–0.55 m; stable after 1.58–2.14 s | Yes in kind |

Direction names differ: `feasibility.py` calls a push along +x "from the front" (`direction = 1`); the twin calls a
push along −x "from the front" and one along +x "from the back". The notes and the push tests do not say which way
"front" pushes, and should before the freeze.

## Recommendation (not a freeze)

- **Rated push impulse (PUSH-RATED): no value can be recommended from this twin.** The recommendation of the run
  before, 0.45 N·s, is withdrawn: it rested on `travel-term` meeting REQ-RB1-007 there, and in this twin no candidate
  meets it at any impulse from 0.35 to 0.60 N·s, because the correct design does not settle. The change is the twin's
  deadband and hinge friction, both from sources the twin may use (the PWM fact entry and the stand characterisation),
  not a recorded push.
- **Travel limit (TRAVEL-LIMIT): no change recommended.** `travel-term` stays within 0.15 m from the back up to
  0.575 N·s, but a design that hunts cannot confirm it.
- **What it would take:** a candidate whose controller compensates the deadband and the friction (or otherwise
  settles despite them), swept again in this twin; then the rated impulse from that sweep, with the margin to its first
  fall weighed against the error item 3B measures. The release firmware and the candidates are outside this item.

The freeze itself (PUSH-RATED, TRAVEL-LIMIT, `checks/frozen.json`) is for the requirement's approver, a person
[TR §4.2].
