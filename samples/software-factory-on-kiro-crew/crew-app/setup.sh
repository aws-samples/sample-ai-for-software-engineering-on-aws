#!/usr/bin/env bash
# Install the Software Factory app into the Kiro Crew running on this Mac: bash setup.sh
#
# Run it in your own terminal, not from an agent's shell: Kiro Crew installs an app only when the
# request comes from its owner. Safe to re-run. What it installs is listed in .install-state, and
# cleanup.sh removes only that.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd -P)"
STATE="$DIR/.install-state"

[ "$(uname -s)" = Darwin ] || { echo "This sample is tested on macOS only." >&2; exit 1; }
command -v git >/dev/null || { echo "git is missing: run xcode-select --install" >&2; exit 1; }
command -v kirocrew >/dev/null || { echo "Kiro Crew is not installed: see https://kiro.dev/docs/crew" >&2; exit 1; }
echo "Kiro Crew: $(kirocrew --version 2>/dev/null | tail -1) (this app needs 0.16.0 or newer)"

if kirocrew app info software-factory >/dev/null 2>&1; then
  echo "software-factory is already installed; updating it from $DIR"
  kirocrew app uninstall software-factory   # keeps the app's data (runs, knowledge, records)
fi
kirocrew app install "$DIR"
kirocrew app enable software-factory
grep -qx "app software-factory" "$STATE" 2>/dev/null || echo "app software-factory" >> "$STATE"

cat <<'MSG'

Installed. Kiro Crew showed you the permissions the app asks for:
  - its own routes under /api/apps/software-factory, and its own data folder;
  - agentTurns: it runs its own three agents (sf-builder, sf-judge, sf-retro), each on a
    session of its own with a credit cap. The agents have no tools; the app gives them the
    files they need and checks what they return.
If the app does not start, add software-factory to the trusted apps when the App Store asks.

Open Kiro Crew -> Apps -> Software Factory. See README.md for the walkthrough.
MSG
