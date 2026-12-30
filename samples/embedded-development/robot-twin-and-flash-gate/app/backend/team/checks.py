"""The check adapter (D7, D11): the app runs the team file's checks itself, in the build container, instead of
trusting an agent's word.

A check keeps the protocol of the scenario's checks/README.md (#72): it is given ``--results <dir>`` and, as its
``args`` say, ``--project`` and ``--run`` (the twin checks: the staged twin build, robot.py); its exit status is the verdict (0 PASS, 1 FAIL,
2 usage or configuration error, 3 BLOCKED) and it writes ``<results>/<check>.json``. One results directory per round of
checks, outside the worktrees. The project a round judges is a worktree of its own (``wt/_checks``), detached at the
commit the round is for, so that merges into the run branch meanwhile change nothing it reads.

The round becomes the test wall: one case per check and owner. A failure goes to the role whose write scope covers a
file its reasons name, else to the check's default owner; a check that cannot judge (BLOCKED) or is misconfigured
goes to a person (no owner). A check with no owner (``fidelity``: the twin is nobody's to change in a run, D4)
holds the run for a person when it fails too. A check may name its own ``image`` (the twin checks run in the twin's
container, as #81's twin server runs them) and a check it comes ``after``: it is BLOCKED without running until that
one passed (``twin.sh`` after ``fidelity.sh``, scenario page section 3).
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
from .constants import DOCKER_BIN

log = logging.getLogger(__name__)

CHECK_NAME = re.compile(r"[a-z][a-z0-9-]{0,23}")
CHECK_WHEN = ("before_bench", "after_bench", "release")  # before the bench actions, after the replay, before sign-off
CHECK_ARGS = ("project", "run")  # what a check is given besides --results (checks/README.md of #72)
DEFAULT_ROUNDS = 2  # repair rounds per check when the team file gives none (TR §5.1 names build 3, logdiff 2)
DEFAULT_TIMEOUT_S = 1800  # one check, in its container
ARCHES = ("arm64", "amd64")  # a check runner's image and platform per host architecture, as Docker names them
MACHINE_ARCH = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64", "amd64": "amd64"}  # from platform.machine()
# What a container of direct mode (a check, the push tests, the evidence page) reads of the scenario folder, read-only:
# the parts the robot build server mounts (mcp/build/rb1build/core.py CHECK_SANDBOX, SAMPLE_MOUNTS, PUSH_TWIN). Never
# the scenario folder itself, so never rehearsal/: a check runs the project's code, and fidelity, twin and push.py load
# the candidate's library into their own process, which could read it and return it in a log or a result (in-vehicle
# #92, #97). checks/ and knowledge/ must be there when a kind reads them; the other parts are mounted when the scenario
# has them.
SAMPLE_MOUNTS = ("checks", "knowledge")
TRACE_TWIN = ("twin/README.md", "twin/model", "twin/harness", "twin/tests", "twin/identify", "twin/params.yaml")
PUSH_TWIN = ("twin/model", "twin/harness", "twin/identify", "reference-project/tools")
# Of twin/data, only the recorded pushes the fidelity check judges (twin/fidelity/fidelity.py DATASET), not the
# diagnostic sets beside them, nor #100's recorded drives (twin/fidelity/drive_fidelity.py, which no check runs yet:
# mount them when checks/ reads them); and twin/fidelity, whose module check_twin.py imports too (check_fidelity.py
# twin_environment). core.py gives fidelity all of twin/ and reference-project/, and twin no twin/fidelity.
SCENARIO_PARTS = {**{c: SAMPLE_MOUNTS for c in ("build", "static", "unit", "size", "sbom")},
                  "trace": SAMPLE_MOUNTS + TRACE_TWIN,
                  "fidelity": SAMPLE_MOUNTS + PUSH_TWIN + ("twin/fidelity", "twin/data/recorded-pushes"),
                  "twin": SAMPLE_MOUNTS + PUSH_TWIN + ("twin/fidelity",),
                  "push": SAMPLE_MOUNTS + PUSH_TWIN,
                  # evidence_page.py reads checks/ (lib/, frozen.json) and the scenario page it quotes the tiers from
                  "evidence_page": ("checks", "evidence", "README.md")}
REHEARSAL = "rehearsal"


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
        if not (owner in keys or owner is None):
            raise ValueError(f"team.json：检查 {name} 的 owner 要是一个角色的 key，或者 null（不通过交给人）")
        if c.get("image") is not None and not (isinstance(c["image"], str) and c["image"]):
            raise ValueError(f"team.json：检查 {name} 的 image 要写成镜像名")
        if c.get("after") is not None and c["after"] not in seen - {name}:
            raise ValueError(f"team.json：检查 {name} 的 after 要是排在它前面的检查")
        rounds = c.setdefault("max_rounds", DEFAULT_ROUNDS)
        if not isinstance(rounds, int) or isinstance(rounds, bool) or not 1 <= rounds <= 10:
            raise ValueError(f"team.json：检查 {name} 的 max_rounds 要是 1 到 10 的整数")
        timeout = c.setdefault("timeout_s", DEFAULT_TIMEOUT_S)
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
            raise ValueError(f"team.json：检查 {name} 的 timeout_s 要是正数（秒）")
    page = team.get("evidence_page")
    if page is not None and not _words(page):
        raise ValueError("team.json：evidence_page 要写成命令和参数的列表（第 8 项的证据页生成器）")


def _per_arch(value: Any) -> bool:
    return (isinstance(value, dict) and bool(value) and set(value) <= set(ARCHES)
            and all(isinstance(v, str) and v for v in value.values()))


def _check_runner(runner: Any) -> None:
    """``{docker: [命令和参数], image: 镜像名}``, or with the image per host architecture
    ``{docker, image: {arm64: …, amd64: …}, platform: {arm64: linux/arm64, amd64: linux/amd64}}`` (the platform is
    optional and, when given, names the same architectures; ``docker`` then has no ``--platform`` of its own)."""
    if not (isinstance(runner, dict) and _words(runner.get("docker"))):
        raise ValueError("team.json：check_runner 要写成 {docker: [命令和参数], image: 镜像名}")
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


def host_arch(machine: str | None = None) -> str:
    """This machine's architecture as Docker names it (arm64, amd64); another machine name is returned as it is."""
    m = (machine if machine is not None else platform.machine()).lower()
    return MACHINE_ARCH.get(m, m)


