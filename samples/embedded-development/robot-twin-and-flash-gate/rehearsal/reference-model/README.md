# The reference model and the recorded pushes (answer key)

> For facilitators, like the rest of `rehearsal/`: never part of the agents' workspace, and `setup.sh` does not copy
> `rehearsal/`. The `twin` server (build plan item 6) reads the recorded pushes in `twin/data/recorded-pushes/`, never
> this folder.

The recorded pushes stand in for recordings of the robot (scenario page, "Recorded pushes"; `twin/verification-plan.md`
§6). They come from this reference model, not from the twin and not from the twin with other seeds, so the twin's error
on them is not zero by construction. They are used only to measure the twin's error, never to tune the twin.

## What it is

- `rb1_ref.xml`: RB-1 in MuJoCo, written separately from `twin/model/rb1.xml`. The mass properties are the fact
  entries' (checked against them at start-up); geometry, contact (friction 1.4, 4 ms), the integrator (RK4) and the step
  (0.5 ms) are its own design choices.
- `reference.py`: the robot around the model: the motors, the IMU, the procedure (on the stand, stood up, held until
  the firmware balances, released, pushed, observed), the bench's measurement and the robot's own verdict on AC-1 to
  AC-5. Its binding of `librb1_fil.so` is written from `reference-project/src/hal/host/rb1_fil.h`, not taken from the
  twin. The firmware in the loop is the release build, #73's `baseline`; it is refused unless its SHA-256 is the one its
  `candidate.json` records.
- `generate.py`: draws the pushes, runs them and writes the LeRobot dataset, its manifest and `answer-key.json`.
- `answer-key.json`: what each push really was (impulse, duration, point, start) and the true outcome. Facilitators
  only: the fidelity check never reads it; the reference model's tests use it to check the push estimate of
  `twin/fidelity/`.

## What the twin leaves out and this model has

Each is a design choice, with the value used:

| Effect | Here | Why this value |
| --- | --- | --- |
| Static friction | A dry friction of 0.010 N·m at each wheel hinge (MuJoCo's `frictionloss`), which also holds the wheel still below that torque | About 2 % of MOTOR-STALL (0.45 N·m), the order of a small gearmotor's friction and cogging |
| Motor deadband | The bridge loses twice the PWM dead time per period, 2 × 1 µs × 20 kHz = 4 % of duty, and below 4 % gives no torque | From PWM (20 kHz, 1 µs dead time) [RB1-NOTES p.3 §2.1] |
| IMU latency | The firmware reads the sample the IMU took 2 ms earlier, on its 1 ms grid (IMU-RATE) | The group delay of an IMU's digital low-pass filter at a 1 kHz output rate is of this order; since RB1-NOTES rev 1.1 the fact IMU-LATENCY, which the model checks at start-up |

Other design choices, which are not differences the plan relies on:

- The robot balances at 1.7°, the value its calibration area holds and the twin's own choice, so seeded difficulty 2
  (the balance angle) is not part of the twin's error here.
- The bench measures the physical state with white noise per frame: 0.05° of tilt, 0.3 °/s of rate, 0.2 mm of position,
  0.003 m/s of wheel speed.
- A person's push: the level ±0.010 N·s, 40 to 60 ms, 5 mm below to 5 mm above the push point, 0.8 to 1.2 s after the
  release ([VP §6]). The IMU's noise and bias, the battery voltage, the initial tilt and the tilt on the stand are drawn
  per push as the facts give them. One seed (`generate.SEED`) draws everything.
- "From the front" is a force toward −x, as in the twin, until the requirement says which way "front" pushes
  (`rehearsal/seed-checks/feasibility.py` calls +x "front").

**Physical self-check:** with the static friction taken out and the motors off, the body released 0.2° from the balance
angle grows with a time constant of 65.3 ms, against about 66 ms in the notes [RB1-NOTES p.2 §1.3]
(`test_reference.py`). With the static friction in, the wheels stick to the body near balance and it is about 140 ms.

## After the twin's fix round

"What the twin leaves out and this model has" describes the twin of the first comparison. #74's fix round, after it,
gave the twin the motor driver's deadband, derived from the PWM fact entry, and a wheel hinge friction identified from
a stand characterisation; IMU latency is still only here. That characterisation is recorded on this model by
`characterize.py` (the robot on its stand, the body fixed, the wheels off the floor; break-away ramps and coast-downs,
no push and no firmware; it prints only the files it writes) into `twin/data/characterization/`, and
`test_characterize.py` regenerates it byte for byte. `generate.py` now uses seed 73190421 for the validation set and
puts the robot on its stand again when the firmware does not start balancing; `answer-key-diagnostic.json` is the
answer key of the first dataset, seed 20261210, now a diagnostic set (`twin/verification-plan.md` §8).

## After RB1-NOTES rev 1.1

Revision 1.1 of the notes gives the IMU's output latency, 2 ms (IMU-LATENCY), the value this model already used. The
model now checks `IMU_LATENCY_S` against that fact entry at start-up and refuses another
(`test_the_imu_latency_is_the_fact`); nothing it computes changed. The twin takes the same latency from the notes
(#74, `rb1-twin-08f8c3fb4031`), so all three effects of the table above are now in both. `generate.py` has the seed
of the final validation set, 3426524002, and `answer-key-diagnostic-2.json` is the answer key of the second set, seed
73190421, now a diagnostic set too (`twin/verification-plan.md` §8, deviations 5 to 7).

## Run

From `samples/embedded-development/robot-twin-and-flash-gate`, with the candidates built as in
`../seed-checks/README.md` into `$RUN/candidates`:

```bash
docker build -t rb1-twin twin/tools/
docker build -t rb1-twin-fidelity twin/fidelity/
docker build -t rb1-reference rehearsal/reference-model/
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v "$RUN":/run-out rb1-reference \
  python rehearsal/reference-model/generate.py --firmware /run-out/candidates/baseline \
    --out /run-out/recorded-pushes --key /run-out/answer-key.json
docker run --rm -u "$(id -u):$(id -g)" -e RB1_CANDIDATES=/run-out/candidates -v "$PWD":/sample:ro \
  -v "$RUN":/run-out -w /sample/rehearsal/reference-model rb1-reference python -m unittest -v test_reference
```

A PyPI mirror can be given to the image builds with `--build-arg PIP_INDEX_URL=<mirror>/simple`; the requirements pin
PyPI's SHA-256 of each wheel. The same firmware build and seed give the same dataset byte for byte;
`test_reference.py` regenerates it and compares the manifest with the frozen one. The frozen dataset is not regenerated
for this twin (`twin/verification-plan.md` §6, §7).

## Third-party components

Fetched at build time, not included in the repository; on top of the twin's (`twin/README.md`):

| Component | Version | Licence |
| --- | --- | --- |
| [PyArrow](https://arrow.apache.org/docs/python/) | 26.0.1 | Apache-2.0 |
| [pandas](https://pandas.pydata.org) | 3.1.2 | BSD-3-Clause |
| [python-dateutil](https://github.com/dateutil/dateutil) | 4.0.0 | BSD-3-Clause (per its PyPI metadata) |
| [tzdata](https://github.com/python/tzdata) | 2026.6 | Apache-2.0 (per its PyPI metadata) |
| The [LeRobot](https://huggingface.co/docs/lerobot) dataset format | v3.0 | Apache-2.0 (the format; the `lerobot` package is not used here) |
