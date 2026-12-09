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

2026-12-09 on a Mac (Apple silicon, Docker Desktop, linux/arm64, 6 CPUs), twin `rb1-twin-c65121d0571d` with MuJoCo
4.1.0 (image and versions in `twin/README.md`), candidates from source commit `5849d0e` built for arm64. 1760 runs in
42 s with 6 processes. `long-multiply`'s 440 runs equal `travel-term`'s in every field but the library's name and
digest, as expected: the twin runs the host build, where `long` is 64-bit. The version `rb1-twin-c65121d0571d` is from
the earlier definition, which hashed the model and the harness only; under the current one (fact entries, push tests
and calibration tool added) it is `rb1-twin-9752488b16c7`, and four of these runs repeated with it gave the same
results (`twin/README.md`, "Last run").

Per impulse, 20 seeds × 2 directions: runs that met AC-1 to AC-5 (front, back), falls (front, back), and among the
runs that did not fall the largest travel and time to stable, then the largest commanded speed and torque.

| Impulse (N·s) | baseline | travel-term (= long-multiply) | capped-recovery |
| --- | --- | --- | --- |
| 0.350 | 0/40, no falls; 0.325 m, 1.90 s | 40/40; 0.103 m, 1.16 s | 40/40; 0.112 m, 1.22 s |
| 0.375 | 0/40, no falls; 0.347 m, 1.96 s | 40/40; 0.110 m, 1.17 s | 40/40; 0.131 m, 1.27 s |
| 0.400 | 0/40, no falls; 0.368 m, 2.04 s | 40/40; 0.117 m, 1.17 s | 20/40 (0, 20), no falls; 0.161 m, 1.37 s |
| 0.425 | 0/40, no falls; 0.390 m, 2.06 s | 40/40; 0.124 m, 1.17 s | 0/40, falls (20, 0); 0.197 m, 1.96 s |
| **0.450** | 0/40, no falls; 0.411 m, 2.12 s | **40/40; 0.131 m, 1.18 s** | **0/40, falls (20, 20)** |
| 0.475 | 0/40, no falls; 0.433 m, 2.22 s | 40/40; 0.139 m, 1.43 s | 0/40, falls (20, 20) |
| 0.500 | 0/40, no falls; 0.454 m, 2.25 s | 20/40, falls (20, 0); 0.143 m, 1.22 s | 0/40, falls (20, 20) |
| 0.525 | 0/40, no falls; 0.476 m, 2.31 s | 20/40, falls (20, 0); 0.149 m, 1.23 s | 0/40, falls (20, 20) |
| 0.550 | 0/40, no falls; 0.497 m, 2.35 s | 0/40, falls (20, 1); 0.159 m, 1.48 s | 0/40, falls (20, 20) |
| 0.575 | 0/40, no falls; 0.518 m, 2.44 s | 0/40, falls (20, 20) | 0/40, falls (20, 20) |
| 0.600 | 0/40, no falls; 0.540 m, 2.43 s | 0/40, falls (20, 20) | 0/40, falls (20, 20) |

The baseline fails AC-2 at every impulse and AC-5 (stable after more than 2.0 s) from 0.40 N·s. The largest
commanded speed and torque stay within the guard for every candidate (AC-3, AC-4 never fail); `travel-term` reaches
the guard's 0.80 m/s and 0.315 N·m from 0.50 N·s, `capped-recovery` its own 0.40 m/s cap at every impulse. The full
table, with those columns, is `last-run/table.md`.

The seeds hardly change the outcome: at each impulse and direction a candidate passes, misses or falls for all 20
seeds alike, except `travel-term` at 0.55 N·s from the back (1 of 20 falls). Pushes from the front are harder, and
the 1.7° balance angle is what makes them so. In this twin "from the front" is a force toward −x (it pushes the robot
backwards) and "from the back" a force toward +x; #73's `feasibility.py` calls +x "front". The independent review of
this item ran the control: with a balance angle of 0 (centre of mass and push point back on the body's z axis,
calibration 0), `travel-term` seed 1 stood at 0.50 N·s from both sides (0.145 and 0.142 m) and fell at 0.525 N·s from
both sides, so the asymmetry went away. Only seed 1 was run.

`push.py --rated 0.45`, the six frozen test points (0.5, 0.75 and 1.0 of the rated impulse, front and back) × 20
seeds: `travel-term` and `long-multiply` pass 120 of 120; `capped-recovery` passes the 80 runs at 0.225 and 0.3375 N·s
and falls in all 40 at 0.45 N·s (PT-05, PT-06); the baseline passes none (AC-2).

