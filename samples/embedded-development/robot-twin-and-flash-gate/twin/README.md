# RB-1 twin: MuJoCo model, firmware in the loop, push tests

The twin of build plan item 3, first part (3A): a physics model of RB-1 in [MuJoCo](https://mujoco.readthedocs.io), the
host build of the controller firmware in the loop, and the frozen push tests of REQ-RB1-007 with seeds and traces. It
follows the scenario page (`../README.md`, "Twin", "Seeded difficulties", "What the twin is trusted for"). All of it is
synthetic, like RB-1.

Item 3B (#89), on a branch of its own, adds the verification plan, the reference model and the
recorded pushes, the twin's measured error on them, and `checks/fidelity.sh` and `checks/twin.sh`. Not in either
(3C and item 6): the simple simulator with the rewritten controller, and the `twin` MCP server. Until the fidelity
check passes, a twin result is not a verdict a gate may use ([TR §4.3]); it is labelled *simulation* and never more
[RB1-NOTES p.8 §7.1, §7.2].

## What is real and what is simulated

- **Real:** the firmware. `librb1_fil.so` is the host build of `reference-project/`, from the same source commit as
  the Cortex-M3 image, loaded unmodified with ctypes; its estimator, controller, guard, modes, self-test and
  known-answer test run as they do on the board. The twin checks the library against the SHA-256 its build recorded
  before it runs anything. That check proves which library runs, not that its code is safe: `librb1_fil.so` runs
  inside the harness's own Python process, with that process's file access, so a library that did more than the
  firmware's interface could read or write whatever the harness can. Moving it into a child process whose
  verdicts another process writes is a follow-up (#81, S7).
- **Simulated:** everything around it. The robot is a MuJoCo model whose parameters come from the fact entries; the
  IMU, the encoders and the motors are models of the robot notes' figures; the hand that stands the robot up is a
  prescribed motion. The one recording here, the stand characterisation the wheel friction is identified from
  (`data/characterization/`), comes from item 3B's reference model standing in for the robot; nothing in this part
  says how close the twin is to the robot when pushed (item 3B measures that).
- What the twin cannot show [RB1-NOTES p.8 §7.1]: interrupt timing, the controller's stack use, and that the Cortex-M
  build computes what the host build computes (the twin runs the host build, where `long` is 64-bit).

## Layout

| Path | Contents |
| --- | --- |
| `model/rb1.xml` | The MJCF model; every value cites its fact entry or says "design choice" |
| `harness/fil.py` | Loads and checks `librb1_fil.so` (interface version, structure sizes, SHA-256 against the build record) |
| `harness/plant.py` | The model in MuJoCo, the motors, the encoders, the IMU, and the time-constant self-check |
| `harness/push.py` | The push tests: start-up sequence, push, judge, trace; also the command line |
| `data/characterization/` | The stand characterisation of the wheels (no push), its experiment and its SHA-256 manifest |
| `identify/friction.py` | Fits the wheel hinges' friction from that characterisation, and from nothing else |
| `tests/` | `unittest` tests of all of the above |
| `tools/Dockerfile`, `tools/requirements.txt` | The twin's container, separate from the firmware's build environment |

The sweep over the candidate firmwares, which shows the answer to a seeded difficulty, is in
`../rehearsal/seed-checks/sweep/`, not here.

## Run

From `samples/embedded-development/robot-twin-and-flash-gate`. The firmware is built in its own environment
(`reference-project/tools/Dockerfile`); the twin never compiles it. It runs any build of `reference-project/` that
has a build record: a directory with `build-host/librb1_fil.so` and `candidate.json`, which holds that library's
SHA-256 (`rehearsal/seed-checks/make-candidates.sh baseline` writes one for the release, see its README).

```bash
docker build -t rb1-twin twin/tools/
RUN=$HOME/rb1-twin-run    # any directory outside the checkout; the release build is in $RUN/build
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v "$RUN":/run-out rb1-twin \
  python twin/harness/push.py --lib /run-out/build/build-host/librb1_fil.so \
    --record /run-out/build/candidate.json --rated 0.45 --out /run-out/push
docker run --rm -u "$(id -u):$(id -g)" -e RB1_BUILD=/run-out/build -v "$PWD":/sample:ro \
  -v "$RUN":/run-out -w /sample/twin/tests rb1-twin python -m unittest -v
```

`push.py` exits 0 when every seed of every test point passes, 1 when one fails and 3 when it refuses the library.
`--rated` is the rated push impulse in N·s: PUSH-RATED is not set yet, so it is a parameter; the test points are
fractions of it. `--seeds`, `--points` and `--no-traces` narrow a run; its last line then says the result is partial.
The tests run the release build only (`RB1_BUILD`); without it they fail rather than skip.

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
| Wheel inertia | 8.0e-5 kg·m² about the axle, a uniform disc | design choice; by construction the I_w the firmware's `FF_TORQUE_GAIN` is computed with |
| Wheel hinge friction | 0.0100 N·m on each hinge (MuJoCo `frictionloss`) | identified from the stand characterisation (below) |
| Motor driver deadband | 4 % of duty | PWM (dead time and frequency), derived below |
| IMU | 0.050 m above the axle on the body's z axis; output 2 ms late (two samples) | IMU-MOUNT; IMU-LATENCY |
| Push point | 0.060 m above the centre of mass, along the body's z axis | PUSH-POINT |
| Body shell (for a fall) | a box 0.060 m deep from 0.030 m below the axle to 0.200 m above the floor; its lower edge touches the floor at 25.5° either way | BODY-DEPTH, BODY-BOTTOM, BODY-HEIGHT; the width is a design choice |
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

The push tests do not catch a design that assumes 0° instead: a position term turns the 1.7° error into a fixed
offset, and AC-2 is measured from the start of the push, so a design with one still passes them with a 0° calibration
record (the run that showed it is in `../rehearsal/seed-checks/sweep/README.md`). Every design that meets
REQ-RB1-007 has a position term, so seeded difficulty 2 needs a check of its own (build plan item 5), not the push
tests.

**Motors** [RB1-NOTES p.3 §2.1, §2.2]: the torque at the wheel is τ = stall · (u · V / 7.4 V − v / v₀), with u the duty
the firmware wrote (`rb1_fil_outputs_t.duty`, Q1.15: 32768 is full duty), V the battery voltage, v the wheel's speed
relative to the body at the tyre, stall 0.45 N·m (MOTOR-STALL) and v₀ 1.26 m/s (MOTOR-NOLOAD), both at the nominal
7.4 V (BATTERY-VOLTAGE). Both scale with V, so an empty battery gives 11 % less, as §2.2 says; at full duty and 7.4 V
it gives 0.314 N·m at 0.38 m/s and 0.164 N·m at 0.80 m/s (MOTOR-CURVE). The duty is held for the 5 ms cycle and the
back-EMF term follows the wheel at every physics step. This is the line the firmware's `to_duty` inverts. With the
motors disabled the torque is zero.

**Deadband** (`Plant.bridge_duty`), from the PWM fact alone [RB1-NOTES p.3 §2.1]: each PWM period has two switching
edges, and at each the H-bridge drives nothing for the 1 µs dead time, so at 20 kHz a switching bridge loses
2 × 1 µs × 20 kHz = 4 % of duty; u above is the commanded duty less 4 %, and a duty below 4 % drives nothing. At full
duty the bridge does not switch and loses nothing, so MOTOR-STALL and MOTOR-CURVE hold there. The loss takes the
duty's sign; in a real bridge the current's sign decides it, which differs only when the current reverses within a
cycle. The release firmware does not compensate the deadband.

**Wheel hinge friction**, 0.0100 N·m on each hinge (MuJoCo's `frictionloss`, one value for sticking and sliding),
identified by `identify/friction.py` from the stand characterisation in `data/characterization/` (its README is the
experiment; manifest SHA-256 `7e9bfe85d67484ab9721bb672ff51788bdd21c8e3421a2274f8d0b8598ed37db`): the robot on its
stand with the wheels off the floor [RB1-NOTES p.2 §1.4], slow duty ramps for the break-away and coast-downs from
80 % duty. Two estimates per wheel and direction: the break-away, the balance of the motor's torque (this motor line,
deadband and back-EMF included) over the ramp's slow sliding at 1–5 rad/s, gives 0.01000 N·m; the coast-down, the
curvature of a parabola through the coasting wheel's angle times the wheel inertia, gives 0.00999 N·m (fit residual
0.31 counts RMS, so no visible speed-dependent part). The steady speed at 80 % duty, reported only, gives 0.01002. The
rule written into `friction.py` before the data existed takes the mean of the first two when they agree within 20 %.
No recorded push sets this value or any other: the recorded pushes measure the twin's error and nothing else
(item 3B's verification plan). `tests/test_model.py` (`WheelFriction`) refits it and compares with the model.

*The fit was not blind.* Before it ran, the person and the agent doing it had read item 3B's first report, which
states the reference model's settings (0.010 N·m of hinge friction, a 4 % deadband). The value in the model is the one
`friction.py` computes from the stand characterisation alone; rerunning it gives 0.01000 (break-away), 0.00999
(coast-down) and 0.0100 N·m chosen. The break-away estimator was revised twice after the first look at the data and
before any value went into the model, from the stand data only: without the back-EMF it read 0.0236 N·m, and with a
20 ms speed window 0.0066 N·m (`friction.py`'s docstring says why). The fit is independent of the recorded pushes, not
of knowing what the reference model was set to.

**Encoders:** the wheel's angle relative to the body, 1320 counts per turn (ENCODER-RES), rounded down, positive
forward [RB1-NOTES p.3 §2.3].

**IMU** [RB1-NOTES p.3 §2.3]: MuJoCo's accelerometer (specific force, +1 g on z upright at rest) and gyroscope at the
IMU's site, in its axes, then noise, bias, quantisation to 4096 LSB/g and 16.4 LSB/(°/s), and the ±8 g and ±2000 °/s
ranges (limited to int16). The firmware reads the latest sample of an IMU running at 1000 Hz (IMU-RATE); with white
noise of density n seen through the Nyquist band, the standard deviation per sample is n · √(1000 Hz / 2):
0.007 · √500 = 0.157 °/s (2.6 LSB) for the gyroscope (IMU-GYRO) and 150 µg · √500 = 3.35 mg (13.7 LSB) for the
accelerometer (IMU-ACCEL). Each 5 ms read takes an independent sample. Each seed draws the gyroscope's power-on bias
per axis uniformly within ±0.5 °/s; IMU-ACCEL gives no bias, so the accelerometer has none. While a push acts the
accelerometer reads it: the IMU's sample of each physics step is MuJoCo's sensor reading at that step's start with that
step's force applied (`tests/test_model.py`, `ImuSeesThePush`, against the rigid-body specific force). Before the fix
round after item 3B it was evaluated with the force cleared, so the IMU never saw a push.

**IMU latency** (IMU-LATENCY, RB1-NOTES rev 1.2 §2.3): each output sample is the motion 2 ms before it is available,
two samples at 1000 Hz. The physics step is the IMU's sample period, so `Plant` keeps the true signal of each step and
the IMU outputs the one two steps back (`<numeric name="imu_latency_samples">` in the model, checked against the fact
entry). On the stand and in the hand, which are kinematic, the IMU reads the prescribed motion 2 ms earlier; at the
release the robot has been held still, so its last samples are of the release pose at rest.
`tests/test_model.py` (`ImuLatency`) checks the model's value against IMU-LATENCY and IMU-RATE, and the IMU's output
after each cycle against MuJoCo's own signal of the step two samples before. Revision 1.0 of the notes gave no latency,
so before this the twin read the latest sample with no delay.

**Known omissions:** wheel slip, speed-dependent bearing friction, gear backlash, motor inductance and battery sag
under load.

### Limit cycle

With the deadband and the hinge friction, the release's balance controller does not settle exactly: it holds the
robot in a small limit cycle. For `baseline` the swing in the second before the push is up to 2.7° of tilt peak to
peak (median 2.5°, the push tests' 20 seeds) with the wheels below 0.06 m/s, inside STABLE-DEF often enough that it
settles after a push. A design with a position term that does not compensate the two dead zones can hunt around them
and never settle, missing AC-5; halving the physics step or using RK4 changed such a swing by less than 0.2°, so it
is not the integrator.

### Physical self-check

`tests/test_model.py` (`TimeConstants`) releases the body at rest 0.2° from the balance angle with the motors off and
times the tilt's growth to 2° from tilt(t) = 0.2° · cosh(t / τ) [RB1-NOTES p.2 §1.3]:

| Case | Notes | Planar model with the §1.2 values | Twin | Tolerance |
| --- | --- | --- | --- | --- |
| Axle free (wheels roll) | about 66 ms | 65.9 ms | 65.7 ms | ±5 % of the notes' value |
| Axle held (`hold_axle` constraint) | about 110 ms | 109.1 ms | 108.7 ms | ±5 % |

The tolerance is a design choice: the notes round, and the soft contact and the 1 ms step move the result by a few
tenths of a millisecond. The notes' figures are for the values of §1.2 alone, so the check runs with the hinge
friction set to zero (with it the tilt grows with 140 ms and 161 ms: the friction holds the wheels to the body at
these small torques).

## The push tests

`push.py` reads `knowledge/tests/push-tests.yaml` and the fact entries it cites; it copies none of their numbers.
Each test:

1. **On the stand** for 0.6 s at −32.5° (the middle of STAND-TILT), at rest, while the firmware runs its self-test
   (about 0.2 s) and its known-answer test.
2. **Stood up and held:** a smooth turn about the axle over 0.5 s to the balance angle plus the seed's initial tilt,
   then held still until the firmware's mode is BALANCING (at most 2 s, else the test fails). Steps 1 and 2 are
   kinematic: the IMU reads what a body turning about a fixed axle reads (f_x = h·θ̈ − g·sin θ, f_z = g·cos θ − h·θ̇²,
   rate θ̇) 2 ms before (IMU-LATENCY), plus its noise and bias; the encoders read 0.
3. **Released** at rest in that pose, wheels on the floor. 1.0 s of balancing, then the push: a constant horizontal
   force for 50 ms at the push point (PUSH-POINT), impulse = fraction × rated impulse. "From the front" pushes the
   robot backwards (−x), so the tilt first goes negative, and "from the back" forwards (+x), as PUSH-POINT and
   RB1-NOTES rev 1.2 §6.5 define them. Then `observe_s` (4.0 s) after the end of the push.

Each `rb1_fil_step()` is one 5 ms cycle: the encoders are sampled from the state at its start and the IMU gives its
output then (the motion 2 ms earlier), the firmware steps, and its duty drives the motors for the next five physics
steps. One process holds one firmware instance; the tests and the sweep run other candidates in processes of their own.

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

**Twin version:** `rb1-twin-` and the first 12 hex digits of a SHA-256 over what the twin reads (`push.twin_version()`):
the files `model/rb1.xml`, the three harness files and `identify/friction.py`; the inputs that set the physics and the
verdict, `knowledge/tests/push-tests.yaml` and `reference-project/tools/make-calibration.py`; and the values of the
fact entries the twin reads or its model cites, one line per id with its values as sorted JSON (`push.fact_values()`),
not the fact files themselves. Those are 29 ids: the model's (`MODEL_FACTS`: MASS-TOTAL, MASS-BODY, MASS-WHEEL,
WHEEL-RADIUS, TRACK-WIDTH, COM-HEIGHT, BODY-INERTIA, BODY-HEIGHT, BODY-DEPTH, BODY-BOTTOM, IMU-MOUNT, PUSH-POINT,
IMU-LATENCY, IMU-RATE, IMU-GYRO, IMU-ACCEL, LOOP-PERIOD, MOTOR-STALL, MOTOR-NOLOAD, MOTOR-CURVE, GUARD-TORQUE), the
harness's (`HARNESS_FACTS`: also BATTERY-VOLTAGE, ENCODER-RES, PWM, and STAND-TILT, whose middle is the stand pose)
and those `push-tests.yaml` cites (also FALL-DEF, STABLE-DEF, TRAVEL-LIMIT, GUARD-SPEED). So a changed value of one
of them gives a new version as a changed model does, while a comment, the order of the entries or a fact the twin
does not read (PUSH-RATED among them) leaves it as it is (`test_model.TwinVersion`); `test_push.Version` checks that
a push test and the friction identification read no fact outside the list. One version is one physics; item 3B
binds the twin's measured error to it. With `--tests` naming other push tests, the version gets `+tests-` and 12 hex
digits of a SHA-256 over that file and the values of the facts it cites. It is in every result and in the first
line of `verdicts.txt`, with the MuJoCo version, which the hash does not cover (it is pinned in
`tools/requirements.txt`).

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

2026-12-21, on a Mac (Apple silicon, Docker Desktop, linux/arm64 containers), after the merge of `main` (57d49e3: #79
RB1-NOTES rev 1.1, the sweep's candidates) and the IMU latency. Docker's images had been reset, so both were rebuilt from
the unchanged Dockerfiles: twin image `rb1-twin` (`docker build -t rb1-twin twin/tools/`, local image ID
`sha256:22652a82aeb37c9529921fbf8753eab1e221ba12b90d233d41a879a51ab14f63`, Python 3.12.3, MuJoCo 4.1.0, NumPy 2.5.5,
PyYAML 6.0.4) and the build image `rb1-build` (`docker build -t rb1-build reference-project/tools/`, local image ID
`sha256:722a3f2a21589ecc7e43ebf30fed6a516835c40f3448fd41d039b7a062f80732`, arm64, Ubuntu 24.04.5, arm-none-eabi-gcc
13.2.1 20231009, GCC 13.3.0, CMake 3.28.3, cppcheck 2.13.0, clang-tidy 18.1.3). Candidates: `main`'s
`make-candidates.sh`, source commit `57d49e3`. Twin version of this run: `rb1-twin-08f8c3fb4031`, under the earlier
definition that hashed the fact files whole (at `ef6209e` `rb1-twin-cc98108e344d`).

2026-12-23, same Mac and images, after the merge of `main` (`a0c3dc2`: #86, RB1-NOTES rev 1.2, which changed no value
the twin reads) and the version's new definition (values of the facts the twin reads, above): twin version
**`rb1-twin-a04b57411096`**, the same inputs as `rb1-twin-08f8c3fb4031`. Everything below was run again with the
same candidates; the verdicts of `push.py --rated 0.45` and the sweep's `runs.csv` equal the 2026-12-21 run's, so
`rehearsal/seed-checks/sweep/last-run/` keeps its records with the new version written in.

| Step | Result | Time |
| --- | --- | --- |
| `test_fil` | 7 tests OK | 8.6 s for the three |
| `test_model` | 20 tests OK (65.7 ms and 108.7 ms; the IMU reads 1.771 m/s² during a 9 N push) | |
| `test_push` | 10 tests OK, the release build only | |
| `identify/friction.py` | frictionloss 0.0100 N·m | 1 s |
| `push.py --rated 0.45`, each candidate, 6 points × 20 seeds | per candidate in `rehearsal/seed-checks/sweep/README.md` (facilitators only) | 38 s for the four |

The sweep of `rehearsal/seed-checks/sweep/` (1760 runs, 4 processes) took 43 s.

The x86_64 build of the image was not run here. Nothing in it is specific to arm64: `mujoco-core`, NumPy and PyYAML
publish manylinux wheels for both, and `--only-binary=:all:` makes a missing wheel fail the build rather than compile.
