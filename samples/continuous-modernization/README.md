# Tech debt and continuous modernization

> [!NOTE]
> **Coming soon.** This page sets out what the sample will deliver, how and why; there is nothing to install yet.
> Contributions are welcome.

## Scenario

A team spends its time chasing outdated dependencies and new vulnerabilities, and carries an aging application on
an old framework that few people still know. A rewrite is risky and slow, and an AI coding assistant that changes a
large codebase in one pass leaves reviewers with more than they can check. The team uses this sample to bring the
debt down every month in small, tested, reviewable steps.

What you will see, on a synthetic legacy application:

1. [AWS Transform](https://aws.amazon.com/transform/) continuous modernization scans the code, groups the outdated
   dependencies and vulnerabilities it finds, and opens pull requests for the team to review.
2. A person reviews one pull request, and the next scan confirms the fix.
3. Business rules are extracted from the old code and reviewed by the people who own it.
4. Kiro builds a new service from those rules, with tests that pin today's behaviour.

| You start with | You end with |
| --- | --- |
| Dependencies and vulnerabilities that someone has to chase | Grouped pull requests on a schedule, each one reviewed, and a next scan that confirms the fix |
| A legacy application with little documentation | A description of what it does, written from the code and reviewed by the people who own it |
| Behaviour that is known only from production | Tests that pin today's behaviour before anything changes |
| A large change nobody can review in one sitting | A plan of small steps, each one built, tested and approved by a person before the next |

## Why it helps

- **Technical debt goes down every month, without a rewrite project.** Fixes arrive as grouped pull requests on a
  schedule, and a later scan checks that they worked.
- **Every step can be reviewed, tested and rolled back.** Each step is small, and tests pin the behaviour before
  anything changes.
- **Knowledge of the old system is kept.** What the application does is written down from the code and approved
  by its owners before it is changed.

No measured figures yet.

## AWS services

Planned; nothing is built yet.

| Service | What it is used for | Required or optional |
| --- | --- | --- |
| [AWS Transform](https://aws.amazon.com/transform/) | Continuous modernization: scans for outdated dependencies and vulnerabilities, opens pull requests, and extracts business rules from old code | Required (planned) |
| [Kiro](https://kiro.dev) and [Kiro Crew](https://kiro.dev/docs/crew/) | The agents that plan the steps and build the new service, with people approving at the gates | Required (planned) |

## How

1. **Scan and fix on a schedule.** AWS Transform finds outdated dependencies and vulnerabilities, groups them and
   opens pull requests; a person reviews each one.
2. **Understand.** Agents read the code and write down what the application does; the owners answer the open
   questions and approve it at a gate.
3. **Pin behaviour.** Tests capture today's behaviour and run as checks the agents cannot change.
4. **Plan and change in small steps.** A person approves the plan, and each step runs through the AI-DLC phases and
   waits for a person before the next.
5. **Where it runs.** [Kiro](https://kiro.dev) IDE or CLI, or [Kiro Crew](https://kiro.dev/docs/crew/) with a
   team of AI-DLC expert agents as in the [agent-team sample](../agent-team-on-kiro-crew/).

## Why it is built this way

- **Small steps keep the risk small.** Each step is reviewed and tested before the next one starts.
- **Tests before changes.** Pinned behaviour is what tells the team that a step changed nothing it should not.
- **Synthetic legacy code, so anyone can try it.** The reference project will be an invented legacy application.

## Quick start

Coming soon.

## Prerequisites

Coming soon: Kiro or Kiro Crew, and an AWS account with access to AWS Transform.

## Cost

Coming soon. AWS Transform use is billed to your AWS account.

## Cleanup

Coming soon.
