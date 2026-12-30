"""Servers mode (D6, after IV-D17): the checks, the twin, the signing step and the robot's actions as tool calls of the
``build``, ``twin`` and ``robot`` MCP servers of #81 (``mcp/build``, ``mcp/twin``, ``mcp/robot``), through the app's own
stdio client (``mcpclient.py``). Direct mode (checks.py, robot.py) is the default; the team file's ``connectors``, or
设置, picks one.

The app reads the servers' own configuration files, never writes them. Before a round it moves the build server's work
tree to the commit the round judges. It starts a server for each round or robot step and ends it afterwards, and keeps
``runs/<run>/servers.jsonl``: each session with its part of the server's audit log, for the audit trail and the
scorecard. One run uses the servers at a time (``holder.json`` beside the work tree). What a server refuses, a call
that times out and a server that exits are BLOCKED or held: a person decides. Every flash and test move still waits at
the operator console: the robot server's ``request_*`` only asks (its README), and the board has no approval (D5).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import checks, gitwork, mcpclient
from .constants import APP_NAME, DOCKER_BIN

MODES = ("direct", "servers")
BUILD_CHECKS = ("build", "static", "unit", "size", "trace", "sbom", "twin")  # run_check of mcp/build
TWIN_CHECKS = ("fidelity",)  # run_fidelity of mcp/twin, with the recorded pushes mounted for it alone
SERVERS = ("build", "twin", "robot")
CALLS = "servers.jsonl"  # runs/<run>/servers.jsonl
HOLDER = "holder.json"  # beside the work tree: the run that uses the servers
FREE = ("done", "stopped")  # a holder run in one of these has given the servers back
MARK = "rb1-team-server-worktree"  # in the work tree's .git: the app made this repository (move_tree)
MARGIN_S = 60  # a call's time on top of the server's own timeout for it
READ_S = 120
POLL_S = 2.0  # read_request, while a request waits at the console
CLASSES = ("read-only", "controlled-write", "sign", "observe", "test-move", "persistent-write")


class Unavailable(RuntimeError):
    """The servers cannot be used now (their configuration, another run holding them, the work tree): a person."""


def on(team: dict[str, Any]) -> bool:
    return team.get("connectors") == "servers"


def _words(x: Any) -> bool:
    return isinstance(x, list) and bool(x) and all(isinstance(w, str) and w for w in x)


def check(team: dict[str, Any]) -> None:
    """``connectors`` (direct by default) and ``servers``: ``{build, twin, robot: [命令和参数]}``, each with
    ``--config <file>``; or a ValueError saying what is wrong. There is no ``board_decides`` (D5)."""
    mode = team.get("connectors", "direct")
    if mode not in MODES:
        raise ValueError("team.json：connectors 只能是 direct 或 servers")
    sv = team.get("servers")
    if sv is not None and not (isinstance(sv, dict) and set(sv) == set(SERVERS)
                               and all(_words(sv[k]) and "--config" in sv[k][:-1] for k in SERVERS)):
        raise ValueError("team.json：servers 要写成 {build: [命令和参数], twin: [命令和参数], robot: [命令和参数]}，"
                         "每条都带 --config 配置文件")
    if mode != "servers":
        return
    if sv is None or not team.get("checks") or not team.get("robot"):
        raise ValueError("team.json：connectors 是 servers 就要有 servers、checks 和 robot")
    for c in team["checks"]:
        if c["name"] not in BUILD_CHECKS + TWIN_CHECKS:
            raise ValueError(f"team.json：servers 模式下检查 {c['name']} 不归任何服务器")


@dataclass(frozen=True)
class Setup:
    build: list[str]
    twin: list[str]
    robot: list[str]
    workspace: Path
    build_state: Path
    twin_state: Path
    robot_state: Path
    holder_name: str
    timeouts: dict[str, float]

    @property
    def holder(self) -> Path:
        return self.workspace.parent / HOLDER

    def words(self, which: str) -> list[str]:
        return {"build": self.build, "twin": self.twin, "robot": self.robot}[which]

    def state(self, which: str) -> Path:
        return {"build": self.build_state, "twin": self.twin_state, "robot": self.robot_state}[which]


def _argv(words: list[str]) -> list[str]:
    return [os.path.expanduser(w) if w.startswith("~") else w for w in words]


def setup(team: dict[str, Any]) -> Setup:
    """What the app needs of the three servers' configuration files; Unavailable when they cannot be read."""
    sv = team["servers"]
    try:
        import tomllib  # Python 3.11+ (Kiro Crew's is 3.12); direct mode does not need it
    except ImportError as exc:
        raise Unavailable("servers 模式要 Python 3.11 以上（读服务器的 TOML 配置）") from exc

    def conf(name: str) -> dict[str, Any]:
        words = _argv(sv[name])
        path = Path(words[words.index("--config") + 1])
        try:
            return tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise Unavailable(f"读不了 {name} 服务器的配置 {path}：{exc}") from exc

    def path(c: dict[str, Any], key: str, name: str) -> Path:
        v = (c.get("paths") or {}).get(key)
        if not isinstance(v, str) or not v:
            raise Unavailable(f"{name} 服务器的配置里没有 paths.{key}")
        return Path(v).expanduser()

    b, w, r = conf("build"), conf("twin"), conf("robot")
    times = {"approval": 300.0, "flash": 600.0, "move": 120.0, "check": 600.0, "sign": 300.0, "push": 1800.0,
             "fidelity": 1800.0}
    for c in (b, w):
        times.update({k: float(v) for k, v in (c.get("timeouts") or {}).items()
                      if k in times and isinstance(v, (int, float)) and not isinstance(v, bool)})
    return Setup(_argv(sv["build"]), _argv(sv["twin"]), _argv(sv["robot"]), path(b, "workspace", "build"),
                 path(b, "state", "build"), path(w, "state", "twin"), path(r, "state", "robot"),
                 str((r.get("bench") or {}).get("holder") or "agent"), times)


