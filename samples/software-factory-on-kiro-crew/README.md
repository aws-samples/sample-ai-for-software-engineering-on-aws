# Software Factory on Kiro Crew

> **Status:** in development. The method is a draft, and the [Kiro Crew app](crew-app/) is at its first milestone
> (M1). Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).

## Scenario

An engineering organization already has AI coding in every team, and several people each run their own agent
team. Delivery has not sped up together: each team sets up agents its own way, lessons stay with individuals, and
nobody can see across teams where work waits or how often people step in. The organization uses this sample to run
delivery as production lines in one Software Factory on [Kiro Crew](https://kiro.dev/docs/crew/).

What you see when it runs (the [Kiro Crew app](crew-app/), in development):

1. An organization view of AnyCompany Engineering with its lines of work (synthetic data, marked as such).
2. A task entering one line: agents build it, and judges that did not do the work check every step.
3. A person approving at a review point declared in advance, and sending one correction back.
4. The correction written to approved line knowledge, and the next run citing it without being told.

This is Level 3 of the [three levels](docs/README.md#three-levels).

| You start with | You end with |
| --- | --- |
| Teams that each use agents in their own way | Several lines, each with one line definition, on the same task lifecycle |
| Rules and lessons in people's heads | Line knowledge that runs read, cite and add to, reviewed by its owner |
| No view across teams | Weekly measures per line and for the organization: autonomy rate, human on the loop, knowledge use, cost, cycle time, throughput, rework |

## Why it helps

- **Delivery capacity grows faster than headcount.** People spend their attention on the decisions at declared
  review points, and the factory takes the steps in between. Evidence: every step has a judge, and only declared
  review points wait for a person.
- **Experience stays when people move.** A correction is made once and every later run on every line that reads
  it starts from it. Evidence: the retro step turns a correction into a knowledge entry that its owner approves.
- **Leaders decide where to invest from numbers they trust.** Evidence: measures come from the run record every
  run leaves, per line and for the organization, and they measure the line, not the people.

No productivity figures yet: the app is in development, and the one-day rehearsal measures a baseline for one
line; it is not a productivity claim.

## AWS services

| Service | What it is used for | Required or optional |
| --- | --- | --- |
| [Kiro Crew](https://kiro.dev/docs/crew/) | Runs the line's agents, the app with the board and the measures, and a [shared crew](https://kiro.dev/docs/crew/shared-crews/) for the people on the lines | Required |
| [Kiro enterprise management](https://kiro.dev/blog/enterprise-management/) | Sets the models, MCP servers and tools allowed across the organization; the sample does not configure it | Optional |

The sample creates no AWS resources. Agent steps use Kiro credits.

One person directing one agent team is Level 2: see [Trusted agent team on Kiro Crew](../trusted-agent-team-on-kiro-crew/)
and [AI-DLC agent team on Kiro Crew](../agent-team-on-kiro-crew/). A single line inside the factory can use them as
a reference.

## How

1. **One line definition per line.** A short YAML file states what the line covers, who owns it, what the agents
   read and may change, the stages of its two loops, its judges, its review points and its guardrails. See
   [`line-definitions/`](line-definitions/).
2. **Two loops.** A requirement loop turns a request into a task that is ready to build. A build loop turns the
   task into a released change. Tasks move between them only through the task board.
3. **A judge on every step.** Each step's output is checked against stated criteria before work moves on. See
   [`judges/`](judges/).
4. **People at declared review points.** Requirements, design and release by default; irreversible actions
   always wait for a person.
5. **Knowledge written back.** A retro step closes each task, proposes knowledge entries from what people
   corrected, and the knowledge owner reviews them. See [`knowledge/`](knowledge/).
6. **Measures for the system.** Every run leaves a run record; the weekly view is built from those records. See
   [`metrics/`](metrics/).
7. **Where it runs.** On [Kiro Crew](https://kiro.dev/docs/crew/): agents for each step, scheduled jobs that
   pick up work from the board, a [shared crew](https://kiro.dev/docs/crew/shared-crews/) for the people on the
   lines, and an [app](https://kiro.dev/docs/crew/apps/) for the board and the measures.

The method behind each part is in [docs/](docs/).

<!-- TODO(wenju): the design of the Kiro Crew implementation: how lines map to crews, members and scheduled
jobs, how the retro step writes back, and how the board and the weekly view are built. -->

## Why it is built this way

- **Lines, so the organization can compare and improve.** With one definition format and one task lifecycle,
  lines can be read side by side, and a fix to one line can be copied to the next.
- **Review points declared in advance, so attention goes where it is needed.** People decide where a decision is
  theirs; anything else is counted as unplanned, and the line is changed until it is needed less.
- **Write-back, so a correction is made once.** Without it, every run starts from the same gaps.
- **Measures of the system, so the numbers are trusted.** Measures that rank people get gamed; measures of the
  line get used.
- **Kiro Crew, so the factory runs in the team's own environment.** Kiro Crew runs locally or on the team's own
  hosts and works with the team's repositories, board and pipelines.

## Demo

The [Kiro Crew app](crew-app/) is the demo: its README has the walkthrough and the install steps. It is in
development (M1).

## Workshop

Coming soon: a hands-on lab on AWS Workshop Studio in which you build a multi-agent Software Factory with
Kiro Crew. The link will go here once it is published.

## Layout

| Folder | Contents |
| --- | --- |
| [`docs/`](docs/) | The method: blueprint, metrics and roles |
| [`crew-app/`](crew-app/) | The Kiro Crew app, M1 (in development): one line, one bug-fix flow with knowledge write-back, and a synthetic organization view |
| [`line-definitions/`](line-definitions/) | The draft line definition schema and an AnyCompany example |
| [`judges/`](judges/) | What a judge checks at each stage, and the format of its verdict |
| [`knowledge/`](knowledge/) | Example line knowledge and the format of a written-back entry |
| [`metrics/`](metrics/) | The run record format and the weekly view |
| [`rehearsal/`](rehearsal/) | Guide and scorecard for a one-day guided rehearsal of one line |

## Prerequisites

The method pages need nothing. For the app, see [crew-app/](crew-app/README.md#prerequisites).

## Cost

The method pages cost nothing. The app creates no AWS resources and uses Kiro credits for agent steps; see
[crew-app/](crew-app/README.md#cost).

## Cleanup

For the app, see [crew-app/](crew-app/README.md#cleanup).
