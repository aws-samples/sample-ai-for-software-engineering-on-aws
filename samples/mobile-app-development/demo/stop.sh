#!/bin/bash
# Ends the phone session that start.sh opened, which stops its billing. Safe to run more than once.
# The game and the pipeline stay in your account; ./delete.sh removes them.
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/common.sh"

session=$(cat "$state/session" 2>/dev/null)
ended() {
  case $(aws devicefarm get-remote-access-session --arn "$session" --query remoteAccessSession.status --output text) in
    COMPLETED | STOPPING) ;;
    *) return 1 ;;
  esac
}

# End the paid session first, then tidy up this computer.
if [ -n "$session" ]; then
  # Stopping a session that is already ending is an error, so the status decides, not the exit code.
  if ! ended && ! error=$(aws devicefarm stop-remote-access-session --arn "$session" 2>&1 >/dev/null) && ! ended; then
    echo "$error" >&2
    echo "THE SESSION MAY STILL BE RUNNING AND BILLING. Run ./stop.sh again, or stop it in the Device Farm console:" >&2
    echo "$session" >&2
    exit 1
  fi
  rm -f "$state/session"
  devicefarm-connect bridge stop >/dev/null 2>&1
fi

# Closing the viewer ends start.sh, which then runs this script once more and finds nothing left to do.
if [ -s "$state/server.pid" ]; then
  pid=$(cat "$state/server.pid")
  rm -f "$state/server.pid"
  # Only stop the process if it is still the viewer.
  case $(ps -p "$pid" -o command= 2>/dev/null) in *server.mjs*) kill "$pid" ;; esac
fi

if [ -n "$session" ]; then echo "The session has ended."; else echo "No session is running."; fi
