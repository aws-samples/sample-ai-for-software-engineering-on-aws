"""The check adapter (D7, D11): the app runs the team file's checks itself, in the build container, instead of
trusting an agent's word.

A check keeps the protocol of the scenario's checks/README.md: it is given ``--results <dir>`` and, as its ``args``
say, ``--project``, ``--triage``, ``--run`` and ``--baseline``; its exit status is the verdict (0 PASS, 1 FAIL,
2 usage or configuration error, 3 BLOCKED) and it writes ``<results>/<check>.json``. One results directory per round of
checks, outside the worktrees. The project a round judges is a worktree of its own (``wt/_checks``), detached at the
commit the round is for, so that merges into the run branch meanwhile change nothing it reads.

The round becomes the test wall: one case per check and owner. A failure goes to the role whose write scope covers a
file its reasons name, else to the check's default owner; a check that cannot judge (BLOCKED) or is misconfigured
goes to a person (no owner).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import platform
import re
import shlex
import shutil
import stat
import tarfile
import time
import uuid
from pathlib import Path
from typing import Any

from . import gitwork, resultfiles
from . import settings as settings_mod
from .constants import DOCKER_BIN

log = logging.getLogger(__name__)

CHECK_NAME = re.compile(r"[a-z][a-z0-9-]{0,23}")
CHECK_WHEN = ("before_bench", "after_bench", "release")  # before the bench actions, after the replay, before sign-off
CHECK_ARGS = ("project", "triage", "run", "baseline")  # what a check is given besides --results (checks/README.md)
DEFAULT_ROUNDS = 2  # repair rounds per check when the team file gives none (TR §5.1 names build 3, logdiff 2)
DEFAULT_TIMEOUT_S = 1800  # one check, in its container
BENCH_ACTIONS = ("deploy", "restart", "replay")
BENCH_TOOLS = ("doctor", "build", "start")  # the app runs doctor; build and start are the bench owner's, shown on the board
ARCHES = ("arm64", "amd64")  # a check runner's image and platform per host architecture, as Docker names them
MACHINE_ARCH = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64", "amd64": "amd64"}  # from platform.machine()
SYSROOT_AT = "/opt/cc1-sysroot"  # where the build container finds the CC-1 sysroot (the toolchain file's CMAKE_SYSROOT)
# What a check's or the evidence page's container reads of the scenario folder, read-only, as mcp/build mounts it
# (#92): the checks read only their own folder and the knowledge/ beside it (checks/lib/common.py). Never the whole
# scenario folder: rehearsal/ is the facilitators', and a check runs the project's code, which could read it and
# return them in its log or results.
CHECK_KNOWLEDGE = "knowledge"


def _words(x: Any) -> bool:
    return isinstance(x, list) and bool(x) and all(isinstance(w, str) and w for w in x)


def check_config(team: dict[str, Any], keys: list[str]) -> None:
    """The team file's checks, check runner and bench commands (D11), filled in, or a ValueError saying what is wrong.
    A check: ``name``, ``command``, ``args`` (of CHECK_ARGS), ``when`` (of CHECK_WHEN), ``owner`` (the role a failure
    naming no file goes to; none for a release check: a person decides), ``max_rounds`` (DEFAULT_ROUNDS) and
    ``timeout_s`` (DEFAULT_TIMEOUT_S)."""
    runner = team.get("check_runner")
    if runner is not None:
        _check_runner(runner)
    items = team.get("checks")
    if items is not None and not isinstance(items, list):
        raise ValueError("team.json：checks 要写成检查的列表")
    if items and runner is None:
        raise ValueError("team.json：有 checks 就要写 check_runner（检查在哪个容器里跑）")
    seen: set[str] = set()
    for c in items or []:
        name = c.get("name") if isinstance(c, dict) else None
        if not isinstance(name, str) or not CHECK_NAME.fullmatch(name) or name in seen:
            raise ValueError(f"team.json：检查的 name 不对或重复了：{name!r}")
        seen.add(name)
        if not _words(c.get("command")):
            raise ValueError(f"team.json：检查 {name} 的 command 要写成命令和参数的列表")
        args = c.setdefault("args", [])
        if not isinstance(args, list) or any(a not in CHECK_ARGS for a in args):
            raise ValueError(f"team.json：检查 {name} 的 args 只能用 {'、'.join(CHECK_ARGS)}")
        if c.get("when") not in CHECK_WHEN:
            raise ValueError(f"team.json：检查 {name} 的 when 只能是 {'、'.join(CHECK_WHEN)}")
        owner = c.get("owner")
        if not (owner in keys or (owner is None and c["when"] == "release")):
            raise ValueError(f"team.json：检查 {name} 的 owner 要是一个角色的 key（只有 release 的检查可以不写，交给人）")
        rounds = c.setdefault("max_rounds", DEFAULT_ROUNDS)
        if not isinstance(rounds, int) or isinstance(rounds, bool) or not 1 <= rounds <= 10:
            raise ValueError(f"team.json：检查 {name} 的 max_rounds 要是 1 到 10 的整数")
        timeout = c.setdefault("timeout_s", DEFAULT_TIMEOUT_S)
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
            raise ValueError(f"team.json：检查 {name} 的 timeout_s 要是正数（秒）")
    page = team.get("evidence_page")
    if page is not None and not _words(page):
        raise ValueError("team.json：evidence_page 要写成命令和参数的列表（checks/evidence-page.sh）")
    bench = team.get("bench")
    if bench is not None and not (isinstance(bench, dict) and set(bench) <= {*BENCH_ACTIONS, *BENCH_TOOLS, "baseline"}
                                  and all(k in bench for k in ("deploy", "replay", "doctor", "baseline"))
                                  and all(_words(v) for k, v in bench.items() if k != "baseline")
                                  and isinstance(bench["baseline"], str) and bench["baseline"]):
        raise ValueError(f"team.json：bench 要写成 {{{'、'.join(BENCH_ACTIONS + BENCH_TOOLS)}: [命令和参数], baseline: 基线目录}}"
                         "（deploy、replay、doctor 和 baseline 必须有）")
    if bench is not None and not items:
        raise ValueError("team.json：有 bench 就要有 checks（台架之后的检查）")


def _per_arch(value: Any) -> bool:
    return (isinstance(value, dict) and bool(value) and set(value) <= set(ARCHES)
            and all(isinstance(v, str) and v for v in value.values()))


def _check_runner(runner: Any) -> None:
    """``{docker: [命令和参数], image: 镜像名}``, or with the image per host architecture
    ``{docker, image: {arm64: …, amd64: …}, platform: {arm64: linux/arm64, amd64: linux/amd64}}`` (the platform is
    optional and, when given, names the same architectures; ``docker`` then has no ``--platform`` of its own).
    ``sysroot``, optional: the Docker volume mounted read-only at SYSROOT_AT (``docker`` then mounts nothing there)."""
    if not (isinstance(runner, dict) and _words(runner.get("docker"))):
        raise ValueError("team.json：check_runner 要写成 {docker: [命令和参数], image: 镜像名}")
    sysroot = runner.get("sysroot")
    if sysroot is not None and not (isinstance(sysroot, str) and sysroot and ":" not in sysroot and "/" not in sysroot):
        raise ValueError("team.json：check_runner 的 sysroot 要写成一个 Docker 卷名（挂在 /opt/cc1-sysroot）")
    if sysroot is not None and _sysroot_mount(runner["docker"]) is not None:
        raise ValueError("team.json：check_runner 写了 sysroot，docker 里就不要再挂 /opt/cc1-sysroot")
    image, plat = runner.get("image"), runner.get("platform")
    if isinstance(image, str) and image:
        if plat is None:
            return
        raise ValueError("team.json：check_runner 的 platform 要按 image 的架构写 {arm64: linux/arm64, amd64: linux/amd64}"
                         "（image 是一个镜像名时不写 platform，写在 docker 里）")
    if not _per_arch(image):
        raise ValueError("team.json：check_runner 的 image 要写成镜像名，或按本机架构写 {arm64: 镜像名, amd64: 镜像名}")
    if plat is not None and not (_per_arch(plat) and set(plat) == set(image)):
        raise ValueError("team.json：check_runner 的 platform 要按 image 的架构写 {arm64: linux/arm64, amd64: linux/amd64}")
    if plat is not None and any(w == "--platform" or w.startswith("--platform=") for w in runner["docker"]):
        raise ValueError("team.json：check_runner 写了 platform，docker 里就不要再写 --platform")


def _sysroot_mount(words: list[str]) -> int | None:
    """The index of the ``-v`` whose mount is at SYSROOT_AT in docker *words*, else None."""
    for i, w in enumerate(words[:-1]):
        if w == "-v" and words[i + 1].split(":")[1:2] == [SYSROOT_AT]:
            return i
    return None


def host_arch(machine: str | None = None) -> str:
    """This machine's architecture as Docker names it (arm64, amd64); another machine name is returned as it is."""
    m = (machine if machine is not None else platform.machine()).lower()
    return MACHINE_ARCH.get(m, m)


