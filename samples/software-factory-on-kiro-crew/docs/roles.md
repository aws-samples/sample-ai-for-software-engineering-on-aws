# Roles in a Software Factory

> [!NOTE]
> **Status: draft.** Parts marked `TODO` are open for contributions.

In a Software Factory, agents do the steps of each line. People move from doing the steps to defining the work
up front, judging the result at the end, and building the lines themselves. This is the move toward
[Frontier Engineering](https://kiro.dev/topics/frontier-engineering/) for a whole organization: responsibility
is organized around outcomes and decisions, and less around handing work from one process stage to the next.

## 1. Who defines up front

| Role | Defines |
| --- | --- |
| Product owner | The intent and the acceptance criteria of each piece of work |
| Domain expert | The line's knowledge: business rules, terms, constraints, known pitfalls. Owns its quality and reviews every entry written back |
| Line owner | The line definition: scope, task types, loops, judges, review points, guardrails and end state |
| Security and compliance | Which actions always wait for a person, and the policy profile the line runs under |

## 2. Who judges at the end

| Review point | Who decides | With what |
| --- | --- | --- |
| Requirements | Product owner | The requirement and its acceptance criteria |
| Design | An engineer on the line | The technical design and the task breakdown |
| Release | The person who owns the release | The evidence the line collected: checks, judge verdicts, review |
| Irreversible actions | The person named in the line's guardrails | The action and its evidence |

A person who steps in outside these points is counted as an unplanned intervention. That is a signal about the
line, never about the person ([metrics.md](metrics.md)).

## 3. Who owns a line

The **line owner** answers for one line end to end:

- keeps the line definition current, and changes it through pull requests;
- reads the line's measures every week and decides what to improve: knowledge, judges, review points;
- works with the domain expert on the knowledge tables, and with the engineers on the judges.

## 4. How each role changes

| Role | Spends less time on | Spends more time on |
| --- | --- | --- |
| Product owner | Writing long documents | Stating intent and acceptance criteria; deciding at the requirements review point |
| Engineer | Writing each line of code | Design decisions, holding the quality bar, and building the line: knowledge, skills, judges, the agent setup |
| Domain expert | Answering the same questions again | Owning the knowledge the agents read |
| Engineering manager | Assigning tasks and chasing status | Setting the baseline and targets; keeping the data complete; response time at review points; keeping the numbers about the system |
| Platform team | Maintaining tools one by one | The shared interfaces: task lifecycle, line definition format, run record format, knowledge interface, dashboard |
| Organization | Adding people to add capacity | Adding lines and parallel runs; carrying knowledge from one team to the next |

Handovers move from meetings to the task board and the knowledge. Experience moves from people's heads into
knowledge that the next team can reuse.

<!-- TODO(@xg-gh-25): check these role changes against the roles and responsibilities your team defined, and
add what a manager owns in a factory team. -->

## 5. What stays with people

- Every decision at a declared review point.
- Every irreversible action: release, anything sent outside the organization, deleting data, changing
  permissions.
- The quality of the knowledge, and the choice of what the line should learn.
- How the measures are used: to change the system, never to rate people.

<!-- TODO(@JiaDe-Wu): a short example of one AnyCompany team before and after it starts a line, with invented names. -->
