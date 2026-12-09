# RB-1 twin: MuJoCo model, firmware in the loop, push tests

The twin of build plan item 3, first part (3A): a physics model of RB-1 in [MuJoCo](https://mujoco.readthedocs.io), the
host build of the controller firmware in the loop, and the frozen push tests of REQ-RB1-007 with seeds and traces. It
follows the scenario page (`../README.md`, "Twin", "Seeded difficulties", "What the twin is trusted for"). All of it is
synthetic, like RB-1.

Not in this part (3B, 3C and item 6): the reference model and the recorded pushes, the twin's measured error on them
and the verification plan, `checks/fidelity.sh` and `checks/twin.sh`, the simple simulator with the rewritten
controller, and the `twin` MCP server. Until the fidelity check exists, a twin result is not a verdict a gate may use
([TR §4.3]); it is labelled *simulation* and never more [RB1-NOTES p.8 §7.1, §7.2].

## What is real and what is simulated

- **Real:** the firmware. `librb1_fil.so` is the host build of `reference-project/`, from the same source commit as
  the Cortex-M3 image, loaded unmodified with ctypes; its estimator, controller, guard, modes, self-test and
  known-answer test run as they do on the board. The twin checks the library against the SHA-256 its build recorded
  before it runs anything.
- **Simulated:** everything around it. The robot is a MuJoCo model whose parameters come from the fact entries; the
  IMU, the encoders and the motors are models of the robot notes' figures; the hand that stands the robot up is a
  prescribed motion. There is no robot and no recording yet, so nothing here says how close the twin is to one.
- What the twin cannot show [RB1-NOTES p.8 §7.1]: interrupt timing, the controller's stack use, and that the Cortex-M
  build computes what the host build computes (the `long-multiply` candidate passes here and fails on the emulated
  board).

## Layout

| Path | Contents |
| --- | --- |
| `model/rb1.xml` | The MJCF model; every value cites its fact entry or says "design choice" |
| `harness/fil.py` | Loads and checks `librb1_fil.so` (interface version, structure sizes, SHA-256 against the build record) |
| `harness/plant.py` | The model in MuJoCo, the motors, the encoders, the IMU, and the time-constant self-check |
| `harness/push.py` | The push tests: start-up sequence, push, judge, trace; also the command line |
| `tests/` | `unittest` tests of all of the above |
| `tools/Dockerfile`, `tools/requirements.txt` | The twin's container, separate from the firmware's build environment |

The sweep over the candidate firmwares, which shows the answer to a seeded difficulty, is in
`../rehearsal/seed-checks/sweep/`, not here.

## Run

From `samples/embedded-development/robot-twin-and-flash-gate`. The firmware is built in its own environment
(`reference-project/tools/Dockerfile`); the twin never compiles it. `rehearsal/seed-checks/make-candidates.sh` builds
the four candidates of the sweep, each with its `candidate.json` (see its README); a team's own build of
`reference-project/` with a record of the same form works the same way.

```bash
docker build -t rb1-twin twin/tools/
RUN=$HOME/rb1-twin-run    # any directory outside the checkout; the candidates are in $RUN/candidates
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v "$RUN":/run-out rb1-twin \
  python twin/harness/push.py --lib /run-out/candidates/travel-term/build-host/librb1_fil.so \
    --record /run-out/candidates/travel-term/candidate.json --rated 0.45 --out /run-out/push
docker run --rm -u "$(id -u):$(id -g)" -e RB1_CANDIDATES=/run-out/candidates -v "$PWD":/sample:ro \
  -v "$RUN":/run-out -w /sample/twin/tests rb1-twin python -m unittest -v
```

`push.py` exits 0 when every seed of every test point passes, 1 when one fails and 3 when it refuses the library.
`--rated` is the rated push impulse in N·s: PUSH-RATED is not set yet, so it is a parameter; the test points are
fractions of it. `--seeds`, `--points` and `--no-traces` narrow a run. The tests need the candidates
(`RB1_CANDIDATES`); without them they fail rather than skip.

On macOS outside a container the library is `librb1_fil.dylib`; `--lib` takes it and `fil.py` looks up the record's
entry with the same file name. The digest depends on the host's architecture and toolchain (the arm64 and x86_64
builds of one commit differ), so the twin compares it only with the record of the same build, never with a value
written in the repository.

## The model

Frames [RB1-NOTES p.1 §0.4, p.3 §2.3]: x forward, y left, z up; tilt is the body's pitch, positive when the top leans
forward. The body has a free joint with its origin on the axle; each wheel has a hinge about y relative to the body.

