# Mobile app development: a Frontier Engineering blueprint for releasing to app stores

**For teams whose release is done only when the store accepts it: the store's rules become gates the agents work
against, so a feature reaches users without a rejected submission.**

> [!NOTE]
> **Coming soon.** This page sets out what the sample will deliver, how and why; there is nothing to install yet.
> Contributions are welcome.

## Scenario

This blueprint is for teams that ship apps through app stores on release trains: retail and e-commerce, games,
financial services, and companion apps for consumer electronics. A release is done only when it meets the store's
publishing requirements and the privacy rules that apply to the app, and one rejection can cost a whole train. The
team wants agents to work in the way [Frontier Engineering](https://kiro.dev/topics/frontier-engineering/)
describes: engineers define the work and judge the result, and the agents build against the store's rules from the
first step.

What you will see: a new feature for the AnyCompany Retail Android app, "scan to claim a coupon", goes from a Kiro
spec to the Google Play internal testing track.

1. The feature is described in one sentence; Kiro writes the spec with the Google Play rule pack loaded, so the
   acceptance criteria include the store's requirements.
2. Agents build the Kotlin and Jetpack Compose screens and an AWS Amplify backend for data and sign-in, and
   produce a signed App Bundle.
3. The gates run. The permissions gate stops a request for broad photo access because the system photo picker is
   enough; the agent switches to the photo picker and every gate passes.
4. The release owner reads the gate report and approves; the App Bundle goes to the internal testing track.
5. A second rule pack shows the same gates with the rules of app stores in mainland China.

## Why it helps

- **Fewer rejected submissions and missed trains.** The store's requirements are checked on every build, so a
  rejection reason is found while the feature is still being written.
- **Releases pass review with evidence.** Each gate reports what it checked and against which published
  requirement, so the release owner approves from one report.
- **One mechanism for every store.** Moving to another store means another rule pack; the gates and the approval
  stay the same.

No measured figures yet.

## From method to the real release

| The method assumes | In a real app release | What this blueprint does |
| --- | --- | --- |
| Done means the tests pass | Done means the store accepts the release, and a rejection misses a train | A rule pack turns the store's requirements into gates that run on every build |
| The team sets its own requirements | Some requirements come from the store and from regulation, and take effect on published dates, for example the [target API level](https://support.google.com/googleplay/android-developer/answer/11926878) | The rule pack follows the published requirements and their effective dates, and the agents cite the source |
| One process, one destination | Google Play and the app stores in mainland China have different rules | The gates and the approval stay the same; only the rule pack changes |
| Quality means the features work | Apps above the [Android vitals](https://developer.android.com/topic/performance/vitals) bad-behaviour thresholds are less visible on Google Play | Stability is checked before release, and the vitals thresholds are watched after it |

## AWS services

Planned; nothing is built yet.

| Service | What it is used for | Required or optional |
| --- | --- | --- |
| [Kiro](https://kiro.dev) and [Kiro Crew](https://kiro.dev/docs/crew/) | The spec, the agents that build the feature, and the release approval | Required (planned) |
| [AWS Amplify](https://aws.amazon.com/amplify/) | The app's backend: data and sign-in | Required (planned) |
| [AWS Device Farm](https://aws.amazon.com/device-farm/) | Tests on real devices, driven by the agent | Optional (planned) |
| [Amazon EC2 Mac instances](https://aws.amazon.com/ec2/instance-types/mac/) | Builds for an iOS version of the app | Optional (planned) |

## How

1. **Store requirements as a rule pack.** Each published requirement is written down for the agents to cite, and
   each checkable one runs as a gate the agents cannot change.
2. **AI-DLC with gates.** Requirements, design and release each wait for a person's approval.
3. **Deterministic gates on every build.** The gates read the build output and the app's declarations, not the
   agent's account of them.
4. **A person releases.** The release step runs only after a person approves, and the track is fixed to internal
   testing.
5. **Where it runs.** [Kiro](https://kiro.dev) IDE or CLI, or [Kiro Crew](https://kiro.dev/docs/crew/) with a
   team of AI-DLC expert agents as in the [agent-team sample](../agent-team-on-kiro-crew/).

### Acceptance gates for Google Play

| Gate | Store requirement | Check |
| --- | --- | --- |
| G1 Target API | [Target API level requirements](https://support.google.com/googleplay/android-developer/answer/11926878) | `targetSdkVersion` read from the bundle manifest |
| G2 Bundle and signing | [Android App Bundles](https://developer.android.com/guide/app-bundle), [Play App Signing](https://support.google.com/googleplay/android-developer/answer/9842756) | `bundletool validate`, upload-key signature, `versionCode` increases |
| G3 16 KB page size | [Support 16 KB page sizes](https://developer.android.com/guide/practices/page-sizes) | ELF alignment of any native libraries |
| G4 Sensitive permissions | [Permissions and APIs that access sensitive information](https://support.google.com/googleplay/android-developer/answer/16558241) | Manifest permissions against an allowlist and the picker rules |
| G5 Data safety | [Data safety section](https://support.google.com/googleplay/android-developer/answer/10787469), [account deletion](https://support.google.com/googleplay/android-developer/answer/13327111) | Declared data types against permissions and SDKs; privacy policy and deletion links resolve |
| G6 Accessibility | [Test your app's accessibility](https://developer.android.com/guide/topics/ui/accessibility/testing) | Accessibility Test Framework checks in instrumented tests |
| G7 Stability | [Android vitals](https://developer.android.com/topic/performance/vitals) | UI tests and an app crawl on an emulator with no crashes or ANRs; vitals thresholds monitored after release |
| G8 Release approval | [Testing tracks](https://support.google.com/googleplay/android-developer/answer/14151465) | A person approves in Kiro Crew; the release track is fixed to internal |

The rule pack for app stores in mainland China replaces the store-specific gates, for example with an app filing
number shown in the app, no collection of personal information before the user accepts the privacy policy, and a
list of the third-party SDKs the app includes. Those rules will be checked against each store's own published
requirements before the pack is built.

## Quick start

Coming soon.

## Prerequisites

Coming soon: Kiro or Kiro Crew, the Android SDK and an emulator, an AWS account for Amplify, and a Google Play
Console account with an app on the internal testing track.

## Cost

Coming soon. The Amplify backend and any Device Farm or EC2 Mac use are billed to your AWS account.

## Cleanup

Coming soon.
