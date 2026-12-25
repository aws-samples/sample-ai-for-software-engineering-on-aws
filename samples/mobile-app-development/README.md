# Mobile app development: a Frontier Engineering blueprint for releasing to app stores

**For teams whose release is done only when the store accepts it: the store's rules become gates the agents work
against, so a feature reaches users without a rejected submission.**

> [!NOTE]
> **In development.** Available now: a reference app, two rule packs, the checker that runs them, a release pipeline
> that stops for a person's approval, and a demo that shows all of it with the app on a real phone. Still to come: the
> upload to Google Play, and the gates marked *planned* below. Contributions are welcome.

## See it running

One command deploys the reference app and its release pipeline to your AWS account. When it is done, a page opens on
your computer with the app on a real Android phone on the left, and a tour of the backend and of the release on the
right. It takes about 20 minutes, and the phone costs $0.17 a minute while it is on.

```bash
cd demo
./deploy.sh
```

[`demo/`](demo/) lists the tools you need first, the costs, and how to delete everything again. The page and the app are
in Chinese. To add the checks and the pipeline to your own app instead, go to [Quick start](#quick-start).

## Scenario

This blueprint is for teams that ship apps through app stores on release trains: retail and e-commerce, games,
financial services, and companion apps for consumer electronics. A release is done only when it meets the store's
publishing requirements and the privacy rules that apply to the app, and one rejection can cost a whole train. The
team wants agents to work in the way [Frontier Engineering](https://kiro.dev/topics/frontier-engineering/)
describes: engineers define the work and judge the result, and the agents build against the store's rules from the
first step.

What you will see: a new feature for a mobile game, a daily check-in that rewards the player with an item, goes
from a Kiro spec to a signed build that waits for the release owner.

1. The feature is described in a few sentences. Kiro writes the requirements, the design and the tasks, and a person
   confirms each before Kiro writes code.
2. Kiro builds the React Native (Expo) screen, the server route and the database table on an AWS Amplify backend.
3. The pipeline builds the App Bundle and the APK in AWS CodeBuild and runs the Google Play rule pack. If a rule does
   not pass, the pipeline stops and the report says what was found and how to fix it. The team gives the report to
   Kiro, which fixes the app.
4. When every rule passes, the pipeline waits. The release owner reads the reports and approves, and the approved
   build is archived for upload.
5. The same checker runs a second rule pack, for app stores in mainland China, and lists what is still missing: code
   to write, and documents the company has to obtain.

## Why it helps

- **Fewer rejected submissions and missed trains.** The store's requirements are checked on every build, so a
  rejection reason is found while the feature is still being written.
- **Releases pass review with evidence.** Each gate reports what it checked and against which published
  requirement, so the release owner approves from one report.
- **One mechanism for every store.** Moving to another store means another rule pack; the gates and the approval
  stay the same.

One run, on the check-in feature in December 2026: the first build passed 2 of the 8 Google Play rules. Kiro fixed
the other 6 in 17 minutes, including the time it waited for its commands to be allowed, and the second build
passed all 8. Each build with its checks took 10 to 13 minutes. This is a single run, not a benchmark.

## From method to the real release

| The method assumes | In a real app release | What this blueprint does |
| --- | --- | --- |
| Done means the tests pass | Done means the store accepts the release, and a rejection misses a train | A rule pack turns the store's requirements into gates that run on every build |
| The team sets its own requirements | Some requirements come from the store and from regulation, and take effect on published dates, for example the [target API level](https://support.google.com/googleplay/android-developer/answer/11926878) | The rule pack follows the published requirements and their effective dates, and the agents cite the source |
| One process, one destination | Google Play and the app stores in mainland China have different rules | The checker and the approval stay the same; only the rule pack changes |
| Quality means the features work | Apps above the [Android vitals](https://developer.android.com/topic/performance/vitals) bad-behaviour thresholds are less visible on Google Play | Planned: stability is checked before release, and the vitals thresholds are watched after it |

## AWS services

| Service | What it is used for | Required or optional |
| --- | --- | --- |
| [Kiro](https://kiro.dev) | The spec, the feature and the fixes | Required |
| [AWS CodePipeline](https://aws.amazon.com/codepipeline/) and [AWS CodeBuild](https://aws.amazon.com/codebuild/) | Builds the app, runs the rule packs and holds the release for approval | Required for the pipeline; the checker also runs without them |
| [AWS Secrets Manager](https://aws.amazon.com/secrets-manager/) | Holds the Android upload key | Required for the pipeline |
| [Amazon S3](https://aws.amazon.com/s3/) | Source, build output and check reports | Required for the pipeline |
| [AWS Amplify](https://aws.amazon.com/amplify/) | The backend of the reference app: server, data and sign-in | Required for the reference app |
| [AWS Device Farm](https://aws.amazon.com/device-farm/) | Trying the build on a real phone before the approval | Optional |
| [Amazon EC2 Mac instances](https://aws.amazon.com/ec2/instance-types/mac/) | Builds for an iOS version of the app | Optional (planned) |

## How

```text
Kiro writes the feature
  -> CodeBuild builds the AAB and the APK, then runs check.mjs with each rule pack
       a Google Play rule does not pass  -> the pipeline stops; the report goes back to Kiro
       every Google Play rule passes     -> the pipeline waits for the release owner
                                              approved -> the build is archived for upload
```

1. **Store requirements as a rule pack.** A rule pack is a JSON file. Each rule names the requirement, its source,
   how it is checked and how to fix it. Moving to another store means another file.
2. **Deterministic checks.** [`check.mjs`](checks/check.mjs) reads the build output, the source and the server. It
   does not call a model, and it does not read the agent's account of the work. When it cannot read the evidence,
   the rule fails.
3. **Facts about the app are kept apart.** Screen files, routes and page text are in `release/project.json`, so the
   rule packs hold only what the stores require.
4. **A person releases.** The step after the checks runs only when a person approves it in CodePipeline.

The checks live in the app's repository, so an agent with write access could change them. Require a review by a
person for every change under `release/`, for example with a code owner rule on a protected branch.

### Acceptance gates for Google Play

| Gate | Store requirement | Check | Status |
| --- | --- | --- | --- |
| G1 Target API | [Target API level requirements](https://support.google.com/googleplay/android-developer/answer/11926878) | `targetSdkVersion` read from the manifest in the artifact | Available |
| G2 Bundle and signing | [Android App Bundles](https://developer.android.com/guide/app-bundle), [Play App Signing](https://support.google.com/googleplay/android-developer/answer/9842756) | The artifact is an AAB with a real package name, not signed with the debug certificate | Available; `bundletool validate` and an increasing `versionCode` are planned |
| G3 16 KB page size | [Support 16 KB page sizes](https://developer.android.com/guide/practices/page-sizes) | ELF alignment of every 64-bit native library | Available |
| G4 Sensitive permissions | [Permissions and APIs that access sensitive information](https://support.google.com/googleplay/android-developer/answer/16558241) | Every permission in the manifest has a stated purpose | Available; an allowlist and the picker rules are planned |
| G5 Data safety | [Data safety section](https://support.google.com/googleplay/android-developer/answer/10787469), [account deletion](https://support.google.com/googleplay/android-developer/answer/13327111) | Account deletion and the privacy policy are in the app and on the web | Available; the declared data types are planned |
| G6 Accessibility | [Test your app's accessibility](https://developer.android.com/guide/topics/ui/accessibility/testing) | Accessibility Test Framework checks in instrumented tests | Planned |
| G7 Stability | [Android vitals](https://developer.android.com/topic/performance/vitals) | UI tests and an app crawl with no crashes or ANRs; vitals thresholds monitored after release | Planned |
| G8 Release approval | [Testing tracks](https://support.google.com/googleplay/android-developer/answer/14151465) | A person approves in CodePipeline | Available; the upload to the internal testing track is planned |

These checks find common reasons for a rejection before you submit. They do not replace the store's review, and
passing them does not mean the store will accept the app.

### Rule pack for app stores in mainland China

[`cn-stores.json`](checks/rules/cn-stores.json) has nine rules for a game: package and signing, account deletion,
privacy policy, APK format, consent to the privacy policy at first start, real-name sign-in, and three documents the
company obtains (publication license number, software copyright registration, app filing number). In the pipeline this
report is for information and does not stop the release.

The pack was written from published regulations and is a starting point. It has not been checked against the
requirements of each store, which differ. Review it with the people responsible for your releases and with your legal
team.

## Layout

| Path | Contents |
| --- | --- |
| [`checks/`](checks/) | The checker, its tests, the rule packs, and examples of the files your app provides |
| [`demo/`](demo/) | Scripts that deploy everything, and the page that shows the app on a real phone next to a tour |
| [`reference-project/`](reference-project/) | The reference app: a mobile game with a daily check-in, its server, its database and the Kiro spec |
| [`pipeline/`](pipeline/) | CloudFormation template, build specification, signing scripts and an Expo config plugin that signs the release build |

## Prerequisites

- An Expo app that runs on Android, with a server that has a public HTTPS address. For another framework, change the
  build commands in `pipeline/buildspec.yml`; the checker does not depend on Expo.
- An AWS account, and the AWS CLI v2 with permission to create the resources in `pipeline/pipeline.yml`.
- Node.js 22 or later, OpenSSL 3, `zip` and `unzip`.
- To fix what the checks find: [Kiro](https://kiro.dev).

The build downloads the Android SDK command-line tools ([Android SDK License Agreement](https://developer.android.com/studio/terms))
and [bundletool](https://github.com/google/bundletool) (Apache-2.0). By running it you accept the Android SDK licenses.

## Quick start

Run the tests of the checker. They need no Android tools and no AWS account:

```bash
node --test checks/check.test.mjs
```

Add the checks and the pipeline to your app. Run this from this folder, with `APP` set to your app's folder:

```bash
mkdir -p "$APP/release" "$APP/plugins"
cp -R checks pipeline "$APP/release/"
cp checks/project.example.json "$APP/release/project.json"
cp checks/materials.example.json "$APP/release/materials.json"
cp pipeline/with-release-signing.js "$APP/plugins/"
```

Then, in your app:

1. Edit `release/project.json` to match your screens, routes and pages.
2. Add `"./plugins/with-release-signing"` to `expo.plugins` in `app.json`.
3. Commit the changes. The pipeline builds what is committed.

Create the upload key and the pipeline, from your app's folder:

```bash
KEY_ARN=$(bash release/pipeline/create-upload-key.sh mobile-release/upload-key "AnyCompany")
aws cloudformation deploy --stack-name mobile-release --template-file release/pipeline/pipeline.yml \
  --capabilities CAPABILITY_IAM --parameter-overrides AppServerUrl=https://your-server.example.com KeystoreSecretArn="$KEY_ARN"
BUCKET=$(aws cloudformation describe-stacks --stack-name mobile-release \
  --query "Stacks[0].Outputs[?OutputKey=='Bucket'].OutputValue" --output text)
```

To try each build on a real phone before you approve it, create a project in AWS Device Farm and add its ARN to the
command as `DeviceFarmProjectArn=...`. The pipeline then uploads every APK that passed the Google Play rules to that
project, where you can open it in a remote access session.

Release:

```bash
git archive --format=zip -o /tmp/app.zip HEAD
aws s3 cp /tmp/app.zip "s3://$BUCKET/source/app.zip"
aws codepipeline start-pipeline-execution --name mobile-release
```

The check results are in the CodeBuild log and, as JSON, in the bucket under `reports/<build number>/`. When a rule
does not pass, download the report into your app's folder and ask Kiro to fix the rules that failed. Do not let it
run with every tool trusted: read the commands it asks to run. Review the change, commit it and release again.

When every Google Play rule passes, the pipeline waits at **Approval**. Read both reports before you approve.

## Cost

You pay for what the pipeline uses in your AWS account: 10 to 13 minutes of a `BUILD_GENERAL1_LARGE` CodeBuild
instance for each release, one CodePipeline V2 pipeline, one Secrets Manager secret, and S3 storage, which includes a
Gradle cache of about 2 GB. See the [CodeBuild](https://aws.amazon.com/codebuild/pricing/),
[CodePipeline](https://aws.amazon.com/codepipeline/pricing/), [Secrets Manager](https://aws.amazon.com/secrets-manager/pricing/)
and [S3](https://aws.amazon.com/s3/pricing/) pricing pages. Kiro is billed by your Kiro plan.

## Cleanup

The bucket keeps versions, so empty it in the S3 console with **Empty** before you delete the stack:

```bash
aws cloudformation delete-stack --stack-name mobile-release
aws secretsmanager delete-secret --secret-id mobile-release/upload-key --recovery-window-in-days 30
```

If you have released an app with this upload key, keep the secret: you need the same key for every update.