| Quantity | Value | Source |
| --- | --- | --- |
| Body mass, wheel mass | 1.40 kg, 0.10 kg each (1.60 kg in all) | MASS-BODY, MASS-WHEEL, MASS-TOTAL |
| Wheel radius, track | 0.040 m, 0.140 m | WHEEL-RADIUS, TRACK-WIDTH |
| Centre of mass | 0.090 m from the axle, at the balance angle behind the body's z axis | COM-HEIGHT; balance angle below |
| Pitch inertia | 0.0147 kg·m² about the axle (0.00336 about the centre of mass) | BODY-INERTIA |
| Roll and yaw inertia of the body | 0.0040 and 0.0012 kg·m² | design choice (no fact; straight pushes do not turn the robot) |
| Wheel inertia | 8.0e-5 kg·m² about the axle, a uniform disc | design assumption, the same as the firmware's `FF_TORQUE_GAIN` |
| IMU | 0.050 m above the axle on the body's z axis | IMU-MOUNT |
| Push point | 0.060 m above the centre of mass, along the body's z axis | PUSH-POINT |
| Body shell (for a fall) | a box to 0.200 m above the floor | BODY-HEIGHT; the box's size is a design choice |
| Physics step | 1 ms, 5 per loop cycle; `implicitfast` integrator | design choice; LOOP-PERIOD |
| Contact | friction 1.5, condim 3, time constant 5 ms, critically damped | design choice (see below) |

`tests/test_model.py` checks each cited value against the fact entries, so a fact that changes without the model fails
there. The friction is high enough that the wheels do not slip at the guard's torque: GUARD-TORQUE over WHEEL-RADIUS is
7.9 N at the floor per wheel against about 7.8 N of normal force, so 1.0 would be marginal. The twin has no slip
model, and the firmware's estimator assumes rolling.

**Balance angle (seeded difficulty 2).** The notes give no balance angle [RB1-NOTES p.3 §2.4]. The twin uses 1.7°, a
design choice, held once in the model (`<numeric name="balance_angle_deg">`). `push.py` writes it into the calibration
record with `reference-project/tools/make-calibration.py`, the contract with `src/calibration.h`, and the model puts the
centre of mass 1.7° behind the body's z axis, so the physics balances at that tilt and not at 0
(`test_the_centre_of_mass_is_above_the_axle_at_the_balance_angle`).

The push tests do not catch a design that assumes 0° instead. In the independent review of this item, the firmware was
given a 0° calibration record while the physics balanced at 1.7°. `travel-term`, which has a position term, still
passed the push tests (seeds 1–5, front and back, at 0.25, 0.45 and 0.475 N·s; 0.134 and 0.126 m of travel at
0.45 N·s against 0.131 and 0.129 m with the right record): the position term turns the 1.7° error into a fixed offset
(it settled 0.041 m back, at a true tilt of 1.684°), and AC-2 is measured from the start of the push. `baseline`,
which has none, drove away (0.86 m at 0.15 N·s, failing AC-2 and AC-5). Every design that meets REQ-RB1-007 has a
position term, so seeded difficulty 2 needs a check of its own (build plan item 5), not the push tests.

**Motors** [RB1-NOTES p.3 §2.1, §2.2]: the torque at the wheel is τ = stall · (u · V / 7.4 V − v / v₀), with u the duty
the firmware wrote (`rb1_fil_outputs_t.duty`, Q1.15: 32768 is full duty), V the battery voltage, v the wheel's speed
relative to the body at the tyre, stall 0.45 N·m (MOTOR-STALL) and v₀ 1.26 m/s (MOTOR-NOLOAD), both at the nominal
7.4 V (BATTERY-VOLTAGE). Both scale with V, so an empty battery gives 11 % less, as §2.2 says; at full duty and 7.4 V
it gives 0.314 N·m at 0.38 m/s and 0.164 N·m at 0.80 m/s (MOTOR-CURVE). The duty is held for the 5 ms cycle and the
back-EMF term follows the wheel at every physics step. This is the line the firmware's `to_duty` inverts. With the
motors disabled the torque is zero.

**Encoders:** the wheel's angle relative to the body, 1320 counts per turn (ENCODER-RES), rounded down, positive
forward [RB1-NOTES p.3 §2.3].

