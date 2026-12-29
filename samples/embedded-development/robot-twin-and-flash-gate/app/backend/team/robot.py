"""Direct mode's bench and twin (D6): the app calls the scenario's own tools, as a person would, and reads the bench.

- ``bench/lib/gate.py`` (#76) for the lease, the board's power, the flash and the test move, with ``RB1_REQUESTER`` set
  to ``rb1-team <run>`` so that the action record ties each request to its run, and the lease's token in
  ``RB1_LEASE`` (#88: never on the command line). Each flash and test move waits for a
  person at ``bench/console.py``: this module has no function that approves, and the board shows the console command
  instead of a button (D5).
- Signing before the build server (open question 4): ``imgtool`` and the bench's test key sign the image, and
  ``bench/lib/manifest.py`` signs its manifest, as #76's tests do. The plan says so on the board.
- ``twin/harness/push.py`` (#74) in the twin's container, on the twin library ``checks/build.sh`` recorded, staged the
  way #81's twin server stages it; ``checks/fidelity.sh`` and ``checks/twin.sh`` are then given that folder as
  ``--run``.
- The bootloader's five files for ``checks/sbom.sh`` (open question 6): copied from the bench's bootloader folder
  with the SHA-256 its record gives, and its SBOM made by the project's own generator, as #81's build server does.

The bench state (``~/.rb1-bench``) is only read here, never written: its files are the bench's (#76 "State").
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import shlex
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

import yaml  # Kiro Crew's Python has PyYAML; the facts are YAML

from . import checks, resultfiles
from .constants import APP_NAME

ACTION_TIMEOUT_S = 900  # one gate.py flash or move: the console's 300 s, the trial start, the board's start, margin
# The run's lease must still be its own when the person's approval comes (the gate checks it again then): one with
# less left than the console's 300 s and a margin is given back and taken again before a flash or move.
LEASE_MARGIN_S = 360
READ_TIMEOUT_S = 60
BOOTLOADER_FILES = ("bootloader.bin", "bootloader.map", "bootloader.compile_commands.json")
BOOTLOADER_RECORD, BOOTLOADER_SBOM = "bootloader-record.json", "bootloader.spdx.json"
TWIN_RUN = "twin-run"  # <results>/twin-run: build-host/<library>, candidate.json, out/ (push.py's)
BENCH_ACTIONS = "bench-actions.jsonl"  # <results>/: the run's action entries the evidence page reads (evidence/README.md)
SIGNED_BY_TEST_KEY = "台架测试密钥（第 6 项之前，app 代替 build 服务器签名）"
CONFIG_KEYS = ("python", "imgtool", "gate", "console", "state", "flash", "bootloader", "key", "manifest_key",
               "twin_version", "move")


def check(team: dict[str, Any]) -> None:
    """The team file's ``robot`` and ``twin``, or a ValueError saying what is wrong."""
    r = team.get("robot")
    if r is not None:
        if not isinstance(r, dict) or set(r) - set(CONFIG_KEYS):
            raise ValueError(f"team.json：robot 只能写 {'、'.join(CONFIG_KEYS)}")
        for k in ("python", "gate", "console", "state", "flash", "bootloader", "key", "manifest_key"):
            if not isinstance(r.get(k), str) or not r[k]:
                raise ValueError(f"team.json：robot.{k} 要写成路径")
        if not isinstance(r.get("twin_version", ""), str):
            raise ValueError("team.json：robot.twin_version 要写成孪生版本（rb1-twin-…）")
    t = team.get("twin")
    if t is not None and not (isinstance(t, dict) and isinstance(t.get("push"), list) and t["push"]
                              and isinstance(t.get("rated_n_s"), (int, float)) and t["rated_n_s"] > 0):
        raise ValueError("team.json：twin 要写成 {push: [命令], rated_n_s: 额定冲量（N·s）, image: 镜像}")


