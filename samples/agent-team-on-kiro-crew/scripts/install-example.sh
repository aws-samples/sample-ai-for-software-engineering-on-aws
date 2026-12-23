#!/usr/bin/env bash
# Install the example into this Mac and into Kiro Crew: simulated business rules and data that give the team realistic
# standards to follow. Safe to re-run: what exists already is kept.
#
#   bash scripts/install-example.sh
#
# Creates: ~/workplace/taoyuan/ (knowledge files, data, brand) and the Kiro Crew knowledge source "桃源科技". The team's
# agents are not installed here: the app ships them (app.json "agents") and Kiro Crew registers them when it enables
# the app. Everything this script creates is recorded in .install-state.json, and cleanup.sh removes only that.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
source "$ROOT/scripts/lib.sh"
SRC="$ROOT/example"
state() { "$PY" "$ROOT/scripts/state.py" "$@"; }   # what this script created: see scripts/state.py

echo "1/2 Knowledge files and data -> $COMPANY_HOME"
[ -e "$COMPANY_HOME" ] || state add created company_home
mkdir -p "$COMPANY_HOME/brand"
rsync -a --delete --exclude .DS_Store "$SRC/knowledge/" "$COMPANY_HOME/knowledge/"
rsync -a --delete --exclude .DS_Store "$SRC/data/" "$COMPANY_HOME/data/"
cp "$SRC/brand/mascot.svg" "$COMPANY_HOME/brand/mascot.svg"

body() { "$PY" -c 'import json,sys; print(json.dumps(dict(a.split("=",1) for a in sys.argv[1:]), ensure_ascii=False))' "$@"; }
has() {  # <path> <list key> <field> <value>
  "$KC" GET "$1" | "$PY" -c "import json,sys; d=json.load(sys.stdin); items=d.get(sys.argv[1], d) if isinstance(d, dict) else d; sys.exit(0 if any(str(x.get(sys.argv[2]))==sys.argv[3] for x in items) else 1)" "$2" "$3" "$4"
}

echo "2/2 Knowledge source $KNOWLEDGE"
if has /api/knowledge/sources sources name "$KNOWLEDGE"; then echo "   exists"; else
  sid="$("$KC" POST /api/knowledge/sources "$(body name="$KNOWLEDGE" source_type=local_folder uri="$COMPANY_HOME/knowledge")" \
         | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print((d.get("source") or d).get("id"))')"
  "$KC" POST "/api/knowledge/sources/$sid/confirm" '{}' >/dev/null
  state add created knowledge
  echo "   + added; Kiro Crew is indexing it (Knowledge -> Sources shows the progress)"
fi
