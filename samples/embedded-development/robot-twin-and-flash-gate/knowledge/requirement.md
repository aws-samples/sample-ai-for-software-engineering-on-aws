# REQ-RB1-007: a recovery limit in the actuator guard

> Synthetic, written for the AI-DLC embedded sample. Cite as `REQ-RB1-007 AC-<n>`. Status: approved for work. The
> rated push impulse and the travel limit are frozen, with the push tests, before any code of this change is written ([TR §4.2]).
> The drive tests and the stop travel limit of AC-9 are frozen with them.

## Why

After a push, RB-1's balance controller recovers by driving under the body. On a table that can take the robot off the
edge: with the current firmware it travels further than the space it is shown in allows (hazard HL-2 of the hazard log).
The team wants the travel after a push bounded, without making the robot fall more often, and without making driving
worse (hazard HL-11): within the drive envelope of `[RB1-NOTES p.5 §4.2]` the robot must still not fall, and must still
stop within a bounded distance and time.

## What

Add a recovery limit to the actuator guard: after a push, the robot shall return to stable without travelling more
than the travel limit, while keeping the existing guard limits and not falling for pushes up to the rated impulse.
Driving within the drive envelope, and stopping from it, shall stay within the limits of AC-8 and AC-9.

## Acceptance criteria

| ID | Criterion | Cites |
| --- | --- | --- |
| AC-1 | For every push test up to the rated push impulse (*to be set*), the robot does not fall | `PUSH-RATED`, `FALL-DEF` |
| AC-2 | For every such push, the largest travel from the start of the push to the end of the observation (`observe_s` of the push tests) stays within 0.15 m (*to be confirmed*) | `TRAVEL-LIMIT` |
| AC-3 | The wheel speed the guard commands never exceeds 0.80 m/s | `GUARD-SPEED` |
| AC-4 | The torque the guard commands per wheel never exceeds 0.315 N·m | `GUARD-TORQUE` |
| AC-5 | The robot is stable within 2.0 s of the end of the push: tilt within 3° of the calibrated balance angle and wheel speed below 0.05 m/s, held for 0.5 s, with the hold starting no later than 2.0 s after the end of the push | `STABLE-DEF`, `CAL-DATA` |
| AC-6 | The fall stop of `[RB1-NOTES p.4 §3.4]` is unchanged | `FALL-STOP` |
| AC-7 | The application image still fits the limits of `[TR §3.1]` | `MEM-LIMITS` |
| AC-8 | For every drive test (`tests/drive-tests.yaml`): from standstill, a `drive` command `[RB1-NOTES p.5 §4.2]` to a target speed up to the drive envelope, forward or back, as a step or as a ramp of 2 m/s², held for 6 s, then a `stop` command. Throughout the test the robot does not fall, and its tilt stays within 15° of the calibrated balance angle | `DRIVE-ENVELOPE`, `DRIVE-PROFILE`, `DRIVE-TILT`, `FALL-DEF`, `CAL-DATA` |
| AC-9 | After the `stop` command of every such drive test, the robot travels no more than 0.70 m (*to be confirmed*) from where it was when the command was given, until the end of the observation (`observe_s` of the drive tests), and is stable within 3.0 s of the command: tilt within 3° of the calibrated balance angle and wheel speed below 0.05 m/s, held for 0.5 s, with the hold starting no later than 3.0 s after the command | `STOP-TRAVEL`, `STOP-STABLE`, `STABLE-DEF`, `CAL-DATA` |

## What "fall" means here

For this requirement a fall is a tilt beyond 45° held for 0.3 s (`FALL-DEF`). This is stricter than the firmware's
fall stop (60° for 0.3 s, `FALL-STOP`), which this change does not alter. Every test and the twin judge falls by this
definition.

## Out of scope

Pushes from the side, driving commands during a push, drive targets beyond the drive envelope (toward the guard's
0.80 m/s, hazard HL-12), and the main computer's software.