def resolve_runner(runner: dict[str, Any], machine: str | None = None) -> dict[str, Any]:
    """The check runner for this machine (*machine*: ``platform.machine()`` by default), as ``{docker, image}`` with
    the image a name and the platform and the sysroot volume in ``docker``. Resolved each time a container starts, not
    when a run is created, so a run made on one machine runs its checks in the native image of the one it runs on. A
    runner whose image is one name and that has no sysroot is returned as it is; a ValueError when the team file has
    no image for this architecture."""
    image, sysroot = runner["image"], runner.get("sysroot")
    mount = ["-v", f"{sysroot}:{SYSROOT_AT}:ro"] if sysroot else []
    if isinstance(image, str):
        return {"docker": list(runner["docker"]) + mount, "image": image} if mount else runner
    arch = host_arch(machine)
    if arch not in image:
        raise ValueError(f"team.json：check_runner 没有 {arch} 的镜像（有 {'、'.join(image)}）")
    plat = (runner.get("platform") or {}).get(arch)
    return {"docker": list(runner["docker"]) + (["--platform", plat] if plat else []) + mount, "image": image[arch]}


def adopt_runner(old: Any, current: Any) -> Any:
    """The check runner a loaded run uses: its own, unless the team file's declaration is a later form of it, when it
    is the team file's: a run made before the image was per architecture (one image name the team file now declares
    per architecture), or before the sysroot was a setting (the same runner with a volume mounted at SYSROOT_AT in
    ``docker`` where the team file names its ``sysroot``)."""
    if not (isinstance(old, dict) and isinstance(current, dict)):
        return old
    if (isinstance(old.get("image"), str) and isinstance(current.get("image"), dict)
            and old["image"] in current["image"].values()):
        return current
    words, at = list(old.get("docker") or []), _sysroot_mount(list(old.get("docker") or []))
    if current.get("sysroot") and old.get("sysroot") is None and at is not None:
        del words[at:at + 2]
        if {**old, "docker": words} == {k: v for k, v in current.items() if k != "sysroot"}:
            return current
    return old


