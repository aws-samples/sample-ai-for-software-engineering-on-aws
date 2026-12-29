#!/usr/bin/env bash
# Install the Kiro Crew app of this scenario into the Kiro Crew running on this Mac or Linux host: bash setup.sh
#
#   bash setup.sh                               # asks once whether the app may auto-approve the sessions it opens
#   bash setup.sh --consent-session-approval    # the same, answering yes without asking
#   bash setup.sh --dry-run                     # checks the prerequisites and says what it would do; changes nothing
#
# Safe to re-run: what exists already is kept, the app is updated in place. What this script creates is recorded in
# .install-state.json, and cleanup.sh removes only that. Keep this folder where it is after setup: Kiro Crew installs
# the app from it, and the app runs the checks and the bench from it (it records this folder's path). After a move,
# run setup.sh again.
#
# It does not build the container images, the emulated board, the bootloader or the bench's test key (D1 and D6 in
# docs/kiro-crew-app.md): it prints the commands for them at the end. It installs next to the in-vehicle app
# (vstatd-team) without touching it: every name it creates is this app's own (D1).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd -P)"
source "$ROOT/scripts/lib.sh"
CONSENT=""; DRY=0
for a in "$@"; do
  case "$a" in
    --consent-session-approval) CONSENT="--consent-session-approval" ;;
    --dry-run) DRY=1 ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done

step 1/5 "Prerequisites"
case "$(uname -s)" in
  Darwin) ok "macOS $(sw_vers -productVersion) ($(uname -m))" ;;
  Linux) ok "$( . /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-Linux}") ($(uname -m))" ;;
  *) bad "setup.sh runs on macOS or Linux (Kiro Crew's desktop app, or its CLI gateway on Linux)"; exit 1 ;;
esac
HINT="install them with the package manager"; [ "$(uname -s)" = Darwin ] && HINT="run xcode-select --install"
command -v git >/dev/null && [ -x "$PY" ] && ok "git and python3" || { bad "git and python3 are missing: $HINT"
  exit 1; }
command -v docker >/dev/null || { bad "docker is missing: install Docker Desktop (or another container runtime with the docker command)"; exit 1; }
docker info >/dev/null 2>&1 && ok "docker $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo '?')" || { bad "docker is installed but its daemon does not answer: start Docker and run setup.sh again"; exit 1; }
node_ok && ok "Node $("$NODE_DIR/node" -v) (builds the board)" || { bad "Node 22 or newer is missing: install it from https://nodejs.org"; exit 1; }
export PATH="$NODE_DIR:$PATH"
KIROCREW="$(kirocrew_bin)" || exit 1   # the templates name it (step 3)
export RB1_KIROCREW_BIN="$KIROCREW" KC_KIROCREW="${KC_KIROCREW:-$KIROCREW}"  # kcapi.sh's token, with no desktop app
ok "kirocrew $KIROCREW"
crew_up || { bad "Kiro Crew is not running: $CREW_START, sign in, and run setup.sh again"; exit 1; }
[ "$("$KC" --status GET /api/version 2>/dev/null)" = 200 ] && ver="$("$KC" GET /api/version 2>/dev/null)" || {
  bad "Kiro Crew answers, but its API refused this shell as the dashboard owner: run setup.sh in your own terminal, not from an agent's shell"
  echo "    (or Kiro Crew is signed out: sign in to it first)"
  exit 1
}
v="$(printf '%s' "$ver" | "$PY" -c 'import json,sys; print(json.load(sys.stdin).get("version",""))' 2>/dev/null || true)"
ok "Kiro Crew ${v:-?}"

step 2/5 "Build the app and install it into Kiro Crew"
echo "  This adds the app $APP to Kiro Crew's trusted apps (for this one app only), so that Kiro Crew runs it."
if [ "$DRY" = 1 ]; then
  rc=0; installed || rc=$?
  case "$rc" in
    0) echo "   (dry run) would update the app $APP in place" ;;
    1) echo "   (dry run) would build the board and install the app $APP" ;;
    *) echo "   (dry run) Kiro Crew did not say whether the app $APP is installed: setup.sh would stop here" ;;
  esac
  echo "   (dry run) would ask whether the sessions the app opens may auto-approve their tool calls"
  echo "   (dry run) would record this folder in $APP_DATA/data/sample.json"
