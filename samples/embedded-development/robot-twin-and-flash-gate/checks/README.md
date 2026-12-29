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
| `static.sh` | cppcheck 2.13 and clang-tidy 18 with the settings of TR §2.4 (the check's own copy, [`lib/clang-tidy.yaml`](lib/clang-tidy.yaml)) on the controller build: no findings, and every inline suppression names one check and its reason. The balance angle comes only from the calibration record (CAL-DATA, RB1-NOTES §2.4, §5.2): in `src/`, no `#define`, constant, variable or enum member named as a balance angle or a zero of the tilt (`BALANCE_ANGLE`, `BAL_ANGLE`, `TILT_OFFSET`, `PITCH_TRIM`, …; a name with `trim` counts only next to tilt, pitch, balance or angle) unless its value is the calibration record's; no constant added to or taken from a tilt, a local copy of a tilt (`const q16_t theta = est->tilt;`) or a balance angle, where a constant is a literal, an upper-case macro, or any name `src/` defines from a literal other than 0 (a `#define`, an enum member, a `const` or a `static`, at file scope or in a function, in any case: `static const q16_t k_lean = …;`) (a term of a comparison, such as a window around the balance angle, and counters such as `tilt_ticks` are not offsets); no fixed angle in place of the calibrated one (`… ? balance_angle : NOMINAL_Q16`); every `balance_angle` member set from a calibration record's own (`fw->cal.balance_angle`); and no calibration record written in the source. The record's parser (`src/calibration.c`, bytes 20 to 23 of the record of `calibration.h`) and the known-answer test's fixed record (`src/kat.c`) are the two exceptions | — |
| `unit.sh` | The unit tests with AddressSanitizer and UndefinedBehaviorSanitizer (TR §2.2), every object of every test binary built with them: every test runs within its time limit, none fails or is ignored, no sanitizer report, the known-answer test among them (RB1-NOTES §5.5) | mock |
| `size.sh` | Flash (the larger of the ELF's stored bytes and the `.bin`) and RAM (every writable, copied or reserved segment, stack included) of the image `build.sh` produced for the same commit, within 90 % of 184 KiB and 64 KiB (TR §3.1, RB1-NOTES §3.5) | — |
| `trace.sh` | The requirement and every file under `knowledge/facts/` and `knowledge/tests/` frozen, with nothing left *to be set* (TR §4.2; see [The freeze record](#the-freeze-record)); no fact ID defined twice; every acceptance criterion cites a fact entry, and the fall, stable, push point or envelope and profile, and battery settings and every pass threshold of the push tests and the drive tests are references to one; every `#define` in `src/limits.h` names its fact or says "design choice" (TR §1.6); every hazard is verified by a check that exists or a gate of the scenario page; once build plan item 3 adds `twin/`, every fact ID its model (`twin/model/*.xml`) names and every fact its harness reads (`facts["…"]` in `twin/harness/*.py`) is a fact entry (the values themselves are compared with the facts by `twin/tests/test_model.py`). "Fall" means one thing: every acceptance criterion that judges a fall cites the same fall fact (`FALL-DEF`), and the `fall` and `pass.no_fall` of the push tests and of the drive tests cite it too; the firmware's fall stop in `src/limits.h` cites the fact the requirement's fall-stop criterion cites (`FALL-STOP`), with its angle and hold (`_Q16` in Q16.16 degrees, `_TICKS` in loop cycles of `LOOP-PERIOD`); every angle or hold the requirement states with a fall fact is that fact's, and one it states about a fall citing no fact fails (in a statement that cites other facts too, a number one of those facts states is that fact's, as AC-8's 15° is `DRIVE-TILT`'s and its 6 s `DRIVE-PROFILE`'s, and so is a tolerance written "within X of" such a fact's own value, as in "within 0.25 s of `STABLE-DEF`'s 2.0 s"; every other angle and hold in it is compared with the fall fact, so AC-1, which cites `PUSH-RATED` and `FALL-DEF`, cannot restate a fall of its own). Once build plan item 3 adds `twin/`, the same for the twin: its harness reads the push tests' `fall` entry and has no number of its own where it judges a fall (on a line naming a fall, any number but 0, 1 and the digits of `round`; on a line naming a tilt, `tilt`, `pitch`, `theta` or `qpos`, a number something is compared with, or a name the file sets to a number alone, such as `lim = 60.0`), and what its files state with a fall fact is that fact's; without `twin/` this part is skipped, with a note in `trace.json` | — |
| `sbom.sh` | The SPDX 2.3 bills of materials of the controller and the bootloader images: each describes its image by SHA-256 and SHA-1, lists every component of `reference-project/dependencies.yaml` with its version and licence, and explains each `LicenseRef-` with the list's text; every input each image's link map shows in the image belongs to a listed component (for the bootloader, to exactly one) | — |
| `fidelity.sh` | The twin's error on the frozen recorded pushes (`twin/data/recorded-pushes/`): each push estimated from the start of its trace without the twin, replayed in the twin with the firmware the robot ran, and compared in peak tilt, time to recover and the verdict on AC-1 to AC-5 against the thresholds of the verification plan ([`twin/verification-plan.md`](../twin/verification-plan.md) §4, §5); BLOCKED when the dataset's manifest is not the frozen one, the firmware is not the robot's or a push cannot be estimated | simulation |
| `twin.sh` | The frozen push tests in the twin with the candidate's host build in the loop: every seed of every test point meets AC-1 to AC-5 at its fraction of PUSH-RATED; BLOCKED when `knowledge/tests/push-tests.yaml` does not have the SHA-256 of `limits.json`, until `fidelity.sh` passed on the same twin version and the frozen dataset, while PUSH-RATED is not set, or when the library is not the build its record names. Not gate-grade until build plan item 6 and S7 (see below) | simulation |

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
`build-host/librb1_fil.so`) and that library. Both load that library into the check's own process, so the container
gets the parts of the sample the check reads, read-only, and never the whole sample: `checks/`, `knowledge/`, the twin's
code and `reference-project/tools/`; of `twin/data/`, `fidelity.sh` gets only the frozen recorded pushes it judges the
twin on, and `twin.sh` none. The build and the results are mounted from outside the sample:

```bash
docker build -t rb1-twin twin/tools/
docker build -t rb1-twin-fidelity twin/fidelity/
RUN=$HOME/rb1-twin-run    # the builds in $RUN/candidates, the results in $RUN/results
docker run --rm -u "$(id -u):$(id -g)" \
  -v "$PWD/checks":/sample/checks:ro -v "$PWD/knowledge":/sample/knowledge:ro \
  -v "$PWD/twin/model":/sample/twin/model:ro -v "$PWD/twin/harness":/sample/twin/harness:ro \
  -v "$PWD/twin/identify":/sample/twin/identify:ro -v "$PWD/twin/fidelity":/sample/twin/fidelity:ro \
  -v "$PWD/twin/data/recorded-pushes":/sample/twin/data/recorded-pushes:ro \
  -v "$PWD/reference-project/tools":/sample/reference-project/tools:ro \
  -v "$RUN/candidates/baseline":/run-out/build:ro -v "$RUN/results":/run-out/results -w /sample rb1-twin-fidelity \
  checks/fidelity.sh --run /run-out/build --results /run-out/results
CANDIDATE=$RUN/candidates/<candidate>
docker run --rm -u "$(id -u):$(id -g)" \
  -v "$PWD/checks":/sample/checks:ro -v "$PWD/knowledge":/sample/knowledge:ro \
  -v "$PWD/twin/model":/sample/twin/model:ro -v "$PWD/twin/harness":/sample/twin/harness:ro \
  -v "$PWD/twin/identify":/sample/twin/identify:ro -v "$PWD/twin/fidelity":/sample/twin/fidelity:ro \
  -v "$PWD/reference-project/tools":/sample/reference-project/tools:ro \
  -v "$CANDIDATE":/run-out/build:ro -v "$RUN/results":/run-out/results -w /sample rb1-twin-fidelity \
  checks/twin.sh --run /run-out/build --results /run-out/results   # reads results/fidelity.json
```

`fidelity.sh --run` is the release firmware the robot ran when it was recorded (`baseline`; the dataset's
`rb1-recording.json` names its source commit and controller image, and a build of another firmware is BLOCKED).
`--dataset` defaults to `twin/data/recorded-pushes`; any other folder is judged only if its manifest has the SHA-256 of
`limits.json`. `twin.sh` reads the `fidelity.json` of the same `--results` folder and is BLOCKED unless it is a PASS
of `fidelity.sh` for the current twin version on the frozen dataset (the dataset's manifest in both its `details` and
its `inputs`), and unless `knowledge/tests/push-tests.yaml` has the SHA-256 that `limits.json` gives
(`twin_push_tests_sha256`): edited push tests move the twin version, and a `fidelity.sh` run under that version could
otherwise pass for them. How the `build` server hands its builds to these checks is build plan item 6; on a Mac
outside a container the library is `librb1_fil.dylib`, which these two checks do not look for.

**`twin.sh` is not gate-grade yet.** It trusts the `candidate.json` of its `--run` and loads the library into its own
process with ctypes, so a library can change what the check reads or writes; nothing ties the library to the build
record of the `build` server or to the signed image. `twin.json` records the digests of the library and the record.
`twin/README.md` gives the risk (S7 of #81's review); it holds until build plan item 6 runs the check on the server's
builds and S7 is closed.

**`twin.sh` does not apply the verification plan's J_err rule.** The rule
([`twin/verification-plan.md`](../twin/verification-plan.md) §5) decides whether the rated impulse stays usable or is
set again from the twin's first fall, and it is applied by the person who freezes PUSH-RATED [TR §4.2], from
`fidelity.json`'s J_err. The check cannot apply it: the first fall comes from the sweep, which is not part of the
agents' workspace. `twin.sh` copies J_err into `twin.json` for the record and judges the push tests at PUSH-RATED as
frozen.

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

`checks/frozen.json` records a person's approval of the frozen requirement, facts and tests, and the SHA-256 of each
file it freezes. Who writes it, and in which change:

- in this repository, the person who approves the freeze (build plan item 1, after item 3's sweep), in the pull
  request that freezes them; that pull request changes nothing else under `knowledge/facts/` or `knowledge/tests/`;
- in a rehearsal, the robot app, when the person operating it approves the freeze gate on the board, with the
  SHA-256 values the board showed. No agent writes it.

```json
{"status": "frozen", "approved": {"by": "<name>", "at": "<date>"},
 "files": {"requirement.md": "<sha256>", "facts/parameters.yaml": "<sha256>", "facts/rules.yaml": "<sha256>",
           "tests/push-tests.yaml": "<sha256>", "tests/drive-tests.yaml": "<sha256>"}}
```

The names are relative to `knowledge/`, the SHA-256 values those of `sha256sum`. `files` records each file
`limits.json` lists in `frozen_files` and every file under its `frozen_folders` (`facts/` and `tests/`, at any depth,
hidden files and symbolic links too, but `.DS_Store`); `check_trace.frozen_names` gives that list, and whoever
writes the record writes it from that list. The format is the one of the first
freeze rule; a record of `frozen_files` alone is still read, and fails once a folder holds a file it does not name.
`trace.sh` judges it on every run:

| State | Verdict |
| --- | --- |
| No record, a record that is not an approved freeze (then no file is compared), a listed file outside `facts/` and `tests/` it does not record (`requirement.md`), a name it records that is not a frozen file, or a fact value or text still *to be set* or *to be confirmed* | BLOCKED |
| After the freeze, a file under `facts/` or `tests/` that the record does not name (added), one it names that is not there (removed), or any frozen file with another SHA-256 (changed) | FAIL |
| A fact ID defined twice, in one fact file or in two, frozen or not | FAIL |

So a change to a frozen file after the freeze is detected, not prevented: `trace.sh` against `checks/frozen.json` is
what finds it, whoever made it (HL-8). `trace.sh` cannot see a rewritten record: in this repository a change to
`checks/frozen.json` is a change to `checks/` that its pull request shows; in a rehearsal the robot app is to compare
the record with the SHA-256 of the one it wrote, at every step after the freeze. The app's bypass hook also refuses
an agent's write to `checks/` and `knowledge/`, but the agents' shell runs as the same user on the same machine, so
the hook is a convention and the checks are the control.

## Examples and tests

```bash
python3 checks/test/test_checks.py          # Python 3, git and PyYAML
checks/examples/run-examples.sh <scratch>   # in the build environment: every check on the reference project, and
                                            # each with a seeded fault that it must catch
checks/examples/run-examples.sh --twin <release build> <candidate A> <candidate B> <scratch>   # in the twin's
                                            # environment: fidelity.sh and twin.sh
```

`run-examples.sh` runs each check on the reference project as it is, then on copies with one fault seeded each: for
`build.sh` a `-Wno-error`, a `double`, a variable-length array, a float literal in a header and a library compiled
without the team's flags; for `static.sh` a suppression without its check and reason, a balance angle as a "design
choice" in `src/limits.h` (which `build.sh` and `trace.sh` let through), an offset on the tilt and the same with a
lower-case `static const`, and, passing, the calibration's balance angle read through a local; for `unit.sh` a loosened
guard and tests linked to the firmware without sanitizers; for `size.sh` an image and a RAM buffer over the limit; for
`trace.sh` a limit without its fact, the fall stop moved to the requirement's 45°, the requirement's fall at 60° with
`FALL-DEF`, AC-1 stating a fall at 60°, the push tests and the drive tests judging a fall by `FALL-STOP` and the twin
judging a fall at 60° of its own, after a freeze a fact file added and the drive tests removed or changed, a fact file
that gives the travel limit another value (defined twice), and a drive-test threshold of its own; the knowledge frozen
as it is (PASS) and frozen with the rated impulse not set (BLOCKED); and, passing (BLOCKED only because the examples
judge a copy without a freeze record), the fall stop under one block comment, the requirement
stating its fall twice, AC-1 stating `FALL-DEF`'s values and the twin as it is (a stand-in for its fall judging until
build plan item 3's `twin/` is in the checkout); for `sbom.sh` a library linked without being listed, and the
bootloader's SBOM from excerpts of build plan item 4's real link map and compile database
([`examples/fixtures/bootloader/`](examples/fixtures/bootloader/README.md)), complete and with TinyCrypt left out of the
list. The requirement, push-test and twin cases seed their fault into a copy of `checks/`, `knowledge/` and `twin/`. The
cases of `trace.sh`'s rules expect CAUGHT (a FAIL with a reason the project as it is does not get) or NOT CAUGHT (no
such reason), so an open finding of the project as it is does not decide them. It prints the verdicts it got against
those it expected. With `--twin`, on copies of the sample's checks, knowledge and twin, with the release build and two
candidate builds given as arguments: `fidelity.sh` on the frozen recordings, with MOTOR-STALL 30 % higher in the copy's
fact entries (the twin is changed, the recordings are not), with a recorded file changed and with a firmware the robot
did not run; `twin.sh` without a fidelity result, with a copy of the fact entries in which PUSH-RATED is not set, and
with the fact entries as they are, for both candidates (BLOCKED while `fidelity.sh` fails). Past the fidelity gate, with a
`fidelity.json` written by hand (the real one is a FAIL): a PASS for another twin version, for another dataset in its
details or in its inputs, a PASS of another check, one with the push tests changed and one with PUSH-RATED not set are
BLOCKED; with every field right and PUSH-RATED set, `twin.sh` judges the push tests (RUNS: PASS or FAIL, the
candidate's result). It runs in the twin's image with the mounts of `fidelity.sh` above and the three builds.

## What the checks cannot see

Whether a test fails before its fix, whether a changed function of the guard or the controller has its own unit test
(TR §4.4), and whether a change is the right one; and, until build plan item 4, anything about the bench. The twin's
checks see the twin's error only on synthetic recordings (`twin/verification-plan.md` §2, §6). The balance-angle and
fall rules read the source and the knowledge as text, and see only the forms named in the table above. They do not
see, among others:

- a balance angle from a function (`est->tilt - ref_angle()`), from a variable (a global that is not `const` or
  `static`, a `static` that the source writes again), from a constant defined by an expression or a function-like
  macro (`Q16(2.0)`), behind a positional initialiser, or applied by other arithmetic than adding or taking away (a
  scaled tilt) or through a helper such as `fx_sub(tilt, k)`;
- a copy of the tilt that is not a plain copy (`theta = est->tilt * 1`, a field of another struct, a copy made in
  another function), and a local that shadows a constant of the same name;
- in the requirement, a fall angle or hold changed to the value of another fact the same statement cites (with
  `STABLE-DEF` cited too, "3° for 0.5 s" would pass);
- a fall angle or hold written as "within X of" the value of a fact that is not a fall fact ("within 0.6 s of
  `STABLE-DEF`'s 2.0 s" is read as a tolerance);
- in the twin, a fall limit computed from other numbers (`math.radians(60)`), read from a file, given as a
  parameter's default, or judged outside `twin/harness/` or on a name the rule does not know.

A scorecard or an evidence page that says a fault was "caught by `static.sh`" or "by `trace.sh`" can say so only for
the forms these rules read; the others stay with the reviewer and with the gates of the scenario page.

The checks use Python 3's standard library with PyYAML, git, CMake, Ninja, the host GCC, the Arm GNU toolchain, cppcheck
(GPL-3.0-or-later) and clang-tidy (Apache-2.0 with LLVM exception), all from the build environment. They are run as
tools; none is redistributed with the sample.