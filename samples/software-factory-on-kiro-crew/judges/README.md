# Judges

> **Status:** planned. This folder says what goes here; nothing in it runs yet.

A judge checks one step's output before work moves on. It reads the output and the criteria for the step, and
returns a verdict: pass, or fail with feedback for the agent that did the step. The method is in
[docs/blueprint.md](../docs/blueprint.md#5-judges).

## What goes here

- **One file per judge**, in Markdown: what it asks, what it may read, its criteria, and examples of a pass and
  a fail. The judges in the draft schema are `entry-check`, `step-check` and `exit-check`.
- **The verdict format**: the fields every judge returns, so that run records can count verdicts the same way on
  every line.
- **Checks the agents cannot change**: where a criterion can be checked by a script or a test, put it there and
  have the judge run it. The [agent-team sample](../../agent-team-on-kiro-crew/) shows company-issued checks of
  this kind.

## Rules

- A judge does not take the agent's own account of its work as evidence.
- A judge's feedback goes to the agent, with the criterion that failed.
- Retries are bounded by the line definition (`limits.max_retries_per_stage`); then the stage asks a person.
- Examples use AnyCompany and invented rules only.

<!-- TODO(@xg-gh-25): the judge types your team uses, what each may read, and the verdict format. -->
