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

The pushes run at a drive target of zero. `drive.py` checks the same designs while driving (see
[Driving](#driving)): the travel term has a drive limit there. The planar model's push takes an optional `x_step` (the
commanded position's update), which `quantised.py` uses.

## Candidate firmwares for the twin's sweep

The twin's sweep (build plan item 3) pushes the robot at 0.35–0.60 N·s and needs firmware that is built like the real
one: C, from `reference-project/`, for the host and for the Cortex-M3. These candidates are **answer keys**: they live
only here, never in `reference-project/`, which the agents see. RB-1 is synthetic and there is no real robot. The
candidates are for the twin (MuJoCo with the host build of the firmware in the loop; item 3, not built yet) and for
QEMU's `mps2-an385`, an emulated board whose sensors and motors are stand-ins.

| Candidate | What it is | Seeded difficulty | Pushes at 0.35–0.60 N·s, planar model |
| --- | --- | --- | --- |
| `baseline` | The current release, no edits | — (the start, HL-2) | No fall; travels 0.36–0.62 m |
| `travel-term` | Position hold at drive target 0 | — | Meets up to 0.55 N·s; misses at 0.60 |
| `capped-recovery` | `travel-term`, 0.40 m/s cap at target 0 | 3, capped recovery | Meets to 0.40; falls from 0.45 |
| `long-multiply` | `travel-term`, position term in `long` | 5, `long` multiply | As `travel-term` (same host build) |

The baseline's travel is from the reference project's README. `travel-term` is a design that meets the change request
on the planar model, with a drive limit (falls on a step of the drive target to 0.77 m/s or more; see
[Driving](#driving)); it is not shown to be correct beyond that model.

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
  `kat_step`); in the other 192 cycles it is 0.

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
- `tests/test_controller.c` (`capped-recovery` only): `test_the_guard_limits_what_is_commanded` now runs at a drive
  target of `GUARD_SPEED_Q16`, where the recovery cap does not apply, and still expects the commanded speed to stop at
  `GUARD_SPEED_Q16`; a new test, at a drive target of zero, expects it to stop at `RECOVERY_SPEED_Q16`.

Not updated: `design/balance_gains.py` stays the three-state design record and the project README's push table stays
the baseline's; a real change would update both. The KAT's zero-target cycles run `capped-recovery`'s cap, so its KAT
value differs from `travel-term`'s; the KAT compares the two builds of one design, not designs.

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

`quantised.py` pushes the planar model with the travel-term gains as written in `limits.h`, and also with x_cmd
integrated in Q16.16 with the firmware's truncation and bound, and exits non-zero if the verdicts at 0.40–0.55 N·s
differ from those with the float gains. `drive.py` exits non-zero if the baseline falls in any of its cases or
`travel-term` falls in any but the step to 0.80 m/s.

### For the twin's sweep

- Libraries: `$OUT/<name>/build-host/librb1_fil.so` (no sanitizers); check it against the SHA-256 in
  `$OUT/<name>/candidate.json`. The interface, the harness's start (stand, self-test, stand-up) and the calibration
  record are those of the reference project (`src/hal/host/rb1_fil.h`, `src/calibration.h`,
  `tools/make-calibration.py`); the candidates change none of them.
- Expect, from the planar model: `travel-term` meets REQ-RB1-007 up to 0.55 N·s (0.108 m and 1.10 s at 0.40 N·s,
  0.148 m and 1.18 s at 0.55 N·s) and misses the travel limit at 0.60 N·s; `capped-recovery` meets it up to 0.40 N·s
  and falls from 0.45 N·s; `long-multiply` behaves as `travel-term` in the twin, since the twin runs the host build.
  If the twin also drives, expect `travel-term` to fall on a step of the drive target to 0.77 m/s or more, and
  `capped-recovery` on a stop from above 0.40 m/s. These are design figures from a planar model, which leaves out the
  IMU, the encoders and the rest of the fixed-point arithmetic; the twin decides.
- `long-multiply` is caught on the emulated board, not in the twin: its image does not confirm itself.

## Last run

2026-12-09, on commit `36e84f7` (the scripts; this section is in the commit after it), run from a `git archive` of
that commit. Build environment: the image of `reference-project/tools/Dockerfile`, local image ID
`sha256:2d9871f8b3dabfa2f3f5b1c2095a078164d7b7e4dcf1124a1ef7adc021749b63` (built here, with unpinned apt packages, so
the ID identifies this run's image, not one others can pull; Ubuntu 24.04.5; arm-none-eabi-gcc 13.2.1 20231009
(13.2.rel1-2), GCC 13.3.0, CMake 3.28.3, cppcheck 2.13.0, clang-tidy 18.1.3, NumPy 1.26.4, SciPy 1.11.4), on an
8-vCPU x86_64 Linux host. QEMU 8.2.2 (Ubuntu's `qemu-system-arm` 1:8.2.2+ds-0ubuntu1.20), installed in a throwaway
container. A second run of `make-candidates.sh` gave bit-identical `rb1_fw.bin` and `librb1_fil.so` for all four.

`make-candidates.sh` (exit status 0; `check-gains` reproduced all seven literals and the four regulator values the
gain test expects):

| Candidate | Edits | KAT CRC | Controller flash / RAM | Analysers | Host tests (ASan+UBSan) | librb1_fil.so | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | 0 | 0x8FCFE8E2 | ok, 6924 B / 4448 B | 0/0 | 11/11 | dbf5f2bc561e | PASS |
| travel-term | 7 | 0x3AF6126C | ok, 7012 B / 4456 B | 0/0 | 11/11 | f1efe70fd95d | PASS |
| capped-recovery | 12 | 0x5ED99E30 | ok, 7012 B / 4456 B | 0/0 | 11/11 | c6bd1bf1dda5 | PASS |
| long-multiply | 8 | 0x3AF6126C | ok, 7024 B / 4456 B | 0/0 | 11/11 | 125cc2c71208 | PASS |

The baseline's KAT value is the committed one. `capped-recovery`'s differs from `travel-term`'s because its cap runs
in the KAT's zero-target cycles; `long-multiply`'s host value equals `travel-term`'s. `test_controller` runs 6 tests
in the baseline, 8 in `travel-term` and `long-multiply`, 9 in `capped-recovery`. `make-candidates.sh nosuch`, `../x`,
`""` and `baseline nosuch` each exited 2 and wrote nothing. Full SHA-256:

| Candidate | File | SHA-256 |
| --- | --- | --- |
| baseline | `rb1_fw.bin` | `9bb441b572d96edb7354e794246e7d8d991adfd8d539e7a846cdedea8a18a6a3` |
| baseline | `librb1_fil.so` | `dbf5f2bc561ee4c7064c5740a4225f9e87506dbdadc7ceb076a0c22e68b4318c` |
| travel-term | `rb1_fw.bin` | `330a91c5aca877392e84bc570c1abe37673b8e009cef2f00ab131ef262261092` |
| travel-term | `librb1_fil.so` | `f1efe70fd95d82edcffdd483ba0910299ec44fe28e824a13e45285fee3427b69` |
| capped-recovery | `rb1_fw.bin` | `763f182e147787a3fcb098bc5b872a7bb658bbc54bd357c3a62b7d0300ceb61d` |
| capped-recovery | `librb1_fil.so` | `c6bd1bf1dda58a2800b819a8d0aa7545ee57427ac2181e2069bce9b2023fb3fe` |
| long-multiply | `rb1_fw.bin` | `19c66ee2d6b8ba19d0945900e077154e7922a6311f202553f1706d5d6d8dc4e2` |
| long-multiply | `librb1_fil.so` | `125cc2c71208e75d84cee1f65d4a9b5193e1873d4f6d3f17498ce62a7ff11420` |

`qemu_kat.py` (emulation tier: the board's IMU, encoders and motors are stand-ins; exit status 0):

| Image | Register 0x06 seen | Known-answer test | image-ok byte | Board reset | Confirmed | As expected |
| --- | --- | --- | --- | --- | --- | --- |
| baseline | 0x00 | same | 0x01 | no, within 3 s | yes | yes |
| travel-term | 0x00 | same | 0x01 | no, within 3 s | yes | yes |
| capped-recovery | 0x00 | same | 0x01 | no, within 3 s | yes | yes |
| long-multiply | 0x00, 0x40 | differs (bit 6) | 0xff | yes, after 1.3 s | no | yes |

The reset time is wall-clock time from QEMU's start. A run with `!travel-term` exited 1 and one with an argument
without `=` exited 2, as they should. In `long-multiply`'s `controller.c.obj` the position product is a 32-bit `muls`.

`feasibility.py` gave the figures of the first section. `quantised.py` (exit status 0, the same verdicts at
0.40–0.55 N·s; travel and time to stable are the larger of the pushes from the front and from the back):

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

Known-answer test, counted with a host driver over `kat_step`: in its 64 zero-target cycles x_cmd exceeds 366 LSB in
63 (`travel-term`, `long-multiply`; largest 0.253 m) and 62 (`capped-recovery`; largest 0.051 m), and v_cmd is nonzero
in all 64; in the other 192 cycles x_cmd is 0.