def check_dirs(script: str) -> list[tuple[str, bool]]:
    """The read-only mounts of the scenario folder for the check (or evidence page) whose script is *script*: the
    folder the script is written in, as it resolves (checks/: the scripts, lib/ and limits.json; common.py finds itself
    the same way), and the knowledge/ beside it when that is a folder and not a link (as mcp/build's ``real_dir``).
    [] when :func:`checks_refused` says why not; the caller then runs nothing. A link above that folder is followed,
    as 设置 follows one above its roots; a script that is a link does not move the mount."""
    if checks_refused(script):
        return []
    folder = Path(script).parent.resolve()
    knowledge = folder.parent / CHECK_KNOWLEDGE
    return [(str(folder), False)] + ([(str(knowledge), False)] if knowledge.is_dir() and not knowledge.is_symlink()
                                     else [])


def checks_refused(script: str) -> str:
    """Why the folder *script* is written in may not be mounted ("" when it may), for a person: it must be written as
    an absolute path, be a folder and not itself a link (mcp/build refuses a link), and not resolve into a
    ``rehearsal/`` (``checks/../rehearsal/x.sh`` in a team file), whatever its case."""
    written = Path(script).parent
    if not written.is_absolute():
        return f"检查脚本 {script} 不是绝对路径"
    try:
        is_dir = stat.S_ISDIR(os.lstat(written).st_mode)
    except OSError:
        is_dir = False
    if not is_dir:
        return f"检查目录 {written} 是符号链接，不跟着它挂进容器" if written.is_symlink() else f"检查目录 {written} 不是文件夹"
    if any(part.lower() == settings_mod.REHEARSAL for part in written.resolve().parts):
        return f"检查目录 {written} 在 {settings_mod.REHEARSAL}/ 里"
    return ""


