#!/bin/bash
# Installs an APK on a real phone in AWS Device Farm and shows the phone in a local web page.
#
#   ./start.sh path/to/app.apk
#   ./start.sh <ARN of an APK that is already uploaded to Device Farm>
#
# Device Farm bills every minute of the session. The session ends when you press Ctrl+C here, when you
# run ./stop.sh, or after 150 minutes at the latest.
#
# Settings (environment variables):
#   DEVICE_NAME    phone to use, by its Device Farm name       (default: Google Pixel 9)
#   PROJECT_NAME   Device Farm project, created when missing   (default: mobile-device-viewer)
#   ADB_PORT       local port of the Device Connect bridge     (default: 5038)
#   VIEWER_PORT    port of the web page                        (default: 8090)
# AWS credentials come from your environment, for example AWS_PROFILE.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
state="${XDG_CACHE_HOME:-$HOME/.cache}/mobile-device-viewer"
DEVICE_NAME=${DEVICE_NAME:-Google Pixel 9}
PROJECT_NAME=${PROJECT_NAME:-mobile-device-viewer}
export ADB_PORT=${ADB_PORT:-5038} VIEWER_PORT=${VIEWER_PORT:-8090}
export AWS_REGION=us-west-2 AWS_PAGER=""   # Device Farm runs in US West (Oregon) only

fail() { echo "$*" >&2; exit 1; }
devicefarm() { aws devicefarm "$@" --output text; }
# For lists: with text output the AWS CLI applies --query to each page of results, with JSON to all of them.
first() { aws devicefarm "$@" --output json | tr -d '"'; }

# Check everything that can be checked before the billing starts.
apk=${1:-}
upload=
case $apk in arn:*:upload:*) upload=$apk ;; esac
[ -n "$upload" ] || [ -f "$apk" ] || fail "Usage: ./start.sh path/to/app.apk (or the ARN of a Device Farm upload)"
for tool in aws adb node curl devicefarm-connect; do
  command -v "$tool" >/dev/null || fail "$tool is not installed or not on the PATH. See README.md."
done
[ ! -s "$state/session" ] || fail "A session from an earlier run is still recorded. Run ./stop.sh first."

device=$(first list-devices --filters "[
  {\"attribute\":\"PLATFORM\",\"operator\":\"EQUALS\",\"values\":[\"ANDROID\"]},
  {\"attribute\":\"FLEET_TYPE\",\"operator\":\"EQUALS\",\"values\":[\"PUBLIC\"]},
  {\"attribute\":\"REMOTE_ACCESS_ENABLED\",\"operator\":\"EQUALS\",\"values\":[\"TRUE\"]}]" \
  --query "sort_by(devices[?name=='$DEVICE_NAME' && (availability=='AVAILABLE' || availability=='HIGHLY_AVAILABLE')], &os)[-1].arn")
[ "$device" != null ] || fail "No '$DEVICE_NAME' is available for remote access right now. Set DEVICE_NAME to another phone."

if [ -n "$upload" ]; then
  # The project is part of the upload ARN: ...:upload:<project>/<upload>
  project=${upload/:upload:/:project:}
  project=${project%/*}
else
  project=$(first list-projects --query "projects[?name=='$PROJECT_NAME'].arn | [0]")
  if [ "$project" = null ]; then
    echo "Creating the Device Farm project $PROJECT_NAME"
    project=$(devicefarm create-project --name "$PROJECT_NAME" --query project.arn)
  fi
  echo "Uploading $(basename "$apk")"
  read -r upload url < <(devicefarm create-upload --project-arn "$project" --type ANDROID_APP \
    --name "$(basename "$apk")" --query '[upload.arn, upload.url]')
  curl -fsS --connect-timeout 15 --retry 5 --retry-delay 2 -o /dev/null -T "$apk" "$url"
  echo "Uploaded. To use this APK again: ./start.sh $upload"
fi
for _ in $(seq 60); do
  status=$(devicefarm get-upload --arn "$upload" --query upload.status)
  case $status in SUCCEEDED | FAILED) break ;; esac
  sleep 3
done
[ "$status" = SUCCEEDED ] || fail "Device Farm did not accept the APK (status: $status): $(devicefarm get-upload --arn "$upload" --query upload.metadata)"
package=$(devicefarm get-upload --arn "$upload" --query upload.metadata |
  node -p 'JSON.parse(require("fs").readFileSync(0, "utf8")).package_name')

# From here on the phone costs money, so every way out of this script ends the session.
mkdir -p "$state"
trap '"$here/stop.sh"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
echo "Starting a session on $DEVICE_NAME. Billing starts now."
session=$(devicefarm create-remote-access-session --project-arn "$project" --device-arn "$device" --app-arn "$upload" \
  --name "viewer-$(date +%Y%m%d-%H%M%S)" --interaction-mode INTERACTIVE --query remoteAccessSession.arn)
echo "$session" > "$state/session"
for _ in $(seq 60); do
  status=$(devicefarm get-remote-access-session --arn "$session" --query remoteAccessSession.status)
  case $status in RUNNING | COMPLETED | STOPPING) break ;; esac
  sleep 5
done
[ "$status" = RUNNING ] || fail "The session did not start (status: $status)."

devicefarm-connect bridge start --port "$ADB_PORT"
devicefarm-connect device add --session-arn "$session"
adb -P "$ADB_PORT" shell monkey -p "$package" -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1 ||
  echo "Could not open $package. Open it on the phone's home screen."

echo "Press Ctrl+C to end the session and stop the billing."
node "$here/server.mjs" &
echo $! > "$state/server.pid"
wait $!