def path(cfg: dict[str, Any], key: str) -> Path:
    return Path(str(cfg[key])).expanduser()


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def _copy_in(src: Path, dest: Path) -> None:
    """*src* copied to a new file at *dest* in a round's results, never through a link a container left there."""
    with open(src, "rb") as f, resultfiles.create(dest) as out:
        shutil.copyfileobj(f, out)


def gate_env(cfg: dict[str, Any], rid: str, twin_version: str = "") -> dict[str, str]:
    """What gate.py reads (bench/README.md "The operator console"), and the requester the action record names."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("RB1_")}
    env.update(RB1_BENCH_STATE=str(path(cfg, "state")), RB1_FLASH=str(path(cfg, "flash")),
               RB1_BOOTLOADER_DIR=str(path(cfg, "bootloader")), RB1_MANIFEST_KEY=str(path(cfg, "manifest_key")),
               RB1_TWIN_VERSION=twin_version or str(cfg.get("twin_version") or ""),
               RB1_REQUESTER=f"{APP_NAME} {rid}")
    env["PATH"] = os.pathsep.join([env.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"])
    if cfg.get("imgtool"):
        env["IMGTOOL"] = str(path(cfg, "imgtool"))
    return env


def console_env(cfg: dict[str, Any]) -> str:
    """The variables a person sets before ``console.py``, as one shell line."""
    return " ".join(f"{k}={shlex.quote(v)}" for k, v in (
        ("RB1_BENCH_STATE", str(path(cfg, "state"))), ("RB1_FLASH", str(path(cfg, "flash"))),
        ("RB1_BOOTLOADER_DIR", str(path(cfg, "bootloader"))), ("RB1_MANIFEST_KEY", str(path(cfg, "manifest_key")))))


def console_command(cfg: dict[str, Any], request: dict[str, Any] | None = None) -> str:
    """The command a person runs at the operator console: approving *request* (its id and the first 12 characters
    of its digest filled in), else the interactive console."""
    head = f"{console_env(cfg)} {shlex.quote(str(path(cfg, 'python')))} {shlex.quote(str(path(cfg, 'console')))}"
    if request and request.get("id"):
        return f"{head} approve {shlex.quote(str(request['id']))} --digest {str(request.get('digest') or '')[:12]}"
    return f"{head} --lang zh"


async def gate(cfg: dict[str, Any], args: list[str], log: Path, rid: str, *, timeout: float = READ_TIMEOUT_S,
               twin_version: str = "", lease: str = "") -> tuple[int | None, str, str]:
    """``gate.py <args>`` → (exit status or None on a time-out, stdout, the tail of stderr). Its output goes to *log*.
    *lease* is the lease's token: gate.py reads it from ``RB1_LEASE`` and has no option for it (#88), since every user
    of the host can read a process's arguments. Neither the log nor the returned stderr shows it, nor the token
    ``lease acquire`` prints."""
    cmd = [str(path(cfg, "python")), str(path(cfg, "gate")), *args]
    log.parent.mkdir(parents=True, exist_ok=True)
    env = gate_env(cfg, rid, twin_version)
    if lease:
        env["RB1_LEASE"] = lease
    try:
        proc = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE, env=env)
    except OSError as exc:
        return None, "", f"跑不了 {cmd[0]}：{exc}"
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        return None, "", f"gate.py {args[0]} 超过 {timeout:g} 秒没结束"
    text, etext = out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    acquired = (parse_entry(text) or {}).get("token") if args[:2] == ["lease", "acquire"] else None
    tokens = [t for t in (lease, str(acquired or "")) if t]

    def hide(s: str) -> str:
        for t in tokens:
            s = s.replace(t, "…")
        return s
    with open(log, "a", encoding="utf-8") as f:
        f.write(hide(f"$ gate.py {shlex.join(args)}\n{text}{etext}[exit {proc.returncode}]\n"))
    return proc.returncode, text, hide("\n".join(etext.strip().splitlines()[-4:]))


def _read(p: Path, default: Any = None) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _result(p: Path, default: Any = None) -> Any:
    """A JSON file of a round's results, which its check containers write: only a regular file, no link followed."""
    try:
        return json.loads(resultfiles.read_text(p) or "")
    except ValueError:
        return default


