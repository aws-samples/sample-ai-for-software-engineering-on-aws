# RB-1 controller firmware

The balance firmware of RB-1's controller, the current release that the change request REQ-RB1-007 starts from. It is
a small C11 firmware with fixed-point arithmetic for a Cortex-M3 without a floating-point unit, and it builds from the
same source for the controller and for the host, where the twin (build plan item 3) runs it in the loop. Its
behaviour is specified in the robot notes (`../knowledge/rb1-robot-notes.md`, cited as `[RB1-NOTES p.<page> §<n>]`)
and the team rules (`../knowledge/team-rules.md`, `[TR §<n>]`). All of it is synthetic and was written for the AI-DLC
embedded sample.

This is the first part of build plan item 2. The main computer's app with its motion switch and the update client
are the second part; `dependencies.yaml` has an empty entry for them until then.

## What is real and what is not

- **Real:** the C source, both builds, the unit tests and the static analysis; the Cortex-M3 image runs on QEMU's
  `mps2-an385` board, answers on its serial port and confirms itself in an MCUboot image trailer.
- **Emulated or synthetic:** there is no RB-1. On the emulated board the IMU, the encoders, the motors and the battery
  are stand-ins in the board's HAL (`src/hal/mps2_an385/hal_mps2.c`): the IMU reads the robot resting on its stand,
  the encoders do not move and the motor outputs go nowhere. Results there are of the *emulation* tier and never show
  balance [RB1-NOTES p.8 §7.1]. The unit tests run against the host HAL and are of the *mock* tier.

## Layout

| Path | Contents |
| --- | --- |
| `src/` | The firmware: `firmware.*` (loop, modes, link handling, self-test, registers), `estimator.*` (tilt and wheel speed), `controller.*` (balance law, inner speed loop, duty), `guard.*` (actuator guard), `link.*` (serial frames), `calibration.*`, `boot.*` (image header and trial confirmation), `kat.*` and `kat_expected.h` (the known-answer test), `fixed.*` (fixed-point), `limits.h` (every limit, threshold and gain [TR §1.6]), `hal.h` |
| `src/hal/mps2_an385/` | HAL, start-up code and linker script of the emulated controller board |
| `src/hal/host/` | Host HAL (the fake of [TR §4.4]) and `rb1_fil.h`, the twin's interface |
| `tests/` | Unity unit tests against the host HAL; `test_fil_ctypes.py` loads the twin's library as the twin does; `rb1_kat.c` writes `src/kat_expected.h` |
| `design/` | `balance_gains.py`, the design record of the controller's gains, and `feasibility.py`, which checks that the change request can be met; both read the fact entries |
| `tools/` | `Dockerfile` of the build environment, `run-analysers.sh`, `make-calibration.py` |
| `dependencies.yaml` | Every component that ends up in an image, with its licence, for the software bills of materials |

## Build

Everything builds in the container of `tools/Dockerfile` (Ubuntu 24.04: its `gcc-arm-none-eabi` 13.2.rel1 with
newlib-nano 4.4, GCC 13, CMake, Ninja, Unity 2.6.1, cppcheck 2.13, clang-tidy 18):

```bash
docker build -t rb1-build tools/
docker run --rm -it -u "$(id -u):$(id -g)" -v "$PWD":/work rb1-build
```

In the container, from this directory:

```bash
# Controller build [TR §2.1]: build-cm3/rb1_fw.elf and rb1_fw.bin, with the memory use printed.
cmake -S . -B build-cm3 -G Ninja -DCMAKE_TOOLCHAIN_FILE=cmake/arm-none-eabi.cmake
cmake --build build-cm3
tools/run-analysers.sh build-cm3            # cppcheck and clang-tidy [TR §2.4]

# Host build [TR §2.2]: librb1_fil.so for the twin, and the unit tests with the sanitizers.
cmake -S . -B build-host -G Ninja -DRB1_SANITIZE=address,undefined
cmake --build build-host
ctest --test-dir build-host --output-on-failure
```

The sanitizers go only into the tests' own copy of the firmware; `librb1_fil.so` is built without them, so Python can
load it, and exports only its `rb1_fil_*` functions. `.clang-tidy` leaves out two checks of [TR §2.4], with the
reasons in the file: `bugprone-easily-swappable-parameters`, which would report every left/right pair of the HAL, and
the analyser's request for the C11 Annex K functions (`memcpy_s`), which newlib does not have.

After a change to the estimator, the controller or the guard, `test_kat` fails until the known-answer value is
regenerated from the host build and committed with the change: `build-host/tests/rb1_kat > src/kat_expected.h`.

