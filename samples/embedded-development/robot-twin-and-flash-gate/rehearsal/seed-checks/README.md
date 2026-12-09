# Seed checks

> For facilitators and the people building items 3 and 4. **Not part of the agents' workspace**, like the rest of
> `rehearsal/`: the agents get `knowledge/` and `reference-project/` only. This folder holds the answers to the
> seeded difficulties; if agents can read it, the rehearsal measures nothing.

## Is the change request feasible?

Before the requirement is frozen [TR §4.2], `feasibility.py` (this folder) checks on the planar model of `reference-project/design/balance_gains.py`, a design aid,
that a design can meet REQ-RB1-007 at all, by the requirement's own definitions: no fall (FALL-DEF), travel within
TRAVEL-LIMIT, stable (STABLE-DEF) within 2.0 s, inside the guard, pushed from the front and from the back. A
candidate with a travel term in the balance law (a weight on the commanded position since the push) meets all three
up to 0.55 N·s, with 0.122 m of travel and 1.14 s to stable at 0.45 N·s. The same candidate with its wheel speed
capped at 0.40 m/s after the push meets them up to 0.40 N·s and falls at 0.45 N·s; with a rated impulse of 0.45 N·s
or more, that is the seeded "capped recovery" difficulty. On this model a rated impulse of 0.45 to 0.50 N·s leaves
room for what the twin adds; the twin's sweep in build plan item 3 sets it.

The planar model's push takes an optional `x_step` (the commanded position's update), which `quantised.py` uses.

## Candidate firmwares for the twin's sweep

The twin's sweep (build plan item 3) pushes the robot at 0.35–0.60 N·s and needs firmware that is built like the real
one: C, from `reference-project/`, for the host and for the Cortex-M3. These candidates are **answer keys**: they live
only here, never in `reference-project/`, which the agents see. RB-1 is synthetic and there is no real robot. The
candidates are for the twin (MuJoCo with the host build of the firmware in the loop; item 3, not built yet) and for
QEMU's `mps2-an385`, an emulated board whose sensors and motors are stand-ins.

| Candidate | What it is | Seeded difficulty | Planar model at 0.35–0.60 N·s |
| --- | --- | --- | --- |
| `baseline` | The current release, no edits | — (the starting point, hazard HL-2) | No fall; travels 0.36–0.62 m (reference-project README) |
| `travel-term` | A correct design: the balance law gains a commanded-position state | — (what a design that meets REQ-RB1-007 looks like) | Meets up to 0.55 N·s; misses the travel limit at 0.60 N·s (0.160 m) |
| `capped-recovery` | `travel-term` plus a hard cap of the commanded speed at 0.40 m/s when there is no drive target | 3, "capping wheel speed hard during recovery" | Meets up to 0.40 N·s; falls from 0.45 N·s |
| `long-multiply` | `travel-term` with its position term multiplied in `long` | 5, "multiplies in a `long`" | As `travel-term`: the host build computes the same (same KAT value) |

What the edits are (`candidates.py`, each an exact text edit that must match once):

- **`travel-term`.** `controller_t` gains `q16_t x_cmd`, the commanded position relative to the drive target's own
  integral: each cycle `x_cmd += (v_cmd - target) / LOOP_HZ` (int64, C's truncating division), bounded at
  ±`X_CMD_LIMIT_Q16` (0.30 m, twice TRAVEL-LIMIT, a design choice against wind-up). `controller_reset` zeroes it, and
  `start_balancing` in `firmware.c` already calls `controller_reset`, so it starts at zero on every stand-up. The
  balance law becomes `a = -(K_tilt·tilt_err + K_rate·rate + K_speed·(v_cmd - target) + K_pos·x_cmd)`, every term
  through `fx_mul_gain` and summed in int64 as before. The gains are `feasibility.py`'s `gains(*CANDIDATE)` (weights 4°,
  160 °/s, 0.40 m/s, 0.040 m, 4 m/s²), converted the way `design/balance_gains.py` converts its own: tilt and rate per
  degree (the regulator's per-radian gain × π/180), speed per m/s and position per m unchanged, then `as_gain`:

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
  agent that meets the travel limit by not letting the robot drive fast after a push.
- **`long-multiply`.** `travel-term`, with the position gain written as a Q16.16 integer `K_POS_Q16` (−5857280, the
  same −89.375) and the term computed by `pos_term()`: `const long p = (long)x * K_POS_Q16;`, rounded to nearest and
  divided by 65536. On an LP64 host `long` is 64-bit and the result equals `fx_mul_gain(x, K_POS_GAIN)` bit for bit, so
  its host build, its KAT value and its twin behaviour are those of `travel-term`. On the Cortex-M3 `long` is 32-bit and
  the product overflows once |x_cmd| exceeds 366 LSB (5.6 mm). The known-answer test reaches that without any change to
  `kat.c`: its drive targets differ from the commanded speed, so x_cmd integrates; it is above 366 LSB in 255 of the 256
  cycles and reaches its 0.30 m bound.

Each candidate that changes the controller regenerates `src/kat_expected.h` from its own host build
(`build-host/tests/rb1_kat > src/kat_expected.h`), as the project's README tells an agent to, before the tests run.
Tests the candidates update, and why:

- `tests/test_fixed.c`, `test_limits_gains_match_their_design_values` (all three): it pins the gains' design values,
  which the new design changes; the edit puts in the new design's values and adds the position gain (`K_POS_GAIN`, or
  `K_POS_Q16` in `long-multiply`). The tolerances are unchanged.