def read_state(cfg: dict[str, Any] | None) -> dict[str, Any]:
    """The bench as the board shows it, read from its files (never written): the robot, the target, the lease's
    holder (not its token), the pending requests, and the last entries of the action record."""
    if not cfg:
        return {"present": False}
    d = path(cfg, "state")
    if not d.is_dir():
        return {"present": False, "dir": str(d)}
    now = time.time()
    pending = []
    for p in sorted((d / "requests").glob("*.json")):
        r = _read(p)
        if isinstance(r, dict) and r.get("id") and not (d / "decisions" / f"{r['id']}.json").exists():
            pending.append({k: r.get(k) for k in ("id", "action", "tier", "what", "digest", "requested_at",
                                                  "requested_by", "timeout_s")}
                           | {"left_s": max(0, round(float(r.get("expires") or 0) - now)),
                              "expired": now >= float(r.get("expires") or 0), "detail": r.get("detail"),
                              "command": console_command(cfg, r)})
    lease = _read(d / "lease.json")
    lease = {"holder": lease.get("holder"), "expires": lease.get("expires")} if isinstance(lease, dict) and \
        float(lease.get("expires") or 0) > now else None
    actions = []
    with contextlib.suppress(OSError):
        for line in (d / "actions.jsonl").read_text(encoding="utf-8").splitlines()[-40:]:
            with contextlib.suppress(ValueError):
                actions.append(json.loads(line))
    robot = _read(d / "robot.json", {}) or {}
    return {"present": True, "dir": str(d), "robot": robot, "target": _read(d / "target.json", {"state": "off"}),
            "lease": lease, "pending": pending, "actions": actions, "console": console_command(cfg)}


