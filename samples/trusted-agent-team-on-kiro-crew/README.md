# Trusted agent team on Kiro Crew

**An agent team that keeps working on its own, in your own AWS account, under your administrator's control.**

> [!NOTE]
> **Status: coming soon.** The Remote Crew app will be added to this folder. Until then this page describes what
> it delivers; there is nothing to install yet.

This sample is a [Kiro Crew app](https://kiro.dev/docs/crew/apps/), the Remote Crew app. It sets the rules and
limits for AI delivery pipelines that run on remote Kiro Crew instances, and it covers how they run and how they
are governed: Kiro Crew runs on Graviton instances in your own AWS account, an administrator starts the machines
and assigns each one to a developer, every Bot carries the same standards, one
[Kiro enterprise management](https://kiro.dev/docs/enterprise/enterprise-management/) policy sets what every Bot may
do, and a board shows the progress.

## Scenario

A company wants its developers to hand work to agent teams, but it cannot have those agents running on laptops,
out of sight, with no one deciding who may use what.

What you see:

1. An administrator writes one Kiro enterprise management policy in the AWS console, at Kiro > Controls. Each
   instance runs [Kiro Crew LTS](https://kiro.dev/docs/crew/lts/), which fetches the policy when it starts and
   enforces it: the models, shell commands, file reads and writes and MCP tools the agents may use, and what only
   Kiro Crew does, such as messaging channels, approval modes (auto-approve is off by default), scheduled jobs,
   the hosts the agents may reach and browser use. A developer cannot loosen these controls from the app.
2. The administrator gives a developer a Kiro Crew instance on Graviton, in the company's own AWS account. The
   developer can use only the instance assigned to them.
3. The developer hands a requirement to the agent pipeline on that instance.
4. The pipeline works through it on its own, step after step, within the policy and the standards attached to its
   Bots.
5. Before any outward action, the pipeline stops and waits for a person to approve it.
6. The developer and the administrator follow the progress on the board.

## Why it helps

- **The agents keep working when nobody is watching.** The pipeline runs on its own instance and moves from step
  to step by itself; a person is needed only where a decision is theirs.
- **Data and compute stay in your own account.** Code, credentials, agent sessions and the machines they run on
  are in your AWS account, not on a laptop or a third-party host.
- **The administrator stays in control.** The administrator writes one Kiro enterprise management policy in the
  AWS console, and Kiro Crew LTS on every instance enforces it: models, shell commands, files and MCP tools, and
  the Kiro Crew controls for messaging channels, approval modes (auto-approve off by default), scheduled jobs,
  outbound hosts and browser use. The administrator also decides who uses which machine and which standards every
  Bot follows, and sees the progress of every pipeline on the board.

## What's in the app

| Part | What it does | Status |
| --- | --- | --- |
| Walkthrough | Explains how the remote setup works and what each step does | Available in the app |
| Guided machine launch | Walks you through starting a Graviton instance that runs Kiro Crew | Available in the app |
| Standards on every Bot | Attaches the same set of standards to every Bot on the instance | Available in the app |
| Board | Shows what each pipeline is doing, what waits for a person and what was delivered | Available in the app |
| What each Bot may do | One Kiro enterprise management policy, written by the administrator in the AWS console and enforced by Kiro Crew LTS on each instance; this comes from Kiro Crew LTS, not from the app | Available in Kiro Crew LTS; not yet tested with this app |
| Who uses which machine | The administrator starts the machines and assigns each one to a developer; a developer can use only their own | In development |

## AWS services

| Service | What it is used for | Required or optional |
| --- | --- | --- |
| [Amazon EC2](https://aws.amazon.com/ec2/) with [AWS Graviton](https://aws.amazon.com/ec2/graviton/) | The instances Kiro Crew runs on | Required |
| [AWS Systems Manager](https://aws.amazon.com/systems-manager/) | Connecting to and managing the instances without opening inbound ports | Required |
| [AWS Identity and Access Management (IAM)](https://aws.amazon.com/iam/) | Permissions for the instances and for the people who use them | Required |
| [Amazon Bedrock](https://aws.amazon.com/bedrock/) | The models the agents use | Required |
| [Kiro enterprise management](https://kiro.dev/docs/enterprise/enterprise-management/) ([Kiro Crew LTS](https://kiro.dev/docs/crew/lts/)) | One policy, written in the AWS console, for the models, shell commands, files and MCP tools allowed across the Kiro IDE, Kiro CLI, Kiro Web and Kiro Crew LTS, and for the Kiro Crew controls such as approval modes, scheduled jobs, outbound hosts and browser use | Recommended |

## How it relates

For the scenario and the development flow the agent team follows, see
[AI-DLC agent team on Kiro Crew](../agent-team-on-kiro-crew/); this sample adds how such a team runs and is governed.

## Status

Coming soon. The install steps, cost and cleanup will be added with the app.

Prerequisites for the policy: a Kiro profile in US East (N. Virginia) (us-east-1) or Europe (Frankfurt)
(eu-central-1) with Enterprise Management on, and Kiro CLI 3.1.0 or later on each instance, signed in through the
organization's single sign-on. See [Kiro Crew LTS](https://kiro.dev/docs/crew/lts/).

Not yet tested: the Remote Crew app on Kiro Crew LTS. Kiro Crew LTS keeps Feature Previews, Debug tools and Remote
Control off, and whether that affects the app is not yet known. Kiro Crew LTS on Graviton (Arm64 Linux) has not been
tested either.
