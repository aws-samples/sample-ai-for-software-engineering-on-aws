# Software Factory app for Kiro Crew (M1)

> **Status:** in development, M1. The design is discussed in a GitHub issue before this folder is merged; see
> [CONTRIBUTING.md](../CONTRIBUTING.md).

A [Kiro Crew app](https://kiro.dev/docs/crew/apps/) that runs the method in [`../docs/`](../docs/) on one machine:

- **A synthetic organization.** AnyCompany Engineering: four teams, eight lines, twelve weeks of run records from
  a fixed-seed generator. Every page that shows it says **Synthetic**.
- **One real line.** The AnyCompany storefront line, from
  [`../line-definitions/examples/anycompany-storefront.yaml`](../line-definitions/examples/anycompany-storefront.yaml),
  runs bug-fix tasks for real on your machine. Its records say **Measured**.
- **One bug-fix flow with write-back.** A person's correction at the release review point becomes a proposed
  knowledge entry. After a person approves it as the domain expert, the next run loads it and its judge cites it.

Every company, team, task and rule in this app is invented.

## What happens in a run

```text
build ──► step check ──► engine runs the tests ──► exit check ──► release review point ──► retro ──► step check
  ▲            │ fail                │ fail              │ fail          │ send back             │
  └────────────┴─────────────────────┴───────────────────┴───────────────┘                       ▼
                    (up to limits.max_retries_per_stage, then the run waits for a person)    proposed entry
                                                                                               │ domain expert approves
                                                                                               ▼
                                                                         approved knowledge ──► next run loads and cites it
```

- **The engine decides the next stage**, from the line definition. A model never decides it, so every stage has
  its judge and every run ends with a run record.
- **Each agent step is one Kiro Crew pooled task** (`ctx.turns.pool`) on a session of its own, in a work folder of
  its own, with a step cap and a credit cap. The agents have no tools: the engine puts the files a step needs into
  its prompt, and checks and applies the files the builder returns.
- **Judges cannot see the builder's conversation.** They read the task, the diff, the engine's test output and the
  line's approved knowledge, and return a JSON verdict with evidence per criterion and the knowledge entries they
  relied on.
- **The engine runs the tests itself**, in a fresh checkout with the original tests restored and the task's
  acceptance tests added. The builder never sees the acceptance tests.
- **Requirement loop and the design review point are skipped for bug-fix tasks in M1** (`SKIP` in
  `backend/software_factory/engine.py`). They are on the M2 list.

## Prerequisites

- macOS (tested on Apple silicon).
- [Kiro Crew](https://kiro.dev/docs/crew/) 0.16.0 or newer, running and signed in, with Kiro credits.
- git. Nothing else: the app's page is a plain ES module with no build step, and the backend uses the Python
  standard library plus the PyYAML that ships inside Kiro Crew.

## Install

In your own terminal (Kiro Crew installs an app only for its owner, not from an agent's shell):

```bash
cd samples/software-factory-on-kiro-crew/crew-app
bash setup.sh
```

Kiro Crew shows the permissions the app asks for. Open **Kiro Crew → Apps → Software Factory**.

## Walkthrough

1. **Overview**: the five parts of the method and the guardrails.
2. **Lines** and **Measures** (Synthetic): the station view, the seven measures for the organization, a team or a
   line, and the split by task type. Pick the line *Logs and alarms*: its run record coverage is under 90 %, so
   its autonomy rate is greyed out. Pick *Returns*: it has fewer than 10 tasks a week, so it shows no trend
   arrows.
3. **Line definitions**: the storefront line, its owners by role, its review points and the five validation
   rules.
4. **Runs** → **STO-T101 → Run**. The run builds, passes the step check, the engine runs the tests, and the exit
   check passes. It then waits on the **release owner**. The note box is pre-filled with a correction:
   *"gift-card items and gift-card balance never count toward any order threshold, not only shipping."*
   Select **Approve as Release owner**. The retro stage turns that note into a proposed entry.
5. **Knowledge** → **Approve as domain expert** on the new entry (for example `STO-004`).
6. **Runs** → **STO-T102 → Run**. Its task text does not mention gift cards. The builder reads the approved entry,
   and the judges' verdicts list it under *cites*. The Measures tab's *Runs on this machine* table shows the
   entry as loaded and cited.

A judge can send the work back; that is part of the demonstration. After `limits.max_retries_per_stage` (3 in the
example line) the run stops and waits for the line owner to retry or stop it, which the measures count as an
unplanned intervention.

## Cost

No AWS resources. Kiro credits only, for the agent steps of real runs. Each step has a credit cap (builder 6,
judge 2, retro 2) and each run a cap of 30 credits, after which the run stops and waits for a person
(`Limits` in `backend/software_factory/engine.py`). The synthetic organization costs nothing. Measured numbers
per run will be added here after M1 testing.

## Guardrails

What the app enforces, through Kiro Crew:

| Guardrail | How |
| --- | --- |
| No agent reads, writes or runs anything itself | The three agents declare no tools and no MCP servers (`"tools": []`, `"includeMcpJson": false`). The engine gives each step its files in the prompt |
| A builder can change only the example code | The engine applies the files a builder returns after refusing absolute paths, `..`, hidden files and oversized files, then commits them in its own clone |
| Tests are not the agent's word | The engine runs the tests itself, inside Kiro Crew's process sandbox, with the original tests restored |
| Agents cannot change approved knowledge, run records or the example repository | `agentReadOnlyDirs: ["knowledge/approved", "records", "repo"]`; only the app writes there |
| A model-written file never becomes a git hook | Returned paths may not start with `.`; the engine copies regular files and runs git with hooks turned off |
| Release waits for a person | `release` is a review point and is on the line's `always_ask` list |
| Only the dashboard owner can start runs and decide | Every write route asks Kiro Crew `require_owner` first |
| No listening port | The backend runs inside the Kiro Crew gateway (`backend.hooks`) |

What it does not do: release here merges into a local example repository and tags it; nothing is deployed.
Model, MCP server and tool policy for an organization is set centrally, for example with Kiro enterprise
management; this sample does not configure it. Decisions are recorded by the role the person picked: on a single
machine there is one person, and in a Shared Kiro Crew every member has the same permissions today.

Run it on a machine with no production credentials and no customer data. See the
[AWS Responsible AI Policy](https://aws.amazon.com/ai/responsible-ai/policy/).

## Layout

| Path | Contents |
| --- | --- |
| `app.json` | The manifest |
| `agents/` | The app's three agents: `sf-builder`, `sf-judge`, `sf-retro` |
| `prompts/` | The task prompt for each step and judge |
| `backend/software_factory/` | Line validation, the engine, knowledge, run records, measures, the synthetic generator |
| `lines/` | The line definitions the app reads (a copy of the sample's example; a test keeps them equal) |
| `policies/` | The `factory-standard` policy profile that validation rule 4 checks |
| `example/` | The AnyCompany storefront code, two example tasks with their acceptance tests, and three seed knowledge entries |
| `ui/index.mjs` | The page |
| `tests/` | Unit tests |
| `docs/` | The backup video recording script |

## Tests

```bash
cd samples/software-factory-on-kiro-crew/crew-app
python3 -m unittest discover -s tests -t tests
```

Python 3.12 or newer with PyYAML and aiohttp, which Kiro Crew's own Python has. The engine tests use a stand-in
agent runner and run the example's tests directly; they do not call a model.

## Cleanup

```bash
bash cleanup.sh               # uninstalls the app, keeps its data
bash cleanup.sh --purge-data  # also deletes its runs, knowledge and records
```

## Known limitations (M1)

- Bug-fix tasks only; the requirement loop and the design review point are not run.
- One line runs for real; the other seven are synthetic.
- The board is local to the app; a GitHub Issues board is planned.
- English UI only.
- Field names in the line definition, verdict, run record and knowledge entry follow the drafts in this sample
  and will change when they are agreed (`TODO(@xg-gh-25)` in the code).
