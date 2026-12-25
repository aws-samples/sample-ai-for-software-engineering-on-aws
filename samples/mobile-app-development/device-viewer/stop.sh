#!/bin/bash
# Ends the session that start.sh opened, which stops the billing. Safe to run more than once.
set -uo pipefail
state="${XDG_CACHE_HOME:-$HOME/.cache}/mobile-device-viewer"
export AWS_REGION=us-west-2 AWS_PAGER=""

if [ -s "$state/server.pid" ]; then
  pid=$(cat "$state/server.pid")
  rm -f "$state/server.pid"
  # Only stop the process if it is still the viewer.
  case $(ps -p "$pid" -o command= 2>/dev/null) in *server.mjs*) kill "$pid" ;; esac
fi

[ -s "$state/session" ] || { echo "No session is running."; exit 0; }
session=$(cat "$state/session")

# End the paid session first, then tidy up this computer.
status=$(aws devicefarm get-remote-access-session --arn "$session" --query remoteAccessSession.status --output text)
case $status in
  COMPLETED | STOPPING) ;;
  *)
    if ! aws devicefarm stop-remote-access-session --arn "$session" --query remoteAccessSession.status --output text; then
      echo "THE SESSION IS STILL RUNNING AND BILLING. Run ./stop.sh again, or stop it in the Device Farm console:" >&2
      echo "$session" >&2
      exit 1
    fi ;;
esac
rm -f "$state/session"
devicefarm-connect bridge stop >/dev/null 2>&1
echo "The session has ended."
