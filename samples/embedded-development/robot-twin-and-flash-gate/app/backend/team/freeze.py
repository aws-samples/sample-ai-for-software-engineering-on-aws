"""The 需求冻结 gate (D4, D5): what a person approves on the board, and the record the app writes then.

The files frozen are those ``trace.sh`` freezes, under the scenario's ``knowledge/``: with checks that have
``frozen_names`` (#91), check_trace's own list, the files ``checks/limits.json`` lists in ``frozen_files`` and every
file under its ``frozen_folders`` (``facts/``, ``tests/``) at any depth; with checks that do not, the ``frozen_files``
alone. The gate shows that whole list, the approval binds it, and ``write`` and ``check`` judge it. The record is
``checks/frozen.json`` in the format of #72's "The freeze record", with two fields ``trace.sh`` does not read:

    {"status": "frozen", "approved": {"by": <name>, "at": <ISO 8601>, "owner": <dashboard user>},
     "files": {<name>: <sha256>, ...}, "commit": {"head": <sha of the checkout>, "uncommitted": [<name>, ...]}}

Every judgement here is ``trace.sh``'s own: the scenario's ``checks/lib/check_trace.py`` is loaded and its
``frozen_problems`` decides, so the gate and the check cannot disagree (#83 review, S1):

- ``proposal``: what the gate shows, and whether it can be approved: only when ``frozen_problems`` on a record of the
  files as they are now finds nothing open (a value or a text still *to be set* or *to be confirmed*). Approved with
  one open, ``trace.sh`` would stay BLOCKED, and setting the value afterwards changes a frozen file: a FAIL.
- ``write``: the approval as the board sent it, with the SHA-256 of each file it showed. Each file is hashed again and
  the open values judged again; a name missing or extra, a hash that differs or a value open is refused before
  anything is written. A record already there that holds for exactly these files is kept as it is.
- ``check``: the record judged as ``trace.sh`` judges it, and, with *expect*, whether it is still the record the app
  wrote or kept (its SHA-256), at every step of the run after the freeze and at sign-off (S2).

Only the app writes the record, and only from ``TeamRun.gate`` when the person operating the app approves the gate on
the board (the route is the dashboard owner's alone, httpkit.py): no role may write it, it is outside every role's
worktree (the checks read the scenario folder, D3), and the bypass hook refuses an agent's write to it. On one machine
this is a convention, not a boundary: an agent's shell runs as the same user and can write the file directly (D8);
``check`` with *expect* finds that at the next round.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path
from typing import Any

RECORD = "frozen.json"
ORIGINAL = "frozen-original.json"  # in the app's data folder: the record before the app's first freeze (S4)
_LOADING = threading.Lock()


class FreezeError(ValueError):
    """The freeze cannot be written as asked (no name, the files changed since the board showed them, a value open)."""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


class Rule:
    """``trace.sh``'s freeze rule, from the checks next to *limits* (``<scenario>/checks/lib/check_trace.py``)."""

    def __init__(self, knowledge: Path, record: Path, limits: Path) -> None:
        lib = Path(limits).resolve().parent / "lib"
        if not (lib / "check_trace.py").is_file() or not (lib / "common.py").is_file():
            raise FreezeError(f"{lib} 里没有 trace.sh 的 check_trace.py：没有它，app 判断不了能不能冻结")
        self.trace = _load(lib)
        c = self.trace.c
        if Path(knowledge).resolve() != c.KNOWLEDGE_DIR.resolve() or Path(record).resolve() != (c.CHECKS_DIR / RECORD).resolve():
            raise FreezeError("团队文件 freeze 的 knowledge、record 不是 trace.sh 自己读的 knowledge/ 和 checks/frozen.json")
        self.knowledge, self.record = c.KNOWLEDGE_DIR, c.CHECKS_DIR / RECORD
        lim = c.limits()
        files = lim.get("frozen_files")
        if not isinstance(files, list) or not files or not all(isinstance(n, str) and n for n in files):
            raise FreezeError(f"{c.CHECKS_DIR / 'limits.json'} 里没有 frozen_files")
        self.files: list[str] = files  # what limits.json lists, as frozen_problems takes it
        # trace.sh's frozen folders, given to frozen_problems as they are given to frozen_names, so both judge one list
        self.folders: list[str] | None = None
        if hasattr(self.trace, "frozen_names"):
            self.folders = lim.get("frozen_folders") or []
            self.names: list[str] = list(self.trace.frozen_names(self.knowledge, files, self.folders))
        else:  # checks from before #91: the listed files are all it freezes
            self.names = list(files)
        self.under = tuple(f.rstrip("/") + "/" for f in self.folders or [])
        self.facts = c.facts()

    def hashes(self) -> dict[str, str | None]:
        """Each frozen file's SHA-256 now (None: not there)."""
        return {n: sha256(self.knowledge / n) if (self.knowledge / n).is_file() else None for n in self.names}

    def problems(self, record: Any) -> tuple[list[str], list[str]]:
        """(blocked, failed) of ``frozen_problems`` for *record* (a path, or a record as data)."""
        path = record if isinstance(record, Path) else _Shown(record)
        if self.folders is None:
            return self.trace.frozen_problems(self.knowledge, path, self.files, self.facts)
        return self.trace.frozen_problems(self.knowledge, path, self.files, self.facts, folders=self.folders)

    def open_values(self, files: dict[str, str | None]) -> list[str]:
        """What ``trace.sh`` would still be BLOCKED on (or FAIL) were *files* frozen now: ``frozen_problems`` on an
        approved record of them, given as data, so no file is written to ask. Empty: the freeze can be approved."""
        blocked, failed = self.problems({"status": "frozen", "approved": {"by": "-", "at": "-"},
                                         "files": {n: v for n, v in files.items() if v}})
        return failed + blocked


