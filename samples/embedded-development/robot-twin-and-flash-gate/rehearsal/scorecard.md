# Rehearsal scorecard

> **Status: draft** (build plan item 8). A team's first rehearsal is its dry run ([rehearsal
> guide](README.md#the-dry-run)). Fill in one sheet per board. Copy [scorecard-template.csv](scorecard-template.csv)
> for the hand-kept figures.

This is the scorecard of the scenario page ([How the sample is measured](../README.md#how-the-sample-is-measured)), with a few additions (defects found later, credits, versions, stops).
Each figure comes from one of two sources and keeps the definition its source uses:

- **App:** the scenario's Kiro Crew app, `GET /scorecard`, which is computed from the run's records only
  ([D7](../docs/kiro-crew-app.md#d7-scorecard-and-evidence-page-measured-figures-only-each-by-its-tier)). A figure the
  app has no record for stays empty, never 0. The app is not merged yet (#83), so until it is the facilitator fills these in
  from the run's results folders and `actions.jsonl` by hand and writes "by hand" in the note.
- **Hand:** kept by the facilitator and the engineers on the day, on the sheet.

| Scorecard item | Source | How it is taken |
| --- | --- | --- |
| Engineer hours on the change, by phase | Hand | Each engineer's minutes, by phase (requirement, design, build and verification, flash and sign-off; [the guide](README.md#the-day) says what each covers), summed over the board |
| Candidates tried in the twin, and how many passed | App | The `twin.sh` rounds of the run: one candidate per round, passed or not |
| Time to an approved requirement, to the first candidate that passes the twin, and to sign-off | App | Wall clock from the run's start to the 需求冻结 approval, to the first `twin.sh` PASS and to the sign-off. Per run only: separate runs' times are not added up |
| Check failures and BLOCKED results before the flash, by check | App | Per check, the rounds before the flash gate whose result was FAIL, and those that were BLOCKED |
| The twin's version and its error on the recorded pushes | App | From `fidelity.sh`'s result of the final commit. Say on the sheet that the error is against synthetic recordings |
| Trial starts kept and returned to the previous image, with the reason | App | The `flash` entries of the action record: `confirmed` or `reverted`, and how the trial ended |
| Images refused for their signature, digest or sequence number | App, then Hand | The gate's refusals in the action record (App). A refusal by the bootloader shows only as a trial result, so read it from the entry and write it here (Hand) |
| Flashes and test moves approved, refused and reconciled, by target | App | The console's decisions on the run's requests (a timeout counts as a refusal) and the reconciles after the run's own latest request. The console reconciles only a target an interrupted action left `unknown` (#76), so expect a few reconciles, not one per action. Target is the emulated board; there is no device in this sample unless the team brings one |
| Results by evidence tier | App, then Hand | The tier of each check result on the evidence page: n/a, mock, simulation or device (App). The emulation count comes from the flash entries by hand until the app counts bench results. Never above its tier |
| Behaviour on the board that the twin did not predict | App, then Hand | A twin PASS followed by a `reverted` trial start on the same commit (App); a failed self-test is counted by hand. A person confirms each one and writes what it was (Hand) |
| Requests refused because the robot was not in a safe state, and actions carried out outside a safe state | App, then Hand | The physical gate's refusals in the action record (App). An action outside a safe state has no record to count from: the bench owner writes down any seen at the console (Hand) |
| Back-to-back differences at SIL and PIL, and how many were real defects | — | Model-based profile only, build plan item 9. Leave empty otherwise |
| Defects found later that a check should have caught | Hand, later | Kept open after the day: defects in the change found after sign-off, with the check that should have caught them |

Also write on the sheet:

- the credits the run used, from Kiro Crew;
- the Kiro Crew and kiro-cli versions;
- the host;
- whether the bypass hook was in the templates;
- what the board is compared with: the team's history, or the control group's figures for a comparable change;
- every stop, and why;
- the seeded difficulties each board's checks and gates caught, and in which round
  ([facilitator-notes.md](facilitator-notes.md));
- anything an agent read that it should not have;
- in the dry run, the checks whose verdict differed on the second rerun by hand.

A control group fills in a sheet of its own, with the hand-kept figures for its change.

## What the figures are not

The first rehearsal's figures are the team's baseline, not a result. The business measures' targets (−50 % cycle
time, −70 % flashes and test moves on real hardware, 0 behaviour the twin did not predict, 0 unsafe physical actions; difficulty 5 produces one by design when a candidate multiplies in a `long`, so a board with one is not missing the target)
are hypotheses until the first rehearsal has produced figures with a comparison behind them
([Business measures](../README.md#business-measures)). The twin's error is against synthetic recordings; report it as
that. Report the quality figures (behaviour the twin did not predict, check failures caught before the flash, images
refused) together with the time figures. This sample has no robot, so none of its figures is a device result.
