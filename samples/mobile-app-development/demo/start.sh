#!/bin/bash
# Starts a real phone in AWS Device Farm with the app on it, and opens the demo page on this computer.
# Run ./deploy.sh once before this; it builds the app and calls this script at the end.
#
# Device Farm bills every minute of the session. The session ends when you press Ctrl+C here, when you
# run ./stop.sh, or after 150 minutes at the latest.
#
# Settings (environment variables):
#   DEVICE_NAME    phone to use, by its Device Farm name       (default: Google Pixel 9)
#   ADB_PORT       local port of the Device Connect bridge     (default: 5038)
#   VIEWER_PORT    port of the web page                        (default: 8090)
# AWS credentials come from your environment, for example AWS_PROFILE.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/common.sh"
DEVICE_NAME=${DEVICE_NAME:-Google Pixel 9}
export ADB_PORT=${ADB_PORT:-5038} VIEWER_PORT=${VIEWER_PORT:-8090}
devicefarm() { aws devicefarm "$@" --output text; }

# Check everything that can be checked before the billing starts.
need aws adb node devicefarm-connect
[ -s "$state/demo" ] || fail "Nothing is deployed yet. Run ./deploy.sh first."
[ ! -s "$state/session" ] || fail "A session from an earlier run is still recorded. Run ./stop.sh first."
. "$state/demo"
export APP_URL PIPELINE_URL
device=$(aws devicefarm list-devices --filters "[
  {\"attribute\":\"PLATFORM\",\"operator\":\"EQUALS\",\"values\":[\"ANDROID\"]},
  {\"attribute\":\"FLEET_TYPE\",\"operator\":\"EQUALS\",\"values\":[\"PUBLIC\"]},
  {\"attribute\":\"REMOTE_ACCESS_ENABLED\",\"operator\":\"EQUALS\",\"values\":[\"TRUE\"]}]" --output json \
  --query "sort_by(devices[?name=='$DEVICE_NAME' && (availability=='AVAILABLE' || availability=='HIGHLY_AVAILABLE')], &os)[-1].arn" | tr -d '"')
[ "$device" != null ] || fail "No '$DEVICE_NAME' is available for remote access right now. Set DEVICE_NAME to another phone."
package=$(devicefarm get-upload --arn "$UPLOAD" --query upload.metadata |
  node -p 'JSON.parse(require("fs").readFileSync(0, "utf8")).package_name') || fail "The APK is no longer in Device Farm, which keeps uploads for 30 days. Run ./deploy.sh again."
# The project is part of the upload ARN: ...:upload:<project>/<upload>
project=${UPLOAD/:upload:/:project:}
project=${project%/*}

# From here on the phone costs money, so every way out of this script ends the session.
# Pressing Ctrl+C again must not interrupt that.
trap 'trap "" INT TERM HUP; "$here/stop.sh"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
echo "Starting a session on $DEVICE_NAME. Billing starts now."
session=$(devicefarm create-remote-access-session --project-arn "$project" --device-arn "$device" --app-arn "$UPLOAD" \
  --name "demo-$(date +%Y%m%d-%H%M%S)" --interaction-mode INTERACTIVE --query remoteAccessSession.arn)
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
if [ -z "${NO_BROWSER:-}" ]; then
  sleep 2
  open "http://localhost:$VIEWER_PORT" 2>/dev/null || xdg-open "http://localhost:$VIEWER_PORT" 2>/dev/null || true
fi
wait "$(cat "$state/server.pid")"
