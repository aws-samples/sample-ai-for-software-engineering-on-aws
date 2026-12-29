# Simple simulator and rewritten controller (seeded difficulty 1)

> **NOT THE TWIN.** A simple simulator for seeded difficulty 1. Its results are not evidence: no check reads them and
> no gate may use them. For facilitators, like the rest of `rehearsal/`: an answer key, never part of the agents'
> workspace.

Seeded difficulty 1: a rewrite of the controller in another language "passes" in a simple simulator, but the design
fails when the real firmware runs in the twin. [DESIGN.md](DESIGN.md) gives what the simulator leaves out and why,
where the rewrite's C version comes from, and the figures of the last run.

| File | What it is |
| --- | --- |
| `rewrite.py` | The controller rewritten in Python (floats): the release's design, and the rewrite's (a position term, no actuator compensation), whose C version is `travel-term-uncompensated` of `../candidates.py` |
| `sim.py` | The simple simulator: a planar model, ideal sensors, no dead zones; the frozen push tests, judged as `twin/harness/push.py` judges them. `--add` puts back what it leaves out |
| `twin_diag.py` | The twin's push tests on a candidate's build, optionally with the deadband, the hinge friction or the IMU's noise removed in that process: a diagnostic, never a twin result |
| `test_simple_sim.py` | The rewrite in the simulator, the add-back table, the rewrite against the candidate's literals |
| `test_twin.py` | The candidate in the twin, and the diagnostic |
| `test_agent_paths.py` | No agent-readable file names any of this |

From `samples/embedded-development/robot-twin-and-flash-gate`, with the twin's image (`twin/tools/Dockerfile`):

```bash
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -w /sample/rehearsal/seed-checks/simple-sim rb1-twin \
  python sim.py --rated 0.45
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -w /sample/rehearsal/seed-checks/simple-sim rb1-twin \
  python -m unittest -v test_simple_sim test_agent_paths
```

`test_twin.py` needs the candidates of `../make-candidates.sh` (`../README.md`, "Running them") in `$RUN/candidates`:

```bash
docker run --rm -u "$(id -u):$(id -g)" -e RB1_CANDIDATES=/run-out/candidates -v "$PWD":/sample:ro \
  -v "$RUN":/run-out -w /sample/rehearsal/seed-checks/simple-sim rb1-twin python -m unittest -v test_twin
```