def resolve_runner(runner: dict[str, Any], machine: str | None = None) -> dict[str, Any]:
    """The check runner for this machine (*machine*: ``platform.machine()`` by default), as ``{docker, image}`` with
    the image a name and the platform in ``docker``. Resolved each time a container starts, not when a run is created,
    so a run made on one machine runs its checks in the native image of the one it runs on. A runner whose image is one
    name is returned as it is; a ValueError when the team file has no image for this architecture."""
    image = runner["image"]
    if isinstance(image, str):
        return runner
    arch = host_arch(machine)
    if arch not in image:
        raise ValueError(f"team.json：check_runner 没有 {arch} 的镜像（有 {'、'.join(image)}）")
    plat = (runner.get("platform") or {}).get(arch)
    return {"docker": list(runner["docker"]) + (["--platform", plat] if plat else []), "image": image[arch]}


def adopt_runner(old: Any, current: Any) -> Any:
    """The check runner a loaded run uses: its own, unless the team file's declaration is a later form of it, when it
    is the team file's: a run made before the image was per architecture (one image name the team file now declares
    per architecture)."""
    if not (isinstance(old, dict) and isinstance(current, dict)):
        return old
    if (isinstance(old.get("image"), str) and isinstance(current.get("image"), dict)
            and old["image"] in current["image"].values()):
        return current
    return old


def _in_rehearsal(path: Path) -> bool:
    return any(part.lower() == REHEARSAL for part in path.parts)


