"""checks/frozen.json put back as it was before the Kiro Crew app first wrote it (#83 review, S4), for cleanup.sh.

Before the app replaces the record at a 需求冻结 gate for the first time (app/backend/team/freeze.py), it keeps what the
record was, its text or none, in its data folder (frozen-original.json), with the SHA-256 of the record it wrote last.
restore puts the first back only while the record is still the app's last one: a record a person wrote or changed
since stays as it is, and restore says so. Either way the backup goes, unless restore fails.

    python3 scripts/frozen.py plan <backup>      # what restore would do; changes nothing
    python3 scripts/frozen.py restore <backup>

Exit 0: done, or nothing to do; 1: it could not, and the backup stays.
"""
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def what(backup: Path) -> tuple[str, dict]:
    """(what restore does: none, put, remove, keep; the backup's contents)"""
    if not backup.is_file():
        return "none", {}
    data = json.loads(backup.read_text(encoding="utf-8"))
    record = Path(data["record"])
    if not record.is_file():
        return "keep" if data.get("text") is not None else "none", data
    if sha(record) != data.get("written"):
        return "keep", data
    return ("remove" if data.get("text") is None else "put"), data


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in ("plan", "restore"):
        print(__doc__, file=sys.stderr)
        return 2
    backup = Path(argv[2])
    try:
        action, data = what(backup)
    except (OSError, ValueError, KeyError) as e:
        print(f"checks/frozen.json: the app's backup {backup} cannot be read ({e}): left as it is")
        return 1
    record = data.get("record", "checks/frozen.json")
    said = {"none": f"{record}: nothing of the app's to put back",
            "put": f"{record}: put back as it was before the app's first freeze",
            "remove": f"{record}: removed (there was none before the app's first freeze)",
            "keep": f"{record}: kept, someone changed it after the app last wrote it (the app's backup goes)"}[action]
    if argv[1] == "plan":
        print(said)
        return 0
    try:
        if action == "put":
            fd, tmp = tempfile.mkstemp(prefix=".frozen-", dir=str(Path(record).parent))
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data["text"])
            os.replace(tmp, record)
        elif action == "remove":
            Path(record).unlink()
        backup.unlink(missing_ok=True)
    except OSError as e:
        print(f"{record}: not put back ({e}); the app's backup {backup} stays")
        return 1
    print(said)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