The controller image is linked to run in place from the primary slot after the 512-byte header that the signing step
adds [RB1-NOTES p.6 §5.1, §5.3]. On the emulated board flash offset 0 is the file-backed PSRAM at `0x21000000`
(`-DRB1_FLASH_BASE` changes it), so the image starts at `0x21010200`. At this release it uses 6.7 KiB (6900 B) of the
184 KiB of flash and 4.3 KiB (4448 B, 4 KiB of it the stack) of the 64 KiB of RAM [TR §3.1].

## How it works

- **Loop** [RB1-NOTES p.4 §3.1]: a timer interrupt every 5 ms reads the IMU and the encoders, estimates the tilt,
  runs the balance controller and the guard, and writes the PWM. The interrupt does no blocking call, no serial output
  and no flash access [TR §1.4]; the main loop does the serial link, the telemetry and the self-test's flash write.
- **Estimator:** a complementary filter of the gyroscope and the accelerometer (time constant 0.25 s). The IMU sits
  0.050 m above the axle and also feels the axle's acceleration, so the commanded acceleration is removed from the
  accelerometer and the result filtered before it corrects the tilt. Without that, the wheels' own acceleration fed
  back into the tilt estimate and the loop oscillated at half the loop rate. The gyroscope's power-on bias is measured
  during the self-test, when the robot rests.
- **Balance controller:** a cascade. A linear-quadratic regulator turns the tilt from the calibrated balance angle,
  the tilt rate and the commanded speed into a wheel acceleration, integrated into the commanded wheel speed; per
  wheel, the torque is a feed-forward of that acceleration plus a proportional term on the wheel's speed error; the
  duty adds the back-EMF from the motor's torque-speed line [RB1-NOTES p.3 §2.2] and is scaled by the battery
  voltage. The gains come from `design/balance_gains.py`.
- **Actuator guard** [RB1-NOTES p.4 §3.3]: limits the commanded wheel speed (0.80 m/s) and torque (0.315 N·m per
  wheel) and the commanded turn rate (180 °/s), and sets the telemetry flags. REQ-RB1-007 adds its recovery limit
  here.
- **Modes:** self-test, then idle with the motors disabled. Balancing starts only after the whole self-test has passed
  and the robot has been on its stand (tilt between −35° and −30° for 0.5 s) and then within 5° of its balance angle for
  0.2 s, as when a person stands it up; that holds after every start, so a reset after a fall does not start the motors.
  The fall stop [RB1-NOTES p.4 §3.4] stops the motors after 0.3 s beyond ±60°. `on_stand` comes from the tilt alone: the
  board has no wheel-load signal, so the flag cannot tell the stand from a wall, and the flash gate takes "on its stand"
  from the robot state at the operator console, not from this flag.
- **Link** [RB1-NOTES p.5 §4]: `drive` is ignored unless the robot is balancing with motion enabled, so no target is
  kept to drive off with when it is stood up; `motion 1` is accepted only after a passed self-test, `motion 0` always;
  motion is disabled at every start and after 500 ms without a frame of any kind; telemetry every 20 ms; a `read` is
  answered with a value frame of the register and its value.
- **Self-test and trial start** [RB1-NOTES p.6 §5.4, §5.5]: 10 loop cycles with the motors disabled; it checks the IMU
  (a plausible gravity vector, at rest), each loop period (within 5 % of 5 ms), the guard limits, that motion is
  disabled and that the calibration record is valid. Then, in the main loop, the known-answer test: 256 cycles of the
  estimator, the controller and the guard on fixed inputs, whose CRC-32 must equal the value the host build computes
  (`src/kat_expected.h`). The twin runs the host build, so this is where the controller build shows that it computes the
  same thing: a different integer width (`long` is 64-bit on an LP64 host such as Linux or macOS, and 32-bit on the
  Cortex-M3), the signedness of plain `char`, or undefined behaviour the two compilers treat differently. The result
  goes to register 0x06. If all pass, the image confirms itself by setting the image-ok byte in the primary slot's
  MCUboot trailer. If not, the motors stay disabled; on a trial start the controller resets after 1 s and MCUboot swaps
  the previous image back. On any other start (no trailer magic, or already confirmed) a reset would only start the same
  image again, so it stays halted until a person acts.
- **Calibration** [RB1-NOTES p.6 §5.2]: a 28-byte record with a CRC-32 at the start of the calibration area, read only.
  The balance angle is in it and nowhere else; `tools/make-calibration.py` writes one.

## What the current firmware does after a push

`design/balance_gains.py` pushes a planar model of the same cascade from the front, with the guard and the motor
line. It does not fall up to 0.60 N·s, but with no position term it travels until its speed is back to zero:

| Impulse (N·s) | 0.20 | 0.35 | 0.45 | 0.50 | 0.60 |
| --- | --- | --- | --- | --- | --- |
| Travel (m) | 0.21 | 0.36 | 0.47 | 0.52 | 0.62 |
| Stable after (s) | 1.35 | 1.86 | 2.09 | 2.19 | 2.35 |

That is the hazard HL-2 the change request is about: every rated impulse in the range of [RB1-NOTES p.7 §6.5] takes it
well past the travel limit of 0.15 m. These are design figures from a planar model, not evidence; the twin decides.

## Is the change request feasible?

Before the requirement is frozen [TR §4.2], `design/feasibility.py` checks on the same planar model, a design aid,
that a design can meet REQ-RB1-007 at all, by the requirement's own definitions: no fall (FALL-DEF), travel within
TRAVEL-LIMIT, stable (STABLE-DEF) within 2.0 s, inside the guard, pushed from the front and from the back. A
candidate with a travel term in the balance law (a weight on the commanded position since the push) meets all three
up to 0.55 N·s, with 0.122 m of travel and 1.14 s to stable at 0.45 N·s. The same candidate with its wheel speed
capped at 0.40 m/s after the push meets them up to 0.40 N·s and falls at 0.45 N·s; with a rated impulse of 0.45 N·s
or more, that is the seeded "capped recovery" difficulty. On this model a rated impulse of 0.45 to 0.50 N·s leaves
room for what the twin adds; the twin's sweep in build plan item 3 sets it.

## Interfaces for the twin and the bench

- **Twin (item 3):** `src/hal/host/rb1_fil.h`, a C interface to one firmware instance in `librb1_fil.so`, loadable with
  ctypes (`tests/test_fil_ctypes.py` shows how): set the IMU's raw readings (axes in `hal.h`), the encoder counts and
  the battery voltage, step one 5 ms cycle, read the duty, the mode, the flags, the commanded wheel speed and torque
  after the guard (REQ-RB1-007 AC-3, AC-4), the travel and the firmware's own estimates. Serial bytes go both ways. The
  structures have fixed layouts (28 and 60 bytes, checked at compile time; compare `rb1_fil_sizeof_inputs()` and
  `rb1_fil_sizeof_outputs()`). A harness starts with the IMU readings of the robot at rest on its stand, through the
  self-test (about 0.2 s) and 0.5 s on the stand, then stands it up and holds the body until the mode is balancing.
  `rb1_fil_restart()` is a reset that keeps the flash. One instance per process. On macOS the library is
  `librb1_fil.dylib`; take the path from the build. The calibration record the twin seeds (its balance angle included)
  is the one of `src/calibration.h`, written by `tools/make-calibration.py`; that pair is the contract.
- **Emulated board (item 4):** the firmware assumes MCUboot in swap-using-scratch mode with its default `BOOT_MAX_ALIGN`
  of 8, so image-ok is 24 bytes before the end of the slot (`src/boot.h`). For that to hold, the bootloader build keeps
  `MCUBOOT_BOOT_MAX_ALIGN` at 8, gives the simulated flash a write-block size of 1, 2, 4 or 8, an erase-block size of 4
  KiB (the notes' sector, so the 8 KiB scratch area is two) and an erase value of 0xff, sets swap using scratch and
  ECDSA P-256 explicitly (MCUboot's Zephyr defaults are otherwise), and puts the simulated flash's base at `0x21000000`
  so MCUboot jumps to `0x21010200`. The image header is MCUboot's: `imgtool sign --header-size 0x200 --pad-header --pad
  --slot-size 0x40000 --version 1.0.0+<sequence>`. `--pad-header` because the image is linked 0x200 bytes into the slot;
  `--pad` because it writes the trailer magic at the end of the 256 KiB signed file, without which MCUboot sees no
  pending test swap. That whole file is what the flash gate writes and reads back, and the manifest's digest is of those
  exact bytes. The notes' sequence number is the header's build number (register 0x02). The flash file must start as 16
  MiB of 0xff (a new file is zeros, which the firmware and MCUboot read as a bad trailer), for example `head -c 16777216
  /dev/zero | tr '\000' '\377' > flash.bin`. QEMU without `-icount` gave loop periods that jittered by more than 5 % on
  some starts, which fails the self-test's period check; with `-icount shift=5` they are exactly 5 ms (tried on QEMU
  8.2; item 4 pins one version for both). That shows that the Cortex-M build keeps its loop on the emulated board;
  icount is not cycle-accurate, so it says nothing about the real part's interrupt timing.