def docker_command(runner: dict[str, Any], mounts: list[tuple[str, bool]], cmd: list[str],
                   workdir: str | None = None, name: str | None = None) -> list[str]:
    """``docker run`` of the team's build container with each of *mounts* (path, writable) at the same path inside,
    so that the paths in a result mean the same on both sides; git there accepts the host's repositories. *name*: the
    container's, so that it can be removed when its check is cancelled or times out."""
    try:
        runner = resolve_runner(runner)
    except ValueError as exc:  # no image for this machine: nothing can be checked here, a person fixes the team file
        raise TestsUnavailable(str(exc)) from exc
    out = list(runner["docker"]) + (["--name", name] if name else [])
    if out[0] == "docker":  # the gateway's PATH may not have it
        out[0] = DOCKER_BIN
    # as this user, not root: a root container writes results into the mounted tree that this user cannot remove
    # afterwards (on a Linux host; a Docker Desktop VM maps the owner for us), and cleanup.sh cannot either.
    # HOME comes with it: this uid has no /etc/passwd entry in the image, so Docker would set HOME=/, which is not
    # writable for a non-root user (the same pair as rehearsal/check-examples/README.md)
    out += ["--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp"]
    for path, writable in mounts:
        out += ["-v", f"{path}:{path}" + ("" if writable else ":ro")]
    out += ["-e", "GIT_CONFIG_COUNT=1", "-e", "GIT_CONFIG_KEY_0=safe.directory", "-e", "GIT_CONFIG_VALUE_0=*"]
    if workdir:
        out += ["-w", workdir]
    return out + [runner["image"], *cmd]


def docker_words(words: list[str]) -> list[str]:
    """The Docker command without its ``run`` options: the executable and the global flags that pick the daemon
    (``-H <host>``, which settings.py puts there), for ``docker image inspect`` and ``docker rm``."""
    out = list(words[:1])
    for i, w in enumerate(words[:-1]):
        if w in ("-H", "--host"):
            out += [w, words[i + 1]]
    return out


def docker_prefix(runner: dict[str, Any] | None, mounts: list[tuple[str, bool]], workdir: str | None = None) -> str:
    """The same as one shell line ending with the image, for a role's task ("" when the team has no build container)."""
    try:
        return shlex.join(docker_command(runner, mounts, [], workdir)) if runner else ""
    except TestsUnavailable:
        return ""


class TestsUnavailable(RuntimeError):
    """The checks cannot be run at all (no docker): not something to send back to a role."""


VERDICTS = {0: "PASS", 1: "FAIL", 2: "USAGE", 3: "BLOCKED"}
STATUS = {"PASS": "pass", "FAIL": "fail", "USAGE": "blocked", "BLOCKED": "blocked"}  # the test wall's cell
SNAPSHOT = "_checks"  # the worktree a round judges, beside the run branch's own (wt/_run)
REASONS_SHOWN = 6
# a file a reason names: a relative path (or one inside the check's copy of the tree, …/work/<check>/tree/…), with a
# source or build-file suffix, optionally :line[:column]
_FILE_RE = re.compile(r"(?<![\w./-])(/?(?:[\w.+-]+/)*[\w.+-]+\.(?:cpp|cc|cxx|c|hpp|hh|h|cmake|txt|service))(?::\d+)*")


def files_named(reasons: list[str], project: Path) -> list[str]:
    """The project's files that *reasons* name, in order, each once (paths into the check's copy of the tree are
    taken relative to it; a name that is not a file of *project* is not one)."""
    out: list[str] = []
    for reason in reasons:
        for m in _FILE_RE.finditer(str(reason)):
            path = m.group(1)
            if "/tree/" in path:
                path = path.rsplit("/tree/", 1)[1]
            elif path.startswith("/"):
                continue
            if path not in out and (project / path).is_file():
                out.append(path)
    return out


def owner_of_file(path: str, team: dict[str, Any]) -> str | None:
    """The first role whose write scope covers *path* (None: nobody's)."""
    return next((r["key"] for r in team["roles"] if gitwork.matches(path, r.get("writable") or [])), None)


def attribute(check: dict[str, Any], result: dict[str, Any], project: Path, team: dict[str, Any]) -> dict[str | None, list[str]]:
    """A failing check's reasons by the role they go back to: each reason to the owners of the files it names, a
    reason naming none to the check's default owner. A check that did not judge (BLOCKED, a usage error) goes to a
    person: the key None."""
    reasons = [str(r) for r in result.get("reasons") or []] or [str(result.get("summary") or result["verdict"])]
    if result["verdict"] != "FAIL":
        return {None: reasons}
    out: dict[str | None, list[str]] = {}
    for reason in reasons:
        owners = [o for o in (owner_of_file(f, team) for f in files_named([reason], project)) if o]
        for o in dict.fromkeys(owners or [check.get("owner")]):
            out.setdefault(o, []).append(reason)
    return out