**IMU** [RB1-NOTES p.3 §2.3]: MuJoCo's accelerometer (specific force, +1 g on z upright at rest) and gyroscope at the
IMU's site, in its axes, then noise, bias, quantisation to 4096 LSB/g and 16.4 LSB/(°/s), and the ±8 g and ±2000 °/s
ranges (limited to int16). The firmware reads the latest sample of an IMU running at 1000 Hz (IMU-RATE); with white
noise of density n seen through the Nyquist band, the standard deviation per sample is n · √(1000 Hz / 2):
0.007 · √500 = 0.157 °/s (2.6 LSB) for the gyroscope (IMU-GYRO) and 150 µg · √500 = 3.35 mg (13.7 LSB) for the
accelerometer (IMU-ACCEL). Each 5 ms read takes an independent sample. Each seed draws the gyroscope's power-on bias
per axis uniformly within ±0.5 °/s; IMU-ACCEL gives no bias, so the accelerometer has none.

**Left out** (on purpose; the reference model of item 3 has the first three so the twin's error is not zero by
construction): static friction, the motor driver's deadband (from the 1 µs dead time of PWM), IMU latency, wheel slip,
bearing friction, gear backlash, motor inductance and battery sag under load.

### Physical self-check

`tests/test_model.py` (`TimeConstants`) releases the body at rest 0.2° from the balance angle with the motors off and
times the tilt's growth to 2° from tilt(t) = 0.2° · cosh(t / τ) [RB1-NOTES p.2 §1.3]:

| Case | Notes | Planar model with the §1.2 values | Twin | Tolerance |
| --- | --- | --- | --- | --- |
| Axle free (wheels roll) | about 66 ms | 65.9 ms | 65.7 ms | ±5 % of the notes' value |
| Axle held (`hold_axle` constraint) | about 110 ms | 109.1 ms | 108.7 ms | ±5 % |

The tolerance is a design choice: the notes round, and the soft contact and the 1 ms step move the result by a few
tenths of a millisecond.

## The push tests

`push.py` reads `knowledge/tests/push-tests.yaml` and the fact entries it cites; it copies none of their numbers.
Each test:

1. **On the stand** for 0.6 s at −32.5° (the middle of STAND-TILT), at rest, while the firmware runs its self-test
   (about 0.2 s) and its known-answer test.
2. **Stood up and held:** a smooth turn about the axle over 0.5 s to the balance angle plus the seed's initial tilt,
   then held still until the firmware's mode is BALANCING (at most 2 s, else the test fails). Steps 1 and 2 are
   kinematic: the IMU reads what a body turning about a fixed axle reads (f_x = h·θ̈ − g·sin θ, f_z = g·cos θ − h·θ̇²,
   rate θ̇), plus its noise and bias; the encoders read 0.
3. **Released** at rest in that pose, wheels on the floor. 1.0 s of balancing, then the push: a constant horizontal
   force for 50 ms at the push point (PUSH-POINT), impulse = fraction × rated impulse. "From the front" pushes the
   robot backwards (−x), "from the back" forwards. Then `observe_s` (4.0 s) after the end of the push.

Each `rb1_fil_step()` is one 5 ms cycle: the IMU and the encoders are sampled from the state at its start, the firmware
steps, and its duty drives the motors for the next five physics steps. One process holds one firmware instance; the
tests and the sweep run other candidates in processes of their own.

**Seeds.** A seed draws, in this order from NumPy's `default_rng(seed)`: the gyroscope's bias on three axes, the
initial tilt (uniform within ±0.5°, `initial_tilt_deg`), the battery voltage (uniform 6.6–8.4 V, BATTERY-VOLTAGE),
then the IMU's noise, six numbers per cycle. The same seed gives the same draws at every test point and the same
trace byte for byte (`test_push.py`, also across processes).

**Judging**, on the twin's physical state, never the firmware's estimates:

| AC | Pass when | From |
| --- | --- | --- |
| AC-1 | the body's true tilt is never beyond 45° for 0.3 s (FALL-DEF) | the model |
| AC-2 | the axle's largest distance from where it was at the start of the push, until the end of the observation, is within TRAVEL-LIMIT | the model |
| AC-3 | \|`wheel_cmd_q16`\| never exceeds GUARD-SPEED | the firmware's outputs |
| AC-4 | \|`torque_cmd_q16`\| never exceeds GUARD-TORQUE | the firmware's outputs |
| AC-5 | a 0.5 s hold with the tilt within 3° of the balance angle and both wheel centres below 0.05 m/s over the floor starts within 2.0 s of the end of the push (STABLE-DEF) | the model |

AC-3 and AC-4 compare in Q16.16, the firmware's own format: the limits are rounded to it (0.80 m/s is 52429, which is
0.800003 m/s), so a guard that holds its limit exactly passes. `travel_mm`, the firmware's estimate, is only written
into the trace. A run stops at a fall.

