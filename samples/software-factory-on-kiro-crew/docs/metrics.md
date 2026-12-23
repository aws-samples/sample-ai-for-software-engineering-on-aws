# Software Factory metrics

> [!NOTE]
> **Status: draft.** Definitions marked `TODO` are still being aligned. Suggested thresholds on this page are
> starting values; each organization sets its own.

A Software Factory is measured on two things: how much of people's attention the work took, and how good the
result was. The measures describe the system. They are used to improve lines and find where work waits. They
are never used to score or rank individuals.

## 1. Principles

- **Measure the system, never individuals.** Views stop at the line and the team. No view shows a person's
  name, picture or rank.
- **One definition everywhere.** Every line computes each measure the same way. The dashboard aggregates run
  records; it does not score runs again, and teams do not compute their own versions.
- **Read autonomy together with quality.** A higher autonomy rate with more rework or lower quality is a step
  back.
- **Be honest about the denominator.** Runs that left no run record count against the autonomy rate, and the
  share of runs with a record is shown next to it.

## 2. Measures

| # | Measure | Definition | Better when | Source |
| --- | --- | --- | --- | --- |
| 1 | **Autonomy rate** | Share of released tasks where people only gave the intent and decided at declared review points, with no other intervention | Higher | Run records |
| 2 | **Human on the loop** | Unplanned interventions per task (declared review points do not count), and the time tasks spent waiting for a person | Lower | Run records, task board history |
| 3 | **Knowledge use** | Knowledge entries loaded, cited and newly written back, per task | Loaded and cited higher; written back read as a trend | Run records |
| 4 | **Cost** | Spend per task: model usage, such as Kiro credits, and the compute the line runs on | Lower | Run records, billing |
| 5 | **Cycle time** | Days from a task entering the line to its end state (merged or released) | Shorter | Task board history |
| 6 | **Throughput** | Tasks that reach their end state per week, per line | Read as a trend | Task board |
| 7 | **Rework** | Share of tasks completed autonomously that are rolled back, hot-fixed or reopened within N days of release | Lower | CI/CD, task board |

Rework is close to the change failure rate in the [DORA](https://dora.dev/) measures, which most engineering
leaders already know. It keeps the autonomy rate honest: a line cannot raise autonomy by merging fast and fixing
later.

Read these next to the outcome measures the organization already has, from its own systems: quality scores
from the business, open security findings, and deployment frequency. The dashboard reads them from their
source; it does not compute them again.

<!-- TODO(@xg-gh-25): the exact definition of the autonomy rate (what counts as an intervention, whether a
person doing work the agent should have done counts, and how it is read from real activity records rather
than from the agent's own report). -->

<!-- TODO(@JiaDe-Wu): N for the rework window (7 or 14 days). -->

## 3. The run record

Every run leaves one record, next to where it ran. Only the record, the outputs and the new knowledge entries
are reported; the full trace of the run stays where it ran. The record links to its task on the board.

A record holds at least: the task and the line; the stages run and the judge verdicts; each human action, marked
as a declared review point or unplanned; the knowledge entries loaded, cited and proposed; cost; start and end
times.

<!-- TODO(@xg-gh-25): the run record format and version, so that every line reports the same fields. -->

## 4. Who looks at what

| View | Who | What |
| --- | --- | --- |
| Organization | CTO, head of engineering | Autonomy, throughput and rework trends; outcome measures; the lines with the lowest autonomy |
| Team | Engineering manager | The same, per team; requirement loop and build loop side by side |
| Line | Line owner | Measures 1 to 7, and the knowledge tables below |
| Task | Line owner | Each run's interventions, knowledge, cost and time |

A station view shows, for each stage, how many tasks are there, how many wait for a person and for how long. It
shows lines and review points, never people.

## 5. Measuring the knowledge flywheel

Three tables at the line level show whether write-back works:

- **Most used:** the entries the most runs loaded.
- **To review:** entries that runs cited, where the run later had an unplanned intervention or rework. The
  knowledge owner decides whether to fix, merge or retire each one.
- **New this period:** entries written back from runs, waiting for the knowledge owner's review.

Together they show a correction becoming an entry, the entry being loaded, and interventions going down; and a
wrong entry surfacing in the "to review" table.

## 6. Rules against misuse

1. No individual view, no ranking of people. Human-on-the-loop numbers stop at the line.
2. Show the share of runs with a run record. Below a threshold (suggested: 90 %), grey out the autonomy rate and
   do not compare it.
3. Split by task type. Features, bug fixes and security fixes are read separately, so a change in the mix is not
   read as a change in efficiency.
4. With few tasks, show numbers only. Below a threshold per period (suggested: 10 tasks), show the number and n,
   with no up or down arrows.
5. Read the autonomy rate only together with rework and the outcome measures.

## 7. Getting started

| When | What |
| --- | --- |
| Week 1 | One team, one line. Measures 1, 2, 3 and 6, plus the security findings the team already tracks |
| Week 2 | Add cycle time and rework; build the three knowledge tables |
| Week 4 onward | Add cost and the outcome measures; bring on a second team |

Expect the autonomy rate to start low and cycle time to grow in the opening weeks. The Kiro
[Frontier Engineering](https://kiro.dev/topics/frontier-engineering/) guide makes the same point for one
engineer: the opening weeks feel slower.

<!-- TODO(@JiaDe-Wu): example charts for the organization and line views, made with synthetic data. -->
