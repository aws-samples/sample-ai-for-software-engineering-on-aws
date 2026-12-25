# AI for Software Engineering on AWS

For CTOs, heads of engineering and architects who want AI coding to turn into faster, reliable delivery for the
whole engineering organization. The samples here run on [Kiro](https://kiro.dev) and
[Kiro Crew](https://kiro.dev/docs/crew/) with the AI-Driven Development Life Cycle
([AI-DLC](https://github.com/awslabs/aidlc-workflows)), on your own toolchain, against your own definition of done,
through your own release process.

Two terms used throughout:

- **Frontier Engineering**: engineers build and run the agent setup that builds the software, and spend their own
  attention on defining the work and judging the result. See Kiro's
  [Frontier Engineering guide](https://kiro.dev/topics/frontier-engineering/).
- **Software Factory**: an engineering organization runs delivery as production lines. Agents do the steps, people
  define and judge at review points declared in advance, and every correction is written back as shared knowledge.
  See [Software Factory](samples/software-factory-on-kiro-crew/docs/).

> [!IMPORTANT]
> **Maturity: early development.** The samples are for learning and evaluation. They are not
> production ready. Review every generated change, and keep human approval on any action that
> touches hardware, production systems or customer data. Generative AI can make mistakes; see the
> [AWS Responsible AI Policy](https://aws.amazon.com/ai/responsible-ai/policy/).
> This is sample code, for non-production usage. You should work with your security and legal teams to meet your organizational security, regulatory and compliance requirements before deployment.

## Three levels

| Level | So what for your business | How it works | Start with |
| --- | --- | --- | --- |
| **1. Individual productivity**: one engineer works with an agent | Each engineer ships trusted code faster, and AI output follows your team's standards from the start. | Skills, MCP tools and steering; Kiro specs; AI-DLC 1.0 | [AI-DLC Quick Start](https://github.com/awslabs/aidlc-workflows#quick-start), Kiro [specs](https://kiro.dev/docs/specs/), [steering](https://kiro.dev/docs/steering/), [skills](https://kiro.dev/docs/skills/) and [MCP](https://kiro.dev/docs/mcp/) |
| **2. Software engineering productivity**: one person runs a team of agents | A feature goes from requirement to a tested, reviewed release while people decide only where it matters. Delivery speeds up and the quality bar stays where you set it: no change reaches a person until it passes your checks. | People define up front and judge at the end; Kiro enterprise management; AI-DLC 2.0 | [Trusted agent team on Kiro Crew](samples/trusted-agent-team-on-kiro-crew/) (coming soon) and [AI-DLC agent team on Kiro Crew](samples/agent-team-on-kiro-crew/) |
| **3. Engineering organization productivity**: several people who each run an agent team work in one Software Factory | Delivery capacity grows faster than headcount. What one team learns is written back and every team builds on it, so the gains compound and experience stays when people move. Leaders see autonomy, cost and quality for each line of work and decide where to invest. | A Software Factory on AI-DLC 2.0: many lines of work, shared knowledge, organization metrics; roles move toward Frontier Engineering | [Software Factory on Kiro Crew](samples/software-factory-on-kiro-crew/) and [its method](samples/software-factory-on-kiro-crew/docs/) |

## Start here

1. **Try Level 2 today.** Install the [AI-DLC agent team on Kiro Crew](samples/agent-team-on-kiro-crew/) app on a
   Mac with three commands (`git clone`, `cd`, `bash setup.sh`) and run a delivery in 15 to 20 minutes.
2. **Read Level 3.** The [Software Factory method](samples/software-factory-on-kiro-crew/docs/) sets out the lines,
   review points, knowledge and measures; its Kiro Crew app is in development.
3. **Watch the samples marked Coming soon.** Each one will be a Kiro Crew app or a set of parts you install from its
   folder; its README says what it will deliver.

Level 1 needs no sample from this repository: start from the links in the table. The samples below cover Levels 2
and 3.

## Samples

| Sample | Scenario | Level | AWS services | Status |
| --- | --- | --- | --- | --- |
| [Software Factory on Kiro Crew](samples/software-factory-on-kiro-crew/) | Several people who each run an agent team work in one Software Factory: agents review each other, people approve at review points, and corrections are written back to line knowledge so the gains compound | 3 | Kiro Crew; Kiro enterprise management (optional) | In development: method draft, Kiro Crew app at its first milestone |
| [Trusted agent team on Kiro Crew](samples/trusted-agent-team-on-kiro-crew/) | An agent team that keeps working on its own, in your own AWS account, under your administrator's control | 2 | Amazon EC2 (Graviton), AWS Systems Manager, AWS IAM, Amazon Bedrock; Kiro enterprise management with Kiro Crew LTS (recommended) | Coming soon |
| [Embedded development: a Frontier Engineering blueprint](samples/embedded-development/) | A blueprint for manufacturing, automotive, consumer electronics and Physical AI teams that closes the gap between the method and a real line: agents on a build server next to the bench take C and C++ changes to a validated build, and every bench action waits for a person. Instances: [in-vehicle software](samples/embedded-development/in-vehicle-dev-server/) and [robot firmware with a digital twin and a flash gate](samples/embedded-development/robot-twin-and-flash-gate/) | 2 | Kiro, Kiro Crew; AWS Systems Manager (optional) | In-vehicle scenario usable; robot scenario in development |
| [Mobile app development: a Frontier Engineering blueprint for app stores](samples/mobile-app-development/) | For teams whose release is done only when the store accepts it: a feature built with Kiro is checked against a rule pack made from the store's publishing requirements on every build, and a person approves the release; a second rule pack covers app stores in mainland China | 2 | Kiro, AWS CodePipeline, AWS CodeBuild, AWS Secrets Manager; AWS Amplify, AWS Device Farm and Amazon EC2 Mac (planned) | In development: rule packs, checker and release pipeline usable |
| [Continuous modernization with AWS Transform and Kiro Crew: a Frontier Engineering blueprint for modernization](samples/continuous-modernization/) | Modernize once during migration, then keep it modern: tech debt is fixed every week in small, reviewed pull requests, so it never builds up into the next rewrite | 2 | AWS Transform, AWS IAM, Amazon EKS; Amazon EventBridge Scheduler with Amazon EC2 or AWS Batch, AWS Security Agent, AWS Health (optional) | Coming soon |
| [AI-DLC agent team on Kiro Crew](samples/agent-team-on-kiro-crew/) | One person directs a team of AI-DLC expert agents on a Mac; the team takes a one-sentence requirement through human gates and company checks to a local deployment and a sign-off. Measured on single deliveries (October 2026, from the app's run records): 13 and 20 minutes from requirement to deployment, 40 of 40 checks passed, 34 to 51 credits | 2 | Kiro Crew; Kiro enterprise management (optional) | Available |

Coming soon: a hands-on lab on AWS Workshop Studio in which you build a multi-agent Software Factory with Kiro
Crew.

## From a sample to your own environment

Every sample is a blueprint you can build in your own AWS account, on your own toolchain. It is made
of plain parts: your standards as knowledge the agents cite, checks the agents cannot change, tool
connectors with guardrails, and a small reference project. You replace each part with your own.

1. **Try it.** Run a sample as it is to see how the work flows and what it produces.
2. **Adapt it.** Swap in your standards, your checks, your tools and one of your own features.
3. **Deploy it with AWS.** Your AWS Solutions Architects can run a hands-on workshop and a one-day
   [guided rehearsal](docs/guided-rehearsal.md) with your engineers, on your toolchain, and help you adapt the
   blueprint into a deployment that fits your organization. Contact your AWS account team to start.

## How a sample is organized

```text
samples/<sample-name>/
├── README.md            What it delivers, how it works and why; prerequisites, cost, cleanup
├── docs/                The sample's own method, design notes and images
├── knowledge/           Standards and reference documents the agents look up and cite
├── checks/              Checks the agents do not control
├── mcp/                 Tool connectors the agents use, with their guardrails
├── reference-project/   A small runnable project to practice on
└── rehearsal/           Guide and scorecard for a one-day guided rehearsal
```

This layout is a suggestion; a sample may adapt it. The agent-team sample is a Kiro Crew app, and its README
describes its own layout.

Every sample README answers three questions: what it delivers, how it works, and why it is built that way. Samples
are built from plain parts (Markdown knowledge and rules, MCP servers, checks as scripts) so that they run in Kiro and
in Kiro Crew. A sample may also package its parts as an AI-DLC
[plugin](https://github.com/awslabs/aidlc-workflows/blob/main/docs/harness-engineering/10-authoring-a-plugin.md),
the official extension mechanism of AI-DLC Workflows 2.0, so that a team that runs AI-DLC can install it without
changing the framework.

## Getting started

1. Install Kiro IDE or Kiro CLI from [kiro.dev](https://kiro.dev), or [Kiro Crew](https://kiro.dev/docs/crew/) for
   the Kiro Crew samples.
2. Install AI-DLC by following the
   [AI-DLC Quick Start](https://github.com/awslabs/aidlc-workflows#quick-start).
3. Pick a sample and follow its README. Each sample lists its own prerequisites, expected cost and
   cleanup steps.

## Contributing

Contributions of new samples, domain knowledge and tool connectors are welcome. Read
[CONTRIBUTING.md](CONTRIBUTING.md) and [docs/adding-a-sample.md](docs/adding-a-sample.md) before you start. In
short, every contribution must:

- use synthetic data and domain-neutral names, with no customer names or customer data;
- build from public packages, and run on a simulated target wherever the domain allows;
- keep a human approval step on irreversible actions, and never rely on `--trust-all-tools`;
- document prerequisites, cost and cleanup.

## Security

See [CONTRIBUTING](CONTRIBUTING.md#security-issue-notifications) for more information.

## License

This library is licensed under the MIT-0 License. See the [LICENSE](LICENSE) file.
