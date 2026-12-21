# Checks

The checks of the robot scenario ([scenario page, section 3](../README.md#3-checks-and-gates-before-the-robot)):
command-line scripts whose exit status is the verdict. They follow the contract of the
[in-vehicle checks](../../in-vehicle-dev-server/checks/README.md): the same verdict rules, the same result files, and
the same shared code (the code of `lib/common.py` above its "robot" line is the in-vehicle `lib/common.py`'s, except
two constants; a test compares it line by line). The build server runs them in the build environment of
[`reference-project/tools/Dockerfile`](../reference-project/tools/Dockerfile); the agents can run them through the
`build` tool (build plan item 6) but cannot change them. They read the knowledge in [`../knowledge/`](../knowledge/)
and their limits from [`limits.json`](limits.json), and judge the project's committed tree.

| Script | Judges | Tier of its evidence |
| --- | --- | --- |
| `build.sh` | The controller build with the project's toolchain file: every file in the tree, compiled by `arm-none-eabi-gcc` with the flags of TR §2.1 in effect (response files read) and as C11, extensions only in the HAL (TR §1.1, §1.5); every object in the image compiled that way or from the toolchain's own libraries; no variable-length array, no floating point in sources, headers or the image's symbols, no dynamic memory (TR §1.2, §1.3). The host build with the flags of TR §2.2. Records the SHA-256 of `rb1_fw.bin`, its ELF and link map, and the twin's library, all from one commit (TR §2.3), and runs the project's SBOM generator. The main computer's app is built when the project has one | — |
| `static.sh` | cppcheck 2.13 and clang-tidy 18 with the settings of TR §2.4 (the check's own copy, [`lib/clang-tidy.yaml`](lib/clang-tidy.yaml)) on the controller build: no findings, and every inline suppression names one check and its reason | — |
| `unit.sh` | The unit tests with AddressSanitizer and UndefinedBehaviorSanitizer (TR §2.2), every object of every test binary built with them: every test runs within its time limit, none fails or is ignored, no sanitizer report, the known-answer test among them (RB1-NOTES §5.5) | mock |
| `size.sh` | Flash (the larger of the ELF's stored bytes and the `.bin`) and RAM (every writable, copied or reserved segment, stack included) of the image `build.sh` produced for the same commit, within 90 % of 184 KiB and 64 KiB (TR §3.1, RB1-NOTES §3.5) | — |
| `trace.sh` | The requirement, the push tests and the fact files frozen, with nothing left *to be set* (TR §4.2); every acceptance criterion cites a fact entry, and every setting and threshold of the push tests is a reference to one; every `#define` in `src/limits.h` names its fact or says "design choice" (TR §1.6); every hazard is verified by a check that exists or a gate of the scenario page | — |
| `sbom.sh` | The SPDX 2.3 bills of materials of the controller and the bootloader images: each describes its image by SHA-256 and SHA-1, lists every component of `reference-project/dependencies.yaml` with its version and licence, and explains each `LicenseRef-` with the list's text; every input each image's link map shows in the image belongs to a listed component (for the bootloader, to exactly one) | — |
| `fidelity.sh` | The twin's error on the frozen recorded pushes (`twin/data/recorded-pushes/`): each push estimated from the start of its trace without the twin, replayed in the twin with the firmware the robot ran, and compared in peak tilt, time to recover and the verdict on AC-1 to AC-5 against the thresholds of the verification plan ([`twin/verification-plan.md`](../twin/verification-plan.md) §4, §5); BLOCKED when the dataset's manifest is not the frozen one, the firmware is not the robot's or a push cannot be estimated | simulation |
| `twin.sh` | The frozen push tests in the twin with the candidate's host build in the loop: every seed of every test point meets AC-1 to AC-5 at its fraction of PUSH-RATED; BLOCKED until `fidelity.sh` passed on the same twin version, while PUSH-RATED is not set, or when the library is not the build its record names | simulation |

## Running

In the build container, with the project as its own git work tree (as `setup.sh` gives it to the agents; a project
that is a subdirectory of a work tree is BLOCKED):

```bash
checks/build.sh  --project <project> --results <results>
checks/static.sh --project <project> --results <results>
checks/unit.sh   --project <project> --results <results>
checks/size.sh   --project <project> --results <results>     # needs a passing build.sh of the same commit
checks/trace.sh  --project <project> --results <results>
checks/sbom.sh   --project <project> --results <results>     # needs a passing build.sh of the same commit
```

Each source check copies the committed tree (`git archive HEAD`) to `<results>/work/` and builds there; nothing is
written into the project. `build.sh` empties `<results>/artifacts/` first. `--local` judges uncommitted changes, for
iterating; the result is marked `local`.

`sbom.sh` reads what `build.sh` left in `<results>`: `build.json` (a PASS of the same commit), the committed tree's
`work/build/tree/dependencies.yaml` and the controller build's `work/build/controller/compile_commands.json`, and in
`artifacts/` the controller's image, link map and SBOM with the digests `build.json` recorded. The bootloader's five
files come from its own build: for `sbom.sh`, after `build.sh`, copy `bootloader.bin`, `.map`,
`.compile_commands.json` and `bootloader-record.json` from the bootloader build into `<results>/artifacts/` and write
`bootloader.spdx.json` there with `tools/make-sbom.py --image bootloader` from the same `dependencies.yaml`
(`bench/README.md` of build plan item 4, "Hand-over to the sbom check", gives the commands).

`fidelity.sh` and `twin.sh` need MuJoCo, so they run in the twin's environment, not the build environment: the twin's
image (`twin/tools/Dockerfile`) with PyArrow added for the recorded pushes (`twin/fidelity/Dockerfile`). They judge
builds, not a git tree: `--run` is a build directory with `candidate.json` (the build record, with the SHA-256 of
`build-host/librb1_fil.so`) and that library, as `rehearsal/seed-checks/make-candidates.sh` writes them. The sample is
mounted read-only; the builds and the results are mounted from outside it:

```bash
docker build -t rb1-twin twin/tools/
docker build -t rb1-twin-fidelity twin/fidelity/
RUN=$HOME/rb1-twin-run    # the builds in $RUN/candidates, the results in $RUN/results
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v "$RUN":/run-out -w /sample rb1-twin-fidelity \
  checks/fidelity.sh --run /run-out/candidates/baseline --results /run-out/results
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v "$RUN":/run-out -w /sample rb1-twin-fidelity \
  checks/twin.sh --run /run-out/candidates/travel-term --results /run-out/results   # reads results/fidelity.json
```

`fidelity.sh --run` is the release firmware the robot ran when it was recorded (`baseline`; the dataset's
`rb1-recording.json` names its source commit and controller image, and a build of another firmware is BLOCKED).
`--dataset` defaults to `twin/data/recorded-pushes`; any other folder is judged only if its manifest has the SHA-256 of
`limits.json`. `twin.sh` reads the `fidelity.json` of the same `--results` folder and is BLOCKED unless it is a PASS
for the current twin version. How the `build` server hands its builds to these checks is build plan item 6; on a Mac
outside a container the library is `librb1_fil.dylib`, which these two checks do not look for.

## Verdict rules

As for the in-vehicle checks: the exit status is the verdict (0 PASS, 1 FAIL, 3 BLOCKED, 2 a usage or configuration
error); no evidence is not a pass; limits come from the knowledge, through `limits.json`, and no option changes one;
each check writes `<results>/<check>.json` and `<results>/<check>.log` (a usage error writes neither, as in the
in-vehicle checks); the committed tree is judged. Three rules of
this scenario on top:

1. **Not frozen is not a pass.** Until the requirement and the push tests are frozen, after build plan item 3's sweep
   sets the rated impulse, `trace.sh` is BLOCKED, and so is the quality gate. A file that changes after the freeze is a
   FAIL, whoever changed it (HL-8).
2. **Half an SBOM is not a pass.** `sbom.sh` judges both images; until build plan item 4 puts the bootloader image,
   its SBOM and its build's evidence in `<results>/artifacts/` (`bootloader.bin`, `bootloader.spdx.json`,
   `bootloader.map`, `bootloader.compile_commands.json`, `bootloader-record.json`) and lists its components in
   `dependencies.yaml`, it is BLOCKED even when the controller's SBOM is complete.
3. **What was linked, not only what was listed.** `build.sh` and `sbom.sh` read the controller's link map: an object
   in the image that was not compiled through `compile_commands.json` fails the build, and one that no component of
   the dependency list claims fails the SBOM, even when the SBOM matches the list. `sbom.sh` reads the bootloader's
   link map the same way: `bootloader-record.json` must give the SHA-256 of the image, map and compile database that
   are there, and every input of the map must belong to exactly one bootloader component, so TinyCrypt linked but
   left out of the list (and so of the SBOM) fails. A component with `links` that claims no input fails too (a stale
   entry); one with `links: []`, such as cmsis_6 (headers only), claims nothing on purpose. The bootloader's `links` are
   in the notation of its build (`bench/tools/Dockerfile.mcuboot`): `<folder>/` of the west workspace at `/ws`,
   `build:<path>` for a file or folder its build generates (under the one build folder of the compile database), and
   `lib<name>.a` for an archive of the toolchain (under the folder of the one compiler the database names). An archive
   member is traced to its source through the database by its CMake target (`lib<target>.a`, `CMakeFiles/<target>.dir/`)
   and file name. A link-map input whose source the database does not give exactly once, a source or archive outside
   those folders, and a `links` entry of another form fail with the reason; the check does not guess.

## The freeze record

`checks/frozen.json` is written by the person who approves the frozen requirement and tests (build plan item 1, after
item 3's sweep), in the change that freezes them:

```json
{"status": "frozen", "approved": {"by": "<name>", "at": "<date>"},
 "files": {"requirement.md": "<sha256>", "tests/push-tests.yaml": "<sha256>",
           "facts/parameters.yaml": "<sha256>", "facts/rules.yaml": "<sha256>"}}
```

The SHA-256 values are those of the files under `knowledge/` (`sha256sum`). `trace.sh` also refuses a freeze while a
fact entry still has a value *to be set*.

## Examples and tests

```bash
python3 checks/test/test_checks.py          # Python 3, git and PyYAML
checks/examples/run-examples.sh <scratch>   # in the build environment: every check on the reference project, and
                                            # each with a seeded fault that it must catch
checks/examples/run-examples.sh --twin <candidates> <scratch>   # in the twin's environment: fidelity.sh and twin.sh
```

`run-examples.sh` runs each check on the reference project as it is, then on copies with one fault seeded each: for
`build.sh` a `-Wno-error`, a `double`, a variable-length array, a float literal in a header and a library compiled
without the team's flags; for `static.sh` a suppression without its check and reason; for `unit.sh` a loosened guard
and tests linked to the firmware without sanitizers; for `size.sh` an image and a RAM buffer over the limit; for
`trace.sh` a limit without its fact; for `sbom.sh` a library linked without being listed, and the bootloader's SBOM
from excerpts of build plan item 4's real link map and compile database
([`examples/fixtures/bootloader/`](examples/fixtures/bootloader/README.md)), complete and with TinyCrypt left out of
the list. It prints the verdicts it got against those it expected. With `--twin`, on copies of the sample's checks,
knowledge and twin and with the candidates of `rehearsal/seed-checks/make-candidates.sh`: `fidelity.sh` on the frozen
recordings, with MOTOR-STALL 30 % higher in the copy's fact entries (the twin is changed, the recordings are not), with
a recorded file changed and with a firmware the robot did not run; `twin.sh` without a fidelity result, while
PUSH-RATED is not set, and with a copy of the fact entries that sets it to 0.45 N·s, for `travel-term` and
`capped-recovery` (BLOCKED while `fidelity.sh` fails).

## What the checks cannot see

Whether a test fails before its fix, whether a changed function of the guard or the controller has its own unit test
(TR §4.4), and whether a change is the right one; and, until build plan item 4, anything about the bench. The twin's
checks see the twin's error only on synthetic recordings (`twin/verification-plan.md` §2, §6). Those stay with the
reviewer and with the gates of the scenario page.

The checks use Python 3's standard library with PyYAML, git, CMake, Ninja, the host GCC, the Arm GNU toolchain, cppcheck
(GPL-3.0-or-later) and clang-tidy (Apache-2.0 with LLVM exception), all from the build environment. They are run as
tools; none is redistributed with the sample.