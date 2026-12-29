"""``GET /readiness``: what a run of the default team needs, before it starts and before its first robot step, for
the board's empty state (D2): the build and twin images of D1, the checks of #72, the flash file, the bootloader folder
and its record, the signing and manifest keys, the bench's Python with imgtool, and the bench state. Read only: the
bench state is read, never written; ``rehearsal/`` is never listed (D9).

The two container images are probed in the background and cached; a request never waits for them.
"""

from __future__ import annotations

import asyncio
import contextlib
import shlex
import time
from pathlib import Path
from typing import Any

from . import checks
from . import robot as robot_mod

IMAGE_TTL_S = 30.0
IMAGE_TIMEOUT_S = 20.0


def runner_here(team: dict[str, Any]) -> dict[str, Any]:
    """The team's check runner as this machine runs it (checks.resolve_runner; {} without one, or without an image
    for this machine's architecture)."""
    runner = team.get("check_runner") or {}
    try:
        return checks.resolve_runner(runner) if runner.get("image") else {}
    except ValueError:
        return {}


async def image_exists(docker: list[str], image: str) -> dict[str, Any]:
    """``docker image inspect``: ok True (there), False (not there, or Docker does not answer: *why*)."""
    return await _inspect(docker, "image", image, "{{.Id}}", "镜像不在本机")


async def _inspect(docker: list[str], kind: str, name: str, fmt: str, missing_why: str) -> dict[str, Any]:
    try:
        proc = await asyncio.create_subprocess_exec(*docker, kind, "inspect", "-f", fmt, name,
                                                    stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE)
    except OSError as exc:
        return {"ok": False, "why": f"没有 {docker[0]}：{exc}", "at": time.time()}
    try:
        out, err = await asyncio.wait_for(proc.communicate(), IMAGE_TIMEOUT_S)
    except asyncio.TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        return {"ok": False, "why": f"Docker {IMAGE_TIMEOUT_S:.0f} 秒没回答", "at": time.time()}
    if proc.returncode == 0:
        return {"ok": True, "why": out.decode(errors="replace").strip()[:19], "at": time.time()}
    msg = err.decode(errors="replace").strip().splitlines()
    missing = any("no such" in ln.lower() for ln in msg)
    return {"ok": False, "why": missing_why if missing else (msg[-1][:200] if msg else "Docker 没回答"), "at": time.time()}


