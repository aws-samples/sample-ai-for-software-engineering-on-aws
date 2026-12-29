# Evidence page generator

Build plan item 8 of the [scenario page](../README.md#build-plan). `evidence-page.sh` reads the results directory of
one independent rerun (every check again on the final commit, in a new results folder; docs/kiro-crew-app.md D4 step
15) and writes `evidence.md` there, the page the release owner signs off from (TR §7.3). It modifies only that page. It
is modelled on the in-vehicle scenario's
[`checks/evidence-page.sh`](../../in-vehicle-dev-server/checks/evidence-page.sh) and uses the robot checks' shared code
(`checks/lib/common.py`). It needs Python 3's standard library only, so it runs in the checks' build container
(`reference-project/tools/Dockerfile`) or on the host.

```bash
evidence/evidence-page.sh --results <results>                 # writes <results>/evidence.md
evidence/evidence-page.sh --results <results> --actions <file> --out <page>
```

| Exit status | Meaning |
| --- | --- |
| 0 | The page is written |
| 1 | The results directory is refused, with the reason on standard error; no page is written, and an `evidence.md` left there from before is removed |
| 2 | Usage error: no `--results`, not a directory, or the scenario page no longer has the tier text the page quotes |

## What it reads

- `<results>/<check>.json` of `build`, `static`, `unit`, `size`, `trace`, `sbom`, `fidelity`, `twin`, and `backtoback`
  when it is there (the model-based profile), in the format of [`checks/README.md`](../checks/README.md).
- `<results>/artifacts/rb1_fw.spdx.json` and `<results>/artifacts/bootloader.spdx.json`, the SBOMs that `sbom.sh`
  judged.
- The bench's action record of this run: `<results>/bench-actions.jsonl` (or `--actions`), the `actions.jsonl` entries
  of the run's requests as `bench/lib/robotstate.py` writes them (`request`, `decision`, `gate`, `flash`, `move`).
- `checks/frozen.json`, the person's approval of the freeze, when it exists.
- The scenario page's "Evidence tiers" and "What the twin is trusted for" paragraphs, which it quotes.

It never reads anything under `rehearsal/`. A path there, given or reached through a symbolic link, is refused.

## What the page carries

- One source commit, and both build digests that `build.sh` recorded from it: the controller image (Cortex-M,
  `rb1_fw.bin`) and the host build of the twin's library.
- The frozen requirement: the SHA-256 of each frozen file that `trace.sh` read, with `trace.sh`'s verdict, the freeze
  record's approval and whether it froze those files, and the SHA-256 of the recorded pushes' manifest that
  `fidelity.sh` read.
- The twin: the fidelity verdict as the result gives it, the twin version and its measured error (pushes within the
  verification plan, peak tilt, time to recover, J_err), stated as measured against synthetic recordings, the
  firmware commit the pushes were replayed with, and the context of use [VP §1]. A `twin.json` PASS next to a
  fidelity verdict that is not PASS gets a note (`twin.sh` is BLOCKED until `fidelity.sh` passes); neither verdict is
  changed.
- Every check's verdict exactly as its result file gives it (PASS, FAIL, BLOCKED, or whatever else the file says), with
  the reasons of each result that is not PASS. A check without a result file is shown as **missing**, not as a pass.
- Each result's evidence tier, never above what its check can give: `unit` mock, `fidelity` and `twin` simulation,
  `backtoback` emulation (SIL on the host, PIL on the emulated board); `build`, `static`, `size`, `trace` and `sbom`
  judge the source, the build or the knowledge and are shown as having no test tier. A result that claims a higher tier
  is shown at its check's tier with what it claimed; a result with no tier, or an unknown one, is shown as not labelled.
  Bench entries are emulation (the emulated board; there is no device profile yet).
- What each tier cannot show, in the scenario page's words.
- Both SBOMs, with their components and licences, or missing.
- For each flash: the request's decision, the build, payload and manifest digests, whether the build is the rerun's
  controller image, its source commit, whether the trial start was confirmed or returned to the previous image, and
  which image the bootloader kept. Every flash and test move request with its decision (approved, refused, timed out
  or none recorded), the gate's refusals, and each test move's outcome.
- Integrity: how many files of the results directory were checked against the SHA-256 that a result recorded, and which
  recorded files are not there.

## When it refuses

- `--results` is a symbolic link, or a result file, an artifact or the action record is one.
- The results are of more than one commit, or none names a commit. `fidelity` and `twin` name no commit of their own
  (they judge the twin build they are given) and do not count.
- A result of any other check that is not BLOCKED and records no commit: the checks record the commit they judged
  before they give a PASS or a FAIL, so such a file is not a check's own. A BLOCKED one may have stopped before it knew
  the commit; the page then says the build names no commit instead of linking its digests to the others'.
- A file that belongs to the results directory no longer has the SHA-256 that a result recorded for it. This covers
  `build.json`'s artifacts and every result's inputs under the directory. A recorded path is mapped from the directory
  where the checks wrote it (`build.json`'s `artifacts/rb1_fw.bin`) to the directory given. Recorded files outside it,
  such as the knowledge and the twin's build, are not read; the checks that recorded them judged them.
- A result file is not JSON, or it is not the result of the check it is named after.

## The robot app's contract (PR #83)

The app's team file names the generator as a command and its arguments (`checks.py`, `evidence_page`):

```json
"evidence_page": ["${sample}/evidence/evidence-page.sh"]
```

After the rerun, the app writes the run's action entries (`robot.actions_of`) to `<results>/bench-actions.jsonl`. It
then runs the command with `--results <results>` in the check runner, as it runs a check: of the scenario folder only
`checks/`, `evidence/` and `README.md`, and the run's folder, read-only, only the rerun's results folder writable. Exit 0 means `<results>/evidence.md` is there for
the sign-off dialog. Any other exit status holds the run with the generator's message.

## Tests

```bash
python3 evidence/tests/test_evidence_page.py
```

The tests use synthetic results directories changed one way each, main's real fidelity result
(`twin/fidelity/last-run/fidelity.json`, a FAIL), and
[`tests/fixtures/main-reference/`](tests/fixtures/main-reference/README.md), the real results of main's checks on the
reference project.
