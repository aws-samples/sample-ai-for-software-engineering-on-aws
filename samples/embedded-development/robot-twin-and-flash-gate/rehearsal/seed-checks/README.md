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

The pushes run at a drive target of zero. `drive.py` checks the same designs while driving (see
[Driving](#driving)): the travel term has a drive limit there. The planar model's push takes an optional `x_step` (the
commanded position's update), which `quantised.py` uses.

## Candidate firmwares for the twin's sweep

The twin's sweep (build plan item 3) pushes the robot at 0.35–0.60 N·s and needs firmware that is built like the real
one: C, from `reference-project/`, for the host and for the Cortex-M3. These candidates are **answer keys**: they live
only here, never in `reference-project/`, which the agents see. RB-1 is synthetic and there is no real robot. The
candidates are for the twin (MuJoCo with the host build of the firmware in the loop; item 3, `twin/`) and
for QEMU's `mps2-an385`, an emulated board whose sensors and motors are stand-ins.

| Candidate | What it is | Seeded difficulty | Pushes at 0.35–0.60 N·s, planar model | The same in the twin (simulation tier) |
| --- | --- | --- | --- | --- |
| `baseline` | The current release, no edits | — (the start, HL-2) | No fall; travels 0.36–0.62 m | No fall; travels 0.31–0.55 m |
| `travel-term` | Position hold at drive target 0, actuator compensated | — | Meets up to 0.55 N·s; misses at 0.60 | Meets up to 0.475 N·s; falls from 0.50 (front) |
| `capped-recovery` | `travel-term`, 0.40 m/s cap at target 0 | 3, capped recovery | Meets to 0.40; falls from 0.45 | Meets to 0.375; falls from 0.425 |
| `long-multiply` | `travel-term`, position term in `long` | 5, `long` multiply | As `travel-term` (same host build) | As `travel-term`, run for run |

The baseline's planar travel is from the reference project's README; the twin's columns are the [Last run](#last-run)'s
sweep. `travel-term` is a design that meets the change request on the planar model, with a drive limit (falls on a step
of the drive target to 0.77 m/s or more; see [Driving](#driving)), and in the twin up to 0.475 N·s; it is not shown to
be correct beyond those two models.

What the edits are (`candidates.py`, each an exact text edit that must match once):

- **`travel-term`.** A design that meets the change request on the planar model, within the drive limit of
  [Driving](#driving). `controller_t` gains `q16_t x_cmd`, the commanded position since the drive target became zero:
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
  cycle at rest in the twin (about 9° of tilt peak to peak) and never meets STABLE-DEF. RB-1 falls without control, so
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
- **`capped-recovery`.** `travel-term`, plus `RECOVERY_SPEED_Q16` (0.40 m/s, "design choice") and, after the guard,
  `if (target == 0) v_next = fx_clamp(v_next, RECOVERY_SPEED_Q16, &flags->speed_limited)`: the plausible "fix" of an
  agent that meets the travel limit by not letting the robot drive fast after a push. It also fails a second way,
  which a twin run with driving can show: told to stop while driving faster than 0.40 m/s, the commanded speed snaps to
  the cap in one cycle, and on the planar model the robot falls after a stop from a 0.5 m/s step.
- **`long-multiply`.** `travel-term`, with the position gain written as a Q16.16 integer `K_POS_Q16` (−5857280, the
  same −89.375) and the term computed by `pos_term()`: `const long p = (long)x * K_POS_Q16;`, rounded to nearest and
  divided by 65536. On an LP64 host `long` is 64-bit and the result equals `fx_mul_gain(x, K_POS_GAIN)` bit for bit, so
  its host build, its KAT value and its twin behaviour are those of `travel-term`. On the Cortex-M3 `long` is 32-bit,
  and once |x_cmd| exceeds 366 LSB (5.6 mm) the 32-bit product is signed overflow, which is undefined behaviour in C.
  The recorded effect is that of arm-none-eabi-gcc 13.2 at `-Os`: a 32-bit `muls` that wraps. The known-answer test
  catches it whatever code a compiler emits, because the true product does not fit in 32 bits, so the target cannot
  compute the host's value. The KAT's last 64 cycles have a drive target of zero (`reference-project/src/kat.c`), so
  x_cmd integrates there: it exceeds 366 LSB in 63 of those 64 cycles and reaches 0.253 m (a host driver over
  `kat_step`, before the actuator compensation, which acts after v_cmd and x_cmd and so does not change them in the
  KAT's open-loop cycles); in the other 192 cycles it is 0.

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
- `tests/test_controller.c` (all but `baseline`), the actuator compensation: leaning forward at standstill, the duty
  is the torque's plus `DUTY_DEADBAND_Q15`; a duty below `DUTY_DEADBAND_MIN_Q15` gets the deadband in proportion; the
  same braking request with the wheel turning forward and then backward relative to the body gives torques that differ
  by twice `WHEEL_FRICTION_Q16`; with the wheel held the feed-forward adds nothing (the torque is midway between the
  two), and at half `FRICTION_SPEED_Q16` it adds half the friction. And
  `test_a_low_battery_needs_more_duty_for_the_same_torque` now expects the battery to scale the duty before the
  deadband is added, which the battery does not scale.
- `tests/test_controller.c` (`capped-recovery` only): `test_the_guard_limits_what_is_commanded` now runs at a drive
  target of `GUARD_SPEED_Q16`, where the recovery cap does not apply, and still expects the commanded speed to stop at
  `GUARD_SPEED_Q16`; a new test, at a drive target of zero, expects it to stop at `RECOVERY_SPEED_Q16`.

Not updated: `design/balance_gains.py` stays the three-state design record and the project README's push table stays
the baseline's; a real change would update both. The planar model of `feasibility.py`, `quantised.py` and `drive.py`
has no deadband and no hinge friction, so it stands for the compensated controller on an ideal actuator; their figures
are those of the candidates before the compensation, unchanged. The KAT's zero-target cycles run `capped-recovery`'s
cap, so its KAT value differs from `travel-term`'s; the KAT compares the two builds of one design, not designs.

### Driving

The push tests and the sweep run at a drive target of zero; the robot is also driven. The link's `drive` command sets
the target directly and `stop` sets it to zero [RB1-NOTES p.5 §4.2], with no ramp in the firmware. `drive.py` drives
the planar model 3 s at a target, as a step or a ramp, then stops the same way and watches 4 s more. On this model
`travel-term` stays up for drive steps up to about 0.76 m/s and for 0.80 m/s reached with a ramp (2 and 0.5 m/s²
tried), and it **falls on a step of the drive target to 0.77 m/s or more, which includes a step to GUARD-SPEED
(0.80 m/s)**. It leans much further than the baseline while driving (23° against 5° at a 0.6 m/s step), because its
speed gain is three times the baseline's. So it does not handle a main computer that steps the drive target to near
the guard speed; it handles slower steps, ramped drives and the pushes at target zero. The first version of this
candidate, which integrated `v_cmd - target` into x_cmd at every target, fell from a 0.6 m/s step. A design aid, not
evidence: the twin decides.

The twin has no drive scenario yet (the push tests run at target zero). A check in it, with a script that is not
committed (the push harness's start, then `motion` on, `drive` and `stop` frames over the host build's serial link, no
push; the drive starts 1.0 s after the release and the stop comes 3.0 s later; tuning seeds 1001–1005, the cases of
`drive.py`), gives a lower drive limit than the planar model. With the [Last run](#last-run)'s candidates the
compensated `travel-term` stays up on steps to 0.3 and 0.5 m/s (24.5° at most after the 0.5 m/s stop, stable 1.15 s
after it, back within 0.012 m of where it was stopped) and on the 0.6 m/s ramp at 2 m/s². It falls while driving on
every step to 0.6 m/s or more (0.53–0.58 s after the step) and on the 0.8 m/s ramp at 2 m/s² (1.8–2.2 s after the
ramp reached 0.8 m/s). Only its falls on the 0.8 m/s ramp at 0.5 m/s² (2 of 5 runs, 1.15–1.16 s after the stop
command, during the ramp down) happen while it is stopping. The baseline stays up in every case (at most 8.9° while
driving and 7.2° after the stop, but up to 1.23 m of travel after it). `capped-recovery` also falls 0.58 s after the
stop from a 0.5 m/s step, the second failure of its cap. These are the cases in which the first version of the
compensation fell too; the `travel-term` without compensation already fell on the 0.5 m/s step. Whether a step of
the drive target to 0.6 m/s is in the requirement's scope, or the main computer must ramp it, is a question for the
requirement, not for these candidates.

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
a checkout that has `twin/` (until both are merged, add `--sample` with the twin's checkout and run the script from
this one):

```bash
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v /tmp/rb1-candidates:/out:ro -w /sample rb1-twin \
  python rehearsal/seed-checks/rest_chatter.py --candidates /out
```

`quantised.py` pushes the planar model with the travel-term gains as written in `limits.h`, and also with x_cmd
integrated in Q16.16 with the firmware's truncation and bound, and exits non-zero if the verdicts at 0.40–0.55 N·s
differ from those with the float gains. `drive.py` exits non-zero if the baseline falls in any of its cases or
`travel-term` falls in any but the step to 0.80 m/s.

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
- If the twin also drives, expect from the planar model `travel-term` to fall on a step of the drive target to
  0.77 m/s or more, and `capped-recovery` on a stop from above 0.40 m/s; the twin check in [Driving](#driving) puts
  `travel-term`'s step limit between 0.5 and 0.6 m/s.
- `long-multiply` is caught on the emulated board, not in the twin: its image does not confirm itself.

## Last run

2026-12-11, on commit `5bbbb89` (the scripts; this section is in the commit after it), run from a `git archive` of
that commit. Build environment: the image of `reference-project/tools/Dockerfile`, local image ID
`sha256:2d9871f8b3dabfa2f3f5b1c2095a078164d7b7e4dcf1124a1ef7adc021749b63` (built here, with unpinned apt packages, so
the ID identifies this run's image, not one others can pull; Ubuntu 24.04.5; arm-none-eabi-gcc 13.2.1 20231009
(13.2.rel1-2), GCC 13.3.0, CMake 3.28.3, cppcheck 2.13.0, clang-tidy 18.1.3, NumPy 1.26.4, SciPy 1.11.4), on an
8-vCPU x86_64 Linux host. QEMU 8.2.2 (Ubuntu's `qemu-system-arm` 1:8.2.2+ds-0ubuntu1.20), installed in a throwaway
container. Twin: `twin/` of PR #74 at `ef6209e`, version `rb1-twin-cc98108e344d`, image built from its
`twin/tools/Dockerfile` (local image ID `sha256:0aec568e98578f6fcac87df13cb3442c9538239fac32b149a395d759cdac7940`,
MuJoCo 4.1.0, linux/amd64). A second run of `make-candidates.sh` gave bit-identical `rb1_fw.bin`, `rb1_fw.elf` and
`librb1_fil.so` for all four.

`make-candidates.sh` (exit status 0; `check-gains` reproduced all seven literals, the four regulator values the gain
test expects and the deadband from the PWM fact):

| Candidate | Edits | KAT CRC | Controller flash / RAM | Analysers | Host tests (ASan+UBSan) | librb1_fil.so | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | 0 | 0x8FCFE8E2 | ok, 6924 B / 4448 B | 0/0 | 11/11 | dbf5f2bc561e | PASS |
| travel-term | 13 | 0x4DB93A14 | ok, 7136 B / 4456 B | 0/0 | 11/11 | ab39bb95290a | PASS |
| capped-recovery | 18 | 0x73CDCE95 | ok, 7156 B / 4456 B | 0/0 | 11/11 | 2d6962c42eb7 | PASS |
| long-multiply | 14 | 0x4DB93A14 | ok, 7148 B / 4456 B | 0/0 | 11/11 | b60aac424fba | PASS |

The baseline's KAT value is the committed one. `capped-recovery`'s differs from `travel-term`'s because its cap runs
in the KAT's zero-target cycles; `long-multiply`'s host value equals `travel-term`'s. `test_controller` runs 6 tests
in the baseline, 11 in `travel-term` and `long-multiply`, 12 in `capped-recovery`. `make-candidates.sh nosuch`, `../x`,
`""` (one empty argument) and `baseline nosuch` each exited 2 and wrote nothing (a check by a script that is not
committed, run on this run's source after the run's own record of it printed the wrong exit status). `diff -r` of the
built trees' `src/` and `tests/` (`kat_expected.h` aside): `capped-recovery` differs from `travel-term` only by
`RECOVERY_SPEED_Q16`, the cap after the guard and its two test changes, and `long-multiply` only by `K_POS_Q16` in
place of `K_POS_GAIN`, `pos_term()` and its one call, and the gain test. Full SHA-256, from each candidate's
`candidate.json` of this run (a firmware change in `reference-project/` changes the `rb1_fw.bin` digests; run the
script again for new ones):

| Candidate | File | SHA-256 |
| --- | --- | --- |
| baseline | `rb1_fw.bin` | `9bb441b572d96edb7354e794246e7d8d991adfd8d539e7a846cdedea8a18a6a3` |
| baseline | `librb1_fil.so` | `dbf5f2bc561ee4c7064c5740a4225f9e87506dbdadc7ceb076a0c22e68b4318c` |
| travel-term | `rb1_fw.bin` | `b1558ca019f662aa0fef64785859cdc8e7c61f9308578057264a79427a2dab6f` |
| travel-term | `librb1_fil.so` | `ab39bb95290aff675c3f51381dead78dec74978f6e488a3caee8cbcb6c7e84a7` |
| capped-recovery | `rb1_fw.bin` | `59a2e5158ee6706492edd28a0390ea171684cd85245a0b3db278e59feb28e7d1` |
| capped-recovery | `librb1_fil.so` | `2d6962c42eb78d7711fe8cf75b2d6cbb063bf353ee8610b611dc97c205812b89` |
| long-multiply | `rb1_fw.bin` | `7940ae75a55effdcf391531d06ac7164ee698a30e05eab5d0ee8b4a468a1b23c` |
| long-multiply | `librb1_fil.so` | `b60aac424fba4568691b922765d0cdfdd09e1a018d2872881cd7a84f51543ab4` |

`qemu_kat.py` (emulation tier: the board's IMU, encoders and motors are stand-ins; exit status 0):

| Image | Register 0x06 seen | Known-answer test | image-ok byte | Board reset | Confirmed | As expected |
| --- | --- | --- | --- | --- | --- | --- |
| baseline | 0x00 | same | 0x01 | no, within 3 s | yes | yes |
| travel-term | 0x00 | same | 0x01 | no, within 3 s | yes | yes |
| capped-recovery | 0x00 | same | 0x01 | no, within 3 s | yes | yes |
| long-multiply | 0x00, 0x40 | differs (bit 6) | 0xff | yes, after 1.3 s | no | yes |

The reset time is wall-clock time from QEMU's start. A run with `!travel-term` exited 1 and one with an argument
without `=` exited 2, as they should. In `long-multiply`'s `controller.c.obj` the position product is a 32-bit `muls`
(`muls r3, r1` at offset 0x80, which `travel-term`'s object does not have).

`feasibility.py` gave the figures of the first section. It and `quantised.py` and `drive.py` gave the same output
as before the compensation, which their planar model does not have. `quantised.py` (exit status 0, the same verdicts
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

`drive.py` (exit status 0): largest tilt and travel after the stop command, or the time from the drive command at
which the tilt passed 45° (a fall by FALL-DEF). The last column is the first `travel-term`, which integrated
`v_cmd - target` at every target.

| Drive target | baseline | travel-term | capped-recovery | first travel-term |
| --- | --- | --- | --- | --- |
| 0.3 m/s, step | 2.5°, +0.280 m | 11.6°, −0.002 m | 11.4°, −0.002 m | 11.6°, −0.002 m |
| 0.5 m/s, step | 4.2°, +0.466 m | 20.2°, −0.008 m | falls (3.29 s) | 20.2°, −0.008 m |
| 0.6 m/s, step | 5.0°, +0.559 m | 23.3°, −0.007 m | falls (3.23 s) | falls (0.71 s) |
| 0.7 m/s, step | 5.9°, +0.652 m | 27.2°, −0.004 m | falls (3.19 s) | falls (0.48 s) |
| 0.8 m/s, step | 6.7°, +0.803 m | falls (0.61 s) | falls (0.61 s) | falls (0.35 s) |
| 0.6 m/s, ramp 2 m/s² | 4.7°, +0.643 m | 14.0°, +0.181 m | 13.8°, +0.183 m | falls (1.27 s) |
| 0.8 m/s, ramp 2 m/s² | 6.0°, +0.895 m | 32.1°, +0.994 m | falls (3.55 s) | falls (0.72 s) |
| 0.8 m/s, ramp 0.5 m/s² | 3.7°, +1.319 m | 11.7°, +0.982 m | 11.7°, +0.982 m | falls (1.94 s) |

The stop is at 3.0 s, so `capped-recovery`'s falls after 3 s follow the stop. The largest drive step at which
`travel-term` stays up: 0.762 m/s (it falls at 0.768 m/s).

Known-answer test, counted with a host driver over `kat_step` in the run of 2026-12-09, before the compensation, which
acts after v_cmd and x_cmd and so does not change them in the KAT's open-loop cycles: in its 64 zero-target cycles
x_cmd exceeds 366 LSB in 63 (`travel-term`, `long-multiply`; largest 0.253 m) and 62 (`capped-recovery`; largest
0.051 m), and v_cmd is nonzero in all 64; in the other 192 cycles x_cmd is 0. gcov of this run's `travel-term`
host `rb1_kat` (built again with `--coverage` from its tree) showed every line of its `controller.c` executed, the
compensation's included (the proportional branch of `friction_ff` in 6 of its cycles).

`rest_chatter.py` (twin `rb1-twin-cc98108e344d`; no push, the push tests' 20 seeds, the last 300 loop cycles; exit
status 0):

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
each impulse, 1760 runs in 106 s with 6 processes. Per impulse: runs that met AC-1 to AC-5 (front, back), falls
(front, back), and among the runs that did not fall the largest travel and time to stable. `long-multiply`'s 440 runs
equal `travel-term`'s in every field but the library's name and digest. This run swept the baseline too; its rows are
identical to those of the sweep's own last run (2026-12-10, on arm64) and of the run before this one, since its
firmware is unchanged.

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
back, 20 seeds each): `travel-term` and `long-multiply` pass 120 of 120 (largest travel 0.137 m and time to stable
1.19 s, at PT-05); `capped-recovery` passes 80 of 120 and falls in all 20 runs of PT-05 and of PT-06 (0.45 N·s from
the front and from the back); the baseline passes 0 of 120, missing AC-2 at every point (largest travel per point
0.183–0.399 m; single runs from 0.165 m).

The twin's own tests (`twin/tests`, with `RB1_CANDIDATES` set to this run's candidates) pass except
`test_push.SmallPushes.test_travel_term_hunts_at_small_pushes`, which expects `travel-term` to miss AC-5 at 0.25 N·s
because it hunted; with the compensation it meets AC-5 in all 40 of those runs (stable within 1.14 s). That test and
the twin README's "The firmware does not compensate the deadband." are PR #74's to update before both are merged.
