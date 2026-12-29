# See the whole demo on your computer

One command deploys the game and its release pipeline to your AWS account, and opens this page on your computer:

- **On the left, the game on a real Android phone** in an AWS Device Farm data center. Press, drag and release on the
  picture to play.
- **On the right, two guided tours.** One shows what AWS Amplify does in the game. The other follows the daily
  check-in feature from the first sentence of its spec to the store checks, the approval and the phone on the left.
- **Below, live data** from the game's backend in your account. Every tap that reaches the server appears as a line.

The page and the game are in Chinese. The code comments and this guide are in English.

## Before you start

You need:

- An AWS account, and credentials that may create the resources listed under [What is created](#what-is-created).
- [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) 2.43.0 or later, which has
  the `aws amplifygen3` commands.
- Node.js 22 or later, OpenSSL 3, `curl` and `zip`.
- [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools), with `adb` on your `PATH`.
- [Device Connect](https://docs.aws.amazon.com/devicefarm/latest/developerguide/device-connect-getting-started.html),
  with `devicefarm-connect` on your `PATH`. It is free, and its source is on
  [GitHub](https://github.com/aws/device-connect-devicefarm) under the Apache-2.0 license.
- A current version of Chrome or Edge.

The scripts run on macOS and Linux. You do not need the Android SDK or Expo: the app is built in AWS CodeBuild.

## Deploy

```bash
git clone https://github.com/aws-samples/sample-ai-for-software-engineering-on-aws.git
cd sample-ai-for-software-engineering-on-aws/samples/mobile-app-development/demo
export AWS_PROFILE=your-profile
./deploy.sh
```

The script shows what it will create and asks before it starts. It takes about 20 minutes, most of it for the Android
build. Then the phone starts and the page opens at <http://localhost:8090>. The first picture can take a moment.

| Command | What it does |
| --- | --- |
| `./deploy.sh` | Deploys everything, then runs `start.sh`. Run it again after you change the code. |
| `./start.sh` | Starts a phone with the app that is already built, and opens the page. Takes about 2 minutes. |
| `./stop.sh` | Ends the phone session. Ctrl+C in the terminal of `start.sh` does the same. |
| `./delete.sh` | Deletes everything from your account. |

The pipeline waits for your approval while you try the app. Open it from step 4 of the release tour, read the reports,
and approve or reject the build in the CodePipeline console. The button on the page only plays an animation.

## Cost

**Device Farm bills every minute that the phone session is open**, whether or not you use the phone. At the metered
rate of $0.17 per device minute, 10 minutes cost $1.70 and a full 150-minute session costs $25.50. See
[Device Farm pricing](https://aws.amazon.com/device-farm/pricing/). Closing the page does not end the session. If the
terminal was closed or the computer went to sleep, run `./stop.sh`, and check in the Device Farm console that no
session is still running.

The other resources stay in your account until you run `./delete.sh`. See [AWS Amplify pricing](https://aws.amazon.com/amplify/pricing/)
and the [cost section](../README.md#cost) of the pipeline.

## What is created

Everything is in US West (Oregon), because Device Farm runs only there, and is named `cloud-tomato-demo`. Set
`DEMO_NAME` to use another name.

| Resource | From |
| --- | --- |
| An Amplify app with a server, a database, sign-in and the web version of the game | [`reference-project/`](../reference-project/) |
| A CloudFormation stack with the pipeline, two CodeBuild projects, an S3 bucket and roles | [`pipeline/`](../pipeline/) |
| The Android signing key in Secrets Manager | [`create-upload-key.sh`](../pipeline/create-upload-key.sh) |
| A Device Farm project with the APKs that passed the checks | `deploy.sh` |

## How the page works

`server.mjs` runs the phone's own `screenrecord` through Device Connect and `adb`, and passes the H.264 video to the page,
which decodes it with WebCodecs. Touches go back as `input motionevent` commands. The server also fetches the live data
from the game's backend. It has no npm dependencies.

| Setting | Default | Meaning |
| --- | --- | --- |
| `DEVICE_NAME` | `Google Pixel 9` | Phone to use, by its Device Farm name. It needs Android 9 or later. |
| `ADB_PORT` | `5038` | Local port for Device Connect. The default leaves your own `adb` server on 5037 alone. |
| `VIEWER_PORT` | `8090` | Port of the page. |
| `BIT_RATE`, `SCALE` | `4000000`, `0.5` | Video bits per second to start with, and picture size relative to the phone's screen. On a slow network the server lowers the bit rate by itself, so that the picture stays close to live, and raises it again when the network has recovered. |

## Good to know

- **Only your computer can open the page.** The server listens on `127.0.0.1` and refuses requests from other web
  sites. It has no sign-in, so do not expose the port to a network.
- **The game itself is on the internet.** Anyone with the URL of the web version can play, and `/api/events` shows the
  latest requests with the players' generated nicknames. Delete the demo when you no longer need it.
- **Do not type real passwords or customer data into the phone.** It is a shared phone in a data center.
- **Starting the phone replaces a running Device Connect bridge**, because each user account on a computer runs one
  bridge. A phone attached to that bridge is detached, and its session keeps billing.
- **The release tour shows one real run**, from December 2026: the results, the times and the recordings of Kiro are
  from that run, and the recordings are sped up. The checks of your own build are in your pipeline.

## Clean up

```bash
./delete.sh
```

This deletes the database and all player accounts in it, and cannot be undone. The script asks you to type the name of
the demo first. The signing key can be restored for 7 days. The app's logs stay in CloudWatch Logs under
`/aws/amplifygen3/cloud-tomato-demo/`; delete them in the console if you do not need them.
