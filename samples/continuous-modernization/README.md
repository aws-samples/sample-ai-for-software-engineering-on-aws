# Continuous modernization with AWS Transform and Kiro Crew: a Frontier Engineering blueprint for modernization

**Modernize once during migration, then keep it modern: tech debt is fixed every week in small, reviewed pull
requests, so it never builds up into the next rewrite.**

> [!NOTE]
> **Coming soon.** This page sets out what the sample will deliver, how and why; there is nothing to install yet.
> Contributions are welcome.

## Scenario

This blueprint is for teams that run long-lived systems: core systems in financial services, telecommunications
and retail, older product lines at ISVs and SaaS companies, and platform teams that keep many repositories current
at once. It follows one line in two stages, in the way
[Frontier Engineering](https://kiro.dev/topics/frontier-engineering/) describes: engineers define the work and judge
the result, and agents do the steps in between.

1. **Modernize once, during migration.** An application that moved to AWS as it was, or is moving now, is assessed,
   upgraded or rewritten, tested and deployed to containers, with people deciding at three reviews.
2. **Keep it modern, every week.** From then on, [AWS Transform continuous modernization](https://aws.amazon.com/transform/continuous-modernization/)
   finds new debt on a schedule and fixes it in grouped pull requests, and a team on
   [Kiro Crew](https://kiro.dev/docs/crew/) plans, approves, verifies and keeps what it learns.

What you will see, on two linked synthetic applications:

1. AWS Transform assesses both applications and maps the findings to modernization pathways; people choose the
   route at the first review.
2. One Java 8 service is upgraded to Java 21, and one .NET Framework service is rewritten in Java 21 with a custom
   transformation; people check the evidence at the second review.
3. Both services are deployed to Amazon EKS, smoke-tested and compared with the old interfaces; traffic moves to
   them step by step, with one rollback rehearsed, after the third review.
4. A scheduled analysis then finds outdated dependencies and vulnerabilities, a person approves a remediation
   plan, and AWS Transform opens one pull request per affected repository.
5. A reviewer agent and tests that pin today's behaviour check each pull request, a person merges it, and the next
   analysis marks the fixed findings obsolete.

## Why it helps

- **Modernize while you migrate, not after.** Assessment and code transformation are done by agents, so an
  application can be modernized during its migration instead of in a second project after it.
- **Debt never builds up again.** Analyses recur on a schedule, and one remediation plan fixes the same problem in
  every affected repository, every week.
- **People stay in control of every change.** Each review can pass, send back with comments, or stop; every
  command waits for a person's approval; analysis and remediation run in your AWS account,
  and nothing changes in a repository until a person merges a pull request.

No measured figures yet.

## From method to the real codebase

| The method assumes | In a real long-lived codebase | What this blueprint does |
| --- | --- | --- |
| The application is ready to change once it is in the cloud | Many applications were moved as they were and still run on old runtimes and frameworks | Stage 1 assesses each application against the modernization pathways and modernizes it during the migration |
| Work starts from a requirement and is done in one pass | The requirements are hidden in old code, and some changes cross languages | Business rules and behaviour are captured first; a custom transformation handles the rewrite, and people review the evidence |
| Tests already exist | Behaviour is known only from production | Smoke tests, a comparison with the old interfaces and tests that pin today's behaviour come before any switch |
| One large change, one review, one cut-over | Reviewers cannot check a large change, and a cut-over can fail | Small steps and pull requests; traffic moves step by step, with a rehearsed rollback |
| Modernization is a project | Outdated dependencies and new vulnerabilities appear every day | Stage 2: AWS Transform analyzes on a schedule, groups and remediates the findings, and the next analysis confirms the fix |

## AWS services

| Service | What it is used for | Required or optional |
| --- | --- | --- |
| [AWS Transform](https://aws.amazon.com/transform/) | Stage 1: assessment, [AWS Transform custom](https://docs.aws.amazon.com/transform/latest/userguide/custom.html) transformations. Stage 2: [continuous modernization](https://docs.aws.amazon.com/transform/latest/userguide/continuous-modernization.html), with recurring analyses, findings grouped across repositories, remediation plans and pull requests | Required (planned) |
| [AWS Identity and Access Management (IAM)](https://aws.amazon.com/iam/) | The execution role that scheduled and remote analyses run under | Required (planned) |
| [Amazon Elastic Kubernetes Service (Amazon EKS)](https://aws.amazon.com/eks/) | Stage 1: runs the modernized services in containers | Required for Stage 1 (planned) |
| [Amazon EventBridge Scheduler](https://aws.amazon.com/eventbridge/scheduler/) with [Amazon EC2](https://aws.amazon.com/ec2/) or [AWS Batch](https://aws.amazon.com/batch/) | Customer-managed schedules that dispatch each run to an EC2 instance or an AWS Batch stack in your account, instead of AWS Transform-managed schedules | Optional (planned) |
| [AWS Security Agent](https://aws.amazon.com/security-agent/) | The `security` analysis: insecure patterns such as SQL injection, hardcoded secrets and unsafe deserialization | Optional (planned) |
| [AWS Health](https://docs.aws.amazon.com/health/latest/ug/what-is-aws-health.html) | The `aws-health-readiness` analysis traces planned lifecycle events to the code that pins the version | Optional (planned) |

Tools: [Kiro](https://kiro.dev) and [Kiro Crew](https://kiro.dev/docs/crew/) for the agents, the reviews and the
board; the [AWS Transform Kiro Power](https://kiro.dev/launch/powers/aws-transform) and the AWS Transform CLI.

## How

### Stage 1: Modernize once, during migration

For applications that were rehosted, or are being migrated now, and still run on old runtimes and frameworks.

1. **Connect and assess.** The repositories are connected to AWS Transform, which maps the technology stack and the
   calls between the applications and assesses them. The findings map to the
   [AWS modernization pathways](https://docs.aws.amazon.com/transform/latest/launchguide/modernization-pathways.html),
   such as moving to containers, to managed databases and to modern DevOps.
2. **Review 1: choose the route.** People decide the scope, the direction of the change and the risks they accept.
3. **Transform.** A Java 8 service is upgraded to Java 21, a language version upgrade. A .NET Framework service is
   rewritten in Java 21 with a custom transformation definition for a
   [language-to-language migration](https://docs.aws.amazon.com/transform/latest/userguide/custom.html#custom-transformation-patterns)
   in AWS Transform custom; the team's own rules, such as its log format, are written into the definition.
4. **Verify.** Build, unit tests, deployment to Amazon EKS and smoke tests; every interface of the new service is
   compared with the old one, and the transformed code is assessed again.
5. **Review 2: accept the result.** People decide whether the evidence is enough and whether the result can be
   trusted, and name the evidence a release needs.
6. **Plan the migration and review 3.** Waves, downtime windows, rollback and the evidence for go-live; the switch
   risks are named: dependency order, downtime, data consistency and rollback.
7. **Move traffic and rehearse a rollback.** Traffic moves to the new services step by step, and one rollback is
   rehearsed.

At every review, people can pass, send back with comments, or stop. Every command waits for a person's approval.

**Workshop:** a one-day hands-on workshop on AWS Workshop Studio (coming soon) takes a team through Stage 1 on two
linked applications and maps each step to the team's own applications.

### Stage 2: Keep it modern, every week

A modernized application does not stay modern. Runtimes reach end of support, dependencies fall behind, new
vulnerabilities are disclosed, AWS Health notices arrive with deadlines, and code that AI helps write faster also
gathers these problems faster. The usual answer is to let them pile up into the next large project. Here they are
found every week and cleared every week.

AWS Transform finds and fixes; Kiro Crew plans, checks, keeps what the team learns and reports.

| Step | Who | What happens |
| --- | --- | --- |
| 1. Analyze | AWS Transform | Scheduled analyses (`atx ct schedule`, AWS Transform-managed or customer-managed) find issues in every connected repository and group them by the problem they share |
| 2. Plan | Kiro Crew agent | Reads the findings through the continuous modernization MCP server (`atx ct mcp`) and proposes a remediation plan in order of business impact and AWS Health deadlines |
| 3. Approve | Person, at a Kiro Crew gate | Approves the plan and the transformation or specialized skill for each group |
| 4. Remediate | AWS Transform | `atx ct remediation create` applies the transformation and opens one pull request per repository |
| 5. Verify | Kiro Crew reviewer agent, then a person | The reviewer agent and tests that pin today's behaviour check each pull request; a person merges it |
| 6. Learn | Kiro Crew, with a person | A fix the team made once becomes a team rule in the Kiro Crew knowledge base; a specialized skill AWS Transform generated is reviewed by a person before it is reused |
| 7. Report | Kiro Crew board | Findings opened and cleared per month, open high-severity findings, and days from pull request to merge |

The agents use the AWS Transform CLI with `--json` output, so every step leaves a record the board can read.

AWS Transform analyzes repositories in GitHub, GitLab or Bitbucket, or local directories with the CLI. Analysis
types include tech debt, security, agentic readiness, modernization readiness, Graviton readiness, AWS Health
readiness and custom analyses that run your own transformation definition; see the
[analysis types](https://docs.aws.amazon.com/transform/latest/userguide/continuous-modernization.html#ct-analysis-types).

### How it connects to the other samples

The Graviton readiness analysis prepares code for the Graviton instances the
[Trusted agent team on Kiro Crew](../trusted-agent-team-on-kiro-crew/) runs on, and the agentic readiness analysis
shows whether a codebase is ready to hand to a [Software Factory on Kiro Crew](../software-factory-on-kiro-crew/).

## Quick start

Coming soon.

## Prerequisites

Coming soon: an AWS account set up for [AWS Transform](https://docs.aws.amazon.com/transform/latest/userguide/ct-getting-started.html),
the AWS Transform CLI, and Kiro or Kiro Crew. Check that AWS Transform is available in the AWS Region you plan to
use.

## Cost

Coming soon. AWS Transform use, the Amazon EKS cluster for Stage 1, and any EC2 or AWS Batch resources for
customer-managed schedules are billed to your AWS account.

## Cleanup

Coming soon.