class Probes:
    """The cached image probes and the background tasks that refresh them."""

    def __init__(self, log_dir: Path) -> None:
        self.log_dir = Path(log_dir)
        self.images: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    @property
    def image(self) -> dict[str, Any] | None:  # the build image's probe (the in-vehicle name)
        return next(iter(self.images.values()), None)

    def running(self, name: str) -> bool:
        task = self._tasks.get(name)
        return task is not None and not task.done()

    def refresh(self, team: dict[str, Any], *, doctor: bool = False) -> None:
        """Start the image probes that are older than IMAGE_TTL_S. *doctor* is accepted and unused (no doctor.sh)."""
        runner = runner_here(team)
        docker = checks.docker_words(runner.get("docker") or ["docker"])
        for name in images(team):
            got = self.images.get(name)
            if not self.running(name) and (got is None or time.time() - got["at"] >= IMAGE_TTL_S):
                self._tasks[name] = asyncio.create_task(self._image(docker, name))

    async def _image(self, docker: list[str], image: str) -> None:
        self.images[image] = await image_exists(docker, image)

    async def stop(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks = {}


def images(team: dict[str, Any]) -> list[str]:
    """The images the checks and the twin run in: the build image, the twin's (the push tests), then each check's own
    (fidelity and twin: rb1-twin-fidelity, built on the twin's, so listed after it)."""
    runner = runner_here(team)
    out = [runner["image"]] if runner.get("image") else []
    out += [(team.get("twin") or {}).get("image") or ""]
    out += [c["image"] for c in team.get("checks") or [] if c.get("image")]
    return [i for i in dict.fromkeys(out) if i]


def pending(team: dict[str, Any], state: dict[str, Any], now: float) -> list[dict[str, Any]]:
    """The requests waiting at the operator console now, whoever made them, with the seconds left and the console
    command that decides each (robot.read_state). The board shows them; it does not decide them (D5)."""
    cfg = team.get("robot") or {}
    out = []
    for r in state.get("pending") or []:
        if r.get("expired"):
            continue
        out.append({"id": r["id"], "action": r.get("action") or "", "digest": r.get("digest") or "",
                    "requested_by": r.get("requested_by") or "", "left_s": r.get("left_s"),
                    "approve": r.get("command") or "",
                    "refuse": (robot_mod.console_command(cfg).replace(" --lang zh", "") +
                               f" refuse {r['id']} --reason <原因>") if cfg else ""})
    return out


def items(team: dict[str, Any], probes: Probes, knowledge: dict[str, Any] | None, state: dict[str, Any],
          sample: Path, now: float, release: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The checklist: each item's state (ok True, False, or None when the app cannot tell or has not read it yet),
    what it found, the command a person runs when it is not ready, and from which step the run needs it.
    *release* is accepted for the in-vehicle signature and not used."""
    out: list[dict[str, Any]] = []
    home = str(Path.home())

    def add(key: str, label: str, ok: bool | None, detail: str, command: str, needed: str, at: float | None = None,
            running: bool = False) -> None:
        out.append({"key": key, "label": label, "ok": ok, "detail": detail.replace(home, "~"),
                    "command": "" if ok else command, "needed": needed,
                    "age_s": round(now - at, 1) if at else None, "running": running})

    kb = str((team.get("knowledge") or {}).get("source") or "")
    if kb:
        if knowledge is None or knowledge.get("present") is None:
            add("knowledge", f"知识库来源「{kb}」", None, "还没从 Kiro Crew 读到知识库来源", "", "start")
        elif not knowledge["present"]:
            add("knowledge", f"知识库来源「{kb}」", False, "Kiro Crew 里没有这个来源", f"bash {shlex.quote(str(sample / 'setup.sh'))}", "start")
        else:
            synced = knowledge.get("status") == "synced" and bool(knowledge.get("items"))
            add("knowledge", f"知识库来源「{kb}」", synced,
                f"{knowledge.get('items') or 0} 份文档 · " + ("已索引" if synced else f"还在索引（{knowledge.get('status') or '未知'}）"),
                "等 Kiro Crew 索引完（「知识库 → 来源」）", "start")
    missing = [Path(c["command"][0]).name for c in team.get("checks") or [] if not Path(c["command"][0]).is_file()]
    add("checks", "场景的检查 checks/（#72）", not missing, "都在" if not missing else f"没有 {'、'.join(missing[:4])}",
        "等 #72 合入，或把它的 checks/ 放进场景文件夹", "start")
    # rb1-twin-fidelity: the twin's image with PyArrow, FROM rb1-twin (twin/fidelity/Dockerfile, core.py twin_image)
    dockerfiles = {"rb1-build": sample / "reference-project" / "tools", "rb1-twin": sample / "twin" / "tools",
                   "rb1-twin-fidelity": sample / "twin" / "fidelity"}
    for name in images(team):
        img = probes.images.get(name)
        src = dockerfiles.get(name)
        add(f"image:{name}", f"容器镜像 {name}", None if img is None else img["ok"],
            "正在查" if img is None else ("在本机" if img["ok"] else img["why"]),
            f"docker build -t {shlex.quote(name)} {shlex.quote(str(src))}/" if src else "", "checks",
            img["at"] if img else None, probes.running(name))
    cfg = team.get("robot")
    if not cfg:
        return out
    py = robot_mod.path(cfg, "python")
    add("python", "台架工具的 Python（imgtool、cryptography）", py.is_file() and robot_mod.path(cfg, "imgtool").is_file()
        if cfg.get("imgtool") else py.is_file(), str(py),
        f"python3 -m venv {shlex.quote(str(py.parents[1]))} && {shlex.quote(str(py))} -m pip install imgtool==2.5.0", "bench")
    boot = robot_mod.path(cfg, "bootloader")
    rec = boot / robot_mod.BOOTLOADER_RECORD
    add("bootloader", "bootloader（build-mcuboot.sh 的输出和记录）", rec.is_file(), str(boot),
        "bench/tools/build-mcuboot.sh <公钥> " + shlex.quote(str(boot)), "bench")
    for key, label in (("key", "台架测试签名密钥（第 6 项之前 app 用它签名）"), ("manifest_key", "清单公钥 RB1_MANIFEST_KEY")):
        add(key, label, robot_mod.path(cfg, key).is_file(), str(robot_mod.path(cfg, key)),
            "bench/tools/make-test-key.sh（见 bench/README.md）", "bench")
    flash = robot_mod.path(cfg, "flash")
    add("flash", "仿真板的 flash 文件", flash.is_file(), str(flash), "见 bench/README.md「The board」", "bench")
    add("bench_state", "台架状态 RB1_BENCH_STATE", bool(state.get("present")), str(robot_mod.path(cfg, "state")),
        robot_mod.console_command(cfg), "bench")
    if state.get("present"):
        tstate = str((state.get("target") or {}).get("state") or "off")
        add("target", "仿真板（目标状态）", tstate in ("off", "known"),
            f"{tstate}：{(state.get('target') or {}).get('why') or ''}".rstrip("："),
            robot_mod.console_command(cfg).replace(" --lang zh", " reconcile"), "bench")
    add("twin_version", "当前孪生版本 RB1_TWIN_VERSION", bool(cfg.get("twin_version")),
        str(cfg.get("twin_version") or "团队文件 robot.twin_version 没写"), "在团队文件或「设置」里写上孪生版本（第 3B 项给出）", "bench")
    add("console", "操作台", None, "app 看不出操作台开着没有：刷写和测试动作要人在操作台上批准，它要在自己的终端里开着",
        robot_mod.console_command(cfg), "bench")
    return out