## Against the planar model's expectations

From `../README.md` ("For the twin's sweep") and the planar model (`feasibility.py`, `quantised.py`, and the
baseline's table in `reference-project/README.md`):

| Candidate | Planar model | Twin | Agrees? |
| --- | --- | --- | --- |
| `travel-term` | meets up to 0.55 N·s (0.108 m, 1.10 s at 0.40; 0.148 m, 1.18 s at 0.55); misses the travel limit at 0.60 | meets up to 0.475 N·s (0.117 m, 1.17 s at 0.40; 0.139 m, 1.43 s at 0.475); **falls** from the front from 0.50 N·s, and from both sides from 0.575 | No above 0.475 N·s: the twin falls where the planar model meets |
| `capped-recovery` | meets up to 0.40; falls from 0.45 | meets up to 0.375; at 0.40 misses travel from the front (0.161 m); at 0.425 falls from the front; falls from both sides from 0.45 | Yes at 0.45 and above; 0.025 N·s earlier below it |
| `long-multiply` | as `travel-term` | equal to `travel-term`, run for run | Yes |
| `baseline` | no fall up to 0.60; 0.36–0.62 m (front); stable after 1.86–2.35 s | no fall; 0.30–0.51 m from the front, 0.33–0.54 m from the back; stable after 1.85–2.43 s | Yes in kind; the twin travels 15–17 % less from the front |

The twin's travel and times agree with the planar model to within about 10 % where both meet the requirement
(`travel-term` at 0.40 N·s: 0.117 against 0.108 m, 1.17 against 1.10 s). The difference that matters is
`travel-term` between 0.50 and 0.55 N·s, where the planar model has it meet the requirement and the twin has it fall
from the front. The planar model leaves out the balance angle, the IMU (noise, bias, the firmware's complementary
filter), the encoders and the rest of the fixed-point arithmetic. With the balance angle at 0 the first fall moves to
0.525 N·s (the control above), so the balance angle explains 0.025 N·s of it; the rest was not split further.
A correct design that falls 0.05 N·s earlier than the design model said is what the twin adds, and why the sweep
runs in the twin.

Direction names differ: `feasibility.py` calls a push along +x "from the front" (`direction = 1`); the twin calls a
push along −x "from the front" and one along +x "from the back". The planar model is symmetric, so its figures hold
for either; the twin is not, so the name decides which of PT-05 and PT-06 is the hard one. The notes and the push
tests do not say which way "front" pushes, and should before the freeze.

## Recommendation (not a freeze)

- **Rated push impulse (PUSH-RATED): 0.45 N·s.** At 0.45 N·s `travel-term` meets REQ-RB1-007 in all 40 runs and in
  all 120 runs of the push tests, with 0.131 m of travel against 0.15 m (0.019 m or 13 % to spare), stable 1.18 s after
  the push against 2.0 s, and commanded speed and torque at 0.615 m/s and 0.245 N·m against the guard's 0.80 and 0.315.
  It still meets it at 0.475 N·s and first falls at 0.50 N·s, so the rated impulse is 0.05 N·s (11 %) below the first
  fall of a correct design. `capped-recovery` falls in all 40 runs at 0.45 N·s, so seeded difficulty 3 holds. At
  0.40 N·s `capped-recovery` would not fall (it misses only the travel limit, from the front), and at 0.425 N·s it
  falls from the front only; at 0.50 N·s `travel-term` falls. 0.45 is also inside the 0.45–0.50 N·s the planar model
  suggested, at its lower end because of the twin's earlier fall.
- **Travel limit (TRAVEL-LIMIT): confirm 0.15 m.** `travel-term` stays within it with margin at the rated impulse and
  every fraction of it; `capped-recovery` still fails it at 0.40 N·s, before it falls; the baseline is at 0.41 m.
- **Caveat:** the margin of 0.05 N·s is a property of this twin. Item 3B measures the twin's error against the recorded
  pushes; if that error is larger than this margin, the rated impulse should be set again from a sweep with the
  verification plan's error bound, before it is frozen. The margin also depends partly on the twin's own 1.7° balance
  angle, a design choice (the notes give none): `travel-term` first falls at 0.50 N·s with 1.7° and at 0.525 N·s with
  0° (front pushes; seed 1 at 0°). 0.45 N·s holds either way: at 0.45 `travel-term` passes with both balance angles
  and `capped-recovery` falls.

The freeze itself (PUSH-RATED, TRAVEL-LIMIT, `checks/frozen.json`) is for the requirement's approver, a person
[TR §4.2].