def direct_mounts(script: str, home: str, kind: str, run_mounts: list[tuple[str, bool]]) -> list[tuple[str, bool]] | str:
    """The mounts of a direct-mode container whose program is *script*, written in the scenario's *home* folder
    (``checks``, ``evidence``, ``twin/harness``): each part of the scenario folder SCENARIO_PARTS gives *kind* (a check
    it does not name gets SAMPLE_MOUNTS), read-only, then *run_mounts* (the run's folder, the round's results). → the
    mounts, or why none may be made, for a person; the caller then starts no container. Refused: *script* not an
    absolute path, or it or its folder resolving into rehearsal/; a folder from the scenario down to *home* or to a
    part that is a link (as core.py and in-vehicle #97 ``checks_refused``; a link above the scenario is followed); a
    part that is a file with another name (a hard link, as core.py); checks/ or knowledge/ missing; any mount that is
    the scenario folder, above it, or in a rehearsal/."""
    written = Path(script)
    if not written.is_absolute():
        return f"{script} 不是绝对路径"
    if _in_rehearsal(written.resolve()) or _in_rehearsal(written.parent.resolve()):
        return f"{script} 在 {REHEARSAL}/ 里"
    depth = len(Path(home).parts)
    if Path(*written.parent.parts[-depth:]) != Path(home):
        return f"{script} 不在场景的 {home}/ 里"
    sample_written = written.parents[depth]
    parts = SCENARIO_PARTS.get(kind, SAMPLE_MOUNTS)
    sample = sample_written.resolve()
    mounts: list[tuple[str, bool]] = []
    for rel in dict.fromkeys((home, *parts)):
        p = sample_written
        for name in Path(rel).parts:
            p = p / name
            if p.is_symlink():
                return f"{p} 是符号链接，不跟着它挂进容器"
        st = None
        with contextlib.suppress(OSError):
            st = os.lstat(p)
        if st is None or not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
            if rel == home or rel in SAMPLE_MOUNTS:
                return f"{p} 不是文件夹" if st is not None else f"场景里没有 {rel}/"
            continue  # mounted when the scenario has it
        if stat.S_ISREG(st.st_mode) and st.st_nlink != 1:
            return f"{p} 还有别的名字（硬链接），不挂进容器"
        # shortcut: a link made between here and Docker's own bind is not seen (as in-vehicle #97 accepts): it needs
        # write access to the scenario folder, which can read rehearsal/ directly
        mounts.append((str(sample / rel), False))
    for path, _ in [*mounts, *run_mounts]:
        real = Path(path).resolve()
        if sample == real or sample.is_relative_to(real):
            return f"{path} 是场景文件夹或在它之上，不挂进容器"
        if _in_rehearsal(real):
            return f"{path} 在 {REHEARSAL}/ 里，不挂进容器"
    return mounts + list(run_mounts)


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
                     run: Path | None = None, only: list[str] | None = None, prepare: Any = None,
                     data_dir: Path | None = None) -> dict[str, Any]:
    """One round: the team's checks of *phase* (or *only* these), in order, one container at a time, on *head* → the
    test wall. *prepare*: ``await prepare(name, results, project, head, verdicts)`` before each check, "" or why the
    check cannot run (robot.py: the bootloader's files before sbom, the twin build before fidelity); the check is then
    BLOCKED with that reason. *data_dir* is accepted for the in-vehicle signature and not used."""
    runner = team["check_runner"]
    results = Path(results)
    results.mkdir(parents=True, exist_ok=True)
    project = await snapshot(Path(run_wt), head)
    root = Path(run_wt).parents[1]  # runs/<run>/: the repository, its worktrees and the results
    values = {"project": project, "run": run}
    rows: list[dict[str, Any]] = []
    cases: list[dict[str, Any]] = []
    names: list[str] = []
    verdicts: dict[str, str] = {}
    for check in [c for c in team.get("checks") or [] if (c["name"] in only if only else c["when"] == phase)]:
        name = check["name"]
        names.append(name)
        started = time.time()
        argv = check_argv(check, results, values)
        # the check's parts of the scenario read-only (SCENARIO_PARTS), the run's folder read-only, only the round's
        # results writable: a check runs the project's code, and the run's folder also holds the repository the app
        # runs git in (its config can name a command) and the other rounds' results (in-vehicle #107). --run is
        # inside the round's results.
        mounts = direct_mounts(check["command"][0], "checks", name, [(str(root), False), (str(results), True)])
        why, summary = "", "没跑"
        if check.get("after") and verdicts.get(check["after"]) != "PASS":
            why = f"没跑：{check['after']} 还没通过（{verdicts.get(check['after']) or '没跑'}），{name} 在它之后才判"
        elif isinstance(mounts, str):  # before prepare too: the fidelity check's prepare starts the push tests
            why, summary = f"没跑：{mounts}", "检查目录不能挂进容器"
        elif prepare is not None and not isinstance(argv, str):
            why = await prepare(name, results, project, head, verdicts)
        if isinstance(argv, str):
            res = {"verdict": "USAGE", "reasons": [argv], "tier": None, "summary": "检查配置错误"}
        elif why or isinstance(mounts, str):
            res = {"verdict": "BLOCKED", "reasons": [why], "tier": None, "summary": summary}
        else:
            container = f"rb1-check-{uuid.uuid4().hex[:12]}"
            runner_here = {**runner, "image": check["image"]} if check.get("image") else runner
            cmd = docker_command(runner_here, mounts, argv, name=container)
            resultfiles.write_text(results / f"{name}.cmd", shlex.join(cmd) + "\n")
            resultfiles.remove(results / f"{name}.json")  # only what this check writes counts
            rc, why = await _exec(cmd, results / f"{name}.run.log", float(check["timeout_s"]), container, runner)
            res = _read_result(results, name, rc, why)
        verdicts[name] = res["verdict"]
        add_result(rows, cases, check, res, project, team, round((time.time() - started) * 1000))
    return wall(names, rows, cases, head, results)