def actions_of(cfg: dict[str, Any] | None, rid: str) -> list[dict[str, Any]]:
    """The action record's entries of this run's requests (``requested_by`` = ``rb1-team <rid>``), and every entry
    naming one of those request IDs: requests, decisions, gate checks, flashes and moves."""
    if not cfg:
        return []
    out, ids = [], set()
    with contextlib.suppress(OSError):
        for line in (path(cfg, "state") / "actions.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("requested_by") == f"{APP_NAME} {rid}":
                ids.add(e.get("id"))
            if e.get("id") in ids or e.get("request") in ids:
                out.append(e)
    return out


def next_sequence(cfg: dict[str, Any]) -> int:
    """The sequence number of the next image: one above the image in the primary slot (the gate's floor, #76)."""
    img = (_read(path(cfg, "state") / "robot.json", {}) or {}).get("image") or {}
    seq = img.get("sequence")
    return int(seq) + 1 if isinstance(seq, int) else 2


def build_result(results: Path) -> dict[str, Any]:
    """``build.json`` of a round, with the controller image and the twin library it recorded."""
    data = _result(Path(results) / "build.json", {}) or {}
    arts = ((data.get("details") or {}).get("artifacts") or {})
    return {"verdict": data.get("verdict"), "commit": data.get("commit"), "local": data.get("local"),
            "controller": arts.get("controller_image") or {}, "twin_library": arts.get("twin_library") or {}}


async def flash_plan(cfg: dict[str, Any], results: Path, out: Path, sequence: int, log: Path) -> dict[str, Any]:
    """The image the checks built (``<results>/artifacts/rb1_fw.bin``, with the SHA-256 build.sh recorded), signed
    with the bench's test key for *sequence*, and its manifest signed with the same key. → the plan, or ``{"error"}``."""
    b = build_result(results)
    bin_path = Path(results) / "artifacts" / "rb1_fw.bin"
    want = b["controller"].get("sha256")
    if b["verdict"] != "PASS" or b["local"] is not False or not want:
        return {"error": f"build.json 不是一次提交过的 PASS（{b['verdict']}），没有可签的镜像"}
    if not resultfiles.is_plain(bin_path, results) or sha256(bin_path) != want:
        return {"error": f"{bin_path} 不是 build.sh 记下的那个镜像（SHA-256 {want[:12]}）"}
    out.mkdir(parents=True, exist_ok=True)
    image, manifest = out / f"rb1_fw-{sequence}.signed.bin", out / f"rb1_fw-{sequence}.manifest.json"
    script = ("import json,pathlib,sys; sys.path[:0]=[sys.argv[1], sys.argv[2]]; import board, manifest as mf\n"
              "payload=board.sign(pathlib.Path(sys.argv[3]), sys.argv[4], int(sys.argv[5]))\n"
              "pathlib.Path(sys.argv[6]).write_bytes(payload)\n"
              "env=mf.sign(mf.build(payload, pathlib.Path(sys.argv[3]).read_bytes(), int(sys.argv[5])), sys.argv[4])\n"
              "pathlib.Path(sys.argv[7]).write_text(json.dumps(env, indent=1)+'\\n')\n")
    bench = path(cfg, "gate").parents[1]
    cmd = [str(path(cfg, "python")), "-c", script, str(bench / "board"), str(bench / "lib"), str(bin_path),
           str(path(cfg, "key")), str(sequence), str(image), str(manifest)]
    env = gate_env(cfg, "")
    try:
        proc = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT, env=env)
        text, _ = await asyncio.wait_for(proc.communicate(), 300)
    except (OSError, asyncio.TimeoutError) as exc:
        return {"error": f"签名没跑完：{exc}"}
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(text.decode("utf-8", "replace"), encoding="utf-8")
    if proc.returncode != 0 or not image.is_file() or not manifest.is_file():
        return {"error": "签名失败：" + " / ".join(text.decode("utf-8", "replace").strip().splitlines()[-3:])[:300]}
    env_m = _read(manifest, {}) or {}
    m = env_m.get("manifest") or {}
    return {"sequence": sequence, "image": str(image), "manifest": str(manifest), "commit": b["commit"],
            "payload_digest": (m.get("payload-digest") or {}).get("value"), "payload_size": m.get("payload-size"),
            "build_digest": (m.get("build-digest") or {}).get("value"), "signed_with": SIGNED_BY_TEST_KEY,
            "results": str(results)}


def parse_entry(text: str) -> dict[str, Any] | None:
    """gate.py's JSON answer (flash and move print the entry they appended)."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def hand_over_bootloader(cfg: dict[str, Any], team: dict[str, Any], results: Path, project: Path,
                               head: str) -> str:
    """After a passing build.sh (which empties ``artifacts/`` first): the bootloader's three files and its record,
    each with the SHA-256 the record gives, and its SBOM by the project's generator. "" when done, else why not."""
    src, arts = path(cfg, "bootloader"), Path(results) / "artifacts"
    record = _read(src / BOOTLOADER_RECORD)
    if not isinstance(record, dict) or not isinstance(record.get("files"), dict):
        return f"{src / BOOTLOADER_RECORD} 没有或读不了"
    if arts.is_symlink() or (arts.exists() and not arts.is_dir()):  # build.sh's container wrote the results
        resultfiles.remove(arts)
    arts.mkdir(parents=True, exist_ok=True)
    for name in BOOTLOADER_FILES:
        f = src / name
        if not f.is_file() or sha256(f) != record["files"].get(name):
            return f"{f} 没有，或不是 {BOOTLOADER_RECORD} 记的那个（SHA-256）"
        _copy_in(f, arts / name)
    _copy_in(src / BOOTLOADER_RECORD, arts / BOOTLOADER_RECORD)
    for name in BOOTLOADER_FILES:  # what was copied is what the record names
        if sha256(arts / name) != record["files"][name]:
            return f"复制后的 {name} 和记录对不上"
    root = Path(results).parents[1]
    container = f"rb1-bootloader-sbom-{uuid.uuid4().hex[:12]}"
    argv = ["python3", str(project / "tools" / "make-sbom.py"), "--image", "bootloader", "--file",
            str(arts / "bootloader.bin"), "--dependencies", str(project / "dependencies.yaml"), "--commit", head,
            "--out", str(arts / BOOTLOADER_SBOM)]
    resultfiles.remove(arts / BOOTLOADER_SBOM)  # only what this container writes counts
    cmd = checks.docker_command(team["check_runner"], [(str(root), False), (str(results), True)], argv, name=container)
    rc, why = await checks._exec(cmd, Path(results) / "bootloader-sbom.run.log", 600, container, team["check_runner"])
    if rc != 0 or not resultfiles.is_plain(arts / BOOTLOADER_SBOM, results):
        return f"make-sbom.py --image bootloader 没成功（{why or f'退出码 {rc}'}）"
    return ""


