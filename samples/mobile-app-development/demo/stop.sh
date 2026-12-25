#!/bin/bash
# Ends the phone session that start.sh opened, which stops its billing. Safe to run more than once.
# The game and the pipeline stay in your account; ./delete.sh removes them.
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/common.sh"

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
