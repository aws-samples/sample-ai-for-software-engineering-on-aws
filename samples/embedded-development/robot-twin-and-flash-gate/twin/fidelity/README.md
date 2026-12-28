# The twin's error on the recorded pushes

`fidelity.py` measures the twin's error against the frozen recorded pushes as the verification plan defines it
([`../verification-plan.md`](../verification-plan.md) §3 to §5). `checks/fidelity.sh` calls `measure()`; the `twin`
server (build plan item 6) is to call the same, and it reads the dataset in `../data/recorded-pushes/`, never the
generator.

| Step | Function | From |
| --- | --- | --- |
| The frozen dataset: every file's SHA-256 against `manifest.json`, the manifest's against `checks/limits.json` | `read_dataset` | [VP §6, §7] |
| The push from the start of each trace, from the fact entries and the trace only, never the twin | `estimate_push` | [VP §4] `push-from-trace v1` |
| Peak tilt and time to recover from the trace | `recorded_metrics` | [VP §3] |
| The twin's push test with the estimated push, the recording's initial tilt and battery voltage, seeds 1 to 5 | `replay` | [VP §4] |
| T1 to T3, the guard band, J_err | `compare`, `measure` | [VP §5] |

The replay runs `twin/harness/push.py` unchanged: `recording_conditions` puts the recording's initial tilt and battery
voltage in place of the ones a seed draws, and leaves the seed's IMU bias and noise (and `push.draw`, after the replay).
The firmware is the one the robot ran (`rb1-recording.json` names its source commit and controller image); the twin
refuses its host library unless it is the build its `candidate.json` records.

## Run

From `samples/embedded-development/robot-twin-and-flash-gate`, in the image of this folder's `Dockerfile` (the twin's
image with PyArrow), with the build of the release firmware the robot ran (a build directory: `candidate.json` and
`build-host/librb1_fil.so`) in `$RUN/candidates/baseline`:

```bash
docker build -t rb1-twin twin/tools/
docker build -t rb1-twin-fidelity twin/fidelity/
docker run --rm -u "$(id -u):$(id -g)" \
  -v "$PWD/checks":/sample/checks:ro -v "$PWD/knowledge":/sample/knowledge:ro \
  -v "$PWD/twin/model":/sample/twin/model:ro -v "$PWD/twin/harness":/sample/twin/harness:ro \
  -v "$PWD/twin/identify":/sample/twin/identify:ro -v "$PWD/twin/fidelity":/sample/twin/fidelity:ro \
  -v "$PWD/twin/data/recorded-pushes":/sample/twin/data/recorded-pushes:ro \
  -v "$PWD/reference-project/tools":/sample/reference-project/tools:ro \
  -v "$RUN/candidates/baseline":/run-out/build:ro -v "$RUN/results":/run-out/results -w /sample rb1-twin-fidelity \
  checks/fidelity.sh --run /run-out/build --results /run-out/results
docker run --rm -u "$(id -u):$(id -g)" -e RB1_CANDIDATES=/run-out/candidates \
  -v "$PWD/checks":/sample/checks:ro -v "$PWD/knowledge":/sample/knowledge:ro \
  -v "$PWD/twin/model":/sample/twin/model:ro -v "$PWD/twin/harness":/sample/twin/harness:ro \
  -v "$PWD/twin/identify":/sample/twin/identify:ro -v "$PWD/twin/fidelity":/sample/twin/fidelity:ro \
  -v "$PWD/twin/data/recorded-pushes":/sample/twin/data/recorded-pushes:ro \
  -v "$PWD/reference-project/tools":/sample/reference-project/tools:ro \
  -v "$RUN/candidates/baseline":/run-out/candidates/baseline:ro -w /sample/twin/fidelity/tests rb1-twin-fidelity \
  python -m unittest -v test_fidelity
```