def _json(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _replace(dest: Path, data: bytes) -> None:
    """The file replaced in its folder (the folder itself is kept: the build server checks its identity)."""
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    tmp.chmod(0o644)
    os.replace(tmp, dest)


# --- one run at a time ------------------------------------------------------------------------------------------ #

def take(st: Setup, rid: str, runs: Path) -> None:
    """The servers for run *rid*: free, its own already, or held by a run that has given them back."""
    held = _json(st.holder)
    other = str(held.get("run")) if isinstance(held, dict) and held.get("run") else None
    if other and other != rid:
        state = _json(Path(runs) / other / "run.json")
        if isinstance(state, dict) and holds(state):
            raise Unavailable(f"build、twin、robot 服务器正被运行 {other} 用着（它做完、被人停下或隐藏以后才能用）")
    if other != rid:
        st.holder.parent.mkdir(parents=True, exist_ok=True)
        _replace(st.holder, (json.dumps({"run": rid, "at": time.time()}) + "\n").encode())


def holds(state: dict[str, Any]) -> bool:
    """Whether a run still holds the servers: it is going, or it failed and waits for a person."""
    if state.get("hidden") or state.get("status") in FREE:
        return False
    if state.get("status") != "failed":
        return True
    return bool(state.get("servers_held") or (state.get("tests") or {}).get("held")
                or (state.get("bench") or {}).get("held"))


async def move_tree(st: Setup, run_wt: Path, commit: str) -> None:
    """The build server's work tree (a repository of its own, made once) at *commit* of the run, clean."""
    ws = st.workspace
    if not (ws / ".git").is_dir():
        if ws.exists() and any(ws.iterdir()):
            raise Unavailable(f"build 服务器的工作树 {ws} 既不是空目录也不是 git 仓库")
        ws.mkdir(parents=True, exist_ok=True)
        await gitwork.git(ws, "init", "-q")
        (ws / ".git" / MARK).write_text("made by rb1-team for the build server (D6)\n", encoding="utf-8")
    if not (ws / ".git" / MARK).is_file():
        raise Unavailable(f"build 服务器的工作树 {ws} 是一个不是 app 建的 git 仓库：检查 build 服务器配置的 "
                          "paths.workspace（要是一个空目录，app 第一次用时把它建成仓库）")
    await gitwork.git(ws, "fetch", "-q", "--no-tags", "--force", str(run_wt), "+refs/heads/*:refs/remotes/run/*",
                      timeout=300)
    await gitwork.git(ws, "checkout", "-q", "--detach", "--force", commit)
    await gitwork.git(ws, "clean", "-q", "-fdx")


async def tests_commit(st: Setup, base: str, head: str) -> str:
    """Tests first: a commit on no branch with the code of *base* and the tests of *head*."""
    ws = st.workspace
    await gitwork.git(ws, "checkout", "-q", "--detach", "--force", base)
    await gitwork.git(ws, "clean", "-q", "-fdx")
    await gitwork.git(ws, "rm", "-r", "-q", "--ignore-unmatch", "--", "tests")
    await gitwork.git(ws, "checkout", head, "--", "tests", ok=(0, 1))
    await gitwork.git(ws, "commit", "-q", "--allow-empty", "-m",
                      f"rb1-team tests first: the tests of {head[:12]} on {base[:12]} (on no branch)")
    return (await gitwork.git(ws, "rev-parse", "HEAD"))[1].strip()


# --- a server session ------------------------------------------------------------------------------------------- #

def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _audit_lines(path: str, start: int, end: int | None = None) -> list[dict[str, Any]]:
    try:
        with open(path, "rb") as f:
            f.seek(start)
            blob = f.read((end - start) if end is not None else -1)
    except OSError:
        return []
    out = []
    for line in blob.decode(errors="replace").splitlines():
        with contextlib.suppress(ValueError):
            r = json.loads(line)
            if isinstance(r, dict):
                out.append(r)
    return out


class Session:
    """One server process for one round or robot step. Its part of the server's audit log is recorded in *calls*
    when it ends (and, by announce(), while a physical call waits for the console)."""

    def __init__(self, st: Setup, which: str, calls: Path, label: str) -> None:
        self.which, self.calls, self.label = which, Path(calls), label
        self.audit = st.state(which) / "audit.jsonl"
        self.client = mcpclient.StdioClient(st.words(which), env=env())
        self.holder = st.holder_name
        self.start = 0

    async def __aenter__(self) -> "Session":
        self.start = _size(self.audit)
        await self.client.start()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.client.close()
        self._record(_size(self.audit))

    async def call(self, tool: str, args: dict[str, str] | None = None, *, timeout_s: float = READ_S) -> Any:
        out = await self.client.call_tool(tool, args, timeout_s=timeout_s)
        if not isinstance(out, dict):
            raise mcpclient.McpError(f"{tool}: the answer is not an object")
        return out

    def requesters(self, end: int | None = None) -> list[str]:
        """How the robot server names its requests at the console (mcp/robot: ``robot server (<holder>)``)."""
        return [f"robot server ({self.holder})"]

    def announce(self) -> None:
        """While a request waits at the console: the session's requester, so the board ties the request to the run."""
        self._record(None)

    def _record(self, end: int | None) -> None:
        line = {"at": time.time(), "server": self.which, "label": self.label, "audit": str(self.audit),
                "from": self.start, "to": end, "requesters": self.requesters(end) if self.which == "robot" else []}
        self.calls.parent.mkdir(parents=True, exist_ok=True)
        with open(self.calls, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")


def env() -> dict[str, str]:
    """A server's environment: the app's PATH with docker's folder first (the servers run `docker` from PATH, and
    Kiro Crew's gateway has /usr/bin:/bin:/usr/sbin:/sbin only)."""
    path = os.environ.get("PATH") or "/usr/bin:/bin"
    docker = str(Path(DOCKER_BIN).parent) if os.path.isabs(DOCKER_BIN) else ""
    return mcpclient.server_env({"PATH": f"{docker}:{path}" if docker and docker not in path.split(":") else path})


def sessions(root: Path) -> list[dict[str, Any]]:
    """The run's server sessions (runs/<run>/servers.jsonl)."""
    return _audit_lines(str(Path(root) / CALLS), 0)


def requesters(root: Path) -> set[str]:
    """Who the run's robot requests name: the robot server, by its holder (shortcut: every session of that server
    names its requests the same way, so a request of another session of it during this run counts as this run's)."""
    return {r for s in sessions(root) for r in s.get("requesters") or []}


def ours(rid: str, repo: Any) -> set[str]:
    """Who the requests of run *rid* name at the console: the app (direct mode) and its robot server sessions."""
    return {f"{APP_NAME} {rid}"} | (requesters(Path(str(repo)).parent) if repo else set())


def tool_calls(root: Path) -> dict[str, int] | None:
    """The app's tool calls of the run by permission class, from the servers' audit logs, and how many the servers
    refused: one per outcome line (a call refused before it began has no ``started`` line). None: the run used no
    server."""
    done = [s for s in sessions(root) if isinstance(s.get("to"), int)]
    if not done:
        return None
    out = {**{c: 0 for c in CLASSES}, "refused": 0}
    for s in done:
        for r in _audit_lines(str(s["audit"]), int(s["from"]), int(s["to"])):
            # build and twin write "class"; robot writes "tier", for its lease "test-move or persistent-write",
            # counted as the first (mcp/robot/rb1robot/core.py); its own lines of a session's end have no tier
            cls = r.get("class") or str(r.get("tier") or "").split(" or ")[0]
            if (r.get("outcome") == "started" or cls not in CLASSES
                    or str(r.get("detail") or "").startswith("released: ")):
                continue
            out[cls] += 1
            # robot's read_request answered: its outcome is the request's (a person refused it), not a refusal
            answered = r.get("tool") == "read_request" and r.get("request_id")
            out["refused"] += r.get("outcome") == "refused" and not answered
    return out


# --- the checks ------------------------------------------------------------------------------------------------- #

def _blocked(why: str) -> dict[str, Any]:
    return {"verdict": "BLOCKED", "reasons": [why], "tier": None, "summary": "服务器没给结果"}


def held_round(team: dict[str, Any], why: str, *, head: str, results: Path, phase: str = "before_bench",
               only: list[str] | None = None, **_: Any) -> Any:
    """A round the servers could not run at all: every check of *phase* (or *only*) BLOCKED with *why*."""
    async def go() -> dict[str, Any]:
        items = [c for c in team.get("checks") or [] if (c["name"] in only if only else c["when"] == phase)]
        rows: list[dict[str, Any]] = []
        cases: list[dict[str, Any]] = []
        for c in items:
            checks.add_result(rows, cases, c, _blocked(why), Path(results), team, 0)
        return {**checks.wall([c["name"] for c in items], rows, cases, head, Path(results)),
                "server_held": [c["name"] for c in items]}
    return go()


def _result(out: dict[str, Any], name: str, which: str, head: str | None, results: Path) -> tuple[dict[str, Any], bool]:
    """A server's check answer as the adapter's result (the check's own result file is kept in *results*), and
    whether a server problem, not the check, made it BLOCKED."""
    (results / f"{name}.run.log").write_text(str(out.get("summary") or out.get("log_tail") or ""), encoding="utf-8")
    data = out.get("result") if isinstance(out.get("result"), dict) else None
    if data is not None:
        (results / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verdict = out.get("verdict")
    if data is None or verdict not in checks.STATUS:
        return _blocked(f"{which} 服务器：{out.get('problem') or out.get('outcome') or '没有结果'}"), True
    if head and data.get("commit") not in (head, None):
        return _blocked(f"{which} 服务器判的是 {str(data.get('commit'))[:12]}，不是这一轮的 {head[:12]}"), True
    return {"verdict": verdict, "reasons": [str(r) for r in data.get("reasons") or []], "tier": data.get("tier"),
            "summary": str(data.get("summary") or ""), "commit": data.get("commit")}, False


async def run_tests(run_wt: Path, team: dict[str, Any], **kw: Any) -> dict[str, Any]:
    """Deps.run_tests: the checks of a round through the servers in servers mode, else as checks.run_checks does."""
    if not on(team):
        return await checks.run_checks(run_wt, team, **kw)
    return await _round(Path(run_wt), team, **kw)


async def _round(run_wt: Path, team: dict[str, Any], *, head: str, results: Path, phase: str = "before_bench",
                 only: list[str] | None = None, **_: Any) -> dict[str, Any]:
    """The checks on the build server (``run_check``), the fidelity check and the push tests on the twin server
    (``run_fidelity``, ``run_push_tests``), each server in its own session; ``twin`` waits for ``fidelity``."""
    results = Path(results)
    results.mkdir(parents=True, exist_ok=True)
    root = run_wt.parents[1]
    items = [c for c in team.get("checks") or [] if (c["name"] in only if only else c["when"] == phase)]
    try:
        st = setup(team)
        await move_tree(st, run_wt, head)
    except (Unavailable, gitwork.GitError, OSError) as exc:
        return await held_round(team, str(exc), head=head, results=results, phase=phase, only=only)
    rows: list[dict[str, Any]] = []
    cases: list[dict[str, Any]] = []
    held: list[str] = []
    verdicts: dict[str, str] = {}
    gone = {"build": "", "twin": ""}
    for c in items:
        started = time.time()
        which = "twin" if c["name"] in TWIN_CHECKS else "build"
        if gone[which]:
            res, server = _blocked(gone[which]), True
        elif c.get("after") and verdicts.get(c["after"]) != "PASS":
            res, server = {"verdict": "BLOCKED", "reasons": [f"没跑：{c['after']} 还没通过"], "tier": None,
                           "summary": "没跑"}, False
        else:
            try:
                async with Session(st, which, root / CALLS, f"{c['name']} {results.name}") as s:
                    if which == "build":
                        ws = await s.call("workspace_status")
                        if ws.get("head") != head or ws.get("changes"):
                            raise Unavailable(f"build 服务器的工作树不在 {head[:12]}，或有没提交的改动")
                        out = await s.call("run_check", {"check": c["name"]}, timeout_s=float(c["timeout_s"]) + MARGIN_S)
                    else:
                        push = await s.call("run_push_tests", timeout_s=st.timeouts["push"] + MARGIN_S)
                        (results / "push-summary.json").write_text(json.dumps(push, ensure_ascii=False, indent=1) + "\n",
                                                                   encoding="utf-8")
                        out = await s.call("run_fidelity", timeout_s=st.timeouts["fidelity"] + MARGIN_S)
                res, server = _result(out, c["name"], which, head if which == "build" else None, results)
            except mcpclient.ToolRefused as exc:
                res, server = _blocked(f"{which} 服务器拒绝了：{exc}"), True
            except (mcpclient.McpError, Unavailable) as exc:
                gone[which] = f"{which} 服务器：{exc}"
                res, server = _blocked(gone[which]), True
        verdicts[c["name"]] = res["verdict"]
        checks.add_result(rows, cases, c, res, st.workspace, team, round((time.time() - started) * 1000))
        held += [c["name"]] if server else []
    return {**checks.wall([c["name"] for c in items], rows, cases, head, results), "server_held": held}


async def tests_first(run_wt: Path, team: dict[str, Any], *, base: str, head: str, results: Path,
                      **_: Any) -> dict[str, Any]:
    """checks.tests_first through the build server: ``run_check unit`` on a commit with the code of *base* and the
    tests of *head*, then the work tree back at *head*. unit.sh names each failing Unity test in its reasons; a new
    test it does not name passed (or did not run), which is not a failure first."""
    run_wt, results = Path(run_wt), Path(results)
    results.mkdir(parents=True, exist_ok=True)
    root = run_wt.parents[1]
    names, reasons = await checks.new_tests(run_wt, base=base, head=head)
    out = {"ok": False, "reasons": reasons, "tests": {"new": names}, "results": str(results), "base": base, "head": head}
    if not names:
        return out
    st = setup(team)
    await move_tree(st, run_wt, head)
    temp = await tests_commit(st, base, head)
    try:
        async with Session(st, "build", root / CALLS, f"tests-first {results.name}") as s:
            ws = await s.call("workspace_status")
            if ws.get("head") != temp:
                raise Unavailable(f"build 服务器的工作树不在测试先行的提交 {temp[:12]}")
            got = await s.call("run_check", {"check": "unit"},
                               timeout_s=float(next((c["timeout_s"] for c in team["checks"] if c["name"] == "unit"),
                                                    checks.DEFAULT_TIMEOUT_S)) + MARGIN_S)
    except mcpclient.McpError as exc:
        raise Unavailable(f"测试先行：build 服务器：{exc}") from exc
    finally:
        await gitwork.git(st.workspace, "checkout", "-q", "--detach", "--force", head)
        await gitwork.git(st.workspace, "clean", "-q", "-fdx")
    data = got.get("result") if isinstance(got.get("result"), dict) else {}
    said = " ".join(str(r) for r in data.get("reasons") or [])
    (results / "tests-first.log").write_text(said, encoding="utf-8")
    ran = {n: "FAIL" for n in names if n in said}
    reasons = checks.judge_first(names, ran, base, reasons)
    out.update(ok=not reasons, reasons=reasons, failed=sorted(ran))
    return out


# --- the robot's steps ------------------------------------------------------------------------------------------ #

async def physical(team: dict[str, Any], root: Path, step: str, label: str) -> dict[str, Any]:
    """A robot step through the servers: ``plan`` is the build server's ``sign`` (→ the plan, or ``{"error"}``);
    ``flash`` and ``move`` are the robot server's ``request_flash`` and ``request_move`` under its lease, then
    ``read_request`` until a person at the console has decided and the gate is done (→ {kind, why, entry}).
    Nothing is retried."""
    try:
        st = setup(team)
    except Unavailable as exc:
        return {"error": str(exc)} if step == "plan" else {"kind": "failed", "why": str(exc), "entry": None}
    if step == "plan":
        try:
            async with Session(st, "build", Path(root) / CALLS, label) as s:
                out = await s.call("sign", timeout_s=st.timeouts["sign"] + MARGIN_S)
        except mcpclient.McpError as exc:
            return {"error": f"build 服务器没签名：{exc}"}
        return {"sequence": out.get("sequence"), "commit": out.get("commit"), "payload_digest": out.get("payload_sha256"),
                "payload_size": out.get("payload_size"), "build_digest": out.get("build_digest"),
                "signed_with": f"build 服务器的签名步骤（key {str(out.get('key_id'))[:12]}）", "image": None,
                "manifest": None, "results": None}
    plan = ((_json(Path(root) / "run.json") or {}).get("bench") or {}).get("plan") or {}
    mv = (team.get("robot") or {}).get("move") or {}
    timeout = st.timeouts["approval"] + st.timeouts[step] + MARGIN_S
    try:
        async with Session(st, "robot", Path(root) / CALLS, label) as s:
            await s.call("lease", {"action": "acquire"})
            s.announce()
            try:
                if step == "flash":
                    got = await s.call("request_flash", {"sequence": str(plan.get("sequence") or "")})
                else:
                    got = await s.call("request_move", {"speed_mm_s": str(int(mv.get("speed_mm_s", 100))),
                                                        "turn_decideg_s": str(int(mv.get("turn_decideg_s", 0))),
                                                        "seconds": str(max(1, int(float(mv.get("seconds", 1)))))})
                if got.get("outcome") != "pending":
                    return {"kind": "refused", "why": str(got.get("result") or got.get("outcome"))[:400], "entry": None}
                deadline = time.monotonic() + timeout
                while True:
                    r = await s.call("read_request", {"request_id": got["request_id"]})
                    if r.get("outcome") != "waiting" or time.monotonic() > deadline:
                        break
                    await asyncio.sleep(POLL_S)
            finally:
                with contextlib.suppress(mcpclient.McpError):
                    await s.call("lease", {"action": "release"})
    except mcpclient.ToolRefused as exc:
        return {"kind": "refused", "why": str(exc)[:400], "entry": None}
    except mcpclient.McpError as exc:
        return {"kind": "failed", "why": f"robot 服务器：{exc}", "entry": None}
    if r.get("outcome") == "done" and isinstance(r.get("result"), dict):
        return {"kind": "ok", "why": "", "entry": r["result"]}
    kind = "refused" if r.get("outcome") == "refused" else "failed"
    return {"kind": kind, "why": str(r.get("detail") or r.get("outcome"))[:400], "entry": None}