class _Shown:
    """A record as data, read the way ``frozen_problems`` reads ``checks/frozen.json`` (``is_file``, ``read_text``)."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.text = json.dumps(data)

    def is_file(self) -> bool:
        return True

    def read_text(self, *_: Any, **__: Any) -> str:
        return self.text


def _load(lib: Path) -> Any:
    """check_trace.py and its common.py from *lib*, under module names of their own: the gateway also hosts the
    in-vehicle app, whose checks have a common.py too, so ``sys.modules["common"]`` is lent only while it loads."""
    tag = hashlib.sha256(str(lib).encode()).hexdigest()[:12]

    def load(name: str) -> Any:  # compiled here, so no __pycache__ is written into checks/lib
        path = lib / f"{name}.py"
        mod = types.ModuleType(f"_rb1_checks_{tag}_{name}")
        mod.__file__ = str(path)
        exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), mod.__dict__)  # noqa: S102 - the checks' own code
        return mod

    # shortcut: another thread importing a module named `common` while this lock is held would get this one; the
    # app's own threads never do. Load the checks in a subprocess if that changes.
    with _LOADING:
        common = load("common")
        saved = sys.modules.get("common")
        sys.modules["common"] = common
        try:
            return load("check_trace")
        finally:
            if saved is None:
                sys.modules.pop("common", None)
            else:
                sys.modules["common"] = saved


def read_record(record: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(Path(record).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def proposal(knowledge: Path, record: Path, limits: Path) -> dict[str, Any]:
    """What the gate shows: each file with its SHA-256 now, the record already there and whether it still holds, what
    ``trace.sh`` would still find open were they frozen now, and whether the gate can be approved (nothing open)."""
    rule = Rule(knowledge, record, limits)
    now = rule.hashes()
    rec = read_record(rule.record)
    opened = rule.open_values(now)
    holds = rec is not None and rule.problems(rule.record) == ([], [])
    return {"files": [{"name": n, "sha256": v, "exists": v is not None} for n, v in now.items()], "record": rec,
            "holds": holds, "to_be_set": opened[:20], "approvable": not opened, "record_path": str(rule.record)}


def commit_of(knowledge: Path, names: list[str]) -> dict[str, Any]:
    """The checkout's HEAD and the frozen files that differ from it (``trace.sh`` hashes the working tree, S7)."""
    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(knowledge), *args], capture_output=True, text=True, timeout=20)
    try:
        head = git("rev-parse", "HEAD")
        if head.returncode != 0:
            return {"head": None, "uncommitted": None}
        out = [n for n in names if git("ls-files", "--error-unmatch", "--", n).returncode != 0
               or git("diff", "--quiet", "HEAD", "--", n).returncode != 0]
        return {"head": head.stdout.strip(), "uncommitted": out}
    except (OSError, subprocess.SubprocessError):
        return {"head": None, "uncommitted": None}


