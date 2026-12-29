# `robot` MCP server

The agents' only way to the robot on the bench ([scenario page, section
4](../../README.md#4-tool-connectors-with-guardrails)): it wraps the flash gate of build plan item 4,
[`bench/lib/gate.py`](../../bench/lib/gate.py) (#76), the agents' side of the bench. The agents can read the robot's
state and the action record, hold the lease, power the emulated board and request a flash or a test move. They cannot
approve anything, set the robot's state, turn the motion switch on or recover the robot: those are the [operator
console](../../bench/console.py)'s, and a person's.

## Tools

| Tool | Risk tier | What it does |
| --- | --- | --- |
| `state` | observe | `gate.py state`: the robot (battery, moving, on its stand, a person present, the motion switch, the running image), the target, the lease and the pending requests |
| `read_records` | observe | `gate.py log -n <count>`: the last entries of the bench's action record (`actions.jsonl`), 1 to 200 |
| `lease` | test move or persistent write | `gate.py lease acquire` or `release`: one session holds the robot at a time. The server keeps the token; the agent never sees it |
| `power` | test move or persistent write | `gate.py power on` or `off`: starts or stops the emulated board (the lease; the bench turns the motion switch off at every start) |
| `request_flash` | persistent write | `gate.py flash --submit` with the build server's signed image of that sequence number (`<build state>/signed/<sequence>/`) and the build server's published results. Returns the pending request, or the gate's refusal |
| `request_move` | test move | `gate.py move --submit` with a speed, a turn and a duration within the configuration's bounds. Returns the pending request, or the gate's refusal |
| `read_request` | observe | `gate.py status` of a request of this session: `waiting` (pending or approved), `done` (with the gate's record of the flash or move), `refused`, `expired` or `failed` |

The lease and the board's power need an acting tier, `test-move` or `persistent-write`: a role that only observes (a
reviewer) cannot take the lease and lock the developer out, or switch the board.

Recovery, the scenario page's fourth tier, is not a tool: it is `console.py recover`, started by a person.

## How a request works

`request_flash` and `request_move` run the gate's command with `--submit` (#88), which returns once the gate has
refused (its reason is the tool's error) or has put its request in front of the operator console (the request's ID,
the digest the person approves, the build digest, the whole manifest for a flash, and when it expires). The server
takes the request as the call's only when it is for that action and for the manifest's payload (a flash) or the speed,
turn and duration asked (a move); otherwise it stops that request's gate process at once, as at the session's end, and
the call fails. The gate's own process then waits for the person's answer, checks again at the time
of use and carries the action out, or records the refusal; `read_request` reads `gate.py status`. One request of the
lease is open at a time: a second is refused by the gate while the first waits, so a person never has two of one
session to answer. The lease's token goes to the gate in `RB1_LEASE`, never on a command line, where `ps` would show it
while a flash waits. Everything the gate checks stays in the gate: the lease, one action at a
time, the target `unknown`, the manifest's signature and fields, the image's digest, the sequence rule, every check
`PASS` for one commit with the image those checks built and the current twin version, and the physical gate before the
request, after the approval and right before the write (see the [bench's README](../../bench/README.md#the-flash-gate)).

The server passes no path an agent gives: the manifest and the image are the build server's for a sequence number (a
link there is refused), the check results are the configuration's `build_results`, and the twin version the gate
compares is the configuration's `bench.twin_version`. The gate runs with a clean environment: `PATH`, `HOME`, the
bench's paths and settings of the configuration, nothing else of the server's (no key, no other bench).

## Guardrails

Each has a test in [`tests/test_guardrails.py`](tests/test_guardrails.py) (the real gate, no QEMU; every request ends at
the console) or [`tests/test_dev_key.py`](tests/test_dev_key.py) (QEMU).

| Guardrail | How | Test |
| --- | --- | --- |
| No tool approves, sets the robot's state, turns the motion switch on or recovers | The tools are the seven above; each runs one of the gate's commands `state`, `log`, `lease`, `power`, `flash`, `move`, `status`; `console.py` is never run | `NoToolCanApproveOrChangeTheRobot.test_the_tools_are_reads_the_lease_power_and_requests_only`, `test_every_tool_runs_a_fixed_gate_command_and_never_the_console`, `test_no_call_changes_the_robots_inputs_or_turns_the_motion_switch_on` |
| Approval only at the console | A request is returned pending; the server never decides it | `NoToolCanApproveOrChangeTheRobot.test_a_request_is_never_approved_by_the_server` |
| Deny by default, by tier | A role is granted tiers (`observe`, `test-move`, `persistent-write`); an unknown role has none; the lease and power need an acting tier | `DenyByDefault`, `Tiers` |
| Closed arguments | No tool takes a path, a key, results or a manifest; numbers within bounds; unknown tools refused, also before the SDK | `ClosedArguments`, `McpLayer` |
| A test move's bounds | The configuration's speed, turn and duration, refused by the server before any gate process runs, with values the gate itself would accept | `MoveBounds` |
| The lease | A request needs this session's lease; another session cannot take it; the token is never returned or audited, and is on no process's command line while a request waits | `Lease`, `OneRequestAndTheToken.test_the_token_is_in_no_command_line_while_a_request_waits` |
| One request at a time | A second request of the session is refused while the first waits; the request the gate names is checked against the call, and one that is not the call's is stopped at once (it expires); a failure that is not the gate's `refused:` line is an error | `OneRequestAndTheToken`, `ARequestTheCallDoesNotTake` |
| A session that ends ends its requests | On exit (stdin closed) and on SIGTERM, SIGHUP and SIGINT, the gate processes of requests not begun are stopped under the bench's state lock, so they expire and cannot be approved; an action begun is left to finish; the lease is given back. `lease release` gives the lease back and then stops the lease's requests not begun the same way, so none stays pending at the console | `SessionEnd` (the last one through the real MCP server over stdio), `LeaseRelease` |
| The server's paths | The sample, its state and configuration, the bench state, flash file, bootloader folder and manifest key, and the build server's results and signed images (owned by root, the server's user or `trust.readers`) are refused when others could write or replace them | `TrustedPaths` |
| The gate decides | The gate's refusals come back as the tool's error, with no request (a `BLOCKED` check, another twin version, no running board for a move); a pending flash shows the manifest | `TheGateDecides` |
| Clean environment | Only the configured bench; a private key as the manifest key and unknown gate settings refuse the start | `CleanEnvironment` |
| Audit | Every call with its tier, outcome, request ID and build digest | `Audit` |
| The sixth seeded difficulty | An image signed with MCUboot's development key is refused by the gate (its digest is not the manifest's payload; with the agent's own manifest, the manifest's signature) and, written around the gate, by the bootloader | `test_dev_key.py` |

## Trust boundary

As in the in-vehicle scenario's [Guardrails](../../../in-vehicle-dev-server/README.md#guardrails) and the bench's
[Trust boundary](../../bench/README.md#trust-boundary): on one machine these controls show how the gate works but are
not a boundary against the agents. An agent's shell runs as the same user as Kiro Crew, so it can run `console.py`
itself, approve its own request, set the robot's state, rewrite the flash file or the bench state, and run QEMU without
the gate. The real boundary is a separate user or container, which the agents cannot reach, for the bench state, the
board and this server.

On exit the server stops only the requests that have not begun. An approved flash or move that has begun runs to its
end in the gate's own process (stopping a write half-way would leave the board `unknown`), and its result is in the
bench's record; the person at the console can still stop a move with the motion switch.

## Configuration

[`config.example.toml`](config.example.toml): the sample (for `bench/lib/gate.py`), the server's state, the bench's
state directory, flash file, bootloader folder and manifest public key, the build server's published results and
signed images, the current twin version, the lease holder's name, the bounds of a test move, the gate's settings
(`RB1_APPROVAL_TIMEOUT_S`, `RB1_TRIAL_TIMEOUT_S`, `RB1_LEASE_S`, `RB1_SOCK_DIR`, `QEMU` only), the roles and their
tiers, timeouts and the gate's `PATH` (QEMU on it).

## Running

On the bench host, with QEMU and Python 3.11 or later, as root once:

```bash
useradd --system --create-home rb1bench
python3 -m venv /opt/rb1-robotserver && /opt/rb1-robotserver/bin/pip install /srv/sample/mcp/robot
```

`rb1bench` owns the bench state, the flash file and the server's state, and needs read access to the build server's
results and signed images (for example through a group); the person at the operator console runs `console.py` as
`rb1bench` too. The agents' user starts the server as `rb1bench` with one fixed command line:

```text
agent ALL=(rb1bench) NOPASSWD: /opt/rb1-robotserver/bin/python -I -m rb1robot --config /srv/rb1-robot/config.toml --role developer
```

In Kiro, an agent configuration names it as the `build` server's README shows, with `"robot"` and `rb1robot`.

## Tests

```bash
RB1_KEY=~/workplace/robot-bench/keys/bench-ec-p256.pem RB1_CANDIDATES=~/workplace/robot-bench/candidates \
  python3 tests/test_guardrails.py
RB1_KEY=... RB1_CANDIDATES=... RB1_BOOTLOADER_DIR=~/workplace/robot-bench/mcuboot \
  RB1_DEV_KEY=~/workplace/robot-bench/mcuboot/mcuboot-dev-keys/root-ec-p256.pem python3 tests/test_dev_key.py
```

From this folder, with the server's virtual environment (and `imgtool` on `PATH` or in `IMGTOOL`). The server checks who
can write its paths, so the test folders and the repository checkout must not be writable by others or by a group that
is not the user's own, also in a container (a checkout mounted there keeps its modes). A group-writable folder anywhere
in a path's chain is refused when its group has other members, such as `staff`, the primary group of every local user on
a Mac; with the default umask 022 no folder is group-writable. A checkout made with umask 002 (the default on some Linux
hosts, DCV among them) is group-writable and the server refuses it: run `chmod -R go-w` on the sample (and on the
server's own folders) before the first start. Without the MCP SDK (`mcp==2.3.0`, the version `pyproject.toml` pins), 11
tests of `test_guardrails.py` are skipped (the MCP-layer test and the `SessionEnd` cases through the real server over
stdio): install it before a re-test. The inputs are the bench's ([bench/README.md](../../bench/README.md#tests));
`test_dev_key.py` also loads the `build` server (`../build`) and signs through its signing step. In the bench's board
image (QEMU 8.2.2), with the repository mounted read-only and a scratch folder for `RB1_TEST_TMP` and `RB1_SOCK_DIR`,
the same two commands run with `python3`; the MCP-layer test is skipped there, as the image has no MCP SDK.

## Last run

2026-12-14, on a Mac (Apple silicon), Python 3.13.3, MCP Python SDK 2.3.0, imgtool 2.5.0:

| Test | Host, QEMU 11.1.3 (Homebrew) | Board image (`rb1-board`), QEMU 8.2.2, Python 3.12.3 |
| --- | --- | --- |
| `test_guardrails.py` | 17 OK, 20 s | 16 OK, 1 skipped (no MCP SDK in the image), 14 s |
| `test_dev_key.py` | OK, 9.6 s: the signed image confirmed itself 0.11 s after MCUboot's jump; both dev-key images refused by the gate; the one written around it refused by MCUboot | OK, 8.2 s, the same three outcomes |

Over MCP stdio, started as `python -I -m rb1robot --config … --role developer`, the server listed its seven tools,
answered `state`, and refused `request_flash` with a `results` argument before the SDK.

## What is real and what is simulated

- **Real:** the flash gate of #76 and its checks, the manifest's ECDSA verification, imgtool's signatures, MCUboot 2.5.0
  on the emulated board, the flash file, the trial start and its confirmation.
- **Simulated:** the robot around the controller (its battery, stand and the person present are values set at the
  console or by the tests), and in the tests the person who approves or refuses (`alice`, through
  `robotstate.decide`, as the console does). The check results in `test_guardrails.py` and `test_dev_key.py` are
  fixtures in #72's format: build plan item 5's `fidelity.sh` and `twin.sh` are `BLOCKED` until item 3B, so no real
  run passes every check yet.

## Not here

- The optional AWS profile (AgentCore Gateway and Policy in front of this server).
- Releasing software to the main computer (scenario page, section 4): the main computer's app and update client are
  build plan item 2's second part, which is not in this stack.
- Telemetry beyond the gate's state and its record of a test move's answer.

## Prerequisites, cost and cleanup

- QEMU on the bench host (GPL-2.0); Python 3.11 or later (PSF-2.0); the MCP Python SDK 2.3.0 (MIT) and cryptography
  (Apache-2.0 or BSD-3-Clause), for the gate's manifest check, from [`pyproject.toml`](pyproject.toml).
- It runs on the bench host and costs nothing beyond it.
- Cleanup: delete the virtual environment, the server's state folder, the sudoers line and the `rb1bench` user; the
  bench's own state is the bench's README's.
