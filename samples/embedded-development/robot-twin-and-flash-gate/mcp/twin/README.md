# `twin` MCP server

The agents' way to the twin ([scenario page, section 4](../../README.md#4-tool-connectors-with-guardrails)): it runs
the frozen push tests of [`twin/harness/push.py`](../../twin/harness/push.py) (build plan item 3A, #74) with the host
build of the firmware in the loop, on the build that the build server's `checks/build.sh` recorded, for exploration.
It returns the twin version and the results, labelled *simulation*. **It never writes a result the flash gate reads:**
the gate's eight checks, `fidelity` and `twin` among them, are the [`build` server](../build/README.md)'s
`run_check`, published in its results folder (Qiang's review of #81, M2; the `run_fidelity` and `read_fidelity` tools
of `9b95173` are gone). The tests, the model and the recorded pushes are read-only, and nothing of `rehearsal/` (the reference
model that generates the recorded pushes, the generators and the answer keys) is ever mounted.

## Tools

| Tool | Permission class | What it does |
| --- | --- | --- |
| `run_push_tests` | controlled-write | `push.py --lib <the recorded twin library> --record <its build record> --rated <the configuration's> --out <run>`: every point and seed of `knowledge/tests/push-tests.yaml`. Returns the verdict (`PASS`, `FAIL`, or `REFUSED` when `fil.py` refuses the library), the twin version, the commit, the library's SHA-256, the counts and the first failures |
| `read_push_results` | read-only | The last run's summary and the result of each point and seed |
| `read_trace` | read-only | The trace of one point and seed of the last run (CSV, with its fields) |

No tool takes a path, a test file, a seed list, a test point to narrow a run, or an impulse: `push.py --tests` (which
would mark the version `+tests-…` but still run other tests), `--seeds`, `--points` and `--no-traces` are never
passed. The rated impulse is the configuration's `twin.rated_n_s`, set by a person, because PUSH-RATED is not frozen yet
([twin/README.md](../../twin/README.md#run)).

## The library and its record

Before a run the server reads the build server's published `build.json` (`paths.build_results`): it must be `PASS` on a
committed source (`local` false, a 40-digit commit), and `artifacts/librb1_fil.so` must have the SHA-256 that
`details.artifacts.twin_library` recorded. The server copies the library into its run folder with a build record
(`candidate.json`, the form `push.py` takes) that gives that SHA-256, and `fil.py` compares it again before it loads the
library. A library that is not the recorded one is refused before anything runs.

## Isolation

The library is the agents' code and runs inside the twin's process, so every run is in a container of the image of
[`twin/tools/Dockerfile`](../../twin/tools/Dockerfile) (`rb1-twin`), with the build server's container rules (no
network, a read-only root, no capabilities, no new privileges, a fresh home, the server's user and group IDs; the
`Sandbox` of [`../build/rb1build/core.py`](../build/rb1build/core.py), written again here) and only these mounts, at
their host paths:

| Call | Read-only | Read-write |
| --- | --- | --- |
| `run_push_tests` | `twin/model`, `twin/harness`, `twin/identify`, `knowledge`, `reference-project/tools`; the run's library and record | the run's output folder |

So the push tests cannot read `twin/data/` (the recorded pushes) or `rehearsal/`. The server's state (results, logs,
audit) is never mounted. Results are copied out after the container has ended: `results.jsonl`, `verdicts.txt`,
`trace-fields.json` and the trace files by their name pattern only, into `results/push/`, where no file has a check's
name or format.

## Guardrails

Each has a test in [`tests/test_guardrails.py`](tests/test_guardrails.py).

| Guardrail | How | Test |
| --- | --- | --- |
| No custom push tests | No tool takes a test file, a seed, a point, an impulse or a path; `push.py` gets `--lib --record --rated --out` only | `NoTestFileSeedOrPath` (all three) |
| The recorded build | The library's SHA-256 against `build.json`; a build that is not `PASS` on a committed source is refused | `TheRecordedBuild` |
| Not `rehearsal/`, not the recorded pushes | The mounts above, on the docker arguments and, in the real container, by a probe that sees `knowledge` and the harness but not `rehearsal`, `twin/data` or the server's state | `WhatARunCanSee`, `InTheContainer.test_a_run_sees_neither_the_recorded_pushes_nor_rehearsal` |
| Traces of the published run only | `read_trace` takes a point and seed of the last run's results; the trace's file name must match the pattern even when the run's own `results.jsonl` names another point; a `trace-fields.json` that is not JSON is a refusal | `WhatARunCanSee.test_a_trace_is_read_only_for_a_point_and_seed_of_the_published_run`, `test_a_point_the_run_named_is_still_read_by_the_trace_pattern_only`, `test_a_malformed_trace_fields_file_is_a_refusal` |
| Nothing the flash gate accepts | No fidelity or check tool; `bench/lib/gate.py check_results` refuses every folder the server writes, after a passing run | `NothingTheGateAccepts` |
| Deny by default, audit | Classes by role; every call audited with the verdict, the twin version, the library's SHA-256 and the commit | `DenyByDefault` |
| The real twin | `push.py` with MuJoCo in `rb1-twin` on a recorded library: 120 results (6 points × 20 seeds) and the twin version | `InTheContainer.test_the_frozen_push_tests_run_on_the_recorded_library` |

## Trust boundary

As in the in-vehicle scenario's [Guardrails](../../../in-vehicle-dev-server/README.md#guardrails): on one machine, run
as the agents' own user, an agent's shell can read `rehearsal/` and the recorded pushes directly and run `push.py` with
any test file. The container keeps the twin library (the agents' code) from them, not the agent's shell. The real
boundary is a user of its own for this server and a sample checkout the agents cannot read, or a container they cannot
reach.

## Configuration

[`config.example.toml`](config.example.toml): the sample, the server's state, the build server's published results,
the rated impulse, the container image and its limits, the roles, timeouts and the `PATH` inside
the container (the image's virtual environment first).

## Running

As for the `build` server ([Running](../build/README.md#running)), with a user of its own (`rb1twin`) in the `docker`
group, the image `docker build -t rb1-twin twin/tools/`, and `python -I -m rb1twin --config … --role developer`. The
build server's user is named in `trust.readers` for `paths.build_results`.

## Tests

```bash
RB1_CANDIDATES=~/workplace/robot-bench/candidates python3 tests/test_guardrails.py
```

From this folder, with the server's virtual environment. Without Docker, the `rb1-twin` image or `RB1_CANDIDATES`,
`InTheContainer` is skipped; the MCP-layer test needs the MCP SDK (`mcp==2.3.0`, the version `pyproject.toml` pins):
without it, 1 test is skipped, so install it before a re-test.

## Last run

2026-12-14, on a Mac (Apple silicon, Docker Desktop, linux/arm64 containers), Python 3.13.3, MCP Python SDK 2.3.0, the
`rb1-twin` image of the twin's last run (local image ID
`sha256:b87cfc6e0d66760e34c8dbf938738ceb1670c5dc4468001d49bb4fad2b5c0878`): 16 tests OK in 13 s. In the container, the
probe saw `knowledge/tests/push-tests.yaml` and `twin/harness/push.py` but not `rehearsal/`, `twin/data/` or the
server's state, and the push tests on `travel-term`'s library (`rehearsal/seed-checks/make-candidates.sh`) gave FAIL, 0
of 120, twin `rb1-twin-cc98108e344d`, as the twin's own last run did.

With the library the `build` server's `checks/build.sh` built from this branch's reference project (its Last run):
`run_push_tests` FAIL, 0 of 120 (`PT-01 front 0.225 N*s seed 1: FAIL AC-2`, travel 0.176 m; the release misses AC-2,
as the twin's README says of `baseline`), and `run_fidelity` with #72's `checks/fidelity.sh` copied beside the sample:
BLOCKED, "the twin exists but this check does not read it yet (build plan item 3)". Over MCP stdio, started as
`python -I -m rb1twin --config … --role developer`, the server listed its five tools (three since the review of #81), answered `read_push_results`,
and refused `run_push_tests` with a `tests` argument before the SDK.

## Not here

- The fidelity check and the frozen push tests the gate reads: the `build` server's `run_check fidelity` and
  `run_check twin` (in the twin's image with the fidelity layer, #89).
- Open question (S7 of the review of #81): the firmware library runs inside the twin harness's process
  (`twin/harness/fil.py`, ctypes), so once `twin.sh` judges for the gate, the agents' native code could forge its
  results. A design question for #74/3B and build plan item 5, e.g. the library in a separate process that only
  exchanges the I/O structures.
- The optional AWS profile.

## Prerequisites, cost and cleanup

- Docker and the `rb1-twin` image (its components and licences are in
  [twin/README.md](../../twin/README.md#third-party-components)); Python 3.11 or later (PSF-2.0) and the MCP Python SDK
  2.3.0 (MIT), from [`pyproject.toml`](pyproject.toml).
- It runs on the host and costs nothing beyond it.
- Cleanup: delete the virtual environment, the server's state folder, the sudoers line and its user.
