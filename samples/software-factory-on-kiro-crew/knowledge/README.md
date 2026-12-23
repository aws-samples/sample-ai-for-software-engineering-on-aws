# Knowledge

> **Status:** planned. This folder says what goes here; nothing in it runs yet.

Line knowledge is what the agents read before they work, and what the retro step adds to after each task. The
method is in [docs/blueprint.md](../docs/blueprint.md#7-knowledge-write-back).

## What goes here

- **Example line knowledge** for the AnyCompany storefront line: a few invented business rules (for example a
  pricing rule and a promotion rule), terms, and one known pitfall. Each entry has an ID that runs can cite.
- **The entry format**: ID, title, the rule in plain words, where it applies, its owner, and, for a written-back
  entry, the run and the correction it came from.
- **A written-back example**: one entry as the retro step proposes it, and the same entry after the knowledge
  owner's review.

## Layers

| Layer | What it holds | Where it lives |
| --- | --- | --- |
| Personal | An engineer's own preferences and findings | The engineer's own agent memory; not in this folder |
| Team practice | Review rules, release steps, common mistakes | Shared skills, for example in a [shared Kiro Crew](https://kiro.dev/docs/crew/shared-crews/) |
| Business rules | Terms, how numbers are computed, which rules apply | A knowledge source the agents search and cite; examples here |
| Code conventions | Layout, build, coding standards | The repository: `AGENTS.md`, steering files |

## Rules

- Invented rules and data only. No real pricing, customer or company rules.
- An entry written back by a run is not used until the knowledge owner approves it.

<!-- TODO(@xg-gh-25): the entry ID format and how a run records which entries it loaded and cited. -->
<!-- TODO(wenju): how the Kiro Crew implementation stores entries and proposes write-backs. -->