else
  # an app installed before setup.sh stays when cleanup.sh runs; what setup.sh adds to it is recorded and undone.
  # When Kiro Crew does not say whether the app is installed or trusted, setup.sh stops before it records anything.
  rc=0; installed || rc=$?
  [ "$rc" -le 1 ] || { bad "Kiro Crew did not say whether the app $APP is installed: run setup.sh again"; exit 1; }
  trc=0; trusted || trc=$?
  [ "$trc" -le 1 ] || { bad "Kiro Crew did not list its trusted apps: run setup.sh again"; exit 1; }
  if [ "$rc" = 1 ]; then state add created app; elif ! state has created app; then state add found app; fi
  [ "$trc" = 0 ] || state add created trust
  [ -e "$ROOT/app/ui/node_modules" ] || state add created ui_node_modules   # npm ci (app/scripts/dev-install.sh)
  [ -e "$ROOT/app/ui/dist" ] || state add created ui_dist                   # the board's build
  if [ -z "$CONSENT" ]; then
    echo "  Each role on the team is a Kiro Crew chat session that this app opens. For the team to work on its own,"
    echo "  the app sets ${B}the sessions it opens itself${N} to auto-approve their tool calls (file edits and shell commands)."
    echo "  Other Kiro Crew sessions are not changed. The agents' shell can then also read the bench's test key, write the"
    echo "  bench state and checks/frozen.json, without the board or the operator console (D8 in docs/kiro-crew-app.md). Use a machine"
    echo "  and user account ${B}without production credentials or customer data${N}. If you answer no, every tool call"
    echo "  waits for you to approve it in Kiro Crew."
    ask "Allow it? Type y and press Return (Return alone = no):" && CONSENT="--consent-session-approval"
  fi
  if [ -n "$CONSENT" ]; then state add created consent; fi   # kept by the app's record until the app is uninstalled
  out="$(cd "$ROOT/app" && NODE_BIN="$NODE_DIR" scripts/dev-install.sh --no-test $CONSENT 2>&1)" || true
  echo "$out" | tail -4 | sed 's/^/     /'
  if echo "$out" | grep -q '"started": true'; then ok "app installed: Kiro Crew sidebar -> Apps -> $APP_LABEL"; else
    bad "the app is not running"
    echo "$out" | grep -q -e app_execution_denied -e trust_setting_overlay_owned && \
      echo "     Kiro Crew runs only trusted third-party apps: add $APP to the trusted apps in Kiro Crew's settings, then run setup.sh again."
    [ -z "$CONSENT" ] && echo "     Without consent the first enable waits for you: Kiro Crew sidebar -> Apps -> $APP_LABEL -> Enable."
    exit 1
  fi
  # the app finds checks/, bench/, knowledge/ and reference-project/ here (app/backend/team/paths.py)
  [ -e "$APP_DATA/data/sample.json" ] || state add created sample_record
  mkdir -p "$APP_DATA/data"
  "$PY" -c 'import json,sys; open(sys.argv[1], "w").write(json.dumps({"sample": sys.argv[2]}) + "\n")' "$APP_DATA/data/sample.json" "$ROOT"
  ok "scenario folder recorded for the app: $ROOT"
fi

step 3/5 "The team: knowledge and agent templates"
TEAM_ARGS=""; [ "$DRY" = 1 ] && TEAM_ARGS=--dry-run
if ! bash "$ROOT/scripts/install-team.sh" ${TEAM_ARGS:+"$TEAM_ARGS"} 2>&1 | sed 's/^/     /'; then
  bad "the team is not installed"; exit 1
fi
[ "$DRY" = 1 ] || ok "team installed"

step 4/5 "Wait for the knowledge base to be indexed"
if [ "$DRY" = 1 ]; then echo "   (dry run) would wait until Kiro Crew has indexed $TEAM_HOME/knowledge"; else
  want="$(find "$TEAM_HOME/knowledge" -type f ! -name .DS_Store | wc -l | tr -d ' ')"
  for i in $(seq 1 60); do
    set -- $(kb_state "$KNOWLEDGE")
    # Kiro Crew skips file types it does not index (the folder holds $want files), so trust its own count once synced
    if [ "$1" = synced ] && [ "$3" -gt 0 ] && [ "$2" = "$3" ]; then ok "knowledge source $KNOWLEDGE: $2 of $want files indexed"; break; fi
    [ "$i" = 60 ] && { warn "still indexing ($1, $2 of $want): wait for Knowledge -> Sources to show it synced before the first run"; break; }
    printf "     indexing (%s, %s of %s)...\r" "$1" "$2" "$want"; sleep 10
  done
fi

step 5/5 "The containers and the bench (not built by setup.sh)"
echo "  The checks run in the build container, the twin in its own, and the bench is an emulated controller board."
echo "  Build them once, from this folder (bench/README.md):"
echo "    docker build -t rb1-build reference-project/tools/      # the checks' build container"
echo "    docker build -t rb1-twin twin/tools/                    # the twin's container"
echo "    docker build -t rb1-twin-fidelity twin/fidelity/        # on rb1-twin: fidelity and twin run in it"
echo "    docker build -t rb1-board -f bench/tools/Dockerfile bench/tools/"
echo "    mkdir -p -m 700 ~/workplace/robot-bench/keys            # then make-test-key.sh and build-mcuboot.sh"
echo "  Then open the operator console in a terminal of its own (python3 bench/console.py --lang zh, with the RB1_*"
echo "  variables of bench/README.md). The board's 准备情况 lists what is still missing, with the command for each;"
echo "  until the bench is ready a run stops before its flash plan and says why."

echo
if [ "$DRY" = 1 ]; then echo "${B}Dry run: nothing was changed.${N}"; else
  # a template name new to Kiro Crew may need a restart before a session runs it (agents/README.md)
  if [ "$(uname -s)" = Linux ]; then RESTART="kirocrew restart (or quit the desktop app and open it again)"
  else RESTART="quit Kiro Crew and open it again"; fi
  echo "${B}Done.${N} Restart Kiro Crew once so that it loads the team's agent templates: $RESTART."
  echo "A restart ends every session Kiro Crew has going, this sample's and your own: restart it when none is running."
  echo "Then open Kiro Crew -> Apps -> $APP_LABEL -> 团队看板, and start a run with 新需求 (see README.md)."
fi
