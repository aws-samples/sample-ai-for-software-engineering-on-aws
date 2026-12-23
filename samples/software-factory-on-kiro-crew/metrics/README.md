# Metrics

> **Status:** planned. This folder says what goes here; nothing in it runs yet.

Every run leaves one run record. The weekly view for each line and for the organization is built from those
records and from the task board. The definitions are in
[docs/metrics.md](../docs/metrics.md).

## What goes here

- **The run record format**: a draft schema with the fields every line reports (task and line, stages and judge
  verdicts, human actions marked as declared or unplanned, knowledge loaded, cited and proposed, cost, start and
  end times).
- **Synthetic run records** for two AnyCompany lines over a few weeks, clearly marked as invented.
- **The weekly view**: how each measure is computed from the records, and what the organization, team, line and
  task views show.

## Rules

- No view shows or ranks individuals.
- The share of runs with a run record is shown next to the autonomy rate.
- Synthetic data is labelled as synthetic wherever it is shown.

<!-- TODO(@xg-gh-25): the run record format and version your team uses. -->
<!-- TODO(wenju): how the Kiro Crew implementation writes run records and renders the weekly view. -->
