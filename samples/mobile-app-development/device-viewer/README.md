# Try the app on a real phone, from a web page

An automated check tells you that a build follows the rules. It does not tell you how the app feels on
a phone. This tool installs an APK on a real Android phone in [AWS Device Farm](https://aws.amazon.com/device-farm/)
and shows the phone live in a web page on your computer. Press, drag and release on the picture to use
the app. Use it to try a release candidate before you approve it, or to show an app in a meeting without
bringing a phone.

```
APK ──▶ Device Farm session ──▶ Device Connect ──▶ adb ──▶ server.mjs ──▶ web page
        (real phone)            (your computer)            video out, touches in
```

[Device Connect](https://docs.aws.amazon.com/devicefarm/latest/developerguide/device-connect.html) makes
the remote phone appear in your local `adb`. `server.mjs` runs the phone's own `screenrecord` through
`adb` and passes the H.264 video to the page. Touches on the page go back as `input motionevent` commands.

## Cost

**Device Farm bills every minute that the session is open**, whether or not you use the phone. At the
metered rate of $0.17 per device minute, 10 minutes cost $1.70 and a full 150-minute session costs
$25.50. See [Device Farm pricing](https://aws.amazon.com/device-farm/pricing/) for the current rate.
The session ends when you press Ctrl+C in the terminal, when you run `./stop.sh`, or after 150 minutes.
Closing the web page does not end it.

## Before you start

- An AWS account, and credentials that may use Device Farm: `ListDevices`, `ListProjects`,
  `CreateProject`, `CreateUpload`, `GetUpload`, `CreateRemoteAccessSession`, `GetRemoteAccessSession`
  and `StopRemoteAccessSession`. Device Connect works with public phones on metered billing.
- [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html), Node.js 20 or
  later, and `curl`.
- [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools), with `adb`
  on your `PATH`.
- [Device Connect](https://docs.aws.amazon.com/devicefarm/latest/developerguide/device-connect-getting-started.html),
  with `devicefarm-connect` on your `PATH`. It is free and its source is on
  [GitHub](https://github.com/aws/device-connect-devicefarm) under the Apache-2.0 license.
- A current version of Chrome or Edge.
- An APK of an app that runs in landscape and is built for arm64. Google Play uses the AAB format; Device
  Farm needs an APK.

The scripts run on macOS and Linux.

## Use it

```bash
export AWS_PROFILE=your-profile
./start.sh path/to/app.apk
```

The script uploads the APK, starts a session, installs and opens the app, and prints the address of the
page: <http://localhost:8090>. Press Ctrl+C to end the session. If the terminal was closed or the computer
went to sleep, run `./stop.sh`, and check in the Device Farm console that no session is still running.

To open the same APK again without uploading it, pass the upload ARN that the script printed:
`./start.sh <upload ARN>`.

| Setting | Default | Meaning |
| --- | --- | --- |
| `DEVICE_NAME` | `Google Pixel 9` | Phone to use, by its Device Farm name. It needs Android 9 or later. |
| `PROJECT_NAME` | `mobile-device-viewer` | Device Farm project. The script creates it when it is missing. |
| `ADB_PORT` | `5038` | Local port for Device Connect. The default leaves your own `adb` server on 5037 alone. |
| `VIEWER_PORT` | `8090` | Port of the web page. |
| `BIT_RATE`, `SCALE` | `4M`, `0.5` | Video bit rate, and picture size relative to the phone's screen. |

## Good to know

- **Only your computer can open the page.** The server listens on `127.0.0.1` and refuses requests from
  other web sites. It has no sign-in, so do not expose the port to a network.
- **Do not type real passwords or customer data into the phone.** It is a shared phone in a data center.
- **Starting the script replaces a running Device Connect bridge**, because each user account on a computer
  runs one bridge. A phone attached to that bridge is detached, and its session keeps billing.
- **The picture lags behind your finger.** Every touch travels to US West (Oregon) and back, so a slow or
  distant network makes the delay longer.
- **One phone, picture only.** There is no sound, no keyboard and no multi-touch.

## Clean up

Ending the session stops the charges. Uploaded APKs stay in the Device Farm project. To remove the
project with everything in it:

```bash
aws devicefarm list-projects --region us-west-2 \
  --query "projects[?name=='mobile-device-viewer'].arn" --output text
aws devicefarm delete-project --region us-west-2 --arn <the ARN printed above>
```