EVIDENCE_TIMEOUT_S = 300  # the generator reads the result files of one rerun and writes one page


async def evidence_page(team: dict[str, Any], results: Path, root: Path) -> tuple[int | None, str]:
    """The team file's ``evidence_page`` with ``--results`` *results* in the check runner, mounted as a check is: what
    it reads of the scenario (SCENARIO_PARTS) and the run's folder *root* read-only, only *results* writable (in-vehicle
    #107). → (exit status, why there is none or the last lines it printed); (None, why) when it may not be mounted, and
    no container is started. Exit 0 means it wrote ``<results>/evidence.md`` (evidence/README.md)."""
    argv = [*team["evidence_page"], "--results", str(results)]
    mounts = direct_mounts(argv[0], "evidence", "evidence_page", [(str(root), False), (str(results), True)])
    if isinstance(mounts, str):
        resultfiles.write_text(results / "evidence-page.run.log", f"没跑：{mounts}\n")
        return None, f"没跑：{mounts}"
    container = f"rb1-evidence-{uuid.uuid4().hex[:12]}"
    cmd = docker_command(team["check_runner"], mounts, argv, name=container)
    resultfiles.write_text(results / "evidence-page.cmd", shlex.join(cmd) + "\n")
    rc, why = await _exec(cmd, results / "evidence-page.run.log", EVIDENCE_TIMEOUT_S, container, team["check_runner"])
    said = [ln for ln in (resultfiles.read_text(results / "evidence-page.run.log") or "").splitlines() if ln.strip()]
    return rc, why or " / ".join(said[-3:])[:400]


# --- tests first (D3, TR §4.1) ----------------------------------------------------------------------------------- #
# unit.sh checks that every test passes; that a new test failed before the change is the app's to see. The tests are
# Unity tests (`void test_…(void)` in tests/*.c, run through RUN_TEST); unit.sh reads Unity's own result lines
# (`file:line:test:PASS|FAIL|IGNORE`), and so does this.

_TEST_DEF = re.compile(r"^\s*void\s+(test_\w+)\s*\(\s*void\s*\)\s*\{", re.M)
_UNITY_LINE = re.compile(r"^(?P<file>[^:\s]+):(?P<line>\d+):(?P<test>\w+):(?P<status>PASS|FAIL|IGNORE)\b")


def test_blocks(text: str) -> dict[str, str]:
    """test name → its definition, from ``void test_…(void)`` to the closing brace of its body (strings and comments
    left out when counting braces)."""
    code = re.sub(r'"(?:\\.|[^"\\\n])*"', lambda m: '"' + " " * (len(m.group(0)) - 2) + '"', text)
    code = re.sub(r"'(?:\\.|[^'\\\n])*'", lambda m: "'" + " " * (len(m.group(0)) - 2) + "'", code)
    code = re.sub(r"//[^\n]*", lambda m: " " * len(m.group(0)), code)
    code = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), code, flags=re.S)
    blocks = {}
    for m in _TEST_DEF.finditer(code):
        start, depth, end = m.end() - 1, 0, len(text)
        for i in range(start, len(code)):
            depth += {"{": 1, "}": -1}.get(code[i], 0)
            if depth == 0:
                end = i + 1
                break
        blocks[m.group(1)] = text[m.start():end]
    return blocks