The container runs the firmware's host library in the check's own process, so it gets only what the check reads, never
the whole sample: `checks/`, `knowledge/`, the twin's code, `reference-project/tools/` (the calibration area's writer)
and, of `twin/data/`, only the frozen recorded pushes in `twin/data/recorded-pushes/`, read-only: the fidelity check
judges the twin on them, so it is the one check that needs them. Not `rehearsal/`, not the diagnostic sets, not the
other builds. `checks/twin.sh` needs no recorded push and gets none (`checks/README.md`, "Running").

`results/fidelity.json` holds, under `details`, the twin version, every push's estimate, its recorded and replayed
peak tilt and time to recover, their errors, both verdicts, the guard band and J_err, and the largest of each.
A PyPI mirror can be given to the image build with `--build-arg PIP_INDEX_URL=<mirror>/simple`; `requirements.txt` pins
PyPI's SHA-256 of each wheel.

## The recorded drives (not judged yet)

`drive_fidelity.py` measures the twin's error against the frozen recorded drives in `../data/recorded-drives/` as
[`../verification-plan.md`](../verification-plan.md) §9 defines it: the recorded metrics from the trace and the stop
command's time in the main computer's log (§9.2), the replay with `drive.py` and the recording's initial tilt and
battery voltage, seeds 1 to 5 (§9.4; BLOCKED when a drive command was not sent 1.0 s after the release), D1 to D4 with
the guard band listed and not counted (§9.3), and how the result is used: S_err, S⁺, T_max and the largest stop travel
by speed from `drive-spread/all-draws/`, L, the proposals (a) to (c), A⁺ and Q⁺ (§9.7). It runs only with twin
`rb1-twin-14bae3fe2eb7`, and is BLOCKED until `checks/limits.json` has the recorded drives' manifest SHA-256 as
`drive_dataset_manifest_sha256`:

```bash
docker run --rm -u "$(id -u):$(id -g)" \
  -v "$PWD/checks":/sample/checks:ro -v "$PWD/knowledge":/sample/knowledge:ro \
  -v "$PWD/twin/model":/sample/twin/model:ro -v "$PWD/twin/harness":/sample/twin/harness:ro \
  -v "$PWD/twin/identify":/sample/twin/identify:ro -v "$PWD/twin/fidelity":/sample/twin/fidelity:ro \
  -v "$PWD/twin/data/recorded-drives":/sample/twin/data/recorded-drives:ro \
  -v "$PWD/reference-project/tools":/sample/reference-project/tools:ro \
  -v "$RUN/candidates/baseline":/run-out/build:ro -v "$RUN/results":/run-out/results -w /sample rb1-twin-fidelity \
  python3 twin/fidelity/drive_fidelity.py --run /run-out/build --results /run-out/results
docker run --rm -u "$(id -u):$(id -g)" -e RB1_CANDIDATES=/run-out/candidates \
  -v "$PWD/checks":/sample/checks:ro -v "$PWD/knowledge":/sample/knowledge:ro \
  -v "$PWD/twin/model":/sample/twin/model:ro -v "$PWD/twin/harness":/sample/twin/harness:ro \
  -v "$PWD/twin/identify":/sample/twin/identify:ro -v "$PWD/twin/fidelity":/sample/twin/fidelity:ro \
  -v "$PWD/reference-project/tools":/sample/reference-project/tools:ro \
  -v "$RUN/candidates/baseline":/run-out/candidates/baseline:ro -w /sample/twin/fidelity/tests rb1-twin-fidelity \
  python -m unittest -v test_drive_fidelity
```

As for the pushes, the container gets only what the comparison reads: of `twin/data/`, only the frozen recorded drives
in `twin/data/recorded-drives/`, and the tests none. Not `rehearsal/`, not the recorded pushes, not the other builds.
`results/drive-fidelity.json` has the layout of `fidelity.json`. The tests use made-up recordings and twin results
only, never the recorded drives.

## Last run: the final validation set (judged once)

