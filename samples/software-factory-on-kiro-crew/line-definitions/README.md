# Line definitions

> **Status:** draft. Field names and values will change.

A line definition is one short file per production line. Both loops of the line read it, and a run cannot start
when a task does not resolve to exactly one valid line definition. The method is in
[docs/blueprint.md](../docs/blueprint.md#3-one-line-definition-per-line).

| File | Contents |
| --- | --- |
| [`schema.yaml`](schema.yaml) | The draft schema: every field, with a comment on what it means |
| [`examples/anycompany-storefront.yaml`](examples/anycompany-storefront.yaml) | An example line for AnyCompany's web storefront, with invented names |

## Rules

- One file per line, kept in git. Changes go through pull requests.
- Owners are named by role in this repository. A real line names the people or groups behind each role.
- Every review point the line uses is declared here, before any run.
- No account IDs, ARNs, private endpoints or credentials in a line definition. Refer to policies and identities
  by name.

## Validation

A line definition passes validation when:

1. every required field is present;
2. each loop has at least one stage, and each stage names a judge;
3. the requirements, design and release review points are declared;
4. every action listed under `guardrails.always_ask` is in the policy profile's approval list;
5. `end_state` is set.

<!-- TODO(@xg-gh-25): align the fields and the validation rules with the schema your team uses, and say which
checks block a run. -->

<!-- TODO(wenju): a validator script, once the schema is agreed, with its prerequisites and how to run it. -->