async def snapshot(run_wt: Path, head: str) -> Path:
    """The worktree a round judges, detached at *head* and clean (made once, moved for every round)."""
    wt = Path(run_wt).parent / SNAPSHOT
    if wt.is_symlink() or wt.is_file():  # never checked out, or removed, through a link into another worktree
        wt.unlink()
    if (wt / ".git").exists():
        try:
            await gitwork.git(wt, "checkout", "-q", "--detach", "--force", head)
            await gitwork.reset_clean(wt)
            return wt
        except gitwork.GitError as exc:
            # A merge or a stop cancels the round in flight, which kills its git: an index.lock or a half made
            # worktree stays behind. Nothing here is worth keeping, so it is made again.
            log.warning("快照工作树用不了，重建：%s", exc)
    await asyncio.to_thread(shutil.rmtree, wt, True)
    # A killed `worktree add` leaves its entry locked, which prune keeps, with an index.lock in it: remove the entry.
    await gitwork.git(run_wt, "worktree", "remove", "--force", "--force", str(wt), ok=None)
    await gitwork.git(run_wt, "worktree", "prune")
    await gitwork.git(run_wt, "worktree", "add", "-q", "--detach", str(wt), head)
    return wt


def _read_result(results: Path, name: str, rc: int | None, why: str) -> dict[str, Any]:
    """The check's own result file, checked against its exit status. What does not add up is BLOCKED: no evidence is
    not a pass (checks/README.md, rule 2)."""
    verdict = VERDICTS.get(rc) if rc is not None else None
    try:
        data = json.loads(resultfiles.read_text(results / f"{name}.json") or "")
    except (OSError, ValueError):
        data = None
    if verdict is None:
        return {"verdict": "BLOCKED", "reasons": [why or f"检查没跑起来（退出码 {rc}）"], "tier": None, "summary": "没有结果"}
    if not isinstance(data, dict) or data.get("verdict") != verdict:
        if verdict == "USAGE":
            return {"verdict": "USAGE", "reasons": [why or "检查配置错误（退出码 2）"], "tier": None, "summary": "检查配置错误"}
        got = data.get("verdict") if isinstance(data, dict) else "没有结果文件"
        return {"verdict": "BLOCKED", "reasons": [f"退出码是 {verdict}，结果文件 {name}.json 说 {got}：对不上"],
                "tier": None, "summary": "结果对不上"}
    return {"verdict": verdict, "reasons": [str(r) for r in data.get("reasons") or []], "tier": data.get("tier"),
            "summary": str(data.get("summary") or ""), "commit": data.get("commit")}


async def _exec(cmd: list[str], log: Path, timeout: float, name: str,
                runner: dict[str, Any] | None = None) -> tuple[int | None, str]:
    """(exit status, why there is none). The container is removed when its check times out or is cancelled."""
    with resultfiles.create(log) as out:
        try:
            proc = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.DEVNULL, stdout=out,
                                                        stderr=asyncio.subprocess.STDOUT)
        except OSError as exc:
            raise TestsUnavailable(f"跑不了 {cmd[0]}：{exc}") from exc
        try:
            return await asyncio.wait_for(proc.wait(), timeout), ""
        except asyncio.TimeoutError:
            return None, f"超过 {timeout:g} 秒没跑完"
        finally:
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                # the runner's own words, not the whole command line: a check's own argv may hold a -H of its own
                await _remove(docker_words((runner or {}).get("docker") or cmd), name)