async def _blocks_at(repo: Path, rev: str) -> dict[str, str]:
    out: dict[str, str] = {}
    _, files, _ = await gitwork.git(repo, "ls-tree", "-r", "--name-only", rev, "--", "tests", locks=False)
    for f in files.split():
        if f.endswith(".c"):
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


async def new_tests(run_wt: Path, *, base: str, head: str) -> tuple[list[str], list[str]]:
    """The tests new or changed at *head*, and the reasons when there are none (the tester's task is to write them)."""
    before, after = await _blocks_at(run_wt, base), await _blocks_at(run_wt, head)
    changed = sorted(n for n, text in after.items() if before.get(n) != text)
    return changed, ([] if changed else ["测试没有新写或改过任何 `void test_…(void)`：开发动手之前要先有失败的测试"])


def unity_results(output: str) -> dict[str, str]:
    """test name → PASS, FAIL or IGNORE, from Unity's result lines (a name seen twice keeps a FAIL)."""
    out: dict[str, str] = {}
    for line in output.splitlines():
        m = _UNITY_LINE.match(line.strip())
        if m and out.get(m.group("test")) != "FAIL":
            out[m.group("test")] = m.group("status")
    return out


def judge_first(names: list[str], ran: dict[str, str], base: str, reasons: list[str]) -> list[str]:
    """What keeps the new tests from counting as written first: each must have run on the base and failed there."""
    out = list(reasons)
    for n in names:
        if n not in ran:
            out.append(f"测试 {n} 在开工提交上没有跑（没有 RUN_TEST，或它的测试程序没编出来）")
        elif ran[n] != "FAIL":
            out.append(f"测试 {n} 在开工提交 {base[:12]} 上是 {ran[n]}，它要先失败（TR §4.1）")
    return out


async def tests_first(run_wt: Path, team: dict[str, Any], *, base: str, head: str, results: Path) -> dict[str, Any]:
    """The tests that are new or changed at *head*, built with the code of *base* in the team's build container and
    run as unit.sh runs them (plain build, every test binary ctest knows): every one must fail there, and there must
    be at least one. A test binary that does not build on the base runs no test, which is not a failure first. →
    {ok, reasons, tests: {"new": [names]}, results}."""
    run_wt, results = Path(run_wt), Path(results)
    if os.path.lexists(results):  # a call that was cut short left it, and its container could write it: a new one
        results = results.with_name(f"{results.name}-{uuid.uuid4().hex[:8]}")
    results.mkdir(parents=True)
    names, reasons = await new_tests(run_wt, base=base, head=head)
    out = {"ok": False, "reasons": reasons, "tests": {"new": names}, "results": str(results), "base": base, "head": head}
    if not names:
        return out
    tree, build, log = results / "tree", results / "build", results / "tests-first.log"
    await asyncio.to_thread(shutil.rmtree, tree, True)
    await asyncio.to_thread(shutil.rmtree, build, True)
    tree.mkdir()
    await _extract(run_wt, base, tree)  # the code of the base commit …
    await asyncio.to_thread(shutil.rmtree, tree / "tests", True)
    await _extract(run_wt, head, tree, "tests")  # … with the tests as the tester wrote them
    script = (f"cmake -S {shlex.quote(str(tree))} -B {shlex.quote(str(build))} -G Ninja >/dev/null; "
              f"ninja -k 0 -C {shlex.quote(str(build))} >/dev/null; "
              f"for t in {shlex.quote(str(build / 'tests'))}/test_*; do [ -x \"$t\" ] && \"$t\"; done; true")
    root = run_wt.parents[1]
    container = f"rb1-tests-first-{uuid.uuid4().hex[:12]}"
    cmd = docker_command(team["check_runner"], [(str(root), False), (str(results), True)], ["sh", "-c", script],
                         name=container)
    resultfiles.write_text(results / "tests-first.cmd", shlex.join(cmd) + "\n")
    rc, why = await _exec(cmd, log, DEFAULT_TIMEOUT_S, container, team["check_runner"])
    text = resultfiles.read_text(log) or ""
    if rc is None:
        out["reasons"] = reasons + [f"新测试在开工提交 {base[:12]} 的代码上没有跑完（{why}）"]
        return out
    ran = unity_results(text)
    reasons = judge_first(names, ran, base, reasons)
    out.update(ok=not reasons, reasons=reasons, failed=sorted(n for n in names if ran.get(n) == "FAIL"))
    return out
