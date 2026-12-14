"""The 需求冻结 gate (D4, D5): what a person approves on the board, and the record the app writes then.

The files frozen are those ``checks/limits.json`` lists in ``frozen_files``, under the scenario's ``knowledge/`` (today
``requirement.md``, ``tests/push-tests.yaml``, ``facts/parameters.yaml`` and ``facts/rules.yaml``). The record is
``checks/frozen.json`` in the format of #72's "The freeze record":

    {"status": "frozen", "approved": {"by": <name>, "at": <ISO 8601>}, "files": {<name>: <sha256>, ...}}

Only the app writes it, and only from ``TeamRun.gate`` when the person operating the app approves the gate on the
board (the route is the dashboard owner's alone, httpkit.py): no role may write it, and it is outside every role's
worktree (the checks read the scenario folder, D3). ``check`` judges a record the way #72's ``trace.sh`` does, so the
board can say before a round of checks that a frozen file changed since (HL-8).

On one machine this is a convention, not a boundary: an agent's shell runs as the same user and can write the file
directly (D8).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

RECORD = "frozen.json"
TO_BE_SET = re.compile(r"\bto be (?:set|confirmed)\b", re.I)  # what trace.sh refuses a freeze for (#72)


class FreezeError(ValueError):
    """The freeze cannot be written as asked (no name, no file to freeze)."""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def frozen_files(limits: Path) -> list[str]:
    """``frozen_files`` of checks/limits.json: names relative to ``knowledge/``."""
    data = json.loads(Path(limits).read_text(encoding="utf-8"))
    names = (data.get("frozen_files") or {}).get("value")
    if not isinstance(names, list) or not names or not all(isinstance(n, str) and n for n in names):
        raise FreezeError(f"{limits} 里没有 frozen_files")
    return names


def read_record(record: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(Path(record).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def to_be_set(knowledge: Path, names: list[str]) -> list[str]:
    """``name: line`` of each line of the frozen files that still says *to be set* or *to be confirmed*."""
    out = []
    for name in names:
        path = Path(knowledge) / name
        if not path.is_file():
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if TO_BE_SET.search(line):
                out.append(f"{name}:{n}: {' '.join(line.split())[:120]}")
    return out


def proposal(knowledge: Path, record: Path, limits: Path) -> dict[str, Any]:
    """What the gate shows: each file with its SHA-256 now, the record already there and whether it still holds, and
    the lines still *to be set* (trace.sh stays BLOCKED on those after the freeze)."""
    names = frozen_files(limits)
    files = []
    for name in names:
        path = Path(knowledge) / name
        files.append({"name": name, "sha256": sha256(path) if path.is_file() else None, "exists": path.is_file()})
    rec = read_record(record)
    return {"files": files, "record": rec, "holds": check(knowledge, record, limits)["verdict"] == "PASS" if rec else False,
            "to_be_set": to_be_set(knowledge, names)[:20], "record_path": str(record)}


def write(knowledge: Path, record: Path, limits: Path, by: str, now: float | None = None) -> dict[str, Any]:
    """The record of a freeze a person approved: written in one step (a temporary file renamed over it). *by* is the
    name the person gave at the gate."""
    by = " ".join(str(by or "").split())[:80]
    if not by:
        raise FreezeError("冻结要写明是谁批准的")
    names = frozen_files(limits)
    missing = [n for n in names if not (Path(knowledge) / n).is_file()]
    if missing:
        raise FreezeError(f"要冻结的文件不在：{'、'.join(missing)}")
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now if now is not None else time.time()))
    data = {"status": "frozen", "approved": {"by": by, "at": at},
            "files": {n: sha256(Path(knowledge) / n) for n in names}}
    record = Path(record)
    fd, tmp = tempfile.mkstemp(prefix=".frozen-", dir=str(record.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
        os.replace(tmp, record)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return data


def check(knowledge: Path, record: Path, limits: Path) -> dict[str, Any]:
    """The record judged as #72's trace.sh judges it: no record, or not an approved freeze, is BLOCKED; a frozen file
    whose SHA-256 differs is a FAIL (HL-8), whoever changed it."""
    rec = read_record(record)
    if rec is None:
        return {"verdict": "BLOCKED", "reasons": ["还没有冻结：没有 checks/frozen.json [TR §4.2]"]}
    reasons, failed = [], []
    approved = rec.get("approved") if isinstance(rec.get("approved"), dict) else {}
    if rec.get("status") != "frozen" or not approved.get("by") or not approved.get("at"):
        reasons.append("checks/frozen.json 不是批准过的冻结（status frozen，approved 的 by 和 at）")
    files = rec.get("files") if isinstance(rec.get("files"), dict) else {}
    for name in frozen_files(limits):
        want, path = files.get(name), Path(knowledge) / name
        if not want:
            reasons.append(f"checks/frozen.json 没有记 {name}")
        elif not path.is_file() or sha256(path) != want:
            failed.append(f"{name} 在冻结之后改过；改它就是改需求，要人批准 [TR §4.2]")
    if failed:
        return {"verdict": "FAIL", "reasons": failed + reasons}
    return {"verdict": "BLOCKED" if reasons else "PASS", "reasons": reasons}