def write(knowledge: Path, record: Path, limits: Path, by: str, shown: Any, owner: str = "",
          now: float | None = None, original: Path | None = None) -> dict[str, Any]:
    """The record of a freeze a person approved, for exactly the files the board showed them (*shown*: name ->
    SHA-256). Refused, with nothing written, if *shown* is not every frozen file, if any file's SHA-256 is not the one
    shown, or if ``trace.sh`` would still find a value open. A record already there that holds for these files is kept;
    otherwise it is written in one step (a temporary file renamed over it). *original*: the app's file that keeps what
    the record was before the app first wrote it, and the SHA-256 of the one it wrote last (scripts/frozen.py puts the
    first back at cleanup). → {"record", "kept", "sha256"}"""
    by = " ".join(str(by or "").split())[:80]
    if not by:
        raise FreezeError("冻结要写明是谁批准的")
    if not isinstance(shown, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in shown.items()):
        raise FreezeError("批准要带上看板显示的每个文件的 SHA-256（files：{文件: sha256}）")
    rule = Rule(knowledge, record, limits)
    current = rule.hashes()
    if set(shown) != set(current):
        raise FreezeError("看板显示的文件不是 trace.sh 现在冻结的文件（limits.json 的 frozen_files 和 frozen_folders 下的文件）："
                          f"少了 {sorted(set(current) - set(shown))}，多了 {sorted(set(shown) - set(current))}")
    missing = [n for n, v in current.items() if v is None]
    if missing:
        raise FreezeError(f"要冻结的文件不在：{'、'.join(missing)}")
    changed = [n for n in rule.names if shown[n] != current[n]]
    if changed:
        raise FreezeError(f"看板显示以后这些文件变了：{'、'.join(changed)}。看板会显示它们现在的 SHA-256，核对后再批准")
    opened = rule.open_values(current)
    if opened:
        raise FreezeError(f"还有 {len(opened)} 处待定（{opened[0]}）：现在冻结，trace.sh 仍是 BLOCKED，之后再填值就是 FAIL")
    rec = read_record(rule.record)
    if rec is not None and rec.get("files") == current and rule.problems(rule.record) == ([], []):
        return {"record": rec, "kept": True, "sha256": sha256(rule.record)}
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now if now is not None else time.time()))
    approved = {"by": by, "at": at, **({"owner": str(owner)[:200]} if owner else {})}
    data = {"status": "frozen", "approved": approved, "files": current, "commit": commit_of(rule.knowledge, rule.names)}
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if original is not None:  # S4: what the record was before the app's first freeze, for cleanup.sh to put back
        kept = read_record(original) or {}
        if "text" not in kept:
            kept = {"record": str(rule.record),
                    "text": rule.record.read_text(encoding="utf-8") if rule.record.is_file() else None}
        _replace(Path(original), json.dumps({**kept, "written": digest}, ensure_ascii=False, indent=1) + "\n")
    _replace(rule.record, text)
    return {"record": data, "kept": False, "sha256": digest}


def _replace(path: Path, text: str) -> None:
    """*path* holds *text*, written in one step (a temporary file beside it, renamed over it)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.stem}-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def check(knowledge: Path, record: Path, limits: Path, expect: str | None = None) -> dict[str, Any]:
    """The record judged by ``trace.sh``'s rule: no record or not an approved freeze, or a value open, is BLOCKED; a
    frozen file whose SHA-256 differs is a FAIL (HL-8), whoever changed it. With *expect*, a record whose own SHA-256
    is not the one the app wrote or kept at the gate is a FAIL too: somebody else wrote it."""
    rule = Rule(knowledge, record, limits)
    blocked, failed = rule.problems(rule.record)
    if expect and rule.record.is_file() and sha256(rule.record) != expect:
        failed = ["checks/frozen.json 不是 app 在需求冻结关卡上写下或保留的那份：有人在关卡以外改了它"] + failed
    elif expect and not rule.record.is_file():
        failed = ["checks/frozen.json 不见了：app 在需求冻结关卡上写下或保留的那份被删了"] + failed
    if rule.record.is_file():  # the files the record froze, whatever limits.json lists now (a name dropped from it is still frozen)
        frozen = (read_record(rule.record) or {}).get("files")
        frozen = frozen if isinstance(frozen, dict) else {}
        if frozen and set(frozen) != set(rule.names):
            failed = ["trace.sh 现在冻结的文件（limits.json 的 frozen_files 和 frozen_folders 下的文件）和冻结时不一样了："
                      f"{sorted(set(frozen) ^ set(rule.names))}"] + failed
        # a file under a frozen folder that is no longer there is frozen_problems' own FAIL already
        failed += [f"{n} changed after it was frozen" for n, v in frozen.items()
                   if n not in rule.names and not n.startswith(rule.under)
                   and (not (rule.knowledge / n).is_file() or sha256(rule.knowledge / n) != v)]
    if failed:
        return {"verdict": "FAIL", "reasons": failed + blocked}
    return {"verdict": "BLOCKED" if blocked else "PASS", "reasons": blocked}
