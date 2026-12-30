"""The app's own settings: ``settings.json`` in its data directory, edited on 设置 (the dashboard owner only, as
every route of this app is: handlers.py), checked before it is saved and written atomically.

Without the file the app behaves exactly as the shipped team file says: every default here is read from
``team/team-rb1.json``, so an install that never opens 设置 runs as before.

  mode            ``direct`` or ``servers``: the team file's ``connectors`` (D6)
  server_configs  each MCP server's ``--config`` file (``build``, ``twin``, ``robot``), as the team file's ``servers``
                  names it
  twin_version    the current twin version the flash gate compares the twin checks' with (``RB1_TWIN_VERSION``,
                  the team file's ``robot.twin_version``); a person sets it, from item 3B's result
  docker          the direct-mode checks' Docker: ``runner`` an executable that speaks Docker's command line ("": the
                  one found on this machine, constants.DOCKER_BIN), ``host`` a daemon as ``docker -H`` takes it
                  ("": the local one). Security-relevant: the runner is run with every check, and a ``tcp://`` host
                  gets the checks and their mounts over the network unencrypted

There is no ``board_decides``: flashes, test moves and recoveries are approved at the operator console only (D5).
The servers' configuration files belong to the servers, not to the app: it keeps their paths here and never writes
them.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any


MODES = ("direct", "servers")
SERVERS = ("build", "twin", "robot")
TWIN_VERSION = re.compile(r"rb1-twin-[0-9a-f]{12}")  # as #74's twin names its versions
DOCKER_SCHEMES = ("unix://", "tcp://", "ssh://", "npipe://", "fd://")
KEPT = ("docker",)  # security-relevant: stored once saved, even when equal to the default (stored)
MAX_PATH = 500  # a path longer than this is the page sending something wrong, not a setting
# a NUL or a newline is the page sending something wrong: a newline inside a path would be read back as a second
# line of the server's own TOML, and a NUL cannot be opened at all
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
AGAIN = "：刷新页面再存一次"
FIELD = {"build": "build 服务器的配置文件", "twin": "twin 服务器的配置文件", "robot": "robot 服务器的配置文件",
         "twin_version": "孪生版本", "runner": "Docker 命令", "host": "Docker 主机"}


def config_of(team: dict[str, Any], which: str) -> str:
    """The ``--config`` file of one server as the team file names it ("" when it names none)."""
    words = (team.get("servers") or {}).get(which)
    if not isinstance(words, list) or not all(isinstance(w, str) for w in words) or "--config" not in words[:-1]:
        return ""
    return words[words.index("--config") + 1]


def defaults(team: dict[str, Any]) -> dict[str, Any]:
    """Today's behaviour, read from *team*: what the app uses when there is no settings file."""
    return {"mode": team.get("connectors") if team.get("connectors") in MODES else "direct",
            "server_configs": {k: config_of(team, k) for k in SERVERS},
            "twin_version": str((team.get("robot") or {}).get("twin_version") or ""),
            "docker": {"runner": "", "host": ""}}


def load(path: Path | str, team: dict[str, Any]) -> dict[str, Any]:
    """The settings in *path*, checked against *team*'s defaults; the defaults alone when there is no file, it
    cannot be read, or what it holds does not hold up (a problem is shown on 设置, it never stops a run)."""
    return loaded(path, team)[0]