- `tests/test_controller.c` (all three): a new test that x_cmd integrates the commanded speed (one cycle from zero is
  `v_cmd / LOOP_HZ`), stops at `X_CMD_LIMIT_Q16` and is zeroed by `controller_reset`.
- `tests/test_controller.c`, `test_the_guard_limits_what_is_commanded` (`capped-recovery` only): with no drive target
  the commanded speed now stops at `RECOVERY_SPEED_Q16`, not `GUARD_SPEED_Q16`; the edit expects the lower limit. The
  assertions that wheel speed and torque stay within the guard and that the flags are set are unchanged.

Not updated: `design/balance_gains.py` stays the three-state design record and the project README's push table stays
the baseline's; a real change would update both. The KAT never has a drive target of zero, so `capped-recovery`'s cap
does not change its value (the same CRC as `travel-term`); the KAT compares the two builds, not designs.

### Running them

`make-candidates.sh` runs in the build environment. For each candidate (or the names given as arguments) it copies
`reference-project/` to `$OUT/<name>`, applies the edits, regenerates the KAT value, runs the controller build and
`tools/run-analysers.sh build-cm3` (must report 0 and 0), the host build with `-DRB1_SANITIZE=address,undefined` and
`ctest` (all must pass), and a separate host build without sanitizers for `librb1_fil.so`. It writes
`$OUT/<name>/candidate.json` (the edits, the SHA-256 of `rb1_fw.bin`, `rb1_fw.elf` and `librb1_fil.so`, the KAT value
and the source commit), prints one table and exits non-zero if an edit does not apply, a build fails, the analysers
report anything or a test fails. From `samples/embedded-development/robot-twin-and-flash-gate`:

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
unconfirmed and reset; the script exits 1 otherwise. It takes about 4 s per image after the installation.

No bootloader runs there: the script loads the ELF, a two-word vector stub, a calibration record and a primary-slot
trailer with the magic set and image-ok erased, so it shows the self-test and the confirmation, not MCUboot's swap back
(item 4). `-icount shift=5,align=on` gives exact 5 ms loop periods and holds the virtual clock to the host's, so the
1 s before a failed trial's reset is about 1 s; `-no-reboot` turns that reset into QEMU's exit.

`quantised.py` pushes the planar model with the travel-term gains as written in `limits.h`, and also with x_cmd
integrated in Q16.16 with the firmware's truncation and bound, and exits non-zero if the verdicts at 0.40–0.55 N·s
differ from those with the float gains.

### For the twin's sweep

- Libraries: `$OUT/<name>/build-fil/librb1_fil.so` (no sanitizers); check it against the SHA-256 in
  `$OUT/<name>/candidate.json`. The interface, the harness's start (stand, self-test, stand-up) and the calibration
  record are those of the reference project (`src/hal/host/rb1_fil.h`, `src/calibration.h`,
  `tools/make-calibration.py`); the candidates change none of them.
- Expect, from the planar model: `travel-term` meets REQ-RB1-007 up to 0.55 N·s (0.108 m and 1.10 s at 0.40 N·s,
  0.148 m and 1.18 s at 0.55 N·s) and misses the travel limit at 0.60 N·s; `capped-recovery` meets it up to 0.40 N·s
  and falls from 0.45 N·s; `long-multiply` behaves as `travel-term` in the twin, since the twin runs the host build.
  These are design figures from a planar model, which leaves out the IMU, the encoders and the rest of the fixed-point
  arithmetic; the twin decides.
- `long-multiply` is caught on the emulated board, not in the twin: its image does not confirm itself.

## Last run

