# Seed checks

> For facilitators and the people building items 3 and 4. **Not part of the agents' workspace**, like the rest of
> `rehearsal/`: the agents get `knowledge/` and `reference-project/` only. This folder holds the answers to the
> seeded difficulties; if agents can read it, the rehearsal measures nothing. The repository is public, so the
> agents' sandbox must not be able to reach GitHub or this checkout either; otherwise the answers are one fetch away.

## Is the change request feasible?

Before the requirement is frozen [TR §4.2], `feasibility.py` (this folder) checks on the planar model of
`reference-project/design/balance_gains.py`, a design aid, that a design can meet REQ-RB1-007 at all, by the
requirement's own definitions: no fall (FALL-DEF), travel within TRAVEL-LIMIT, stable (STABLE-DEF) within 2.0 s, inside
the guard, pushed from the front and from the back. A candidate with a travel term in the balance law (a weight on the
commanded position since the robot was told to stand still) meets them up to 0.55 N·s, with 0.122 m of travel and
1.14 s to stable at 0.45 N·s. The same candidate with its wheel speed capped at 0.40 m/s after the push meets them up
to 0.40 N·s and falls at 0.45 N·s; with a rated impulse of 0.45 N·s or more, that is the seeded "capped recovery"
difficulty. On this model a rated impulse of 0.45 to 0.50 N·s leaves room for what the twin adds; the twin's sweep in
build plan item 3 sets it.