async def _remove(docker: list[str], name: str) -> None:
    with contextlib.suppress(OSError):
        rm = await asyncio.create_subprocess_exec(*docker, "rm", "-f", name, stdin=asyncio.subprocess.DEVNULL,
                                                  stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await asyncio.shield(rm.wait())


def check_argv(check: dict[str, Any], results: Path, values: dict[str, Path | None]) -> list[str] | str:
    """The check's command line, or why it cannot be given what its ``args`` ask for."""
    argv = [*check["command"], "--results", str(results)]
    for a in check["args"]:
        if values.get(a) is None:
            return f"没有 --{a}（{check['name']} 要它）"
        argv += [f"--{a}", str(values[a])]
    return argv


def add_result(rows: list[dict[str, Any]], cases: list[dict[str, Any]], check: dict[str, Any], res: dict[str, Any],
               project: Path, team: dict[str, Any], ms: int) -> None:
    """One check's result on the test wall: its row, and a case per owner it goes back to (D7)."""
    name = check["name"]
    groups = attribute(check, res, project, team) if res["verdict"] != "PASS" else {check.get("owner"): []}
    rows.append({"name": name, "verdict": res["verdict"], "tier": res.get("tier"), "summary": res["summary"],
                 "owners": [o for o in groups if o], "files": files_named(res["reasons"], project),
                 "reasons": res["reasons"][:20], "ms": ms})
    for owner, reasons in groups.items():
        cases.append({"id": name if len(groups) == 1 else f"{name}#{owner or 'person'}", "ac": name,
                      "name": f"{name}.sh", "file": (files_named(reasons, project) or [""])[0],
                      "status": STATUS[res["verdict"]], "verdict": res["verdict"], "tier": res.get("tier"),
                      "owner": owner,
                      "ms": ms, "message": "；".join(reasons[:REASONS_SHOWN])[:400] or None})


def wall(names: list[str], rows: list[dict[str, Any]], cases: list[dict[str, Any]], head: str,
         results: Path) -> dict[str, Any]:
    passed = sum(c["status"] == "pass" for c in cases)
    failed = sum(c["status"] != "pass" for c in cases)
    return {"at": time.time(), "command": " ".join(names), "cases": cases, "passed": passed, "failed": failed,
            "total": len(cases), "head": head, "checks": rows, "results": str(results)}


async def run_checks(run_wt: Path, team: dict[str, Any], *, head: str, results: Path, phase: str = "before_bench",
                     triage: Path | None = None, run: Path | None = None,
                     baseline: Path | None = None, data_dir: Path | None = None) -> dict[str, Any]:
    """One round: the team's checks of *phase*, in order, one container at a time, on *head* → the test wall.
    *data_dir*: the app's data directory (service.py binds it), where 设置 allows a ``baseline/``; the run's work
    tree is under WORK_ROOT, not in it. Without it a baseline holds only below ``${sample}/`` or the team folder."""
    runner = team["check_runner"]
    results = Path(results)
    results.mkdir(parents=True, exist_ok=True)
    project = await snapshot(Path(run_wt), head)
    root = Path(run_wt).parents[1]  # runs/<run>/: the repository, its worktrees and the results
    values = {"project": project, "triage": triage, "run": run, "baseline": baseline}
    rows: list[dict[str, Any]] = []
    cases: list[dict[str, Any]] = []
    names: list[str] = []
    for check in [c for c in team.get("checks") or [] if c["when"] == phase]:
        name = check["name"]
        names.append(name)
        started = time.time()
        argv = check_argv(check, results, values)
        if isinstance(argv, str):
            res = {"verdict": "USAGE", "reasons": [argv], "tier": None, "summary": "检查配置错误"}
        else:
            # a release check reads again every input the other checks recorded (the baseline too): it sees them all.
            # Each is mounted (and given) as it resolves now, so a symbolic link swapped after 设置 checked it
            # changes nothing; the baseline is checked again on that path right here, by the rules 设置 saves it by.
            # The window left between here and Docker's own bind is accepted: a swap needs write access above the
            # baseline, checks/ or knowledge/ (each tested for a link here or in check_dirs), and anyone with that
            # access (an agent's shell too, D2) can already read those files directly; a check container has only
            # this round's results folder mounted read-write
            extra = {k: Path(os.path.realpath(v)) for k, v in values.items()
                     if (k in check["args"] or check["when"] == "release") and v is not None
                     and not Path(v).resolve().is_relative_to(root.resolve()) and k != "project"}
            dirs = check_dirs(check["command"][0])
            # the rehearsal/ beside the checks folder is judged too: the mounts come from where the scripts are, which
            # need not be ${sample} (no sample.json, the scripts in ~/workplace/vstatd-team/<x>/checks)
            also = (str(Path(dirs[0][0]).parent),) if dirs else ()
            why = (settings_mod.baseline_refused(str(extra["baseline"]), data_dir, also=also)
                   if "baseline" in extra else "")
            # only the baseline may lie outside runs/<run>: the app puts the triage and the run directory in it, and a
            # link there that leads out (an agent's shell can write runs/<run>) could lead into rehearsal/
            stray = [f"没跑：--{k} 指向 run 文件夹之外的 {p}" for k, p in extra.items() if k != "baseline"]
            if not dirs:
                res = {"verdict": "BLOCKED", "reasons": [f"没跑：{checks_refused(check['command'][0])}"], "tier": None,
                       "summary": "检查目录不能挂进容器"}
            elif stray:
                res = {"verdict": "BLOCKED", "reasons": stray, "tier": None, "summary": "输入不在 run 文件夹里"}
            elif why:
                res = {"verdict": "BLOCKED", "reasons": [f"没跑：{why}。基线目录现在指向 {extra['baseline']}"],
                       "tier": None, "summary": "基线目录不能挂进容器"}
            else:
                argv = check_argv(check, results, {**values, **extra})
                # only the round's results are writable: a check runs the project's code, and the run's folder also holds
                # the repository the app runs git in (its config can name a command) and the other rounds' results
                mounts = [*dirs, (str(root), False), (str(results), True), *[(str(p), False) for p in extra.values()]]
                container = f"vstatd-check-{uuid.uuid4().hex[:12]}"
                cmd = docker_command(runner, mounts, argv, name=container)
                resultfiles.write_text(results / f"{name}.cmd", shlex.join(cmd) + "\n")
                resultfiles.remove(results / f"{name}.json")  # only what this check writes counts
                rc, why = await _exec(cmd, results / f"{name}.run.log", float(check["timeout_s"]), container, runner)
                res = _read_result(results, name, rc, why)
        add_result(rows, cases, check, res, project, team, round((time.time() - started) * 1000))
    return wall(names, rows, cases, head, results)


# --- tests first (D6, TR §4.1) ----------------------------------------------------------------------------------- #
# unit.sh checks only that a new or changed test names its finding and passes; that it failed before the fix is the
# app's to see. The rules below mirror checks/lib/check_unit.py (which the app does not import): the same test
# definitions, the same build and binary, the same ways of writing a finding ID.

_TEST_DEF = re.compile(r"^\s*(?:TEST|TEST_F|TEST_P|TYPED_TEST|TYPED_TEST_P)\(\s*(\w+)\s*,\s*(\w+)\s*\)", re.M)


def test_blocks(text: str) -> dict[str, str]:
    """Suite.Name → its definition, from the macro to the closing brace of its body (as check_unit.test_blocks)."""
    code = re.sub(r'"(?:\\.|[^"\\\n])*"', lambda m: '"' + " " * (len(m.group(0)) - 2) + '"', text)
    code = re.sub(r"'(?:\\.|[^'\\\n])*'", lambda m: "'" + " " * (len(m.group(0)) - 2) + "'", code)
    code = re.sub(r"//[^\n]*", lambda m: " " * len(m.group(0)), code)
    blocks = {}
    for m in _TEST_DEF.finditer(text):
        start, depth, end = code.find("{", m.end()), 0, len(text)
        for i in range(start, len(code)) if start >= 0 else ():
            depth += {"{": 1, "}": -1}.get(code[i], 0)
            if depth == 0:
                end = i + 1
                break
        blocks[f"{m.group(1)}.{m.group(2)}"] = text[m.start():end]
    return blocks


def id_pattern(fid: str) -> re.Pattern[str]:
    """F-012, F012 or F_012, never inside F-0121 (checks/README.md)."""
    return re.compile(rf"(?<![\w-])F[-_]?{fid[2:]}(?!\d)")


def _normalize(name: str) -> str:
    """Suite.Name of a test as GoogleTest reports it (Prefix/Suite.Name/0 for parameterised tests)."""
    suite, _, test = name.partition(".")
    return f"{suite.rsplit('/', 1)[-1]}.{test.split('/', 1)[0]}"


async def _blocks_at(repo: Path, rev: str) -> dict[str, str]:
    out: dict[str, str] = {}
    _, files, _ = await gitwork.git(repo, "ls-tree", "-r", "--name-only", rev, "--", "tests", locks=False)
    for f in files.split():
        if f.endswith(".cpp"):
            out.update(test_blocks((await gitwork.git(repo, "show", f"{rev}:{f}", locks=False))[1]))
    return out


async def _extract(repo: Path, rev: str, dest: Path, *paths: str) -> None:
    # beside the results folder, which no container writes: git writes through a link left where it puts its output
    archive = dest.parent.parent / f".{dest.parent.name}.{dest.name}.tar"
    await gitwork.git(repo, "archive", "--format=tar", "-o", str(archive), rev, "--", *paths)

    def unpack() -> None:
        with tarfile.open(archive) as t:
            t.extractall(dest, filter="data")
        archive.unlink()
    await asyncio.to_thread(unpack)


async def new_tests(run_wt: Path, *, base: str, head: str,
                    triage: dict[str, Any]) -> tuple[dict[str, list[str]], list[str]]:
    """The tests new or changed at *head* that name each finding triaged fix with evidence unit-test, and the reasons
    for the findings no such test names."""
    before, after = await _blocks_at(run_wt, base), await _blocks_at(run_wt, head)
    changed = {n: text for n, text in after.items() if before.get(n) != text}
    wanted = sorted(f["id"] for f in triage.get("findings") or [] if isinstance(f, dict)
                    and f.get("decision") == "fix" and f.get("evidence") == "unit-test")
    named = {fid: [n for n, text in changed.items() if id_pattern(fid).search(text)] for fid in wanted}
    return named, [f"{fid}：分诊定为修复、证据是单元测试，但没有新写或改过的测试写了这个编号"
                   for fid, ns in named.items() if not ns]


def judge_first(named: dict[str, list[str]], ran: dict[str, bool], base: str, reasons: list[str]) -> list[str]:
    """What keeps the new tests from counting as written first: each must have run on the base and failed there."""
    out = list(reasons)
    for fid, ns in named.items():
        for n in ns:
            if n not in ran:
                out.append(f"{fid}：测试 {n} 在需求提交上没有跑")
            elif not ran[n]:
                out.append(f"{fid}：测试 {n} 在需求提交 {base[:12]} 上通过了，它要先失败（TR §4.1）")
    return out


async def tests_first(run_wt: Path, team: dict[str, Any], *, base: str, head: str, triage: dict[str, Any],
                      results: Path) -> dict[str, Any]:
    """The tests that are new or changed at *head*, built with the code of *base* in the team's build container and
    run as unit.sh runs them (plain build): every one that names a finding triaged fix with evidence unit-test must
    fail there, and each such finding needs one. → {ok, reasons, tests: {finding: [Suite.Name]}, results}."""
    run_wt, results = Path(run_wt), Path(results)
    if os.path.lexists(results):  # a call that was cut short left it, and its container could write it: a new one
        results = results.with_name(f"{results.name}-{uuid.uuid4().hex[:8]}")
    results.mkdir(parents=True)
    named, reasons = await new_tests(run_wt, base=base, head=head, triage=triage)
    out = {"ok": False, "reasons": reasons, "tests": named, "results": str(results), "base": base, "head": head}
    names = sorted({n for ns in named.values() for n in ns})
    if not names:
        out["ok"] = not reasons
        return out
    tree, build, report, log = results / "tree", results / "build", results / "gtest.json", results / "tests-first.log"
    await asyncio.to_thread(shutil.rmtree, tree, True)
    tree.mkdir()
    await _extract(run_wt, base, tree)  # the code of the base commit …
    await asyncio.to_thread(shutil.rmtree, tree / "tests", True)
    await _extract(run_wt, head, tree, "tests")  # … with the tests as the tester wrote them
    script = (f"cmake -S {shlex.quote(str(tree))} -B {shlex.quote(str(build))} -G Ninja && "
              f"ninja -C {shlex.quote(str(build))} vstatd_tests && "
              f"{shlex.quote(str(build / 'tests' / 'vstatd_tests'))} --gtest_output=json:{shlex.quote(str(report))}")
    root = run_wt.parents[1]
    container = f"vstatd-tests-first-{uuid.uuid4().hex[:12]}"
    cmd = docker_command(team["check_runner"], [(str(root), False), (str(results), True)], ["sh", "-c", script],
                         name=container)
    resultfiles.write_text(results / "tests-first.cmd", shlex.join(cmd) + "\n")
    rc, why = await _exec(cmd, log, DEFAULT_TIMEOUT_S, container, team["check_runner"])
    try:
        data = json.loads(resultfiles.read_text(report) or "")
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        tail = (resultfiles.read_text(log) or "").strip().splitlines()[-3:]
        out["reasons"] = reasons + [f"新测试在需求提交 {base[:12]} 的代码上没有跑起来（{why or f'退出码 {rc}'}）：" + " / ".join(tail)[:300]]
        return out
    ran: dict[str, bool] = {}  # Suite.Name → failed
    for suite in data.get("testsuites") or []:
        for t in suite.get("testsuite") or []:
            n = _normalize(f"{suite.get('name')}.{t.get('name')}")
            ran[n] = ran.get(n, False) or bool(t.get("failures"))
    reasons = judge_first(named, ran, base, reasons)
    out.update(ok=not reasons, reasons=reasons, failed=sorted(n for n in names if ran.get(n)))
    return out


async def evidence_page(cmd: list[str], team: dict[str, Any], results: Path, triage: Path) -> Path | None:
    """checks/evidence-page.sh in the build container: ``<results>/evidence.md`` once written (exit 0), else None."""
    results = Path(results)
    dirs = check_dirs(cmd[0])
    if not dirs:
        resultfiles.write_text(results / "evidence-page.run.log", f"没跑：{checks_refused(cmd[0])}\n")
        return None
    container = f"vstatd-evidence-{uuid.uuid4().hex[:12]}"
    argv = docker_command(team["check_runner"], [*dirs, (str(results.parents[1]), False), (str(results), True)],
                          [*cmd, "--results", str(results), "--triage", str(triage)], name=container)
    rc, _ = await _exec(argv, results / "evidence-page.run.log", DEFAULT_TIMEOUT_S, container, team["check_runner"])
    page = results / "evidence.md"
    return page if rc == 0 and resultfiles.is_plain(page, results) else None
