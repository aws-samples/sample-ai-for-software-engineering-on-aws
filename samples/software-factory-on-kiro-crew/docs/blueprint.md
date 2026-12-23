# Software Factory blueprint

> [!NOTE]
> **Status: draft.** This page describes a reference architecture in general terms. Parts marked `TODO` are
> open for contributions. Product availability changes; check each linked page for the current status.

This blueprint describes how to run delivery as production lines: what a line is made of, how work moves through
it, where people decide, and how what people correct becomes knowledge for the next run. It is written for an
engineering organization that already has Level 2 in place: a team of agents that works under the
organization's policies, with gates where people decide. See [README.md](README.md#three-levels).

## 1. Scope

- **Start with one line.** One team, one product or service, one kind of task with clear edges, such as bug
  fixes. Add lines once the measures for the opening line are stable.
- **Run in your own environment.** The lines run in the organization's own accounts, repositories, task board
  and pipelines. Nothing here requires a new task board or a new CI system.
- **Standardize the interfaces, leave the inside to the team.** Lines share a task lifecycle, a line definition
  format, a run record format and a way to read and write knowledge. How a team works inside a step, and which
  coding agent it uses, stays the team's choice.

## 2. Reference architecture

<!-- TODO(@JiaDe-Wu): reference architecture diagram, left to right: task board -> line definition -> requirement
loop -> build loop -> release, with judges on each step, review points marked, and the knowledge write-back
arrow from retro to the line's knowledge. -->

| Part | What it does | Where it lives |
| --- | --- | --- |
| Task board | The single record of each piece of work: its state, its stage, the decisions at review points, its outputs and links to its run records | The team's existing tracker, such as GitHub Issues or Jira |
| Line definition | One short file per line: its scope, owners, knowledge, repositories, pipelines, loops, judges, review points and guardrails | A git repository; changes go through pull requests |
| Line knowledge | What the agents read before they work: business rules, terms, technical constraints and known pitfalls | A shared knowledge source the agents can search and cite |
| Requirement loop | Turns a request into a task that is ready to build | Agents, with a person at the declared review points |
| Build loop | Turns a ready task into a released change | Agents, with a person at the declared review points |
| Judges | Check each step's output against stated criteria before work moves on | Part of each step |
| Review points | The places where a person decides, declared in the line definition in advance | The line definition and the task board |
| Guardrails | Policies on models, tools and MCP servers; a separate identity for the factory; human approval on irreversible actions | The organization's agent management policies |
| Run records and metrics | One record per run, and the measures built from them | Next to the run; the dashboard only aggregates |
| Retro | After a task closes, finds what was missing and proposes knowledge entries | A step at the end of the build loop |

## 3. One line definition per line

Each line has exactly one definition. Both loops read the same definition and the same knowledge, so the
requirement loop and the build loop never work from two versions of the rules. A run cannot start when the task
does not resolve to a line definition, or when the definition fails validation.

A line definition states:

- **what the line covers:** the product or service, and the task types it accepts;
- **who owns it:** the line owner and the people behind each review point, by role;
- **what the agents read:** the knowledge sources, and where new entries are written back;
- **what the agents may change:** repositories and pipelines;
- **how work moves:** the stages of each loop, the judge on each stage, and the review points;
- **what keeps it safe:** the policy profile the agents run under, and which actions always wait for a person;
- **where it ends:** a merged pull request, or a release to production.

A draft schema and an AnyCompany example are in the sample's
[`line-definitions/`](../line-definitions/) folder.

<!-- TODO(@xg-gh-25): align the fields of the line definition with the schema your team uses, and list the
validation rules that block a run (for example a missing owner or an undeclared review point). -->

## 4. Two loops

Work moves through two loops. Each loop is a sequence of stages; each stage has an agent that does the work and
a judge that checks it.

**Requirement loop.** A request comes in and leaves as a task that is ready to build. Typical stages:

1. **Clarify.** Read the line's knowledge, then ask only the questions the knowledge does not answer.
2. **Draft.** Write the requirement with acceptance criteria, for example as a
   [Kiro spec](https://kiro.dev/docs/specs/) `requirements.md`.
3. **Align.** The requester or product owner approves the requirement at a review point.

**Build loop.** A ready task comes in and leaves as a released change. Typical stages:

1. **Spec.** Write the technical design and the task breakdown.
2. **Build.** Implement with tests, on its own branch, and work through check failures.
3. **Review.** An independent reviewer reads the change against the spec and the acceptance criteria.
4. **Release.** A person approves the release with the evidence the line collected.
5. **Retro.** Find the knowledge that was missing and propose entries (section 7).

A task moves between the loops only through the task board. Agents do not hand work over in chat, and they do
not rely on their own memory of an earlier run.

Teams that already have a product requirements process keep it. An approved requirements document goes on the
task as the input to the build loop.

<!-- TODO(@xg-gh-25): the stage names and the order your team settled on for each loop, and which stages a line
may skip (for example a bug fix that goes straight to the build loop). -->

## 5. Judges

A judge checks one step's output before the work moves on. It returns a verdict and, when the output fails,
feedback that goes back to the agent that did the step. The Kiro team describes the same loop: every step
produces a candidate, checks it against the signals the team trusts, and takes another pass when it falls short
([source](https://kiro.dev/blog/software-factory-human-attention/)).

| Judge | Asks | Reads |
| --- | --- | --- |
| Entry check | Is this task ready for this loop? | The task, the line definition, the line's knowledge |
| Step check | Does this step's output meet its criteria? | The output and the criteria stated for the step |
| Exit check | Does the change meet the acceptance criteria? | The change, the tests, the acceptance criteria |

Rules:

- A judge reads the output and the criteria. It does not take the agent's own account of what it did as
  evidence.
- Checks that the organization issues run as checks the agents cannot change. The
  [agent-team sample](../../agent-team-on-kiro-crew/) shows this with its company checks.
- Retries are bounded. When a step keeps failing, it stops and asks a person.

<!-- TODO(@xg-gh-25): judge types, what each one is allowed to read, the retry limit, and the format of a
verdict and its feedback. -->

## 6. Review points

A review point is a place where a person decides. Each line declares its review points in its line definition,
before any run. People step in at those points, and the agents run the rest.

| Review point | Where | The person decides |
| --- | --- | --- |
| Requirements | End of the requirement loop | Is this the right thing to build? |
| Design | Start of the build loop | Can this design be built, and can it be rolled back? |
| Release | End of the build loop | Does this go out, given the evidence? |

Rules:

- **Irreversible actions always wait for a person.** Release, sending anything outside the organization,
  deleting data and changing permissions need a person's approval, whatever else the line declares.
- **Anything else is unplanned.** A person stepping in anywhere other than a declared review point is an
  unplanned intervention, and the metrics count it ([metrics.md](metrics.md)).
- **A decision is answered once.** Each decision and correction at a review point is recorded, so the next run
  does not ask the same question again.

<!-- TODO(@xg-gh-25): the catalog of optional review points a line may switch on, and the rule (if any) for
moving a review point from every run to sampling after a run of clean results, and back again. -->

## 7. Knowledge write-back

The factory gets better only when what people correct reaches the next run. A retro step closes each task:

1. It reads what happened: send-backs at review points, judge failures, review comments and fixes after
   release.
2. It finds the knowledge that was missing or wrong, and proposes new or changed entries.
3. The knowledge owner reviews the entries. Approved entries go into the line's knowledge.
4. Later runs load the entries, and the judges check against them.

The Kiro team's factory works the same way: a Learn step reads every correction on the board item or the pull
request and proposes changes to the skills every step runs on
([source](https://kiro.dev/blog/software-factory-human-attention/)).

Knowledge sits in four layers. Each layer has its own home, so that an entry reaches the people and runs it is
meant for.

| Layer | What it holds | Typical home |
| --- | --- | --- |
| Personal | An engineer's own preferences and findings | The engineer's own agent memory; outside the factory's measures |
| Team practice | Review rules, release steps, common mistakes | Shared skills, such as skills in a [shared Kiro Crew](https://kiro.dev/docs/crew/shared-crews/) |
| Business rules | Terms, how numbers are computed, which rules apply | A knowledge source the agents search and cite |
| Code conventions | Layout, build, coding standards | The repository: `AGENTS.md`, steering files |

<!-- TODO(@xg-gh-25): the read and write interface for knowledge entries (entry IDs, how a run records which
entries it loaded and cited, and how a write-back links to the run that produced it). -->

## 8. Guardrails

- **Policies.** Models, MCP servers and tools are set by policy, centrally. With
  [Kiro enterprise management](https://kiro.dev/blog/enterprise-management/), an administrator sets these
  policies for Kiro clients across the organization.
- **A separate identity.** The factory runs under its own machine identity, with the least privilege its work
  needs, separate from any person's account. Its pull requests come from that identity.
- **Human approval on irreversible actions.** See section 6. Do not rely on `--trust-all-tools`.
- **Synthetic data in samples.** Examples in this repository use invented companies and data.

## 9. On Kiro

| Part | Kiro building block |
| --- | --- |
| Requirements and design documents | [Kiro specs](https://kiro.dev/docs/specs/) |
| Agents for each step, scheduled jobs, an app for the board | [Kiro Crew](https://kiro.dev/docs/crew/) and its [apps](https://kiro.dev/docs/crew/apps/) |
| Team practice shared across people | [Shared Kiro Crew](https://kiro.dev/docs/crew/shared-crews/) ([announcement](https://kiro.dev/blog/crew-for-teams/)) |
| Policies and usage data | [Kiro enterprise management](https://kiro.dev/blog/enterprise-management/) |
| Lifecycle steps as prompts and skills | [Kiro Factory Manual](https://github.com/kirodotdev-labs/sample-kiro-factory-manual) |

The [Software Factory on Kiro Crew](../) sample puts these parts
together for several lines and several people. Inside a single line, one person directing one agent team is the
Level 2 [agent-team sample](../../agent-team-on-kiro-crew/), which a line can use as a reference.

## 10. Start in five steps

1. **Pick one line and its owner.** One team, one product, one kind of task with clear edges.
2. **Write its line definition.** Owners, knowledge, repositories, loops, judges, review points, guardrails.
3. **Put the task lifecycle on your existing board.** The same labels and states on every task of the line.
4. **Switch on the judges and the review points.** Every run leaves a run record.
5. **Look at the numbers every week, and let the retro feed the knowledge.** Expect the autonomy rate to start
   low and cycle time to grow in the opening weeks, while the knowledge fills in.

<!-- TODO(@xg-gh-25): check the five steps against how your team brings a new line on, and add the exit
criteria for each step. -->

## 11. Open items

- <!-- TODO(@xg-gh-25): the task lifecycle labels and states that every line shares. -->
- <!-- TODO(@xg-gh-25): the run record format the dashboard reads. -->
- <!-- TODO(wenju): how the sample implements several lines, shared knowledge write-back and the
  organization view on Kiro Crew. -->