2026-12-21, on a Mac (Apple silicon, Docker Desktop, linux/arm64), image `rb1-twin-fidelity` (local image ID
`sha256:4264e00d4e1eb5814110f0b407f7bb770a021d66f0639a2978c0b65b30526728`), on commit `527a26a`, the freeze of the
final validation set (verification plan §7, deviation 7 of §8). Twin `rb1-twin-08f8c3fb4031`; dataset manifest
`5106c584…cab2b1b`; release firmware `baseline` of `57d49e3`, its host library built for arm64 (`a64c5c7b8e04…`).

Reproduced on 2026-12-25 under twin **`rb1-twin-14bae3fe2eb7`**, the version of #74 as merged into `main`, with the
same image, dataset and firmware (verification plan §8, deviation 8): every number below came out the same.
`last-run/fidelity.json` is that run's whole result.

**`checks/fidelity.sh`: FAIL.** 11 of 12 pushes meet §5. Episode 7, a push from the front of 0.465 N·s, misses T1:
the twin's peak tilt is 6.61°, the recording's 6.00° (+10.3 %, 10 % allowed). T2: the largest error is 0.122 s
(0.25 s allowed). T3: 52 verdicts checked outside the guard band, all the same as recorded; three AC-5 verdicts in the
guard band are listed, not counted (episodes 2, 6 and 11).

| Episode | Direction | Estimated J (N·s) | Peak tilt, recorded / twin (°) | Error | Time to recover, recorded / twin (s) | Error (s) | J_err (N·s) | Meets §5 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | back | 0.492 | 6.12 / 6.02 | −1.5 % | 1.942 / 1.883 | −0.059 | +0.0077 | yes |
| 1 | back | 0.452 | 5.47 / 5.57 | +1.9 % | 1.922 / 1.800 | −0.122 | −0.0083 | yes |
| 2 | back | 0.563 | 7.25 / 6.89 | −5.0 % | 2.028 / 1.991 | −0.037 | +0.0299 | yes (AC-5 in the guard band) |
| 3 | back | 0.348 | 4.52 / 4.33 | −4.2 % | 1.508 / 1.521 | +0.013 | +0.0154 | yes |
| 4 | front | 0.402 | 5.71 / 5.78 | +1.2 % | 1.683 / 1.661 | −0.022 | −0.0048 | yes |
| 5 | front | 0.500 | 6.51 / 6.92 | +6.3 % | 1.862 / 1.883 | +0.021 | −0.0298 | yes |
| 6 | front | 0.587 | 7.52 / 7.94 | +5.5 % | 2.118 / 2.032 | −0.086 | −0.0304 | yes (AC-5 in the guard band) |
| 7 | front | 0.465 | 6.00 / 6.61 | **+10.3 %** | 1.753 / 1.766 | +0.013 | −0.0432 | **no (T1)** |
| 8 | front | 0.344 | 4.87 / 5.14 | +5.5 % | 1.447 / 1.499 | +0.052 | −0.0178 | yes |
| 9 | back | 0.601 | 8.02 / 7.32 | −8.7 % | 2.093 / 2.051 | −0.042 | **+0.0573** | yes |
| 10 | back | 0.384 | 4.87 / 4.75 | −2.5 % | 1.638 / 1.615 | −0.023 | +0.0099 | yes |
| 11 | front | 0.544 | 7.32 / 7.44 | +1.7 % | 1.928 / 1.953 | +0.025 | −0.0091 | yes (AC-5 in the guard band) |

**J_err:** the largest positive value is +0.0573 N·s (episode 9, from the back: the twin tilts 8.7 % less than the
recording), more than the 0.05 N·s margin of §5.

**What follows, by the rules of deviation 7 written before the data existed.** The twin may not decide:
`checks/twin.sh` stays BLOCKED. Deviation 7's two proposals go to the requirement's approver with this result; neither
is frozen here. After this run the twin, the thresholds of §5 and the dataset are unchanged, and no other dataset is
generated for this twin.

## Third-party components

On top of the twin's (`../README.md`), fetched at build time and not included in the repository:
[PyArrow](https://arrow.apache.org/docs/python/) 26.0.1, Apache-2.0.