def loaded(path: Path | str, team: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """(:func:`load`'s settings, what of the stored file was dropped for the team file's value and why): a file
    that cannot be read, or a field that no longer passes :func:`check` (a rule added since it was saved, a folder
    gone), is said on 设置 rather than dropped silently. No file is no problem: nothing was saved."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return defaults(team), []
    except (OSError, ValueError) as exc:
        return defaults(team), [f"settings.json 读不了（{exc}），全部用团队文件的默认值"]
    return check(data, team, Path(path).parent)


def stored(settings: dict[str, Any], team: dict[str, Any]) -> dict[str, Any]:
    """What ``settings.json`` keeps of *settings*: the security-relevant switches (``docker``'s
    ``runner`` and ``host``) every time, so they stay as the owner saved them whatever a later team file or app
    version says; of the other fields (and the keys of ``server_configs``) only what differs from *team*'s defaults,
    so a default the team file changes later is followed. A file saved whole before this is still read:
    :func:`check` starts from the defaults and takes each key it finds."""
    base, out = defaults(team), {}
    for key, value in settings.items():
        if key in KEPT:
            out[key] = value
        elif isinstance(value, dict) and isinstance(base.get(key), dict):
            diff = {k: v for k, v in value.items() if base[key].get(k) != v}
            if diff:
                out[key] = diff
        elif base.get(key) != value:
            out[key] = value
    return out


def save(path: Path | str, settings: dict[str, Any]) -> None:
    """*settings* into *path*, replaced in one step (a half-written file would be read as none): on disk before the
    rename, and no temporary file left behind when anything fails."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".settings.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(settings, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


def _path(v: Any) -> str:
    return v.strip() if isinstance(v, str) else ""


def _bad_chars(key: str) -> str:
    return f"「{FIELD[key]}」里有不能用的字符（空字节、换行一类）"




def _text(p: str, key: str, probs: list[str]) -> bool:
    """Whether *p* can be a path at all: not empty, not too long, no control character."""
    if not p:
        probs.append(f"「{FIELD[key]}」不能留空")
    elif len(p) > MAX_PATH:
        probs.append(f"「{FIELD[key]}」太长了（最多 {MAX_PATH} 个字符）")
    elif CONTROL.search(p):
        probs.append(_bad_chars(key))
    else:
        return True
    return False


def _abs(value: Any, key: str, probs: list[str]) -> str:
    """The path as it was written (``~`` kept: the modules that use it expand it), or "" with what is wrong about it
    in *probs*. Checked on the expanded form, because that is what is opened."""
    p = _path(value)
    if not _text(p, key, probs):
        return ""
    if not os.path.isabs(os.path.expanduser(p)):
        probs.append(f"「{FIELD[key]}」要写绝对路径，或以 ~ 开头")
        return ""
    return p


def _runner(value: Any, probs: list[str]) -> str | None:
    """The Docker command as it was written ("": the one found on this machine), or None with what is wrong in
    *probs*. Security-relevant: it is run with every check, so it must be an executable file."""
    runner = _path(value)
    if not runner:
        return ""
    if not _text(runner, "runner", probs):
        return None
    full = os.path.expanduser(runner)
    if not os.path.isabs(full):
        probs.append(f"「{FIELD['runner']}」要写绝对路径（留空用本机找到的 docker）")
    elif not (os.path.isfile(full) and os.access(full, os.X_OK)):
        probs.append(f"「{FIELD['runner']}」不是一个能执行的文件：{runner}")
    else:
        return runner
    return None


def check(data: Any, team: dict[str, Any], data_dir: Path | str | None = None) -> tuple[dict[str, Any], list[str]]:
    """(the settings that hold, what is wrong with the rest). Keys this version does not know are dropped, and a
    field that does not hold up keeps *team*'s default: a saved file can never leave the app without settings. A
    field sent back exactly as the team file has it is that default and is not checked again (the team file may
    write ``${sample}/…``, which paths.py fills in later). *data_dir* is accepted for the in-vehicle signature."""
    probs: list[str] = []
    out = defaults(team)
    if not isinstance(data, dict):
        return out, ["设置的格式不对" + AGAIN]
    if "mode" in data:
        if data["mode"] in MODES:
            out["mode"] = data["mode"]
        else:
            probs.append("「模式」只能是 direct 或 servers")
    confs = data.get("server_configs")
    if confs is not None and not isinstance(confs, dict):
        probs.append("服务器配置文件的格式不对" + AGAIN)
    elif confs:
        for k in SERVERS:
            if k in confs and _path(confs[k]) != out["server_configs"][k]:
                conf = _abs(confs[k], k, probs)
                if conf and PurePosixPath(conf).suffix != ".toml":  # the servers read --config as TOML
                    probs.append(f"「{FIELD[k]}」要是 .toml 文件")
                    conf = ""
                out["server_configs"][k] = conf or out["server_configs"][k]
    if "twin_version" in data and _path(data["twin_version"]) != out["twin_version"]:
        tv = _path(data["twin_version"])
        if tv and not TWIN_VERSION.fullmatch(tv):
            probs.append(f"「{FIELD['twin_version']}」要写成 rb1-twin- 加 12 位十六进制（第 3B 项给出的版本）")
        else:
            out["twin_version"] = tv
    docker = data.get("docker")
    if docker is not None and not isinstance(docker, dict):
        probs.append("Docker 的设置格式不对" + AGAIN)
    elif docker:
        if "runner" in docker:
            runner = _runner(docker["runner"], probs)
            if runner is not None:
                out["docker"]["runner"] = runner
        if "host" in docker:
            host = _path(docker["host"])
            if len(host) > MAX_PATH:
                probs.append(f"「{FIELD['host']}」太长了（最多 {MAX_PATH} 个字符）")
            elif CONTROL.search(host):
                probs.append(_bad_chars("host"))
            elif host and not host.startswith(DOCKER_SCHEMES):
                probs.append(f"「{FIELD['host']}」要以 {'、'.join(DOCKER_SCHEMES)} 开头（留空用本机的 Docker）")
            else:
                out["docker"]["host"] = host
    if out["mode"] == "servers" and not isinstance(team.get("servers"), dict):
        probs.append("这个团队文件没有 servers，不能切到 servers 模式")
        out["mode"] = "direct"
    return out, probs


def apply(team: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
    """*team* with what the settings change: the mode, each server's ``--config``, the twin version, and the Docker
    the direct-mode checks run. The team file on disk is not touched, and
    neither is any server's configuration."""
    out = dict(team)
    out["connectors"] = settings["mode"]
    servers = out.get("servers")
    if isinstance(servers, dict):
        servers = dict(servers)
        for key in SERVERS:
            words, conf = servers.get(key), settings["server_configs"].get(key) or ""
            if conf and isinstance(words, list) and all(isinstance(w, str) for w in words) and "--config" in words[:-1]:
                words = list(words)
                words[words.index("--config") + 1] = conf
                servers[key] = words
        out["servers"] = servers
    if settings["twin_version"] and isinstance(out.get("robot"), dict):
        out["robot"] = {**out["robot"], "twin_version": settings["twin_version"]}
    runner, docker = out.get("check_runner"), settings["docker"]
    if isinstance(runner, dict) and isinstance(runner.get("docker"), list) and runner["docker"]:
        words = list(runner["docker"])
        if docker["runner"]:
            words[0] = os.path.expanduser(docker["runner"])  # nothing downstream expands the docker words
        if docker["host"] and not any(w in ("-H", "--host") for w in words[:-1]):
            words[1:1] = ["-H", docker["host"]]
        out["check_runner"] = {**runner, "docker": words}
    return out
