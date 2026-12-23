# Software Factory

> [!NOTE]
> **Status: draft.** These pages set out the method. They are open for contributions, and parts marked
> `TODO` are still to be written. The runnable sample that goes with them,
> [Software Factory on Kiro Crew](../), is in development.

A Software Factory runs an engineering organization's delivery as production lines. Each line turns items on
a team's task board into released changes. Agents do the steps. People define the work up front and judge the
result at review points the line declares in advance. Every run is measured, and what people correct goes back
into the line's knowledge, so the next run starts from it.

## Why

Agents can now write code faster than people can review it. The Kiro team describes this in
[Building a software factory around human attention](https://kiro.dev/blog/software-factory-human-attention/):
pull requests get bigger and arrive faster, and the limit on what a team can hand to agents becomes human
attention.

When each engineer sets up agents in their own way, individuals get faster, and the organization still has:

- no shared bar for what "done" means across teams;
- no shared knowledge: a correction one person makes helps only that person;
- no view of where work waits, what it costs, or how often a person had to step in.

A Software Factory addresses these at the level of the organization. It puts every line on the same task
lifecycle, the same kind of line definition and the same measures. It spends people's attention only where a
decision needs a person. It turns each correction into knowledge that every later run reads.

## Three levels

This repository uses three levels to describe how AI changes software engineering. A Software Factory is
Level 3.

| Level | What changes | In this repository |
| --- | --- | --- |
| **Level 1: Individual productivity** | One engineer works with an agent: skills, MCP servers, steering, Kiro specs; AI-DLC 1.0 | [Getting started](../../../README.md#getting-started) |
| **Level 2: Software engineering productivity** | One person directs one agent team that delivers a feature: multi-agent collaboration, Kiro enterprise management, humans define up front and judge at the end; AI-DLC 2.0 | [AI-DLC agent team on Kiro Crew](../../agent-team-on-kiro-crew/), [Embedded development](../../embedded-development/) |
| **Level 3: Engineering organization productivity** | The organization runs delivery as a Software Factory on AI-DLC 2.0, with several lines and many people: roles move toward Frontier Engineering; a knowledge flywheel; organization-wide measures | These pages and [Software Factory on Kiro Crew](../) |

Level 3 needs Level 2 in place: agents that already work under the organization's policies, with gates where
people decide. The factory adds what one person with one agent team cannot provide: one definition per line,
many people working on many lines, shared measures, and knowledge that flows back from every run to every line
that needs it.

## Software Factory and Frontier Engineering

Kiro's [Frontier Engineering](https://kiro.dev/topics/frontier-engineering/) guide says that developers who see
step-function productivity gains "are no longer building the software directly, they are building the agent setup that builds the
software."

A Software Factory is where that way of working lands for a whole organization. Engineers build and improve the
lines: the line definitions, the knowledge, the judges and the measures. Product owners and domain experts
define the work and the rules up front. People with the authority to decide judge the result at the declared
review points. [roles.md](roles.md) describes how responsibilities move.

## Pages

| Page | What it covers |
| --- | --- |
| [blueprint.md](blueprint.md) | Reference architecture: line definitions, the requirement loop and the build loop, judges, review points, knowledge write-back, guardrails, and how to start in five steps |
| [metrics.md](metrics.md) | What to measure: autonomy rate, human on the loop, knowledge use, cost, cycle time, throughput and rework; rules that keep the measures about the system and away from individuals |
| [roles.md](roles.md) | How roles and responsibilities move toward Frontier Engineering: who defines up front, who judges at the end, who owns a line |

## Related public work

- [AI-DLC Workflows](https://github.com/awslabs/aidlc-workflows): the AI-Driven Development Life Cycle that the
  lines follow.
- [Building a software factory around human attention](https://kiro.dev/blog/software-factory-human-attention/)
  and [Kiro Factory Manual](https://github.com/kirodotdev-labs/sample-kiro-factory-manual): how the Kiro team runs
  its own factory, and the open-source prompts and skills behind it.
- [Frontier Engineering](https://kiro.dev/topics/frontier-engineering/): the practice the roles move toward.
- [AI-DLC agent team on Kiro Crew](../../agent-team-on-kiro-crew/): the Level 2 sample, where one person
  directs one agent team. A single factory line can use it as a reference.

## Contributing

Read [docs/adding-a-sample.md](../../../docs/adding-a-sample.md) and the sample's
[CONTRIBUTING.md](../CONTRIBUTING.md). Use public sources only, and
invented names such as AnyCompany in examples.

<!-- TODO(@JiaDe-Wu): add a one-page diagram of the three levels and where the factory sits. -->
