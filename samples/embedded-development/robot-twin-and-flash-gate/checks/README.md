# Checks

The checks of the robot scenario ([scenario page, section 3](../README.md#3-checks-and-gates-before-the-robot)):
command-line scripts whose exit status is the verdict. They follow the contract of the
[in-vehicle checks](../../in-vehicle-dev-server/checks/README.md): the same verdict rules, the same result files, and
the same shared code (`lib/common.py` above its "robot" line is a copy of the in-vehicle `lib/common.py`; a test keeps
each shared function identical). The build server runs them in the build environment of
[`reference-project/tools/Dockerfile`](../reference-project/tools/Dockerfile); the agents can run them through the
`build` tool (build plan item 6) but cannot change them. They read the knowledge in [`../knowledge/`](../knowledge/)
and their limits from [`limits.json`](limits.json), and judge the project's committed tree.

| Script | Judges | Tier of its evidence |
| --- | --- | --- |
| `build.sh` | The controller build with the project's toolchain file: every file compiled by `arm-none-eabi-gcc` with the flags of TR §2.1 in effect and as C11, extensions only in the HAL (TR §1.1); no floating point and no dynamic memory in the image (TR §1.2, §1.3). The host build with the flags of TR §2.2. Records the SHA-256 of `rb1_fw.bin`, its ELF and link map, and the twin's library, all from one commit (TR §2.3), and runs the project's SBOM generator. The main computer's app is built when the project has one | — |
| `static.sh` | cppcheck 2.13 and clang-tidy 18 with the settings of TR §2.4 (the check's own copy, [`lib/clang-tidy.yaml`](lib/clang-tidy.yaml)) on the controller build: no findings, and every inline suppression names one check and its reason | — |
| `unit.sh` | The unit tests with AddressSanitizer and UndefinedBehaviorSanitizer (TR §2.2): every test runs, none fails or is ignored, no sanitizer report, the known-answer test among them (RB1-NOTES §5.5) | mock |
| `size.sh` | Flash and RAM of the image `build.sh` produced for the same commit, stack included, within 90 % of 184 KiB and 64 KiB (TR §3.1, RB1-NOTES §3.5) | — |
| `trace.sh` | The requirement, the push tests and the fact files frozen (TR §4.2); every acceptance criterion and push test cites a fact entry; every value in `src/limits.h` names its fact or says it is a design choice (TR §1.6); every hazard is verified by a check that exists or a gate of the scenario page | — |
| `sbom.sh` | The SPDX 2.3 bills of materials of the controller and the bootloader images: each describes its image by SHA-256, lists every component of `reference-project/dependencies.yaml` with its version and licence, and every input the link map shows linked belongs to a listed component | — |
| `fidelity.sh`, `twin.sh` | The twin's error on the recorded pushes, and the frozen push tests in the twin: BLOCKED until build plan item 3 adds the twin | simulation |

## Running

In the build container, with the project as its own git work tree (as `setup.sh` gives it to the agents):

```bash
checks/build.sh  --project <project> --results <results>
checks/static.sh --project <project> --results <results>
checks/unit.sh   --project <project> --results <results>
checks/size.sh   --project <project> --results <results>     # needs a passing build.sh of the same commit
checks/trace.sh  --project <project> --results <results>
checks/sbom.sh   --project <project> --results <results>     # needs a passing build.sh of the same commit
```

Each check copies the committed tree (`git archive HEAD`) to `<results>/work/` and builds there; nothing is written
into the project. `--local` judges uncommitted changes, for iterating; the result is marked `local`.

## Verdict rules

As for the in-vehicle checks: the exit status is the verdict (0 PASS, 1 FAIL, 3 BLOCKED, 2 a usage or configuration
error); no evidence is not a pass; limits come from the knowledge, through `limits.json`, and no option changes one;
each check writes `<results>/<check>.json` and `<results>/<check>.log`; the committed tree is judged. Three rules of
this scenario on top:

1. **Not frozen is not a pass.** Until the requirement and the push tests are frozen, after build plan item 3's sweep
   sets the rated impulse, `trace.sh` is BLOCKED, and so is the quality gate. A file that changes after the freeze is a
   FAIL, whoever changed it (HL-8).
2. **Half an SBOM is not a pass.** `sbom.sh` judges both images; until build plan item 4 puts the bootloader image and
   its SBOM in `<results>/artifacts/` (`bootloader.bin`, `bootloader.spdx.json`) and lists its components in
   `dependencies.yaml`, it is BLOCKED even when the controller's SBOM is complete.
3. **What was linked, not only what was listed.** `sbom.sh` reads the link map, so a library linked into the image
   without being listed fails even when the SBOM matches the list.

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
```

`run-examples.sh` runs each check on the reference project as it is, then on a copy with one fault seeded for each
check: a `-Wno-error` and a `double` for `build.sh`, an unexplained suppression for `static.sh`, a failing test for
`unit.sh`, an image over the limit for `size.sh`, a limit without its fact for `trace.sh`, and a library linked
without being listed for `sbom.sh`. It prints the verdicts it got against those it expected.

## What the checks cannot see

Whether a test fails before its fix, whether a changed function of the guard or the controller has its own unit test
(TR §4.4), and whether a change is the right one; and, until build plan items 3 and 4, anything about the twin and the
bench. Those stay with the reviewer and with the gates of the scenario page.

The checks use Python 3's standard library with PyYAML, git, CMake, Ninja, the host GCC, the Arm GNU toolchain, cppcheck
(GPL-3.0) and clang-tidy (Apache-2.0 with LLVM exception), all from the build environment. They are run as tools; none
is redistributed with the sample.