def stage_twin(results: Path) -> str:
    """``<results>/twin-run/``: the twin library build.sh recorded and its candidate.json, as push.py and #72's twin
    checks take them (#81 ``stage``). "" when staged, else why not."""
    b = build_result(results)
    lib = b["twin_library"]
    name = os.path.basename(str(lib.get("path") or ""))
    if b["verdict"] != "PASS" or b["local"] is not False or name not in ("librb1_fil.so", "librb1_fil.dylib"):
        return "build.json 没有一次提交过的 PASS 记下的孪生库"
    blob = Path(results) / "artifacts" / name
    if not resultfiles.is_plain(blob, results) or sha256(blob) != lib.get("sha256"):
        return f"artifacts/{name} 不是 build.sh 记下的孪生库"
    run = Path(results) / TWIN_RUN
    resultfiles.remove(run)  # a link a container left there itself, not what it leads to
    (run / "build-host").mkdir(parents=True)
    (run / "out").mkdir()
    shutil.copyfile(blob, run / "build-host" / name)
    record = {"name": f"build {str(b['commit'])[:12]}", "commit": b["commit"], "sha256": {f"build-host/{name}": lib["sha256"]}}
    resultfiles.write_text(run / "candidate.json", json.dumps(record, indent=1) + "\n")
    return ""


def rated_impulse(team: dict[str, Any]) -> tuple[float, bool]:
    """The rated push impulse push.py runs at: ``PUSH-RATED``'s ``n_s`` in the facts (RB1-NOTES p.7 §6.5), or, while
    it is still null, the team file's ``twin.rated_n_s``, which is then provisional (#83 review, S5). → (N·s,
    provisional)"""
    k = (team.get("freeze") or {}).get("knowledge")
    for path in sorted((Path(k) / "facts").glob("*.yaml")) if k else []:
        with contextlib.suppress(OSError, ValueError, yaml.YAMLError):
            for e in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("facts") or []:
                v = (e.get("values") or {}).get("n_s") if isinstance(e, dict) and e.get("id") == "PUSH-RATED" else None
                if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                    return float(v), False
    return float(team["twin"]["rated_n_s"]), True


