# `build` MCP server

The agents' only way to build RB-1's controller firmware, to run the team's checks on it and to have an image signed
([scenario page, section 4 and "Action gate"](../../README.md#4-tool-connectors-with-guardrails)). The guardrails live
in the server, whatever the agent session allows. It is the in-vehicle
[`build` server](../../../in-vehicle-dev-server/mcp/build/README.md) written again for this scenario: the sandbox, the
trusted paths, the closed arguments, the audit and the rule that a check's result is published only when it is this
run's are that server's. The profiles, targets and checks are the robot's ([`checks/README.md`](../../checks/README.md),
build plan item 5, #72), and two parts are new: the bootloader's hand-over to `checks/sbom.sh` and the signing step.
The in-vehicle server's repair count, the bench's results and the evidence page are not here.

## Tools

| Tool | Permission class | What it does |
| --- | --- | --- |
| `workspace_status` | read-only | HEAD, branch and uncommitted changes of the agents' work tree |
| `configure` | controlled-write | CMake configure of the work tree for a profile: `controller` (the project's `cmake/arm-none-eabi.cmake`) or `host`, into the server's build folder for that profile |
| `build` | controlled-write | Ninja build of a configured profile; target `rb1_fw.elf`, `rb1_fil` or `all` |
| `run_check` | controlled-write | One of the checks `build`, `static`, `unit`, `size`, `trace`, `sbom`, `fidelity` or `twin`, on a clean clone of the committed HEAD, with `--project` and `--results` only; returns the verdict from the exit status (0 PASS, 1 FAIL, 3 BLOCKED). After a passing `build`, the server adds the bootloader's files and SBOM ([below](#the-bootloaders-hand-over)) |
| `read_result` | read-only | A check's last published result and the tail of its log |
| `read_log` | read-only | The tail of the last configure or build log of a profile |
| `sign` | sign | Signs the controller image of the published results and writes its manifest, if the checks allow it ([below](#the-signing-step)); takes no argument |

No tool takes a command, a path, a key, a sequence number, a check option or a limit. No tool commits, pushes, flashes
or approves: flashing is the [`robot` server](../robot/README.md)'s, approved at the operator console.

## Isolation

As in the in-vehicle server: configuring and building runs the project's own code, so everything that touches it runs in
a container of the image of [`reference-project/tools/Dockerfile`](../../reference-project/tools/Dockerfile)
(`rb1-build`) started for the one call: no network, a read-only root, no capabilities, no new privileges, a fresh home
on a temporary file system, at most 1024 processes, the server's user and group IDs, and only these mounts, at their
host paths:

| Call | Read-only | Read-write |
| --- | --- | --- |
| `workspace_status` | the work tree | none |
| `configure`, `build` | the work tree | `builds/<profile>` of the state |
| `run_check`, taking HEAD | the work tree, then the bundle | a scratch folder for `git bundle` of HEAD, then `run/` for the clone |
| `run_check` | the sample's `checks/` and `knowledge/`, and of `twin/` and `reference-project/` what the check reads (the table below; never the sample's root, `rehearsal/` or `bench/`) | `run/`: the clean clone and a copy of the published results |
| the bootloader's SBOM, after a passing `build` | `run/` | `sbom-out/`, its output only |

The signing key, `signed/`, `sequence.json`, the logs and `audit.jsonl` are never mounted.

**Which image and which folders a check gets** is a fixed table in the server (`CHECK_SANDBOX`), not a setting: `build`,
`static`, `unit`, `size`, `trace` and `sbom` run in `sandbox.image` (`rb1-build`); `fidelity` and `twin` in
`sandbox.twin_image`, the twin's image with the fidelity layer (`rb1-twin-fidelity`: `twin/tools/Dockerfile`, then
`twin/fidelity/Dockerfile`, #74 and #89), whose Python with MuJoCo is in `/opt/rb1-twin/venv`: the sandbox's `PATH`
(`environment.path`) starts with `/opt/rb1-twin/venv/bin`, as the `twin` server's does, or the twin checks run the
system `python3` and are `BLOCKED`. All eight publish to the one `results/` folder that `sign` and the flash
gate read; the `twin` server's runs never write there. `docker run --pull never`: an image that is not built on the
host is an error, never one fetched by its name. **Until `rb1-twin-fidelity` is built** on the host (`docker build -t
rb1-twin twin/tools/`, then `docker build -t rb1-twin-fidelity twin/fidelity/`, as in
[`checks/README.md`](../../checks/README.md)), `fidelity` and `twin` are therefore `ERROR` ("No such image" in their
log), so `sign` refuses.

Of the sample, each check mounts read-only `checks/` and `knowledge/`, and of `twin/` and `reference-project/` only the
parts its code reads:

| Check | Of `twin/` and `reference-project/` | Why |
| --- | --- | --- |
| `build`, `static`, `unit`, `size`, `sbom` | nothing | they read the project, `checks/` and `knowledge/` only |
| `trace` | all of `twin/` but `data/` and `tools/`: `README.md`, `verification-plan.md`, `model/`, `harness/`, `tests/`, `identify/`, `fidelity/`, `params.yaml` | `check_trace.py` checks the fall values in the twin's `.md`, `.py`, `.xml` and `.yaml` files, the facts its model and harness cite, and `twin/params.yaml` when there; `tools/` holds none of those files |
| `twin` | `twin/model/`, `twin/harness/`, `twin/identify/`, `twin/fidelity/`, `reference-project/tools/` | the push tests, with what the `twin` server's push tests get (`PUSH_MOUNTS`), and `twin/fidelity/fidelity.py`, which loads the twin for `check_twin.py` |
| `fidelity` | all of `twin/` and `reference-project/` | the twin judged on the recorded pushes, `twin/data/` |

Two tests keep the table with the code. One reads each check's code from `checks/lib/check_<name>.py` and fails when
it imports or opens a file of the sample outside the check's mounts (`WhatChecksRead`; without `twin/fidelity/` the
`twin` check was `BLOCKED`, "no twin or no twin/fidelity in this release", on the server). The other fails when a
top-level part of `twin/` is neither mounted for `trace` nor listed as left out on purpose (`data/`, `tools/`).

`checks/` and `knowledge/` must be in the sample; the other parts are mounted when the sample has them at the server's
start, as a folder or a file with no second name (hard link) and not a link, in a folder that is not a link. A hard
link inside a mounted folder (say `twin/harness/`) to a file of `twin/data/` is not caught: the folder is mounted whole.
Only root or the server's user can make one, as the server refuses a sample anyone else can write. Each call is
refused when one of the parts, or `twin/` or `reference-project/`, was replaced since (by a link to the same one, too),
and so is a `run_check` in which one was replaced while HEAD was taken; a check during which one was replaced is an
`ERROR`, and its output is not returned. A part is pinned by its identity, not its content: a file saved by an editor
(a new file under the old name) also refuses every call, until the server is restarted.

**The agents' user must not be able to read `rehearsal/`.** It holds the answer keys (the reference model, the
generators, the candidate firmwares). The checks run the agents' code and the log tail comes back in `run_check` and
`read_result`, so a check never mounts it; and on the host, the sample the server reads is the server's, with
`rehearsal/` not readable by the agents' user (mode 700 for `rb1build`, or not on the agents' host at all).

**Only the fidelity check gets `twin/data/`.** It holds the recorded pushes, which only the fidelity check judges the
twin on (the `twin` server never gives them to a push test); the build checks run the project's code, and neither
`trace` nor the `twin` check reads them. So `trace` misses a fall value stated in `twin/data/` (its READMEs), and a
new top-level part of `twin/` fails the tests until it is added to the table or to the parts left out on purpose.

What a build check publishes: its result, log and diff; the files of `artifacts/` that the later checks and the signing
step read, each only with the SHA-256 recorded for it (by the check in its `inputs`; for the bootloader's five files, by
the server when it put them there), and no file without one, except the controller's SBOM `rb1_fw.spdx.json`, which
`checks/build.sh` names in `details.sbom` but records no SHA-256 of; and its work folder `work/build/` (the committed
tree, the controller's link map and compile database), copied without links or FIFOs, because `checks/sbom.sh` reads
them from the same results. A work folder of more than 256 MiB of regular files turns the build result into an
`ERROR`. As in the in-vehicle server, a project can fool the check that builds it: the project's code
ran in that container and could change its work folder, so a verdict is what the check saw, and the person at the
gate still reviews the change. Git runs on the agents' work
tree only inside a container; the server reads only the bundle's header. At start the server refuses its configuration,
state, sample and bootloader folders, and the folders above the work tree, when someone other than root or the
server's user could write or replace them; before each call it refuses when a mounted folder is no longer the one it
checked.

## The bootloader's hand-over

`checks/sbom.sh` judges the bootloader from five files in `<results>/artifacts/` (#72, `checks/README.md` rule 2; the
[bench's README](../../bench/README.md#hand-over-to-the-sbom-check-build-plan-item-5) names them), and
`checks/build.sh` empties `artifacts/` first. So after a `run_check build` that passed, the server copies
`bootloader.bin`, `bootloader.map` and `bootloader.compile_commands.json` from `paths.bootloader` (the output folder of
`bench/tools/build-mcuboot.sh`), each only with the SHA-256 that `bootloader-record.json` gives for it, and the record
itself. It then runs the project's own `tools/make-sbom.py --image bootloader` in the sandbox, with the run read-only
and only its output folder writable, and adds `bootloader.spdx.json`. A file that is missing or not its record's, or a
generator that fails, turns the build result into an `ERROR` record. The file names, `files.<name>`, the `/ws` west
workspace of the compile database and the three forms of `links` are as #72 reads them; this server changes none of
them.

## The signing step

`sign` reads only the server's published results and signs only when:

- every check of `checks/README.md` (`build`, `static`, `unit`, `size`, `trace`, `sbom`, `fidelity`, `twin`) is `PASS`:
  none `FAIL`, `BLOCKED`, `ERROR` or missing;
- all of them judged one committed source commit (`local` false, a 40-digit commit, not `-dirty`);
- `rb1_fw.bin` in the published `artifacts/` has the SHA-256 that `build.json` recorded
  (`details.artifacts.controller_image.sha256`); `publish` already copies an artifact only when it matches what the
  check recorded.

It then takes the next sequence number, signs `rb1_fw.bin` with imgtool as the robot notes give it (`imgtool sign
--header-size 0x200 --pad-header --pad --align 4 --slot-size 0x40000 --version 1.0.0+<sequence>`) and writes the
manifest of [`bench/lib/manifest.py`](../../bench/lib/manifest.py) (build plan item 4, loaded from the sample, not
copied), signed with the same key, into `signed/<sequence>/rb1_fw.signed.bin` and `manifest.json`. It returns the
sequence number, the commit, the build digest, the payload's SHA-256 and size, the manifest's SHA-256, the manifest
and the key ID (the SHA-256 of the public key).

- **The sequence number** is the server's: `sequence.json` records the last one, the next is one more (or
  `signing.first_sequence`, 2, as the factory image is 1). It is written before imgtool runs, so a signing that fails
  uses its number up: a number is never given twice and never goes down. An unreadable record refuses until a person
  checks it. The gate refuses a number lower than the board's (the bootloader does not, see the bench's README).
- **The key** is `signing.key` in the configuration: a regular file (not a link) of the server's user, mode 600 or 400,
  outside the work tree, the state, the sample and the bootloader folder. imgtool runs on the server, outside the
  sandbox, with a clean environment. No configuration error names the path; every refusal, every audit line and
  `logs/sign.log` (imgtool's output) has the path replaced and any line with the key's content removed; no tool returns
  either. The sample's key is a test key; the bootloader is never built with MCUboot's development keys.

## Guardrails

Each has a test in [`tests/test_guardrails.py`](tests/test_guardrails.py).

| Guardrail | How | Test |
| --- | --- | --- |
| Deny by default | A call runs only when the role of `--role` grants the tool's class; `sign` is a class of its own; an unknown role has none | `DenyByDefault` (all three) |
| Closed arguments | Profiles, targets, checks and log kinds from fixed lists; an unknown tool, an extra or missing argument or a value that is not a string is refused and audited, also before the SDK would reject it | `ClosedArguments`, `DenyByDefault.test_unknown_tools_extra_and_missing_arguments_are_refused_and_audited`, `McpLayer.test_a_sign_call_with_a_key_is_refused_before_the_sdk_and_audited` |
| The server's paths are not the agents' | State, checks and bootloader outside the work tree; relative paths refused | `ServerPaths.test_server_paths_inside_the_work_tree_are_rejected`, `test_a_relative_key_or_path_is_rejected` |
| Only the committed HEAD, fixed check arguments | `--project` and `--results` only, never `--local`, on a clone | `Checks.test_fixed_arguments_on_a_clean_clone_and_never_local` |
| Results that are this run's | A result that disagrees with the exit status, is older than the call or judged another commit than the cloned HEAD becomes `ERROR` | `Checks.test_a_result_that_disagrees_or_is_old_is_not_published`, `test_a_result_for_another_commit_than_head_is_not_published` |
| Each check's image and folders | A fixed table: the twin checks in the twin's image, the others in `rb1-build`; `checks/` and `knowledge/` read-only, of `twin/` and `reference-project/` only what each check reads, `twin/data/` for `fidelity` alone, never `rehearsal/`; all eight in one results folder, which signs; every file a check's code imports or opens in the sample is in its mounts | `Mounts.test_each_check_runs_in_its_image_and_all_eight_publish_to_one_folder`, `test_a_check_mounts_only_the_parts_of_the_sample_it_reads_never_rehearsal`, `test_the_twin_check_mounts_twin_fidelity`, `test_in_the_container_a_check_cannot_read_rehearsal` (Docker: `rb1-build`, and `rb1-twin-fidelity` when built), `test_in_the_twin_image_the_twin_check_loads_the_twin_with_its_mounts` (Docker: `rb1-twin-fidelity`), `test_the_sandbox_path_finds_the_twin_images_python`, `WhatChecksRead` (both) |
| Mounts as checked | Read-only mounts carry `,readonly`; a mounted folder or file swapped after start, or while HEAD is taken, refuses the call, and one swapped during the check makes it an `ERROR` without its output; the container user is never root; `--pull never`, so an image not on the host is an `ERROR`, not fetched | `Mounts.test_read_only_mounts_are_readonly_and_the_run_folder_is_not`, `test_an_image_not_on_this_host_is_an_error_never_pulled` (Docker), `test_a_mounted_folder_swapped_after_start_refuses_every_call`, `test_a_part_swapped_while_head_is_taken_refuses_before_the_check_runs`, `test_a_part_swapped_while_a_check_runs_makes_it_an_error`, `test_the_sandbox_user_is_never_root` |
| Artifacts with a recorded digest | No artifact without its SHA-256 (the SBOM `details.sbom` names excepted); a work folder above 256 MiB is an `ERROR` | `Artifacts` |
| The bootloader's files are its record's | Copied only with the recorded SHA-256; a mismatch is an `ERROR`; nothing on a failing build; the generator cannot write them | `BootloaderHandOver` (all four) |
| Signs only what every check passed | All eight `PASS`, one committed commit, the recorded image | `Signing.test_signs_only_when_every_check_passed` (FAIL, BLOCKED and ERROR of each check), `test_a_missing_check_a_local_result_or_two_commits_refuse`, `test_an_image_that_is_not_the_one_the_build_check_recorded_refuses` |
| imgtool's arguments and #76's manifest | The header, padding, slot size and version of the robot notes; a manifest the gate's `manifest.load` verifies | `Signing.test_the_image_and_manifest_as_the_gate_reads_them` |
| The sequence number only increases | Recorded before signing; a failed signing uses its number; unreadable refuses | `Signing.test_the_sequence_number_only_increases` |
| The key stays in the configuration | No argument names a key; the key's path and content in no result, error, audit line or log, even from an imgtool that prints them | `Signing.test_sign_takes_no_key_image_or_sequence`, `test_neither_the_key_nor_its_path_leaves_the_server`, `ServerPaths.test_a_key_inside_a_mounted_folder_or_others_can_read_or_a_link_is_rejected`, `test_no_configuration_error_names_the_key`, `Mounts.test_the_sandbox_options_and_what_a_check_mounts` |
| Audit | A `started` and an outcome line for every call; verdict and digest for a check; sequence and digests for a signing | `Audit` |
| Sandbox | Its docker options; `runner = "none"` only with `RB1_BUILDSERVER_UNSANDBOXED_FOR_TESTS=1` | `Mounts` |

The sixth seeded difficulty (an image an agent signs with MCUboot's development key) is tested end to end with the
`robot` server in [`../robot/tests/test_dev_key.py`](../robot/tests/test_dev_key.py).

## Trust boundary

As in the in-vehicle scenario's [Guardrails](../../../in-vehicle-dev-server/README.md#guardrails): on one machine, with
the server running as the agents' own user, these controls show how the signing step works but are not a boundary.
An agent's shell can then read the key file, sign an image itself and write the server's state. The real boundary is
a user of its own (`rb1build`, as in [Running](#running)) or a container the agents cannot reach, for the signing
step and its key. The server's user also starts containers, which on a default Docker installation is root on the host,
so that user is the server's alone.

## Configuration

[`config.example.toml`](config.example.toml): the paths (work tree, state, the sample's `checks/`, the bootloader
folder), the signing key and the first sequence number, the container image and its limits, the roles and their
classes, timeouts, the `PATH` inside the container and the tool commands (imgtool on the server).

## Running

On the build host, with Docker, git and Python 3.11 or later, as root once:

```bash
useradd --system --create-home rb1build && usermod -aG docker rb1build
docker build -t rb1-build /srv/sample/reference-project/tools
python3 -m venv /opt/rb1-buildserver && /opt/rb1-buildserver/bin/pip install /srv/sample/mcp/build
install -d -o rb1build -m 700 /srv/rb1-build/keys     # the signing key goes here, mode 600, owned by rb1build
```

`rb1build` owns the state and the key; root or `rb1build` owns the virtual environment, the configuration, the sample
and the bootloader folder; the agents' user owns only the work tree. None of them may be writable by group or others,
or the server refuses to start. On a host whose umask is 002 (the default on some Linux hosts, DCV among them) a
checkout and the folders made after it are group-writable, so before the first start run, as root:

```bash
chmod -R go-w /srv/sample /srv/rb1-build /opt/rb1-buildserver
```

`/srv/sample` is the sample folder, `samples/embedded-development/robot-twin-and-flash-gate/` of a clone of this
repository (the parent of `paths.checks`; all of it, as the server checks every file under it), `/srv/rb1-build` holds
the configuration, the state, the key and the bootloader folder, and `/opt/rb1-buildserver` is the virtual
environment. The agents' user starts the server as `rb1build` with one fixed command line, which also fixes the role:

```text
agent ALL=(rb1build) NOPASSWD: /opt/rb1-buildserver/bin/python -I -m rb1build --config /srv/rb1-build/config.toml --role developer
```

In Kiro, an agent configuration names it like this (the complete Kiro and Kiro Crew configurations are build plan
item 7):

```json
{
  "mcpServers": {
    "build": {
      "command": "sudo",
      "args": ["-n", "-u", "rb1build", "/opt/rb1-buildserver/bin/python", "-I", "-m", "rb1build",
               "--config", "/srv/rb1-build/config.toml", "--role", "developer"]
    }
  },
  "tools": ["@build"]
}
```

## Tests

```bash
python3 tests/test_guardrails.py      # from this folder, with the server's virtual environment
```

The tests run the server logic without a container (`sandbox.runner = "none"`), with stand-in checks and tools, the real
imgtool and `bench/lib/manifest.py`, and a key made for the test; what each call mounts is checked on the docker
arguments. They need git and imgtool 2.5.0 (installed with the server); the MCP-layer tests need the MCP SDK. The server
checks who can write its paths: a group-writable folder anywhere in a path's chain is refused when its group has other
members, such as `staff`, the primary group of every local user on a Mac; with the default umask 022 no folder is
group-writable. A checkout made with umask 002 (the default on some Linux hosts, DCV among them) is group-writable and
the server refuses it: run `chmod -R go-w samples/embedded-development/robot-twin-and-flash-gate` from the clone's root
(and on the server's own folders, see [Running](#running)) before the first start.

## Last run

2026-12-14, on a Mac (Apple silicon, Docker Desktop, linux/arm64 containers), Python 3.13.3, MCP Python SDK 2.3.0,
imgtool 2.5.0: 27 guardrail tests OK in 32 s.

Then the server's call path with its Docker sandbox (`rb1-build`, local image ID
`sha256:f3d7ce53a0208173e25a5567f55492f04a5d9795f159598270d133c70ca7d7c4`, the one of the twin's last run), on this
branch's `reference-project/` committed as its own work tree, with the checks of #72 at `083c422` copied beside the
sample for the run (they are not in this pull request's stack), the bootloader of `bench/tools/build-mcuboot.sh` and the
bench's test key:

| Check | Verdict | Time |
| --- | --- | --- |
| `build` | PASS, and the server's hand-over of the bootloader's files and SBOM | 4.4 s |
| `static` | PASS, no findings in 11 files | 5.0 s |
| `unit` | PASS, 53 tests in 11 binaries with `-fsanitize=address,undefined` | 7.3 s |
| `size` | PASS, flash 7436 B of 169574 B, RAM 4448 B of 58982 B | 2.1 s |
| `trace` | BLOCKED: the requirement and the push tests are not frozen yet (no `checks/frozen.json`) | 1.8 s |
| `sbom` | PASS, "both images have a complete SBOM" | 1.5 s |
| `fidelity`, `twin` | BLOCKED: #72's placeholders until build plan item 3B | 1.3 s, 1.8 s |

`sign` was then refused, naming `trace`, `fidelity` and `twin`. The first `sbom` run of that day failed ("the project
has no dependencies.yaml"): `checks/sbom.sh` reads `build.sh`'s work folder from the same results, which this server did
not publish then; it does now (Isolation). Over MCP stdio, started as `python -I -m rb1build --config … --role
developer`, the server listed its seven tools, answered `read_result`, and refused `sign` with a `key` argument before
the SDK.

The signing step after a passing set of checks ran only with check results in #72's format written by the tests
(`tests/test_guardrails.py`, and `../robot/tests/test_dev_key.py`, whose image the gate then flashed and the board
confirmed): no real set of checks passes yet.

## Not here

- The optional AWS profile (scenario page, "Optional AWS profile").
- The in-vehicle server's repair count (TR §5.1 has no robot counterpart in `checks/limits.json`), the bench's results
  and the evidence page (build plan item 8).
- A separate key for the manifest: one key signs the image and the manifest, as the bench's README says the signing
  step will.

## Prerequisites, cost and cleanup

- Docker on the build host; Python 3.11 or later (PSF-2.0); the [MCP Python
  SDK](https://github.com/modelcontextprotocol/python-sdk) 2.3.0 (MIT), pinned in [`pyproject.toml`](pyproject.toml) as
  in the in-vehicle servers; imgtool 2.5.0 (Apache-2.0) with cryptography (Apache-2.0 or BSD-3-Clause).
- It runs on the build host and costs nothing beyond it.
- Cleanup: delete the virtual environment, the `rb1-build` image, the state folder, the key, the sudoers line and the
  `rb1build` user. Keep `audit.jsonl` as long as the evidence of the change is kept.