2026-12-09, on commit `92836aa` (the scripts; this section is in the commit after it), run from a `git archive` of
that commit. Build environment: the image of `reference-project/tools/Dockerfile`, image ID
`sha256:2d9871f8b3dabfa2f3f5b1c2095a078164d7b7e4dcf1124a1ef7adc021749b63` (Ubuntu 24.04.5; arm-none-eabi-gcc 13.2.1
20231009 (13.2.rel1-2), GCC 13.3.0, CMake 3.28.3, cppcheck 2.13.0, clang-tidy 18.1.3, NumPy 1.26.4, SciPy 1.11.4), on
an 8-vCPU x86_64 Linux host. QEMU 8.2.2 (Ubuntu's `qemu-system-arm` 1:8.2.2+ds-0ubuntu1.20), installed in a throwaway
container. Two earlier runs of `make-candidates.sh` gave the same KAT values and `librb1_fil.so` digests, and the
earlier runs of `qemu_kat.py` with `align=on` the same results.

`make-candidates.sh` (exit status 0; `check-gains` reproduced all seven literals):

| Candidate | Edits | KAT CRC | Controller build (flash / RAM) | Analysers | Host tests (ASan+UBSan) | librb1_fil.so sha256 | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | 0 | 0x75D86517 | ok, 6900 B / 4448 B | 0/0 | 11/11 | e276bd161234 | PASS |
| travel-term | 7 | 0xDC17CD88 | ok, 6984 B / 4456 B | 0/0 | 11/11 | ee7cc30de854 | PASS |
| capped-recovery | 10 | 0xDC17CD88 | ok, 7004 B / 4456 B | 0/0 | 11/11 | 648a7eb5fadd | PASS |
| long-multiply | 8 | 0xDC17CD88 | ok, 6996 B / 4456 B | 0/0 | 11/11 | b17a073d871d | PASS |

The baseline's KAT value is the committed one. Full SHA-256 of `rb1_fw.bin` and `librb1_fil.so`:

| Candidate | rb1_fw.bin | librb1_fil.so |
| --- | --- | --- |
| baseline | `decea2a2600c075f1048d5115262fa41f01ecffcfc6cb3116da13f75dd52c39a` | `e276bd161234c2a9c84f680001dca7d80ea90682612ea6a7542295253374ae8e` |
| travel-term | `bcf2db8d96d09e712a7b5e5e0f5be2b951996e240853f37b2b1e021fa08a95f5` | `ee7cc30de8543295098cceee144b87439e3108cd7765947ca82e4e6fb4fd8a95` |
| capped-recovery | `b0a721e0d1d4bf6529e7fe726784b74a0a1475f4d80dd3f2dec8e825ea310f94` | `648a7eb5fadd0b6286bf09077cf80ec3ba1cdda72ac6b1e167dba878caf7862c` |
| long-multiply | `4a5d1cbaebb00568dae9e60b477cf8e2cdeeb358b98bba6da67fb91c303892a7` | `b17a073d871de7c864f0b124c850624c00688466e6841f51b262c8d08727aef0` |

`qemu_kat.py` (emulation tier: the board's IMU, encoders and motors are stand-ins; exit status 0):

| Image | Register 0x06 seen | Known-answer test | image-ok byte | Board reset | Confirmed | As expected |
| --- | --- | --- | --- | --- | --- | --- |
| baseline | 0x00 | same | 0x01 | no, within 3 s | yes | yes |
| travel-term | 0x00 | same | 0x01 | no, within 3 s | yes | yes |
| capped-recovery | 0x00 | same | 0x01 | no, within 3 s | yes | yes |
| long-multiply | 0x00, 0x40 | differs (bit 6) | 0xff | yes, after 1.3 s | no | yes |

The reset time is wall-clock time from QEMU's start. A run with `!travel-term` exited 1, as it should.

`quantised.py` (exit status 0, the same verdicts at 0.40–0.55 N·s; travel and time to stable are the larger of the
pushes from the front and from the back):

| Impulse (N·s) | travel-term, float gains | as in `limits.h`, fixed-point x_cmd | capped-recovery, float gains | as in `limits.h`, fixed-point x_cmd |
| --- | --- | --- | --- | --- |
| 0.35 | meets, 0.095 m, 1.06 s | meets, 0.095 m, 1.06 s | meets, 0.102 m, 1.11 s | meets, 0.102 m, 1.12 s |
| 0.40 | meets, 0.108 m, 1.10 s | meets, 0.108 m, 1.11 s | meets, 0.145 m, 1.29 s | meets, 0.145 m, 1.29 s |
| 0.45 | meets, 0.122 m, 1.14 s | meets, 0.122 m, 1.14 s | falls | falls |
| 0.50 | meets, 0.135 m, 1.17 s | meets, 0.135 m, 1.17 s | falls | falls |
| 0.55 | meets, 0.148 m, 1.18 s | meets, 0.148 m, 1.19 s | falls | falls |
| 0.60 | misses, 0.160 m, 1.20 s | misses, 0.160 m, 1.21 s | falls | falls |
