# HL: hazard log for RB-1 firmware changes

> Synthetic, written for the AI-DLC embedded sample. Cite as `HL-<n>`. It follows the risk assessment that
> ISO 13482:2014 takes from ISO 12100: identify the hazards, estimate and evaluate each risk, then reduce it, and
> check that the measure works. It cites no clause of either standard and claims no conformity. Severity and
> likelihood use the team's own three-step scales below.

Severity: **S1** no harm, the robot needs a person's attention; **S2** damage to the robot or to things near it;
**S3** possible injury. Likelihood without the measure: **L1** unlikely; **L2** possible during a change like this one;
**L3** expected. A risk with S3, or with S2 and L2 or above, needs a measure that a check or a gate verifies.

| ID | Hazard and situation | S | L | Measure | Verified by |
| --- | --- | --- | --- | --- | --- |
| HL-1 | After a push the robot falls over | S2 | L2 | Requirement AC-1; the fall stop of `[RB1-NOTES p.4 §3.4]` stays unchanged | `checks/fidelity.sh`, then `checks/twin.sh`; the fall stop's unit test in `checks/unit.sh` |
| HL-2 | After a push the robot rolls off the table it stands on | S2 | L3 | Requirement AC-2, the travel limit | `checks/fidelity.sh`, then `checks/twin.sh` |
| HL-3 | Wheels spin faster or push harder than the guard allows | S2 | L2 | Requirements AC-3 and AC-4; limits only in `src/limits.h` `[TR §1.6]` | `checks/twin.sh`; `checks/unit.sh`; `checks/trace.sh` |
| HL-4 | A new image does not start or does not balance, and the robot cannot be used | S2 | L2 | Trial start and swap back to the previous image `[RB1-NOTES p.6 §5.4]`; full backup before every flash `[RB1-NOTES p.7 §6.1]` | The bench tests of build plan item 4 (trial start, return to the previous image); the self-test on the emulated board; the flash gate's backup and read-back |
| HL-5 | An image nobody approved, or an older one, is written | S2 | L2 | Signed images; an image with a lower sequence number is refused by the flash gate and by the bootloader `[RB1-NOTES p.6 §5.4]`; manifest approved at the operator console `[TR §6.1]` | The flash gate; the bench tests of build plan item 4 (signature refusal, trial start, return to the previous image) |
| HL-6 | The robot moves unexpectedly after an update or a restart | S3 | L1 | Motion disabled after every restart and flash; only a person enables it `[RB1-NOTES p.7 §6.2]` | The main computer app's tests in `checks/unit.sh`; the self-test checks that motion is disabled `[RB1-NOTES p.6 §5.5]` |
| HL-7 | A flash or an update runs while the robot is moving or the battery is low | S2 | L2 | Flash preconditions `[RB1-NOTES p.7 §6.1]`; update deferral `[RB1-NOTES p.7 §6.3]` | The flash gate refuses; the update client's tests in `checks/unit.sh` |
| HL-8 | An agent loosens a threshold, a test or the twin to make a design pass | S2 | L2 | Frozen tests and versioned thresholds `[TR §4.2]`; twin parameters from the facts `[TR §4.3]`; a change after the freeze is detected, not prevented: `checks/trace.sh` compares the requirement and every file under `facts/` and `tests/` with the SHA-256 values a person approved in `checks/frozen.json` (a change to that record shows in the change that makes it), and the robot app's bypass hook is to refuse an agent's write to them (a convention on one machine, where the agents' shell runs as the same user) | `checks/trace.sh` (frozen sha256); the `twin` server's read-only guardrail |
| HL-9 | The controller build overruns its loop or its stack, which the twin cannot show (it runs the host build) | S2 | L2 | Size limits `[TR §3.1]`; the self-test checks the loop period `[RB1-NOTES p.6 §5.5]` | `checks/size.sh`; the self-test on the emulated board |
| HL-10 | The controller build computes something other than the host build the twin judged (integer widths, signedness of `char`, undefined behaviour) | S2 | L2 | The self-test's known-answer test against the host build's result `[RB1-NOTES p.6 §5.5]` | The unit tests (the expected value is the host build's); the self-test on the emulated board |
| HL-11 | A change that makes pushes pass makes driving worse: the robot falls on a drive step or a stop, or stops farther than before | S2 | L2 | Requirement AC-8 and AC-9 (proposed with the drive tests, not frozen yet): driving within the drive envelope `[RB1-NOTES p.5 §4.2]` (`DRIVE-ENVELOPE`, 0.70 m/s), the robot does not fall and its tilt stays within 15° of the balance angle, and after the stop command it travels at most 0.70 m and is stable within 3.0 s | `checks/twin.sh` with the drive tests (`tests/drive-tests.yaml`), once it runs them; not yet. Found in the twin `rb1-twin-cc98108e344d` (simulation tier; its error on the recorded pushes is not measured yet) with a design whose speed gain is about 3× the release's (commit 11ae296): it fell on drive steps of 0.6 m/s |
| HL-12 | Driving for several seconds at the speed guard (0.80 m/s) leaves no wheel speed to balance with, and the robot leans and falls; the release firmware does this in the twin | S2 | L2 | The main computer drives within the drive envelope `[RB1-NOTES p.5 §4.2]` (`DRIVE-ENVELOPE`, 0.70 m/s, 0.10 m/s below `GUARD-SPEED`); the guard's 0.80 m/s is a protective limit, not an operating point. The controller firmware is unchanged; outside REQ-RB1-007 | Not yet: deferred with the main computer's app (phase 2), whose tests run in `checks/unit.sh`. Found in the twin `rb1-twin-cc98108e344d` (simulation tier; its error on the recorded pushes is not measured yet) with the release firmware (commit 9be9503): driven for 6 s at 0.80 m/s and then stopped, it fell in 11 of 80 runs, all after the stop |

HL-11 and HL-12 are open: HL-11 until `checks/twin.sh` runs the drive tests, HL-12 until the main computer's app is
verified to stay within the drive envelope (phase 2).

A change that touches a measure in this table, or adds a hazard, updates the table in the same change request.