async def push_tests(team: dict[str, Any], results: Path, timeout: float = 1800) -> dict[str, Any]:
    """push.py on the staged build in the twin's container, at the rated impulse (``rated_impulse``). → its summary
    (verdict PASS, FAIL or REFUSED as #81's twin server reads push.py's exit status, the counts, the twin version);
    BLOCKED, with no container started, when its parts of the scenario may not be mounted (checks.direct_mounts)."""
    spec, run = team["twin"], Path(results) / TWIN_RUN
    rated, provisional = rated_impulse(team)
    name = next((p.name for p in (run / "build-host").iterdir()), "librb1_fil.so")
    argv = [*spec["push"], "--lib", str(run / "build-host" / name), "--record", str(run / "candidate.json"),
            "--rated", repr(rated), "--out", str(run / "out")]
    runner = {**team["check_runner"], "image": spec.get("image") or team["check_runner"]["image"]}
    container = f"rb1-push-{uuid.uuid4().hex[:12]}"
    # what push.py reads of the scenario (checks.SCENARIO_PARTS "push") and the run's folder read-only, only the
    # round's results writable (as the checks, in-vehicle #107)
    mounts = checks.direct_mounts(spec["push"][-1], "twin/harness", "push",
                                  [(str(Path(results).parents[1]), False), (str(results), True)])
    if isinstance(mounts, str):  # no container: push.py loads the candidate's library in its own process
        summary = {"verdict": "BLOCKED", "why": f"没跑：{mounts}", "rated_n_s": rated, "rated_provisional": provisional,
                   "tests": 0, "passed": 0, "twin_version": None}
        resultfiles.write_text(Path(results) / "push-summary.json", json.dumps(summary, indent=1) + "\n")
        return summary
    cmd = checks.docker_command(runner, mounts, argv, workdir=str(run / "out"), name=container)
    resultfiles.write_text(Path(results) / "push.cmd", shlex.join(cmd) + "\n")
    rc, why = await checks._exec(cmd, Path(results) / "push.run.log", timeout, container, runner)
    verdict = {0: "PASS", 1: "FAIL", 3: "REFUSED"}.get(rc, "ERROR")
    rows = []
    with contextlib.suppress(OSError):
        for line in (resultfiles.read_text(run / "out" / "results.jsonl") or "").splitlines():
            with contextlib.suppress(ValueError):
                rows.append(json.loads(line))
    versions = {r.get("twin_version") for r in rows if r.get("twin_version")}
    summary = {"verdict": verdict, "why": why, "rated_n_s": rated, "rated_provisional": provisional, "tests": len(rows),
               "passed": sum(bool(r.get("pass")) for r in rows),
               "twin_version": versions.pop() if len(versions) == 1 else None}
    resultfiles.write_text(Path(results) / "push-summary.json", json.dumps(summary, indent=1) + "\n")
    return summary


def evidence_problems(results: Path, flashes: list[dict[str, Any]], plan: dict[str, Any] | None) -> list[str]:
    """What the app checks before it enables sign-off (D7), on the rerun's results: one source commit and both build
    digests from it, both SBOMs, every result with its tier, the twin version and its error, each flash with the image
    kept, and the manifest's build digest equal to build.json's controller image."""
    out, results = [], Path(results)
    b = build_result(results)
    if b["verdict"] != "PASS" or not b["controller"].get("sha256") or not b["twin_library"].get("sha256"):
        out.append("build.json 没有同一次提交的两个构建摘要（控制器镜像和孪生库）")
    commits = set()
    for p in sorted(results.glob("*.json")):
        d = _result(p, {}) or {}
        if isinstance(d, dict) and d.get("check"):
            if d.get("commit"):  # fidelity and twin record none: they judge the twin build given (as evidence_page.py)
                commits.add(d["commit"])
            if d.get("tier") is None and d.get("check") in ("unit", "fidelity", "twin"):
                out.append(f"{p.name} 没写证据等级")
    if len(commits) > 1:
        out.append(f"重跑的检查判的不是同一个提交（{len(commits)} 个）")
    for name in ("rb1_fw.spdx.json", BOOTLOADER_SBOM):
        if not resultfiles.is_plain(results / "artifacts" / name, results):
            out.append(f"没有 {name}")
    fid = _result(results / "fidelity.json", {}) or {}
    if not (fid.get("details") or {}).get("twin_version"):
        out.append("fidelity.json 没写孪生版本和误差（第 3B 项）")
    if not flashes:
        out.append("这次运行没有刷写记录")
    for f in flashes:
        if f.get("result") not in ("confirmed", "reverted") or not f.get("kept"):
            out.append(f"刷写 {f.get('id')} 没有记下保留的镜像和试运行结果")
    if plan and b["controller"].get("sha256") and plan.get("build_digest") != b["controller"]["sha256"]:
        out.append("清单的构建摘要和 build.json 的控制器镜像 SHA-256 不一样")
    return out
