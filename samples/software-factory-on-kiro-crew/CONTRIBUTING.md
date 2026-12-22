# Contributing to the Software Factory sample

Read the repository's [CONTRIBUTING.md](../../CONTRIBUTING.md) and
[docs/adding-a-sample.md](../../docs/adding-a-sample.md) before you start. This page adds what is specific to
this sample.

## What this sample accepts

- **Method.** Changes to the pages in [docs/](docs/): the blueprint, the
  metrics and the roles.
- **Line definitions.** Changes to the draft schema, and more AnyCompany example lines.
- **Judges.** Criteria and verdict formats for the stages of the two loops.
- **Knowledge.** Example line knowledge and the format of written-back entries, with invented rules and data.
- **Metrics.** The run record format and the weekly view, with synthetic data.
- **Rehearsal.** The one-day guide and scorecard for one line.
- **The Kiro Crew implementation.** Once its design is agreed in an issue.

## Slots

Each slot is a part of the sample that a contributor can take on. Changes to any slot are reviewed by the code
owners of this folder, listed in [`.github/CODEOWNERS`](../../.github/CODEOWNERS).

| Slot | Path | State |
| --- | --- | --- |
| Method | `docs/` | Draft |
| Line definitions | `line-definitions/` | Draft schema and one example |
| Judges | `judges/` | Planned |
| Knowledge | `knowledge/` | Planned |
| Metrics | `metrics/` | Planned |
| Rehearsal | `rehearsal/` | Planned |
| Kiro Crew implementation | to be decided in an issue | Planned |

## How to contribute

1. **Open an issue** for anything larger than a fix: say which slot it touches and what it adds.
2. **Work on a branch** and keep each pull request to one slot.
3. **Check the content** before you push: the checklist below.
4. **Open a pull request.** GitHub requests a review from the code owners of the paths it changes.
5. **Review.** A code owner who did not write the change reviews it and approves it, or asks for changes. When
   the author is the only code owner of a path, a repository maintainer reviews instead.
6. **Merge** after approval. Anything merged into `main` is public at once.

## Checklist before you push

Everything pushed to this repository is public, including branches that are not merged.

- [ ] Public sources only. Link to public pages, such as [AI-DLC Workflows](https://github.com/awslabs/aidlc-workflows),
      [kiro.dev](https://kiro.dev), AWS documentation or public aws-samples repositories.
- [ ] Written in your own words. No text or code copied from private repositories or non-public documents.
- [ ] Invented names only, such as AnyCompany. No customer names, team names, people's user names, account IDs,
      ARNs, private endpoints or internal links.
- [ ] Synthetic data only.
- [ ] No release dates or commitments on behalf of a team.
- [ ] A new runnable part states its prerequisites, cost and cleanup, and lists its third-party dependencies and
      their licences.
- [ ] A new runnable part has completed a security review before it is pushed.
