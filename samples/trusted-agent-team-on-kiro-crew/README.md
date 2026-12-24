# Trusted agent team on Kiro Crew

**An agent team that keeps working on its own, in your own AWS account, under your administrator's control.**

> [!NOTE]
> **Status: coming soon.** The Remote Crew app will be added to this folder. Until then this page describes what
> it delivers; there is nothing to install yet.

This sample is a [Kiro Crew app](https://kiro.dev/docs/crew/apps/), the Remote Crew app. It sets the rules and
limits for AI delivery pipelines that run on remote Kiro Crew instances, and it covers how they run and how they
are governed: Kiro Crew runs on Graviton instances in your own AWS account, an administrator starts the machines
and assigns each one to a developer, every Bot carries the same standards, and a board shows the progress.

## Scenario

A company wants its developers to hand work to agent teams, but it cannot have those agents running on laptops,
out of sight, with no one deciding who may use what.

What you see:

1. An administrator gives a developer a Kiro Crew instance on Graviton, in the company's own AWS account. The
   developer can use only the instance assigned to them.
2. The developer hands a requirement to the agent pipeline on that instance.
3. The pipeline works through it on its own, step after step, within the standards attached to its Bots.
4. Before any outward action, the pipeline stops and waits for a person to approve it.
5. The developer and the administrator follow the progress on the board.

## Why it helps

- **The agents keep working when nobody is watching.** The pipeline runs on its own instance and moves from step
  to step by itself; a person is needed only where a decision is theirs.
- **Data and compute stay in your own account.** Code, credentials, agent sessions and the machines they run on
  are in your AWS account, not on a laptop or a third-party host.
- **The administrator stays in control.** The administrator decides who uses which machine and which standards
  every Bot follows, and sees the progress of every pipeline on the board.

## What's in the app

| Part | What it does | Status |
| --- | --- | --- |
| Walkthrough | Explains how the remote setup works and what each step does | Available in the app |
| Guided machine launch | Walks you through starting a Graviton instance that runs Kiro Crew | Available in the app |
| Standards on every Bot | Attaches the same set of standards to every Bot on the instance | Available in the app |
| Board | Shows what each pipeline is doing, what waits for a person and what was delivered | Available in the app |
| Access control in the enterprise | The administrator starts the machines and assigns each one to a developer; a developer can use only their own | In development |

## AWS services

| Service | What it is used for | Required or optional |
| --- | --- | --- |
| [Amazon EC2](https://aws.amazon.com/ec2/) with [AWS Graviton](https://aws.amazon.com/ec2/graviton/) | The instances Kiro Crew runs on | Required |
| [AWS Systems Manager](https://aws.amazon.com/systems-manager/) | Connecting to and managing the instances without opening inbound ports | Required |
| [AWS Identity and Access Management (IAM)](https://aws.amazon.com/iam/) | Permissions for the instances and for the people who use them | Required |
| [Amazon Bedrock](https://aws.amazon.com/bedrock/) | The models the agents use | Required |
| [Kiro enterprise management](https://kiro.dev/blog/enterprise-management/) | One policy for the models, MCP servers and tools allowed across the Kiro IDE, CLI, web and Kiro Crew | Optional (planned) |

## How it relates

For the scenario and the development flow the agent team follows, see
[AI-DLC agent team on Kiro Crew](../agent-team-on-kiro-crew/); this sample adds how such a team runs and is governed.

## Status

Coming soon. The install steps, prerequisites, cost and cleanup will be added with the app.
