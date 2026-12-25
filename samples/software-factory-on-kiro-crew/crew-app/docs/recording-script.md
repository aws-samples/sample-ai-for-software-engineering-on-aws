# Backup video: recording script

A screen recording of one full M1 run, used when a live run is not possible. About four minutes once edited.
Record at 1920×1080, browser zoom 110 %, dark or light theme, no notifications.

## Before you record

1. A fresh install: `bash cleanup.sh --purge-data`, then `bash setup.sh`.
2. Open Kiro Crew → Apps → Software Factory. Check the Overview footer says *Agent tasks: available* and
   *Line definitions: 1 of 1 valid*.
3. Close other apps and chats that could show private content.

## Shots

| # | Screen | Action | Caption on screen (optional) |
| --- | --- | --- | --- |
| 1 | Overview | Hold 5 s, scroll to Guardrails | Lines, judges, review points, write-back, measures |
| 2 | Measures, Organization | Hold on the cards and the weekly chart | Synthetic organization: four teams, eight lines, twelve weeks |
| 3 | Measures, Line: Logs and alarms | Show the greyed autonomy rate | Under 90 % run record coverage: not compared |
| 4 | Lines | Hover a cell that waits on a role | Where work waits, by role, never by person |
| 5 | Line definitions | Open the storefront card, show the five checks, open the YAML | One line definition drives the run |
| 6 | Runs | Select **Run** on STO-T101 | A real run on this machine |
| 7 | Runs | Let the stage chips move; cut the waiting time | Each stage and judge is its own session |
| 8 | Runs | Point at the exit check row: criteria ✓ and the engine's tests passed | The judge never saw the builder's conversation |
| 9 | Runs | At *Waiting on: Release owner*, show the pre-filled note, select **Approve** | The correction a person makes once |
| 10 | Runs | Retro row: *PROPOSED: …* | The retro proposes an entry |
| 11 | Knowledge | Show the proposal with *From the correction*, select **Approve as domain expert** | Knowledge only after a person approves it |
| 12 | Runs | Select **Run** on STO-T102; cut to the exit check row with *cites STO-00N* | The next run cites it |
| 13 | Measures | *Runs on this machine*: loaded and cited columns | Measured, from the run records |

## If a judge sends work back

Keep it in the recording: it shows that work without evidence does not pass. If the run stops after three
attempts, record the *Waiting on: Line owner* card and **Retry the stage**, then cut.

## After recording

- Check every frame for local usernames, file paths outside the app, notifications and other chats. Blur or cut.
- Keep the run records the recording came from (`records/measured/` in the app's data folder) next to the video,
  so the numbers in the video can be traced.