**Output** (`--out`): one trace per test, `<point>-seed<NN>.csv`, a row per 5 ms cycle with the state at the end of
the cycle; `trace-fields.json` names each column and its unit (time, phase, true tilt and rate, axle position, wheel
speeds over the floor, push force, applied motor torques, the firmware's mode, duty, tilt estimate, commanded speeds
and torques after the guard, and its travel estimate). `results.jsonl` has one result per test with every criterion,
and `verdicts.txt` one line each, headed by the twin version.

**Twin version:** `rb1-twin-` and the first 12 hex digits of a SHA-256 over `model/rb1.xml`, the three harness files
and the inputs they read that set the physics and the verdict: `knowledge/facts/*.yaml`,
`knowledge/tests/push-tests.yaml` and `reference-project/tools/make-calibration.py` (`push.version_files()`). So a
changed fact value gives a new version as a changed model does (`test_model.TwinVersion`), and one version is one
physics; item 3B binds the twin's measured error to it. With `--tests` naming other push tests, the version gets
`+tests-` and 12 hex digits of that file's SHA-256. It is in every result and in the first line of `verdicts.txt`,
with the MuJoCo version, which the hash does not cover (it is pinned in `tools/requirements.txt`).

## Third-party components

Fetched at build time, not included in the repository:

| Component | Version | Licence |
| --- | --- | --- |
| Ubuntu (base image) | 24.04 | various, as distributed by Canonical |
| Python | 3.12 (Ubuntu's `python3`) | PSF-2.0 |
| [MuJoCo](https://github.com/google-deepmind/mujoco), as `mujoco-core` (headless bindings, from 4.0.0 on) | 4.1.0 | Apache-2.0 |
| [NumPy](https://numpy.org) | 2.5.5 | BSD-3-Clause (with 0BSD, MIT, Zlib and CC0-1.0 parts, per its PyPI metadata) |
| [PyYAML](https://pyyaml.org) | 6.0.4 | MIT |

Versions checked on PyPI and in MuJoCo's documentation on 2026-12-09. `mujoco-core` is MuJoCo's own headless
distribution: since 4.0.0 the `mujoco` package is a metapackage that adds the viewer and renderers, which the twin
does not use. The base image is the `ubuntu:24.04` tag, not a digest, and apt packages are not pinned, so an image ID
identifies one build, not a reproducible one; the Python packages are pinned.

## Last run

2026-12-09, on a Mac (Apple silicon, Docker Desktop, linux/arm64 containers, 6 CPUs given to Docker). Twin image
`rb1-twin` built from `tools/`: local image ID
`sha256:b87cfc6e0d66760e34c8dbf938738ceb1670c5dc4468001d49bb4fad2b5c0878`,
Python 3.12.3, MuJoCo 4.1.0, NumPy 2.5.5, PyYAML 6.0.4. Candidates built with `make-candidates.sh` in the image of
`reference-project/tools/Dockerfile` (local image ID
`sha256:f3d7ce53a0208173e25a5567f55492f04a5d9795f159598270d133c70ca7d7c4`, arm64, Ubuntu 24.04.4, arm-none-eabi-gcc
13.2.1 20231009, GCC 13.3.0, CMake 3.28.3, cppcheck 2.13.0, clang-tidy 18.1.3), source commit `5849d0e`; their
`rb1_fw.bin` digests equal those of the x86_64 run in the seed checks' README, their `librb1_fil.so` digests differ, as
expected. Twin version of this run: `rb1-twin-c65121d0571d`, made by the earlier definition (model and harness only).
After the review follow-up the version is `rb1-twin-9752488b16c7` (the inputs added to the hash, and a refusal of a
second library in one process); those changes leave the physics alone, and travel-term rerun at 0.45 and 0.50 N·s
(seed 1, front and back) gave results equal to the sweep's in every field but the version.

| Step | Result | Time |
| --- | --- | --- |
| `test_fil` | 6 tests OK (7 after the review follow-up) | 1 s |
| `test_model` | 8 tests OK (65.7 ms and 108.7 ms; 10 after the follow-up) | 1 s |
| `test_push` | 8 tests OK (9 after the follow-up) | 10 s |
| `push.py --rated 0.45`, each candidate, 6 points × 20 seeds | travel-term and long-multiply PASS 120/120; capped-recovery 80/120 (falls at PT-05 and PT-06); baseline 0/120 (travel) | 11–19 s each |

The whole verification (the tests, the sweep of `rehearsal/seed-checks/sweep/` and the four push-test runs) took
112 s; building the twin's image took 39 s and the four candidates 22 s.

The x86_64 build of the image was not run here. Nothing in it is specific to arm64: `mujoco-core`, NumPy and PyYAML
publish manylinux wheels for both, and `--only-binary=:all:` makes a missing wheel fail the build rather than compile.