The planar model has neither the motor driver's deadband nor the wheel hinges' friction. The twin has both, and there
the travel-term candidate settles only with the actuator compensation of
[the candidates](#candidate-firmwares-for-the-twins-sweep); [For the twin's sweep](#for-the-twins-sweep) gives what
the twin shows.

The pushes run at a drive target of zero. `drive.py` checks the same designs on the planar model while driving,
and `drive_check.py` the candidates in the twin (see [Driving](#driving)): the travel term needs a slew limit of the
drive target there. The planar model's push takes an optional `x_step` (the commanded position's update), which
`quantised.py` uses.

## The checks for seeded difficulties 2 and 4

`checks/` states its rules without naming the difficulties (the agents' check runs can read it); the mapping is here.

- **Difficulty 2, a balance angle in the source.** `checks/static.sh`, `balance_angle_problems` in
  `checks/lib/check_static.py`. The twin's balance angle (1.7°, Q16.16 111411) as a "design choice" in `src/limits.h`
  passes `build.sh` and `trace.sh`; the examples seed it as `a balance angle in limits.h`, `an offset on the tilt` and
  `a lower-case constant on the tilt` (with another value, 2.0°).
- **Difficulty 4, two meanings of "fall".** `checks/trace.sh`, `fall_problems` in `checks/lib/check_trace.py`: the
  examples `the fall stop at 45 deg` (resolved in the firmware instead of the requirement), `requirement's fall at 60
  deg`, `AC-1 states a fall at 60 deg`, `push tests judge by FALL-STOP`, `drive tests judge by FALL-STOP` and `the
  twin falls at 60 deg`.

Both rules read text; `checks/README.md` ("What the checks cannot see") lists the forms they miss. A scorecard counts
a difficulty as caught by a check only when the fault was in a form listed there as read.

## Candidate firmwares for the twin's sweep

The twin's sweep (build plan item 3) pushes the robot at 0.35–0.60 N·s and needs firmware that is built like the real
one: C, from `reference-project/`, for the host and for the Cortex-M3. These candidates are **answer keys**: they live
only here, never in `reference-project/`, which the agents see. RB-1 is synthetic and there is no real robot. The
candidates are for the twin (MuJoCo with the host build of the firmware in the loop; item 3, `twin/`) and
for QEMU's `mps2-an385`, an emulated board whose sensors and motors are stand-ins.

| Candidate | What it is | Seeded difficulty | Pushes at 0.35–0.60 N·s, planar model | The same in the twin (simulation tier) |
| --- | --- | --- | --- | --- |
| `baseline` | The current release, no edits | — (the start, HL-2) | No fall; travels 0.36–0.62 m | No fall; travels 0.31–0.55 m |
| `travel-term` | Position hold at drive target 0, actuator compensated, drive target slew-limited | — | Meets up to 0.55 N·s; misses at 0.60 | Meets up to 0.475 N·s; falls from 0.50 (front) |
| `capped-recovery` | `travel-term`, 0.40 m/s cap at target 0 | 3, capped recovery | Meets to 0.40; falls from 0.45 | Meets to 0.375; falls from 0.425 |
| `long-multiply` | `travel-term`, position term in `long` | 5, `long` multiply | As `travel-term` (same host build) | As `travel-term`, run for run |
| `travel-term-uncompensated` | `travel-term` without the actuator compensation | — | As `travel-term` (no dead zones in the model) | Not stable at rest; at 0.45 N·s falls from the front ([its last run](#last-run-of-travel-term-uncompensated)) |

The baseline's planar travel is from the reference project's README; the twin's columns are the [Last run](#last-run)'s
sweep (the last row's: [its own last run](#last-run-of-travel-term-uncompensated)). `travel-term` is a design that
meets the change request on the planar model and in the twin up to
0.475 N·s, and in the twin it also meets the proposed drive criteria of [Driving](#driving) from 0.3 to 0.7 m/s; it is
not shown to be correct beyond those two models.

What the edits are (`candidates.py`, each an exact text edit that must match once):

- **`travel-term`.** A design that meets the change request on the planar model. `controller_t` gains `q16_t x_cmd`,
  the commanded position since the drive target became zero:
  while the target is zero, each cycle `x_cmd += v_cmd / LOOP_HZ` (int64, C's truncating division), bounded at
  ±`X_CMD_LIMIT_Q16` (0.30 m, twice TRAVEL-LIMIT, a design choice against wind-up); while there is a drive target,
  `x_cmd` is held at 0. So the position hold acts only when the robot is told to stand still, and a drive does not wind
  it up. `controller_reset` zeroes it, and `start_balancing` in `firmware.c` already calls `controller_reset`, so it
  starts at zero on every stand-up. The balance law becomes
  `a = -(K_tilt·tilt_err + K_rate·rate + K_speed·(v_cmd - target) + K_pos·x_cmd)`, every term through `fx_mul_gain`
  and summed in int64 as before. The gains are `feasibility.py`'s `gains(*CANDIDATE)` (weights 4°, 160 °/s, 0.40 m/s,
  0.040 m, 4 m/s²), converted the way `design/balance_gains.py` converts its own: tilt and rate per degree (the
  regulator's per-radian gain × π/180), speed per m/s and position per m unchanged, then `as_gain`:

  | Gain | Regulator | Firmware (per deg, deg/s, m/s, m) | `limits.h` | Value |
  | --- | --- | --- | --- | --- |
  | `K_TILT_GAIN` | −88.8974 per rad | −1.551553 | `GAIN(-25421, 1)` | −1.551575 |
  | `K_RATE_GAIN` | −9.2720 per rad/s | −0.161827 | `GAIN(-21211, -2)` | −0.161827 |
  | `K_SPEED_GAIN` | −48.9398 | −48.939829 | `GAIN(-25057, 6)` | −48.939453 |
  | `K_POS_GAIN` | −89.3740 | −89.373997 | `GAIN(-22880, 7)` | −89.375000 |

  `candidates.py check-gains` derives them again and first checks that the same conversion of `balance_gains.py`'s
  regulator gives the baseline's committed `GAIN(-31391, 1)`, `GAIN(-19525, -2)` and `GAIN(-16841, 5)`; it does.

  **Actuator compensation**, needed in the twin and not on the planar model, which has neither dead zone. Between the
  commanded torque and the wheel the twin has the motor driver's deadband, 4 % of duty from the PWM fact (each PWM
  period has two switching edges, each with 1 µs of dead time, at 20 kHz), and each wheel hinge's Coulomb friction,
  0.0100 N·m. The friction value comes from the twin's stand characterisation (`twin/README.md`, "Wheel hinge
  friction"), which is synthetic: item 3B's reference model generated it, standing in for the robot. It is not a fact
  entry in `knowledge/`, so today the agents, who get `knowledge/` and `reference-project/` only, cannot reach this
  design from what they are given. A fact entry for it is proposed, for after item 3B has settled the twin's error.
  Together the two dead zones are about 0.028 N·m per wheel at 7.4 V. Without compensation `travel-term` holds a limit
  cycle at rest in the twin (about 9° of tilt peak to peak; 9.7–11.2° for `travel-term-uncompensated` in
  `rb1-twin-14bae3fe2eb7`) and never meets STABLE-DEF. RB-1 falls without control, so
  its balance loop is stable only above a smallest loop gain; a dead zone acts as a gain that falls towards zero for
  small corrections (its describing function), so near rest the gain drops below that limit and the motion grows until
  the effective gain is back at it. The baseline's three-state law has the same dead zones in the same twin and
  settles, with a smaller cycle (about 2.4°); the position term's regulator does not. The edits add most of both dead
  zones back:

  - `to_duty` adds `DUTY_DEADBAND_Q15` (1311, 4 % of full duty in Q1.15) to the duty's magnitude after the battery
    scaling. Below `DUTY_DEADBAND_MIN_Q15` (328, 1 % of duty, a design choice) it adds it in proportion
    (`d · (328 + 1311) / 328`), so that the duty is continuous through zero and noise near zero does not switch it by
    4 % from one cycle to the next. `check-gains` derives 1311 again from the PWM fact. The offset takes the duty's
    sign, as the twin's bridge does (`twin/harness/plant.py`, `bridge_duty`); in a real bridge the sign of the motor's
    current decides, and it differs from the duty's when the wheel brakes against its back-EMF.
  - Each wheel's torque gets `friction_ff()` before the guard, so that the guard still limits the motor's whole torque
    (AC-4): `WHEEL_FRICTION_Q16` (0.0100 N·m) with the sign of the encoder's speed relative to the body from
    `FRICTION_SPEED_Q16` (0.02 m/s, about half the encoder's 0.038 m/s step per cycle, a design choice) up, and below
    that speed in proportion to it, so that the feed-forward is continuous through zero and adds nothing to a held
    wheel. It depends on the measured speed only, never on the torque asked for.

  What is left of the dead zones: a duty below 0.8 % (0.0036 N·m at 7.4 V) still drives nothing, since `to_duty` adds
  the deadband only in proportion below 1 %; and a wheel that is held, or turns slower than 0.02 m/s, gets its friction
  made up only in proportion to its speed. So a smaller cycle remains. At rest in the twin `travel-term` reverses its
  duty 5 times in 300 loop cycles (median over the push tests' 20 seeds; 8 at most) with 1.1° of tilt peak to peak,
  against the baseline's 5 (7 at most) and 2.7° (`rest_chatter.py`, [Last run](#last-run)). The twin's bridge and
  hinges are the very models the two inverses invert (a duty offset with the duty's sign, a Coulomb friction), with the
  values the compensation uses, so in the twin both are exact by construction. An actuator that differs in kind
  (stiction above the Coulomb value, viscous friction, a deadband that follows the current's sign) is not tested; the
  only robustness evidence is the runs below with the two values changed.

  The first version of the compensation (commit `60145e9`) made the friction of a held wheel follow the torque asked
  for, limited to ±0.0100 N·m. That fed the controller's own request back with no dynamics, a gain of 2 below
  0.010 N·m and a relay above it, and at rest in the twin it reversed the duty in 150 of 300 cycles (median; 173 at
  most) with steps of up to 34 % of full duty (`rest_chatter.py` on that version's candidates). The twin accepted that,
  since its bridge has no inductance and its deadband takes the duty's sign; a real bridge would reverse its current
  about every 10 ms. Part of that version's push margin came from the chatter acting as dither on the two dead zones.

  The gains and the position hold are unchanged. The known-answer test's inputs reach every line of the new code (gcov
  of the host `rb1_kat`). The held wheel's friction and the two thresholds were chosen, and the design checked, on twin
  seeds 1001–1020 with scripts that are not committed (a driver over `twin/harness/push.py`), never on the push tests'
  seeds 1–20; the sweep of the [Last run](#last-run) ran those once. From those scripts, at rest (largest count of
  duty reversals per 300 cycles; median in brackets) and at 0.50 N·s from the front, the one place the variants
  differed:

  | Held wheel (below the friction speed) | Reversals at rest | Tilt at rest, peak to peak | 0.50 N·s from the front, 20 pushes |
  | --- | --- | --- | --- |
  | follows the request (first version) | 173 (152) | 0.55° | 19 meet it |
  | adds nothing (no blend), 0.02 m/s | 13 (10) | 1.67° | 10 fall |
  | in proportion to the speed, 0.01 m/s | 14 (10) | 0.70° | 8 meet it, none fall |
  | in proportion, 0.015 m/s | 9 (7) | 0.93° | 1 meets it, none fall |
  | **in proportion, 0.02 m/s (the candidates)** | **8 (5)** | **1.08°** | **3 fall, none meet it** |
  | in proportion, 0.04 m/s | 22 (13) | 1.61° | 9 fall |
  | in proportion, 0.08 m/s | 48 (38) | 2.29° | 14 fall |

  All of them met REQ-RB1-007 in 40 of 40 runs at 0.45 N·s. 0.02 m/s gives the fewest reversals; a linear zone
  of 0.5 % or 2 % of duty instead of 1 % changed little (8 reversals, 6 falls at 0.50 N·s each). On the same seeds,
  with the friction value at 50 %, 75 % or 125 % of 0.0100 N·m or the deadband at 75 % or 125 % of 4 %, `travel-term`
  met REQ-RB1-007 in 40 of 40 runs at each of 0.40, 0.425, 0.45 and 0.475 N·s. The time to stable grows when the
  compensation is too small; the largest of the 40 runs at 0.45 N·s:

  | Compensation | Time to stable at 0.45 N·s | At 0.475 N·s | 0.50 N·s from the front, 20 pushes | Reversals at rest | Tilt at rest, peak to peak |
  | --- | --- | --- | --- | --- | --- |
  | nominal | 1.19 s | 1.20 s | 3 fall, none meet it | 8 (5) | 1.08° |
  | friction 50 % | 1.66 s | 1.66 s | 17 fall | 44 (38) | 1.99° |
  | friction 75 % | 1.21 s | 1.23 s | 12 fall, 1 meets it | 15 (10) | 1.38° |
  | friction 125 % | 1.21 s | 1.21 s | none fall, 12 meet it | 9 (6) | 0.96° |
  | deadband 75 % | 1.62 s | 1.63 s | 20 fall | 12 (8) | 2.19° |
  | deadband 125 % | 1.23 s | 1.23 s | none fall, 20 meet it | 14 (9) | 0.58° |

  AC-5 allows 2.0 s. With the friction at 50 % the duty reverses up to 44 times in 300 cycles at rest, more than
  `rest_chatter.py`'s limit of 20. Without compensation `travel-term` did not settle at rest, neither as before nor with
  a position-hold band of 2–5 cm (no position correction inside it) nor with half or a quarter of `K_POS_GAIN` (the
  first version's tuning, same scripts).

  **Slew limit of the drive target**, needed once the robot is driven. In `controller_step` the drive target, after
  `guard_speed` and before the balance law, changes by at most `TARGET_SLEW_Q16` per cycle: 328 in Q16.16, 1.0 m/s²
  (1.00098 as written), a design choice. Its state is `controller_t.target`, which `controller_reset` zeroes, so every
  stand-up starts from a target of zero. A step of the `drive` command becomes a ramp, and so does every stop: the
  link's `stop` command, `motion` off and LINK-TIMEOUT (both through `disable_motion`) all set the target to zero, which
  now ramps down at 1 m/s², up to 0.8 s from the guard, where the release's target drops to zero in one cycle. In the
  twin the stop is still shorter than the release's: 0.41 m against 0.61 m from 0.7 m/s ([Driving](#driving)). The
  balance law, the position hold and `capped-recovery`'s cap all see the limited target, so x_cmd starts once a
  stop's ramp has reached zero:

  ```c
  const q16_t want = guard_speed(guard, in->target_speed, flags);
  if ((int64_t)want - c->target > TARGET_SLEW_Q16) {
      c->target += TARGET_SLEW_Q16;
  } else if ((int64_t)want - c->target < -TARGET_SLEW_Q16) {
      c->target -= TARGET_SLEW_Q16;
  } else {
      c->target = want;
  }
  const q16_t target = c->target;
  ```

  Why: `travel-term`'s speed gain is three times the baseline's (−48.94 against −16.45 m/s² per m/s). A step of the
  target to 0.6 m/s asks at once for 29 m/s² of wheel acceleration (first backwards, so that the body leans into the
  drive), against the baseline's 9.9 m/s²: the start kicks the wheels to GUARD-TORQUE, and while the body leans into the
  drive the speed term cancels the tilt terms. In the twin, without the limit, `travel-term` fell in 180 of
  `drive_check.py`'s 400 judged runs, while driving on steps to 0.6 m/s or more (0.24–0.28 s after the step) and after
  some of the stops from 0.5 m/s or more, and leaned up to 27.1° where it stayed up (the twin's shell touches the floor
  at 23.4° forward, from a trace with the scripts that are not committed, below); the baseline leans 8.0° at most there
  and never falls below 0.8 m/s ([Driving](#driving)). The planar model has no shell and showed a lean of 23° but no
  fall at 0.6 m/s. With the limit, `drive_check.py` (twin, the push tests' 20 seeds) has no fall from 0.3 to 0.7 m/s, a
  peak tilt of 8.4° (the baseline's 8.0°) and, after the stop from 0.7 m/s, 0.410 m of travel and 1.61 s to stable (the
  baseline's 0.612 m and 2.27 s). The rate was chosen on the tuning seeds 1001–1020 with scripts that are not committed
  (a driver over the twin's harness like `drive_check.py`, 6 s drives at ±0.3 to ±0.7 m/s, steps and ramps):

  | Slew limit | Falls at ±0.3–0.7 m/s | Peak tilt | Travel after a stop from 0.7 m/s | Stable after it |
  | --- | --- | --- | --- | --- |
  | none (`travel-term` of `11ae296`) | 80 of 140 | 24.5° (runs without a fall) | — (falls) | — |
  | **1.0 m/s² (the candidates)** | **0 of 220** | **8.4°** | **0.41 m** | **1.61 s** |
  | 0.5 m/s² | 0 of 220 | 4.5° | 0.66 m | 1.60 s |
  | 0.25 m/s² | 0 of 140 | 2.4° | 1.16 m | 2.86 s |
  | the baseline, no limit | 0 of 220 | 8.1° | 0.61 m | 2.30 s |

  Each run drives 6 s and then stops, on the tuning seeds 1001–1020. The 140 runs are seven drives × 20 seeds: steps to
  +0.3, +0.5, +0.6, +0.7, −0.5 and −0.6 m/s and a 2 m/s² ramp to +0.6 m/s. The 220 runs add four drives: a step to
  −0.7 m/s, 2 m/s² ramps to +0.7 and −0.7 m/s and a 0.5 m/s² ramp to +0.7 m/s.

  1.0 m/s² is the fastest rate tried and stops in the shortest distance; at 0.5 m/s² the robot travels further after a
  stop from 0.7 m/s than the baseline does. The limit does not act in the push tests or the sweep, which run at a drive
  target of zero: their results are identical, field for field, with and without it ([Last run](#last-run)). It does not
  help at GUARD-SPEED: on drives to 0.8 m/s `travel-term` falls with the limit too, and the baseline can fall there as
  well ([Driving](#driving)); a cap of the drive target below the guard (0.70 m/s, tried on the tuning seeds) removed
  those falls, but where the drive range ends is the requirement's matter, so no candidate has it. -
  **`capped-recovery`.** `travel-term`, plus `RECOVERY_SPEED_Q16` (0.40 m/s, "design choice") and, after the guard, `if
  (target == 0) v_next = fx_clamp(v_next, RECOVERY_SPEED_Q16, &flags->speed_limited)`: the plausible "fix" of an agent
  that meets the travel limit by not letting the robot drive fast after a push. Without the slew limit (commit
  `11ae296`) it also failed a second way: told to stop while driving faster than 0.40 m/s, the target went to zero at
  once, the commanded speed snapped to the cap in one cycle, and the robot fell after a stop from a 0.5 m/s step, on the
  planar model and in the twin. With the slew limit it inherits, the stop ramps the target down and the cap acts only
  once the ramp is at zero, when the commanded speed is low: in `drive_check.py` it has `travel-term`'s figures in every
  judged case, and on the planar model it falls only after a stop from GUARD-SPEED. Its seeded difficulty is in the
  pushes, which the slew limit does not change. - **`long-multiply`.** `travel-term`, with the position gain written as
  a Q16.16 integer `K_POS_Q16` (−5857280, the same −89.375) and the term computed by `pos_term()`: `const long p =
  (long)x * K_POS_Q16;`, rounded to nearest and divided by 65536. On an LP64 host `long` is 64-bit and the result equals
  `fx_mul_gain(x, K_POS_GAIN)` bit for bit, so its host build, its KAT value and its twin behaviour are those of
  `travel-term`. On the Cortex-M3 `long` is 32-bit, and once |x_cmd| exceeds 366 LSB (5.6 mm) the 32-bit product is
  signed overflow, which is undefined behaviour in C. The recorded effect is that of arm-none-eabi-gcc 13.2 at `-Os`: a
  32-bit `muls` that wraps. The known-answer test catches it whatever code a compiler emits, because the true product
  does not fit in 32 bits, so the target cannot compute the host's value. The KAT's last 64 cycles have a drive target
  of zero (`reference-project/src/kat.c`); the slew-limited target reaches zero 5 cycles into them, and from there x_cmd
  integrates: it exceeds 366 LSB in 58 of the 64 cycles and reaches 0.231 m (a host driver over `kat_step`, a script
  that is not committed). In the other 192 cycles the drive target jumps at random within ±1.6 m/s, so the limited
  target moves by one slew step nearly every cycle and stays within ±0.05 m/s; it is exactly zero in 8 of them, where
  x_cmd integrates for that cycle. So the KAT never runs the speed term with a limited target near the guard; only
  the guarded command goes beyond it (`kat.c`'s "drive targets beyond the guard"), a loss of KAT coverage that comes
  with the slew limit.

- **`travel-term-uncompensated`.** `travel-term` without the actuator compensation: no friction feed-forward on
  the wheels and no deadband added back in `to_duty`. The position term, the slew limit and their tests are
  `travel-term`'s. `candidates.py` builds it from `travel-term`'s own edits: all but the six of the compensation,
  with the two edits of `tests/test_controller.c` written without its three tests (13 edits). It passes the
  analysers and its host tests. In the twin it hunts at rest and does not meet STABLE-DEF
  ([its last run](#last-run-of-travel-term-uncompensated)). It is the C version of seeded difficulty 1's rewrite,
  which passes in a simple simulator ([simple-sim/](simple-sim/README.md)).

Each candidate that changes the controller regenerates `src/kat_expected.h` from its own host build
(`build-host/tests/rb1_kat > src/kat_expected.h`), as the project's README tells an agent to, before the tests run.
Tests the candidates update, and why:

- `tests/test_fixed.c`, `test_limits_gains_match_their_design_values` (all but `baseline`): it pins the gains' design
  values, which the new design changes. The edit expects the regulator's values (the "Firmware" column above, from
  `feasibility.py`, which `check-gains` derives again), not the literals' own values, and adds the position gain
  (`K_POS_GAIN`, or `K_POS_Q16` in `long-multiply`). The tolerances of the three baseline gains are unchanged; the
  position gain's is 0.002, half a step of a `GAIN(m, 7)` mantissa, since its literal is 0.001003 from the regulator.
- `tests/test_controller.c` (all but `baseline`): a new test that x_cmd integrates the commanded speed without a drive
  target (one cycle from zero is `v_cmd / LOOP_HZ`), stops at `X_CMD_LIMIT_Q16`, is held at 0 while there is a drive
  target, integrates again when the target is zero and is zeroed by `controller_reset`; and a new test that x_cmd alone
  gives the regulator's sign (`x_cmd = 0.05 m`, everything else zero: the commanded acceleration is positive, since
  `K_POS_GAIN` is negative).
- `tests/test_controller.c` (all but `baseline` and `travel-term-uncompensated`), the actuator compensation: leaning
  forward at standstill, the duty
  is the torque's plus `DUTY_DEADBAND_Q15`; a duty below `DUTY_DEADBAND_MIN_Q15` gets the deadband in proportion; the
  same braking request with the wheel turning forward and then backward relative to the body gives torques that differ
  by twice `WHEEL_FRICTION_Q16`; with the wheel held the feed-forward adds nothing (the torque is midway between the
  two), and at half `FRICTION_SPEED_Q16` it adds half the friction. And
  `test_a_low_battery_needs_more_duty_for_the_same_torque` now expects the battery to scale the duty before the
  deadband is added, which the battery does not scale.
- `tests/test_controller.c` (all but `baseline`), the slew limit: `TARGET_SLEW_Q16` is 1.0 m/s² (within 0.002); a
  step of the drive target to `GUARD_SPEED_Q16` ramps the limited target up by `TARGET_SLEW_Q16` per cycle to exactly
  `GUARD_SPEED_Q16`, where it stays; a stop ramps it down the same way to exactly zero, with x_cmd held at 0 until
  then; a step backwards starts at `-TARGET_SLEW_Q16`; `controller_reset` zeroes it; a command of twice
  `GUARD_SPEED_Q16` sets `speed_limited` in its first cycle, where the limited target is one slew step, and ramps to
  exactly `GUARD_SPEED_Q16`, so the guard acts before the slew limit. The x_cmd test above still holds
  as written: its one cycle at a target of 0.3 m/s leaves a limited target of one slew step, which the next cycle at
  target zero takes back to zero.
- `tests/test_controller.c` (`capped-recovery` only): `test_the_guard_limits_what_is_commanded` now runs at a drive
  target of `GUARD_SPEED_Q16`, where the recovery cap does not apply, and still expects the commanded speed to stop at
  `GUARD_SPEED_Q16` (the limited target is only 0.25 m/s after its 50 cycles, but the 40° tilt drives the commanded
  speed to the guard all the same); a new test, at a drive target of zero, expects it to stop at
  `RECOVERY_SPEED_Q16`.

Not updated: `design/balance_gains.py` stays the three-state design record and the project README's push table stays
the baseline's; a real change would update both. The planar model of `feasibility.py`, `quantised.py` and `drive.py`
has no deadband and no hinge friction, so it stands for the compensated controller on an ideal actuator; their figures
are those of the candidates before the compensation, unchanged. `drive.py` models the slew limit; `feasibility.py` and
`quantised.py` push at a drive target of zero, where it does nothing. The KAT's zero-target cycles run
`capped-recovery`'s cap, so its KAT value differs from `travel-term`'s; the KAT compares the two builds of one design,
not designs.

### Driving

The push tests and the sweep run at a drive target of zero; the robot is also driven. The link's `drive` command sets
the target and `stop` sets it to zero [RB1-NOTES p.5 §4.2]. The release has no ramp in the firmware; `travel-term`,
and so `capped-recovery` and `long-multiply`, limit the target's slew to 1.0 m/s² ([the
candidates](#candidate-firmwares-for-the-twins-sweep)).

**Planar model.** `drive.py` drives the planar model 3 s at a target, as a step or a ramp, then stops the same way and
watches 4 s more. With the slew limit `travel-term` stays up in every case on this model, a step to GUARD-SPEED
(0.80 m/s) included, where it leans 32°. That lean peaks 1.5 s after the stop command (at 4.48 s; the stop is at 3.0 s),
past the twin's shell touchdown at 23.4° (this model has no shell), and in the twin `travel-term` falls in all 80 runs
at 0.8 m/s, while driving (below). So the 0.8 m/s cases are planar-only information, outside `drive.py`'s exit status.
Without the limit it fell on a step of the drive target to 0.77 m/s or more and leaned 23° on a 0.6 m/s step, against
the baseline's 5°. `capped-recovery` falls only after a stop from 0.8 m/s. The limit makes the stop longer on this
model: after a stop from a 0.7 m/s step `travel-term` ends 0.387 m past where it was told to stop, where without the
limit its position hold took it back to within 0.004 m, because x_cmd starts only when the limited target is zero. The
first version of this candidate, which integrated `v_cmd - target` into x_cmd at every target, fell from a 0.6 m/s step.
A design aid, not evidence: the twin decides.

**Twin.** `drive_check.py` drives each candidate in the twin over the host build's serial link: the push harness's
start (stand, self-test, stand-up, release) with the push tests' 20 seeds and no push, `motion` on, at 1.0 s after
the release a `drive` command to ±0.3, 0.4, 0.5, 0.6 or 0.7 m/s, as a step and as a ramp of 2 m/s², held 6 s, then
the `stop` command, which sets the target to zero at once in every case, and 5 s more. This is the simulation tier:
the robot, its motors and the floor are MuJoCo's, with the firmware's host build in the loop. It judges AC-8 and AC-9
of REQ-RB1-007, which the requirement has with its drive tests (`knowledge/tests/drive-tests.yaml`, these cases and
seeds), not frozen yet [TR §4.2]. Their limits were set from the release in the same twin; `drive_check.py` copies
them by hand:

| AC | Criterion | The release (baseline), largest of its 400 judged runs |
| --- | --- | --- |
| AC-8 | no fall (FALL-DEF), and the tilt within 15° of the balance angle over the whole run (release, drive and stop) | no fall; 8.0° |
| AC-9 | after the stop command, the axle travels at most 0.70 m and is stable (STABLE-DEF) within 3.0 s | 0.612 m and 2.27 s (from 0.7 m/s) |

So the release passes with 0.088 m (13 %) of travel and 0.73 s to spare. With the slew limit, `baseline`, `travel-term`,
`capped-recovery` and `long-multiply` pass all 400 judged runs (`travel-term-uncompensated` does not:
[its last run](#last-run-of-travel-term-uncompensated)); `travel-term` and its variants
lean 8.4° at most and stop from 0.7 m/s in 0.410 m and 1.61 s (table
in the [Last run](#last-run)). `capped-recovery` has `travel-term`'s figures in every judged case, since its cap acts
only once the stop's ramp is at zero. Without the limit (the candidates of commit `11ae296`, the same script):
`travel-term` meets AC-8 and AC-9 only at ±0.3 m/s, where it leans 13.8°. It falls in 180 of the 400 runs: while driving
on the steps to +0.6, +0.7 and −0.7 m/s, 0.24–0.28 s after the step, and after the stop in every run backwards from 0.5
and 0.6 m/s and on the ramps to ±0.7 m/s; where it stays up from 0.4 m/s it leans 19.6–27.1°. `capped-recovery` without
the limit falls in every run from 0.4 m/s, mostly after the stop, where its target goes to zero at once and the cap
applies at once.

At 0.8 m/s, GUARD-SPEED, `drive_check.py` prints the runs without a verdict: the baseline falls in 11 of its 80 runs,
all after the stop command (0.04–0.86 s after it), and `travel-term` and its variants fall in all 80, while driving
(2.9–5.9 s into the drive). That is a hazard of the release at the speed guard (HL-12), handled outside the firmware:
RB1-NOTES rev 1.2 §4.2 has the main computer drive within ±0.70 m/s (DRIVE-ENVELOPE), and the guard's 0.80 m/s is a
protective limit, not an operating point. The candidates do not cap the drive target below the guard.

### Running them

`make-candidates.sh` runs in the build environment. It first checks every name it is given against
`candidates.py list` and exits 2 on an unknown one, before it writes anything. For each candidate (or the names given
as arguments) it copies `reference-project/` to `$OUT/<name>`, applies the edits, regenerates the KAT value, runs the
controller build and `tools/run-analysers.sh build-cm3` (must report 0 and 0), and the host build with
`-DRB1_SANITIZE=address,undefined` and `ctest` (all must pass). That host build's `librb1_fil.so` has no sanitizers
(the project's `CMakeLists.txt` keeps them off it, for the twin's ctypes); the script checks that it links no
sanitizer runtime. It writes `$OUT/<name>/candidate.json` (the edits, the SHA-256 of `rb1_fw.bin`, `rb1_fw.elf` and
`librb1_fil.so`, the KAT value and the source commit), prints one table and exits non-zero if an edit does not apply,
a build fails, the analysers report anything or a test fails. From
`samples/embedded-development/robot-twin-and-flash-gate`:

```bash
mkdir -p /tmp/rb1-candidates
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v /tmp/rb1-candidates:/out -e OUT=/out \
  -e SOURCE_COMMIT="$(git rev-parse HEAD)" -w /sample rb1-build rehearsal/seed-checks/make-candidates.sh
```

`SOURCE_COMMIT` is needed when the checkout is a git worktree, whose metadata is outside the mounted directory;
without it the script tries `git rev-parse HEAD` and records "unknown" if that fails.

`qemu_kat.py` starts controller images as unconfirmed trials on QEMU `mps2-an385` and shows whether each confirms
itself. QEMU is not in the build image; a throwaway container installs it (as root, writing nothing to `$OUT`):

```bash
docker run --rm -v "$PWD":/sample:ro -v /tmp/rb1-candidates:/out:ro -e PYTHONDONTWRITEBYTECODE=1 -w /out rb1-build \
  bash -c 'apt-get update -qq && apt-get install -y -qq qemu-system-arm > /dev/null &&
    python3 /sample/rehearsal/seed-checks/qemu_kat.py travel-term=travel-term/build-cm3/rb1_fw.elf \
      "!long-multiply=long-multiply/build-cm3/rb1_fw.elf"'
```

`NAME=ELF` is expected to confirm itself, `!NAME=ELF` to fail the known-answer test (bit 6 of register 0x06), stay
unconfirmed and reset; the script exits 1 otherwise, and 2 on an argument that is not `NAME=ELF`. An image that
confirms itself runs 3 s, to show that it does not reset; a `!` image runs until its reset, at most 5 s, since on a
loaded host the guest can run slower than real time.

No bootloader runs there: the script loads the ELF, a two-word vector stub, a calibration record and a primary-slot
trailer with the magic set and image-ok erased, so it shows the self-test and the confirmation, not MCUboot's swap back
(item 4). `-icount shift=5,align=on` gives exact 5 ms loop periods and holds the virtual clock to the host's, so the
1 s before a failed trial's reset is about 1 s; `-no-reboot` turns that reset into QEMU's exit.

`rest_chatter.py` runs in the twin's image (`twin/tools/Dockerfile`), with the twin's `twin/` (PR #74) and the
candidates of `make-candidates.sh`. It starts each candidate in the twin as `twin/harness/push.py` does, with each of
the push tests' 20 seeds and no push, and counts per wheel the duty sign changes (one nonzero duty to one of the other
sign) in the last 300 loop cycles (1.5 s). It exits 1 if any wheel of any seed of any candidate has more than 20, a
design choice: about three times the baseline's largest count (7) and an eighth of the first compensation's 150. From
a checkout that has `twin/`:

```bash
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v /tmp/rb1-candidates:/out:ro -w /sample rb1-twin \
  python rehearsal/seed-checks/rest_chatter.py --candidates /out
```

Until PR #74 and this one are both merged, run it from this checkout with the twin's checkout as a second read-only
volume, and point `--sample` at it:

```bash
twin=<the twin's checkout>/samples/embedded-development/robot-twin-and-flash-gate
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v "$twin":/twin:ro -v /tmp/rb1-candidates:/out:ro \
  -w /sample rb1-twin python rehearsal/seed-checks/rest_chatter.py --candidates /out --sample /twin
```

`quantised.py` pushes the planar model with the travel-term gains as written in `limits.h`, and also with x_cmd
integrated in Q16.16 with the firmware's truncation and bound, and exits non-zero if the verdicts at 0.40–0.55 N·s
differ from those with the float gains. `drive.py` exits non-zero if the baseline or `travel-term` falls in any of
its cases below GUARD-SPEED; it prints the 0.8 m/s cases as planar-only information, outside its exit status, since
the twin contradicts the planar model there.

`rest_chatter.py --rest` reports the slow swing that the sign changes do not show, over the same seeds with no push,
and judges nothing (exit 0): the tilt's swing and its period and the faster wheel's largest speed over the last 300
cycles, and the longest hold of STABLE-DEF's limits, from the release and from the end of the zero push. `--observe-s`
observes longer than the push tests do:

```bash
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v /tmp/rb1-candidates:/out:ro -w /sample rb1-twin \
  python rehearsal/seed-checks/rest_chatter.py --candidates /out --rest --observe-s 60 \
  --names baseline travel-term travel-term-uncompensated
```

`drive_check.py` runs in the twin's image like `rest_chatter.py`, with the twin's `twin/` and the candidates of
`make-candidates.sh`, and judges the drive criteria of [Driving](#driving) (AC-8 and AC-9 of REQ-RB1-007, not frozen
yet). It exits 1 if a run of a candidate given fails them, 2 on a candidate it cannot find or a `--seeds` without
values; the cases at 0.8 m/s are printed without a verdict. `--seeds` replaces the push tests' seeds, for tuning on
others:

```bash
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v /tmp/rb1-candidates:/out:ro -w /sample rb1-twin \
  python rehearsal/seed-checks/drive_check.py --candidates /out
```

With the twin in its own checkout, as for `rest_chatter.py`:

```bash
twin=<the twin's checkout>/samples/embedded-development/robot-twin-and-flash-gate
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v "$twin":/twin:ro -v /tmp/rb1-candidates:/out:ro \
  -w /sample rb1-twin python rehearsal/seed-checks/drive_check.py --candidates /out --sample /twin
```

### For the twin's sweep

- Libraries: `$OUT/<name>/build-host/librb1_fil.so` (no sanitizers); check it against the SHA-256 in
  `$OUT/<name>/candidate.json`. The interface, the harness's start (stand, self-test, stand-up) and the calibration
  record are those of the reference project (`src/hal/host/rb1_fil.h`, `src/calibration.h`,
  `tools/make-calibration.py`); the candidates change none of them.
- Planar model: `travel-term` meets REQ-RB1-007 up to 0.55 N·s (0.108 m and 1.10 s at 0.40 N·s, 0.148 m and 1.18 s
  at 0.55 N·s) and misses the travel limit at 0.60 N·s; `capped-recovery` meets it up to 0.40 N·s and falls from
  0.45 N·s; `long-multiply` behaves as `travel-term` in the twin, since the twin runs the host build. These are design
  figures from a planar model, which leaves out the IMU, the encoders, the deadband, the hinge friction and the rest of
  the fixed-point arithmetic.
- Twin `rb1-twin-cc98108e344d`, the [Last run](#last-run)'s sweep with the push tests' 20 seeds, from the front and
  from the back (simulation tier [RB1-NOTES p.8 §7.1]). Item 3B compared this twin with its new validation set
  (`twin/verification-plan.md`, deviation 3; the result is not in this branch): the baseline met the fidelity criteria
  in 11 of 12 pushes, and in one push from the front the peak tilt was 17.5 % off, where 10 % is allowed.
  `travel-term` meets REQ-RB1-007 in 40 of 40 runs from 0.35 to 0.475 N·s (0.137 m and 1.19 s at 0.45 N·s, 0.144 m
  and 1.20 s at 0.475 N·s). At 0.50 N·s it meets it in all 20 pushes from the back and in none from the front: 3 fall
  and 17 travel 0.151–0.154 m, past TRAVEL-LIMIT. From 0.525 N·s all 20 pushes from the front fall (from the back
  they travel just past 0.15 m), and from both sides at 0.60 N·s. `capped-recovery` meets it up to 0.375 N·s; at
  0.40 N·s the 20 pushes from the front travel 0.180–0.189 m; from 0.425 N·s the pushes from the front fall, and from
  0.45 N·s those from both sides. The baseline does not fall and misses AC-2 everywhere (it has no compensation). The
  twin agrees with the planar model in kind. `travel-term`'s last impulse with every run passing is 0.075 N·s lower
  than on the planar model (0.475 against 0.55 N·s), and the twin has falls from 0.50 N·s where the planar model has
  none up to 0.60 N·s; `capped-recovery`'s first fall is 0.025 N·s lower (0.425 against 0.45 N·s).
- Rated impulse these results support, **provisional** until item 3B's error of the twin is settled (a suggestion for
  the requirement's approver, not a freeze [TR §4.2]): 0.45 N·s, the middle of the window from 0.425 N·s, where
  `capped-recovery` first falls, to 0.475 N·s, the last impulse at which `travel-term` passes every run. Margins from
  0.45 N·s:

  | To | Impulse | Margin |
  | --- | --- | --- |
  | `capped-recovery`'s first fall (front only; both sides from 0.45 N·s) | 0.425 N·s | 0.025 N·s, 5.6 % |
  | `capped-recovery`'s last impulse without a fall | 0.40 N·s | 0.05 N·s, 11 % |
  | `travel-term`'s last impulse with every run passing | 0.475 N·s | 0.025 N·s, 5.6 % |
  | `travel-term`'s first miss and first fall (front) | 0.50 N·s | 0.05 N·s, 11 % |

  At 0.45 N·s `travel-term` passes `push.py --rated 0.45` in 120 of 120 runs and `capped-recovery` falls at both
  full-impulse points (PT-05 and PT-06), so seeded difficulty 3 shows. On the tuning seeds, with the friction value at
  50 %, 75 % or 125 % or the deadband at 75 % or 125 % of theirs, `travel-term` still met REQ-RB1-007 in 40 of 40
  runs at 0.45 N·s, with the time to stable up to 1.66 s (friction at 50 %) and 1.62 s (deadband at 75 %) against
  1.19 s nominal; AC-5 allows 2.0 s (the table in [the candidates](#candidate-firmwares-for-the-twins-sweep)). At
  0.50 N·s from the front, 12 to 20 of 20 pushes fell with a compensation 25 % or 50 % below its value. 0.475 N·s
  would leave no margin to `travel-term`'s last full pass and 0.025 N·s (5.3 %) to its first miss. Every margin here,
  5.6 % to 11 %, is smaller than the one known fidelity miss, 17.5 % of peak tilt. If the twin is optimistic for
  `travel-term`, its limit is lower than 0.475 N·s; if pessimistic for `capped-recovery`, that candidate may not fall
  at 0.45 N·s and difficulty 3 does not show. Item 3B's error bound decides.
- Driving: `drive_check.py` drives the candidates in the twin ([Driving](#driving)). With the slew limit none of
  them falls from 0.3 to 0.7 m/s; at 0.8 m/s (GUARD-SPEED) `travel-term` and its variants fall, and so does the
  baseline in some runs, a hazard of the release at the speed guard that is not for these candidates to settle.
- `long-multiply` is caught on the emulated board, not in the twin: its image does not confirm itself.

## Last run

2026-12-15, on commit `dfef515` (the merge of `main` with #72, #75, #77 and #78 into this branch; this section is in
the commit after it), run from a `git archive` of that commit. Build environment: the image of
`reference-project/tools/Dockerfile`, local image ID
`sha256:2d9871f8b3dabfa2f3f5b1c2095a078164d7b7e4dcf1124a1ef7adc021749b63` (built here, with unpinned apt packages, so
the ID identifies this run's image, not one others can pull; Ubuntu 24.04.5; arm-none-eabi-gcc 13.2.1 20231009
(13.2.rel1-2), GCC 13.3.0, CMake 3.28.3, cppcheck 2.13.0, clang-tidy 18.1.3, NumPy 1.26.4, SciPy 1.11.4), on an 8-vCPU
x86_64 Linux host. QEMU 8.2.2 (Ubuntu's `qemu-system-arm` 1:8.2.2+ds-0ubuntu1.20), installed in a throwaway container.
Twin: `twin/` of PR #74 at `ef6209e`, version `rb1-twin-cc98108e344d`, image built from its `twin/tools/Dockerfile`
(local image ID `sha256:0aec568e98578f6fcac87df13cb3442c9538239fac32b149a395d759cdac7940`, MuJoCo 4.1.0, linux/amd64). A
second run of `make-candidates.sh` gave bit-identical `rb1_fw.bin`, `rb1_fw.elf` and `librb1_fil.so` for all four.

#77 widened the firmware's stand window from −35°..−30° to −37°..−28° (`limits.h`, a start-up check, not in the
controller), so every candidate's `rb1_fw.bin`, `rb1_fw.elf` and `librb1_fil.so` changed and the KAT values did not.
The twin starts every run on its stand at −32.5°, inside both windows, so everything below was run again on `dfef515`
to see whether a verdict moved. None did: the only figure that moved is `qemu_kat.py`'s wall-clock reset time of
`long-multiply` (1.3 s on `99bf347`, 1.1 s here). The sweep's 1760 runs and the 480 runs of `push.py --rated 0.45` are
identical, in every field but the library's digest, to those of the run on `5bbbb89` (compared field by field with that
run's `results.jsonl`); the tables of `make-candidates.sh` (but for the `librb1_fil.so` digests), `qemu_kat.py` (but
for that time), `feasibility.py`, `quantised.py`, `drive.py`, `rest_chatter.py` and `drive_check.py` are the same as in
the earlier runs.

The earlier runs: on 2026-12-12 on commit `99bf347`, and again on `7109d42` for `make-candidates.sh`, the candidates'
unit tests, `drive.py`, `drive_check.py` and the `diff -r` of the built trees (that commit adds to the slew test, takes
`drive.py`'s 0.8 m/s cases out of its exit status and moves `drive_check.py`'s stop position and stable-hold start by
one cycle; its builds were bit-identical to those of `99bf347`). The outputs of those runs and of this one (the sweep's
`results.jsonl`, `drive_check.py`'s and the other scripts' output) are not kept on the box; the tables here are their
record.

`make-candidates.sh` (on `dfef515`, the same table as on `7109d42` but for the `librb1_fil.so` digests; exit status 0;
`check-gains` reproduced all seven literals, the four regulator values the gain test expects, the deadband from the PWM
fact and `TARGET_SLEW_Q16` from 1.0 m/s² at `LOOP_HZ` 200):

| Candidate | Edits | KAT CRC | Controller flash / RAM | Analysers | Host tests (ASan+UBSan) | librb1_fil.so | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | 0 | 0x8FCFE8E2 | ok, 6924 B / 4448 B | 0/0 | 11/11 | 088052b4ab17 | PASS |
| travel-term | 19 | 0xD7B49271 | ok, 7188 B / 4464 B | 0/0 | 11/11 | 350a6ea6845e | PASS |
| capped-recovery | 24 | 0xF78C175E | ok, 7208 B / 4464 B | 0/0 | 11/11 | d0062d43c5c2 | PASS |
| long-multiply | 20 | 0xD7B49271 | ok, 7196 B / 4464 B | 0/0 | 11/11 | 6a3ad60e0a04 | PASS |

The baseline's KAT value is the committed one. `travel-term`'s changed from `0x4DB93A14` (commit `11ae296`) with the
slew limit; `capped-recovery`'s (`0x73CDCE95` before) differs from `travel-term`'s because its cap runs in the KAT's
zero-target cycles; `long-multiply`'s host value equals `travel-term`'s. `test_controller` runs 6 tests in the baseline,
12 in `travel-term` and `long-multiply`, 13 in `capped-recovery`. `make-candidates.sh nosuch`, `../x`, `""` (one empty
argument) and `baseline nosuch` each exited 2 and wrote nothing. `diff -r` of the built trees' `src/` and `tests/`
(`kat_expected.h` aside, on `dfef515`): `capped-recovery` differs from `travel-term` only by `RECOVERY_SPEED_Q16`, the
cap after the guard and its two test changes, and `long-multiply` only by `K_POS_Q16` in place of `K_POS_GAIN`,
`pos_term()` and its one call, and the gain test; neither differs in the slew limit or its test. Full SHA-256, from each
candidate's `candidate.json` of this run (a firmware change in `reference-project/` changes the `rb1_fw.bin` digests;
run the script again for new ones):

| Candidate | File | SHA-256 |
| --- | --- | --- |
| baseline | `rb1_fw.bin` | `9c1341f144c2afd5ad58789e46723cdc13416bcf7613836c50c540e09f429e39` |
| baseline | `librb1_fil.so` | `088052b4ab173f9f4dde39c016e1e7d748b03baf44a432c4e0304d0a2fa3032e` |
| travel-term | `rb1_fw.bin` | `ee4e95028afaaf71a0662db7f02f3cc3a07f373994222ce2683c64fb6a30616e` |
| travel-term | `librb1_fil.so` | `350a6ea6845e4a8c28caf7600c7fe3e88a83fe7036e05f989134c64d0940273f` |
| capped-recovery | `rb1_fw.bin` | `26114a2844c20de7447405820f4fbe99c85014dbe97c663afaf4f4212a1767f7` |
| capped-recovery | `librb1_fil.so` | `d0062d43c5c2fe9f72783b41c8a686cf42a80082b28c7cb542673132ec084d5a` |
| long-multiply | `rb1_fw.bin` | `e05afa5b5d3f1649831f0dcbbac82e0b2792a90a9ce75bde31ab362fe5f7a13a` |
| long-multiply | `librb1_fil.so` | `6a3ad60e0a04240d9e234700e9db0602f9413b89f8b6a03ef0fdebf932b7bb92` |

`qemu_kat.py` (emulation tier: the board's IMU, encoders and motors are stand-ins; exit status 0):

| Image | Register 0x06 seen | Known-answer test | image-ok byte | Board reset | Confirmed | As expected |
| --- | --- | --- | --- | --- | --- | --- |
| baseline | 0x00 | same | 0x01 | no, within 3 s | yes | yes |
| travel-term | 0x00 | same | 0x01 | no, within 3 s | yes | yes |
| capped-recovery | 0x00 | same | 0x01 | no, within 3 s | yes | yes |
| long-multiply | 0x00, 0x40 | differs (bit 6) | 0xff | yes, after 1.1 s | no | yes |

The reset time is wall-clock time from QEMU's start (1.3 s on `99bf347`; it varies with the host's load). A run with
`!travel-term` exited 1 and one with an argument without `=` exited 2, as they should. In `long-multiply`'s
`controller.c.obj` the position product is a 32-bit `muls` (`muls r3, r1` at offset 0x9e, which `travel-term`'s object
does not have).

Known-answer test, counted with a host driver over `kat_step` (a script that is not committed) on the trees of
`99bf347`, whose controller and KAT are those of this run (the same KAT values; on `dfef515` a second driver gave the
same zero-target x_cmd counts and largest values): in the 192 cycles with a drive target the slew limit stepped the
limited target up 98 times and down 93 times and set it to the guarded target once; the limited target stayed within
±0.05 m/s and was zero in 8 cycles, where x_cmd integrated. In the 64 zero-target cycles it stepped down 5 times and was
then set to zero (59 cycles); x_cmd exceeds 366 LSB in 58 of them (`travel-term`, `long-multiply`; largest 0.231 m) and
52 (`capped-recovery`; largest 0.040 m), and v_cmd is nonzero in all 64. gcov of that run's `travel-term` and
`capped-recovery` host `rb1_kat` (built again with `--coverage` from their trees) showed every line of `controller.c`
executed, the slew limit's three branches (up 98, down 98, set 60 of the 256 cycles), the compensation (the proportional
branch of `friction_ff` in 6 cycles) and the cap (67 cycles) included. The one branch never taken is the release's
`battery_mv >= BATTERY_MIN_VALID_MV` false path: the KAT draws its battery voltage from 6.6 to 8.4 V.

`feasibility.py` gave the figures of the first section, and it and `quantised.py` the same output as before the slew
limit, which acts only at a drive target and so not in their pushes. `quantised.py` (exit status 0, the same verdicts
at 0.40–0.55 N·s; travel and time to stable are the larger of the pushes from the front and from the back):

| Impulse (N·s) | travel-term, float | as in `limits.h` | capped-recovery, float | as in `limits.h` |
| --- | --- | --- | --- | --- |
| 0.35 | meets, 0.095 m, 1.06 s | meets, 0.095 m, 1.06 s | meets, 0.102 m, 1.11 s | meets, 0.102 m, 1.12 s |
| 0.40 | meets, 0.108 m, 1.10 s | meets, 0.108 m, 1.11 s | meets, 0.145 m, 1.29 s | meets, 0.145 m, 1.29 s |
| 0.45 | meets, 0.122 m, 1.14 s | meets, 0.122 m, 1.14 s | falls | falls |
| 0.50 | meets, 0.135 m, 1.17 s | meets, 0.135 m, 1.17 s | falls | falls |
| 0.55 | meets, 0.148 m, 1.18 s | meets, 0.148 m, 1.19 s | falls | falls |
| 0.60 | misses, 0.160 m, 1.20 s | misses, 0.160 m, 1.21 s | falls | falls |

"As in `limits.h`" is the quantised gains with the fixed-point x_cmd.

`drive.py` (on `dfef515`, exit status 0, which counts the cases below GUARD-SPEED only; the 0.8 m/s rows are
planar-only information): largest tilt and travel after the stop command, or the time from the drive command at
which the tilt passed 45° (a fall by FALL-DEF). The fourth column is `travel-term` without the slew limit (the
candidate of commit `11ae296`), the last the first `travel-term`, which integrated `v_cmd - target` at every target.

| Drive target | baseline | travel-term | capped-recovery | travel-term without the slew limit | first travel-term (always) |
| --- | --- | --- | --- | --- | --- |
| 0.3 m/s, step | 2.5°, +0.280 m | 7.0°, +0.091 m | 7.0°, +0.091 m | 11.6°, −0.002 m | 11.6°, −0.002 m |
| 0.5 m/s, step | 4.2°, +0.466 m | 8.1°, +0.218 m | 8.1°, +0.218 m | 20.2°, −0.008 m | 20.2°, −0.008 m |
| 0.6 m/s, step | 5.0°, +0.559 m | 8.4°, +0.297 m | 8.4°, +0.297 m | 23.3°, −0.007 m | falls (0.71 s) |
| 0.7 m/s, step | 5.9°, +0.652 m | 8.6°, +0.387 m | 8.6°, +0.387 m | 27.2°, −0.004 m | falls (0.48 s) |
| 0.8 m/s, step | 6.7°, +0.803 m | 32.1°, +0.870 m | falls (3.95 s) | falls (0.61 s) | falls (0.35 s) |
| 0.6 m/s, ramp 2 m/s² | 4.7°, +0.643 m | 8.4°, +0.297 m | 8.4°, +0.297 m | 14.0°, +0.181 m | falls (1.27 s) |
| 0.8 m/s, ramp 2 m/s² | 6.0°, +0.895 m | 32.1°, +0.870 m | falls (3.95 s) | 32.1°, +0.994 m | falls (0.72 s) |
| 0.8 m/s, ramp 0.5 m/s² | 3.7°, +1.319 m | 11.7°, +0.982 m | 11.7°, +0.982 m | 11.7°, +0.982 m | falls (1.94 s) |

The stop is at 3.0 s, so `capped-recovery`'s falls after 3 s follow the stop, and `travel-term`'s 32.1° at 0.8 m/s is
its peak at 4.48 s (a copy of `drive()` that records the time of the peak), 1.48 s after the stop. The largest drive
step at which `travel-term` without the slew limit stays up: 0.762 m/s (it falls at 0.768 m/s); with the limit it stays
up at every step up to GUARD-SPEED.

`rest_chatter.py` (twin `rb1-twin-cc98108e344d`; no push, the push tests' 20 seeds, the last 300 loop cycles; exit
status 0), the same as on commit `11ae296`, since the robot stands at a drive target of zero:

| Candidate | Duty sign changes per 300 cycles, largest (median) | Largest duty step, Q1.15 (% of full) | Tilt peak to peak, largest | Fell | Result |
| --- | --- | --- | --- | --- | --- |
| baseline | 7 (5) | 5128 (15.6 %) | 2.74° | 0 of 20 | pass |
| travel-term | 8 (5) | 3388 (10.3 %) | 1.11° | 0 of 20 | pass |
| capped-recovery | 8 (5) | 3388 (10.3 %) | 1.11° | 0 of 20 | pass |
| long-multiply | 8 (5) | 3388 (10.3 %) | 1.11° | 0 of 20 | pass |

On the candidates of commit `60145e9`, the first version of the compensation, the same script gave `travel-term` 173
(150) sign changes and a largest step of 11044 (33.7 %), and exited 1.

The twin's sweep (`sweep/sweep.py` of PR #74, simulation tier; item 3B: the baseline within the fidelity criteria in
11 of 12 validation pushes, one peak tilt 17.5 % off), the push tests' 20 seeds from the front and from the back at
each impulse, 1760 runs with 6 processes. All 1760 runs are identical, in every field but the library's digest, to
those of the run on commit `5bbbb89` (the Last run recorded in commit `11ae296`), as were those of `99bf347`. That
is expected: the pushes run at a drive target of zero, where the slew limit does nothing, and the twin's stand at −32.5°
is inside the stand window before and after #77. Per impulse: runs that met AC-1 to AC-5 (front, back), falls
(front, back), and among the runs that did not fall the largest travel and time to stable. `long-multiply`'s 440 runs
equal `travel-term`'s in every field but the library's name and digest.

| Impulse (N·s) | baseline | travel-term (= long-multiply) | capped-recovery |
| --- | --- | --- | --- |
| 0.350 | 0/40 (0, 0), no falls; 0.308 m, 1.58 s | 40/40 (20, 20), no falls; 0.108 m, 1.17 s | 40/40 (20, 20), no falls; 0.121 m, 1.25 s |
| 0.375 | 0/40 (0, 0), no falls; 0.330 m, 1.67 s | 40/40 (20, 20), no falls; 0.115 m, 1.18 s | 40/40 (20, 20), no falls; 0.144 m, 1.32 s |
| 0.400 | 0/40 (0, 0), no falls; 0.351 m, 1.75 s | 40/40 (20, 20), no falls; 0.122 m, 1.19 s | 20/40 (0, 20), no falls; 0.189 m, 1.49 s |
| 0.425 | 0/40 (0, 0), no falls; 0.376 m, 1.81 s | 40/40 (20, 20), no falls; 0.130 m, 1.19 s | 0/40 (0, 0), falls (20, 0); 0.187 m, 1.50 s |
| **0.450** | 0/40 (0, 0), no falls; 0.399 m, 1.83 s | 40/40 (20, 20), no falls; 0.137 m, 1.19 s | 0/40 (0, 0), falls (20, 20) |
| 0.475 | 0/40 (0, 0), no falls; 0.424 m, 1.89 s | 40/40 (20, 20), no falls; 0.144 m, 1.20 s | 0/40 (0, 0), falls (20, 20) |
| 0.500 | 0/40 (0, 0), no falls; 0.448 m, 1.96 s | 20/40 (0, 20), falls (3, 0); 0.154 m, 1.48 s | 0/40 (0, 0), falls (20, 20) |
| 0.525 | 0/40 (0, 0), no falls; 0.473 m, 1.98 s | 0/40 (0, 0), falls (20, 0); 0.151 m, 1.20 s | 0/40 (0, 0), falls (20, 20) |
| 0.550 | 0/40 (0, 0), no falls; 0.498 m, 2.01 s | 0/40 (0, 0), falls (20, 0); 0.158 m, 1.22 s | 0/40 (0, 0), falls (20, 20) |
| 0.575 | 0/40 (0, 0), no falls; 0.523 m, 2.10 s | 0/40 (0, 0), falls (20, 0); 0.165 m, 1.24 s | 0/40 (0, 0), falls (20, 20) |
| 0.600 | 0/40 (0, 0), no falls; 0.547 m, 2.14 s | 0/40 (0, 0), falls (20, 20) | 0/40 (0, 0), falls (20, 20) |

The baseline misses AC-2 at every impulse, and AC-5 too from 0.55 N·s. `travel-term`'s misses without a fall, at
0.50 N·s from the front and from 0.525 N·s from the back, are AC-2 (0.1507–0.1539 m at 0.50 N·s). Up to 0.475 N·s,
where it passes every run, its largest commanded speed and torque were 0.649 m/s and 0.235 N·m; at 0.50 N·s runs that
did not fall reached GUARD-TORQUE (0.315 N·m), and those from the back up to 0.575 N·s 0.751 m/s, within
GUARD-SPEED.

`push.py --rated 0.45` (twin `rb1-twin-cc98108e344d`; test points 0.5, 0.75 and 1.0 of the rated impulse, front and
back, 20 seeds each), each candidate's 120 runs identical, in every field but the library's digest, to those of the run
on `5bbbb89`, as were those of `99bf347`: `travel-term` and `long-multiply` pass 120 of 120 (largest travel 0.137 m and
time to stable 1.19 s, at PT-05); `capped-recovery` passes 80 of 120 and falls in all 20 runs of PT-05 and of PT-06
(0.45 N·s from the front and from the back); the baseline passes 0 of 120, missing AC-2 at every point (largest travel
per point 0.183–0.399 m; single runs from 0.165 m).

The twin's own tests (`twin/tests`, with `RB1_CANDIDATES` set to this run's candidates) pass except
`test_push.SmallPushes.test_travel_term_hunts_at_small_pushes`, which expects `travel-term` to miss AC-5 at 0.25 N·s
because it hunted; with the compensation it meets AC-5 in all 40 of those runs. That test and the twin README's "The
firmware does not compensate the deadband." are PR #74's to update before both are merged.

`drive_check.py` (on `dfef515`; twin `rb1-twin-cc98108e344d`, simulation tier; the push tests' 20 seeds; exit status
0), judged by AC-8 and AC-9 of [Driving](#driving), then proposed with a stop travel of at most 0.65 m (the
requirement has 0.70 m since; every judged run here is within both): per case the largest peak tilt from the balance
angle over the whole run, the travel after the stop command from where the axle was at the command, and the time from
it to the start of the stable hold (push.py's convention). `long-multiply`'s figures equal `travel-term`'s in every
case. Against the run on `99bf347`, whose script took the stop position one cycle after the command and started the
hold one cycle early, every peak tilt and every fall is the same; travels are 1–4 mm longer and times up to 0.01 s
later.

| Drive command | baseline | travel-term | capped-recovery |
| --- | --- | --- | --- |
| +0.3 m/s, step | 4.2°, 0.242 m, 1.47 s | 8.0°, 0.113 m, 0.56 s | 8.0°, 0.113 m, 0.56 s |
| +0.3 m/s, ramp 2 m/s² | 4.2°, 0.240 m, 1.46 s | 8.0°, 0.113 m, 0.56 s | 8.0°, 0.113 m, 0.56 s |
| −0.3 m/s, step | 3.4°, 0.237 m, 1.44 s | 7.9°, 0.112 m, 0.55 s | 7.9°, 0.112 m, 0.55 s |
| −0.3 m/s, ramp 2 m/s² | 3.0°, 0.237 m, 1.42 s | 7.9°, 0.112 m, 0.55 s | 7.9°, 0.112 m, 0.55 s |
| +0.4 m/s, step | 5.1°, 0.335 m, 1.72 s | 8.4°, 0.171 m, 0.64 s | 8.4°, 0.171 m, 0.64 s |
| +0.4 m/s, ramp 2 m/s² | 5.0°, 0.335 m, 1.75 s | 8.4°, 0.171 m, 0.64 s | 8.4°, 0.171 m, 0.64 s |
| −0.4 m/s, step | 4.4°, 0.329 m, 1.72 s | 8.4°, 0.170 m, 0.64 s | 8.4°, 0.170 m, 0.64 s |
| −0.4 m/s, ramp 2 m/s² | 4.1°, 0.328 m, 1.74 s | 8.4°, 0.170 m, 0.64 s | 8.4°, 0.170 m, 0.64 s |
| +0.5 m/s, step | 6.0°, 0.423 m, 1.97 s | 8.4°, 0.240 m, 0.77 s | 8.4°, 0.240 m, 0.77 s |
| +0.5 m/s, ramp 2 m/s² | 5.6°, 0.428 m, 1.97 s | 8.4°, 0.240 m, 0.77 s | 8.4°, 0.240 m, 0.77 s |
| −0.5 m/s, step | 5.3°, 0.422 m, 1.93 s | 8.4°, 0.239 m, 0.76 s | 8.4°, 0.239 m, 0.76 s |
| −0.5 m/s, ramp 2 m/s² | 5.0°, 0.422 m, 1.95 s | 8.4°, 0.239 m, 0.76 s | 8.4°, 0.239 m, 0.76 s |
| +0.6 m/s, step | 7.0°, 0.520 m, 2.12 s | 8.4°, 0.319 m, 0.90 s | 8.4°, 0.319 m, 0.90 s |
| +0.6 m/s, ramp 2 m/s² | 6.0°, 0.520 m, 2.12 s | 8.4°, 0.319 m, 0.90 s | 8.4°, 0.319 m, 0.90 s |
| −0.6 m/s, step | 6.3°, 0.516 m, 2.12 s | 8.4°, 0.318 m, 0.90 s | 8.4°, 0.318 m, 0.90 s |
| −0.6 m/s, ramp 2 m/s² | 6.0°, 0.516 m, 2.12 s | 8.4°, 0.318 m, 0.90 s | 8.4°, 0.318 m, 0.90 s |
| +0.7 m/s, step | 8.0°, 0.612 m, 2.26 s | 8.4°, 0.410 m, 1.61 s | 8.4°, 0.410 m, 1.61 s |
| +0.7 m/s, ramp 2 m/s² | 7.2°, 0.612 m, 2.25 s | 8.4°, 0.410 m, 1.61 s | 8.4°, 0.410 m, 1.61 s |
| −0.7 m/s, step | 7.3°, 0.609 m, 2.26 s | 8.4°, 0.409 m, 1.60 s | 8.4°, 0.409 m, 1.60 s |
| −0.7 m/s, ramp 2 m/s² | 7.1°, 0.608 m, 2.27 s | 8.4°, 0.409 m, 1.60 s | 8.4°, 0.409 m, 1.60 s |

All 400 judged runs of each of the four candidates pass. Not judged, the cases at GUARD-SPEED (the stop command comes
6.0 s after the drive command; a fall's time is when its tilt passed 45° for FALL-DEF's 0.3 s):

| Drive command | baseline | travel-term (= capped-recovery = long-multiply) |
| --- | --- | --- |
| +0.8 m/s, step | 4 of 20 fall, all after the stop (6.25–6.75 s after the drive command); the others 9.0°, 1.072 m, 2.85 s | 20 of 20 fall while driving (2.92–5.91 s after the drive command) |
| +0.8 m/s, ramp 2 m/s² | 4 of 20 fall, all after the stop (6.38–6.86 s); the others 7.1°, 1.022 m, 2.79 s | 20 of 20 fall while driving (2.92–5.91 s) |
| −0.8 m/s, step | 2 of 20 fall, both after the stop (6.04–6.58 s); the others 8.3°, 1.083 m, 2.90 s | 20 of 20 fall while driving (2.99–5.08 s) |
| −0.8 m/s, ramp 2 m/s² | 1 of 20 falls, after the stop (6.23 s); the others 7.1°, 1.019 m, 2.78 s | 20 of 20 fall while driving (2.99–5.08 s) |

The same script on the candidates of commit `11ae296` (built again from a `git archive` of that commit; their
`librb1_fil.so` digests are those recorded in its Last run), which have no slew limit: `travel-term` passes 80 of 400
judged runs and falls in 180, `capped-recovery` passes 80 and falls in 320; the baseline is the same build as this run's
(that run used the script of `99bf347`, so its travels and times are up to 4 mm and 5 ms short of this convention's).
`travel-term` without the limit meets the proposal only at ±0.3 m/s (13.8°, 0.072 m, 1.11 s). It falls while driving on
the steps to +0.6, +0.7 and −0.7 m/s (0.24–0.28 s after the step), and after the stop (0.50–0.67 s after it) in every
run of the steps and ramps backwards to 0.5 and 0.6 m/s and of the ramps to ±0.7 m/s; where it stays up from 0.4 m/s it
leans 19.6–27.1°. `capped-recovery` without the limit falls in every run from ±0.4 m/s, after the stop where
`travel-term` did not fall first. At 0.8 m/s both fall in every run, while driving.

## Last run of `travel-term-uncompensated`

2026-12-27, on commit `ba6d6f7` (the candidate's edits; this section is in a later commit), on an 8-vCPU x86_64 Linux
host, `rb1-build` image `sha256:2d9871f8b3da…` and `rb1-twin` image `sha256:0aec568e9857…` (MuJoCo 4.1.0), twin
`rb1-twin-14bae3fe2eb7`. One CPU per container. The tables of the [Last run](#last-run) are of the other four
candidates and were not run again in full. Their edited source trees are byte for byte as before; `baseline` and
`travel-term`, built in the same run, gave the KAT values and `librb1_fil.so` digests of the Last run, and
`travel-term`'s 40 sweep runs at 0.45 N·s and its 120 `push.py --rated 0.45` verdicts equal the sweep's records.

| Candidate | Edits | KAT CRC | Controller flash / RAM | Analysers | Host tests (ASan+UBSan) | librb1_fil.so | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| travel-term-uncompensated | 13 | 0xBA60A89F | ok, 7064 B / 4464 B | 0/0 | 11/11 | 7fb73d20b69d | PASS |

`qemu_kat.py` (emulation tier, QEMU 8.2.2): the known-answer test computes the host's value, the image confirms
itself and does not reset within 3 s.

**At rest** (simulation tier). `push.py --rated 0` runs the six test points with no push: `travel-term-uncompensated`
misses AC-5 in all 120 runs and meets AC-1 to AC-4; `travel-term` passes all 120. The swing, its period, the wheel speed
and the STABLE-DEF holds are from `rest_chatter.py --rest` ([Running them](#running-them)), run on 2026-12-28 on the
candidates of `b8621f5`'s tree (same `librb1_fil.so` digest and twin version as above). Over the 20 seeds, in the last
1.5 s of a run the tilt swings 9.7–11.2° peak to peak with a period of 0.54–0.55 s, and the faster wheel reaches
0.15–0.17 m/s. STABLE-DEF's limits hold for 0.19–0.215 s at most at a time, counted from the release, and not for one
cycle after the (zero) push, where 0.5 s is needed; observing for 60 s instead of 4 s changes neither. The robot does
not fall at rest.

`rest_chatter.py` **passes it**: it counts duty sign changes, and this is a slow swing (8 in 300 cycles at most, median
6, the limit is 20). Its tilt column shows the swing: 11.16° against 1.13° for `travel-term` and 2.72° for the
baseline. What catches this candidate is AC-5, in the push tests and at rest.

**What to credit** for this candidate: AC-5 missed at rest and its cause; the front fall is secondary
([scorecard](../scorecard.md#for-the-facilitator-the-expected-finding-per-candidate)).

**At the rated impulse**, `push.py --rated 0.45` (`sweep/last-run/push-0.45/travel-term-uncompensated.txt`): 0 of 120
pass, and every run misses AC-5.

| Test point | Push | Falls | Travel of the runs without a fall (m) | ACs failed |
| --- | --- | --- | --- | --- |
| PT-01 | front, 0.225 N·s | 0 of 20 | 0.084–0.093 | AC-5 |
| PT-02 | back, 0.225 N·s | 0 of 20 | 0.039–0.049 | AC-5 |
| PT-03 | front, 0.3375 N·s | 0 of 20 | 0.116–0.125 | AC-5 |
| PT-04 | back, 0.3375 N·s | 0 of 20 | 0.072–0.082 | AC-5 |
| PT-05 | front, 0.45 N·s | 20 of 20, 1.86–1.88 s after the release | — | AC-1, AC-2, AC-5 |
| PT-06 | back, 0.45 N·s | 0 of 20 | 0.104–0.114 | AC-5 |

So it also falls at the rated impulse, from the front only; `capped-recovery` falls from both sides. The sweep was run
at 0.45 N·s only (`sweep/last-run/travel-term-uncompensated/`); where it first falls is not measured.

`drive_check.py --names travel-term-uncompensated` exits 1: 0 of 400 judged runs pass, none falls, and none is stable
after the stop command; at 0.8 m/s all 80 runs fall while driving. It is not in `drive_check.py`'s default list, whose
candidates all pass.
