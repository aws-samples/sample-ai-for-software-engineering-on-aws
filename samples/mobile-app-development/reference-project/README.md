# Cloud Tomato: the reference app

A small mobile game to practice the [mobile app development sample](../) on. Two chefs stand on floating islands and
throw tomatoes at each other over a pillar of cloud. Play the computer offline, or another player online.

The feature to look at is the **daily check-in**: a player checks in once a day and gets an item for the next online
match. Kiro wrote its spec and its code, and later fixed what the store checks found: account deletion, a privacy
policy, unused permissions and release signing.

> [!NOTE]
> This is sample code for learning, not a finished product. The privacy policy is a draft, and guest accounts
> cannot be recovered after signing out.

## What to look at

| To see | Open |
| --- | --- |
| The spec: requirements, design and tasks | [`.kiro/specs/daily-checkin/`](.kiro/specs/daily-checkin/) |
| The rules of the check-in, as pure functions, and their checks | [`src/shared/checkin.ts`](src/shared/checkin.ts), [`scripts/checkin-check.ts`](scripts/checkin-check.ts) |
| The server: it decides the date, the rewards, the wind and the damage | [`server/index.ts`](server/index.ts) |
| The tables. Players can only read their own rows, and only the server writes | [`migrations/`](migrations/) |
| The check-in screen | [`src/app/checkin.tsx`](src/app/checkin.tsx) |
| What the store checks need to know about this app | [`release/`](release/) |

The game's screens are in Chinese; the code comments are in English. The spec was written in Chinese and translated
for this repository. The game was changed in small ways after the
spec was finished, so the code is the reference where they differ.

## Prerequisites

- Node.js 24 and npm.
- To deploy: an AWS account, and AWS CLI 2.43.0 or later, which has the `aws amplifygen3` commands
  ([documentation](https://docs.aws.amazon.com/amplify/latest/userguide/)).
- To build the Android app on your machine: the Android SDK and JDK 17. The release pipeline builds it in AWS
  CodeBuild, so you do not need them for a release.

Main dependencies: Expo, React Native, Hono (MIT) and the Amplify client libraries (Apache-2.0).

## Quick start

```bash
npm ci
npm test
```

Deploy the server, the database and the web version of the game. The first deployment creates the Amplify app
`cloud-tomato` in your account and takes about two minutes. To use another name, change `name` in `amplify.jsonc`.

```bash
aws amplifygen3 deploy
```

The command prints a URL. Open it in a browser to play. Then run the end-to-end test against it: guest players play a
match, check in, try to cheat, and delete an account.

```bash
APP_URL=https://preview-xxxx--cloud-tomato.amplify.app npx tsx scripts/e2e.ts
```

## Run the store checks

The checks and the pipeline are in the parent folder. Follow its [Quick start](../README.md#quick-start) with this
app. `release/project.json`, `release/materials.json`, `release/permissions.json` and the signing plugin are already
here, so copy only two folders:

```bash
cp -R ../checks ../pipeline release/
```

The pipeline takes a zip file with the app at its root. Use the URL from the deployment as `AppServerUrl`, and create
the zip from this folder with:

```bash
git ls-files -co --exclude-standard | zip -q /tmp/app.zip -@
```

What to expect: all 8 Google Play rules pass. The pack for app stores in mainland China reports 4 of 9, because the
app has no consent dialog, allows guest accounts, and has no license, copyright or filing number. Adding the first
two with Kiro is a good exercise.

Before you publish a version of this app, change `com.anycompany.cloudtomato` in `app.json` to your own package name.

## Try it with Kiro

Open this folder in Kiro. To repeat the check-in from the start, delete `.kiro/specs/daily-checkin/`, begin a new
spec, and describe the feature:

> Add a daily check-in. A player checks in once a day and gets an item; the seventh day in a row gives a Melon Bomb.
> A missed day starts again at day 1. The server decides the date, in Beijing time. Items go into a bag and join the
> next online match. Only `server/index.ts` writes to the database.

Confirm the requirements, the design and the tasks one at a time, and read each command before you allow it.

## Cost

The deployment creates an Amplify app with a database, a server and hosting in your AWS account. See
[AWS Amplify pricing](https://aws.amazon.com/amplify/pricing/). The pipeline is billed separately; see the
[cost section](../README.md#cost) of the sample.

## Cleanup

Delete the app. This also deletes its database and all accounts in it, and cannot be undone:

```bash
aws amplifygen3 app delete --app cloud-tomato
```

The app's log groups in CloudWatch Logs, under `/aws/amplifygen3/cloud-tomato/`, are kept. Delete them in the CloudWatch
console if you do not need them. Then delete the pipeline as described in the [cleanup section](../README.md#cleanup) of the sample.
