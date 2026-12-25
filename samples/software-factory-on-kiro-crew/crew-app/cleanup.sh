#!/usr/bin/env bash
# Remove what setup.sh installed: bash cleanup.sh            (keeps the app's data)
#                                  bash cleanup.sh --purge-data (also deletes runs, knowledge and records)
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd -P)"
STATE="$DIR/.install-state"
PURGE=""
case "${1:-}" in
  "") ;;
  --purge-data) PURGE="--purge-data" ;;
  *) echo "unknown option: $1" >&2; exit 2 ;;
esac
[ -f "$STATE" ] || { echo "Nothing to remove: $STATE does not exist."; exit 0; }
if grep -qx "app software-factory" "$STATE"; then
  kirocrew app uninstall $PURGE software-factory || echo "software-factory was not installed"
fi
rm -f "$STATE"
echo "Done."
