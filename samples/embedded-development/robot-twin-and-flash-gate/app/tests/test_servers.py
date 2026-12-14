"""Servers mode (D6) with stand-in ``build``, ``twin`` and ``robot`` MCP servers: one script that speaks MCP over
stdio as #81's servers do, keeps an audit log in a state folder of its own, and does what a test's spec says. No
Docker, no QEMU, no console: the robot stand-in answers ``read_request`` from the spec, as the person at the console
would decide."""

import asyncio
import json
import re
import sys
from pathlib import Path

import pytest

from teamkit import mod, sh
import robotkit

servers, gitwork, checks = mod("servers"), mod("gitwork"), mod("checks")

FAKE = r'''
import json, os, subprocess, sys, tomllib
which, cfg = sys.argv[1], tomllib.load(open(sys.argv[sys.argv.index("--config") + 1], "rb"))
P = cfg["paths"]
state = P["state"]
os.makedirs(state, exist_ok=True)
CLASS = {"workspace_status": "read-only", "run_check": "controlled-write", "sign": "sign",
         "run_push_tests": "read-only", "run_fidelity": "read-only", "lease": "controlled-write",
         "request_flash": "persistent-write", "request_move": "test-move", "read_request": "observe"}

def spec():
    return json.load(open(cfg["fake"]["spec"]))

def audit(**kw):
    with open(state + "/audit.jsonl", "a") as f:
        f.write(json.dumps(kw) + "\n")

def send(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()

def git(*a):
    return subprocess.run(["git", "-C", P["workspace"], *a], capture_output=True, text=True).stdout.strip()

class Refused(Exception):
    pass

def tool(name, args):
    sp = spec()
    if name in sp.get("exit", []):
        sys.exit(4)
    if name in sp.get("refuse", []):
        raise Refused(f"role 'developer' is not granted {name}")
    if name == "workspace_status":
        return {"outcome": "ok", "head": git("rev-parse", "HEAD"), "changes": git("status", "--porcelain").splitlines()}
    if name in ("run_check", "run_fidelity"):
        check = args.get("check", "fidelity")
        if check == "unit":  # tests first: unit.sh names each failing Unity test
            with open(state + "/unit-trees.log", "a") as f:
                f.write(json.dumps(sorted(os.listdir(P["workspace"] + "/tests"))) + "\n")
        v = sp.get(check, {})
        verdict = v.get("verdict", "PASS")
        commit = git("rev-parse", "HEAD") if which == "build" else None
        data = {"check": check, "verdict": verdict, "commit": v.get("commit", commit), "reasons": v.get("reasons", []),
                "tier": "simulation", "summary": f"{check}: {verdict}"}
        return {"outcome": "ok", "check": check, "verdict": verdict, "summary": "", "result": data}
    if name == "run_push_tests":
        return {"outcome": "ok", "tests": 3, "passed": 3}
    if name == "sign":
        return {"outcome": "ok", "sequence": 7, "commit": git("rev-parse", "HEAD"), "payload_sha256": "ab" * 32,
                "payload_size": 1024, "build_digest": "cd" * 32, "key_id": "ef" * 16}
    if name == "lease":
        return {"outcome": "ok", "action": args["action"]}
    if name in ("request_flash", "request_move"):
        if sp.get("gate_refuses"):
            return {"outcome": "refused", "result": sp["gate_refuses"]}
        return {"outcome": "pending", "request_id": "20261214T120000-" + name[8:] + "-ab12"}
    if name == "read_request":
        dec = sp.get("decision", "approved")
        if dec == "approved":
            return {"outcome": "done", "result": {"id": args["request_id"], "event": "flash", "result": "confirmed"}}
        return {"outcome": "refused", "detail": "refused (alice at the console): not this build"}
    raise Refused(f"no tool {name}")

for line in sys.stdin:
    msg = json.loads(line)
    rid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                                                       "serverInfo": {"name": which, "version": "0"}}})
    elif method == "tools/call":
        name, args = params["name"], params.get("arguments") or {}
        entry = {"tool": name, "class": CLASS.get(name), "args": args}
        audit(**entry, outcome="started")
        try:
            out = tool(name, args)
        except Refused as e:
            audit(**entry, outcome="refused", detail=str(e))
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": f"Error executing tool {name}: refused: {e}"}], "isError": True}})
            continue
        audit(**entry, outcome="ok")
        send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": json.dumps(out)}],
                                                       "structuredContent": {"result": out}}})
'''


class Rig:
    """A run's work tree, the three stand-in servers' configuration files and the team that names them."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        script = tmp / "fake_server.py"
        script.write_text(FAKE, encoding="utf-8")
        self.spec = tmp / "servers.json"
        self.set()
        self.workspace = tmp / "server" / "worktree"
        words = {}
        for which in servers.SERVERS:
            conf = tmp / f"{which}.toml"
            ws = f'workspace = "{self.workspace}"\n' if which == "build" else ""
            conf.write_text(f'[paths]\n{ws}state = "{tmp / (which + "-state")}"\n[fake]\nspec = "{self.spec}"\n',
                            encoding="utf-8")
            words[which] = [sys.executable, str(script), which, "--config", str(conf)]
        sample = robotkit.scenario(tmp)
        team = robotkit.team(sample, tmp / "robot-bench")
        self.team = {**team, "connectors": "servers", "servers": words}
        servers.check(self.team)
        self.wt, self.base = self._repo()
        self.root = self.wt.parents[1]

    def _repo(self):
        async def go():
            src = self.tmp / "src-tree"
            (src / "src").mkdir(parents=True)
            (src / "tests").mkdir()
            (src / "src" / "guard.c").write_text("int guard;\n", encoding="utf-8")
            (src / "tests" / "test_guard.c").write_text("void test_old(void) {\n}\n", encoding="utf-8")
            r = self.tmp / "runs" / "r1" / "repo"
            base = await gitwork.create_repo(src, r, "", "x", existing=True)
            wt = self.tmp / "runs" / "r1" / "wt" / "_run"
            await gitwork.add_worktree(r, wt, "team/r1/run", base)
            return wt, base
        return asyncio.run(go())

    def set(self, **spec) -> None:
        self.spec.write_text(json.dumps(spec), encoding="utf-8")

    def audit(self, which: str) -> list:
        log = self.tmp / f"{which}-state" / "audit.jsonl"
        return [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []

    def round(self, n=1, **kw):
        return asyncio.run(servers.run_tests(self.wt, self.team, head=self.base, results=self.root / "results" / str(n),
                                             **kw))


def test_the_team_file_switch():
    """``connectors`` direct (the default) or servers; ``servers`` names build, twin and robot, each with --config;
    servers mode needs checks and robot, and every check must belong to a server. No board_decides (D5)."""
    ok = {"connectors": "servers", "checks": [{"name": "build"}, {"name": "fidelity"}], "robot": {"x": 1},
          "servers": {k: ["python3", "-m", k, "--config", f"/{k}.toml"] for k in servers.SERVERS}}
    servers.check(ok)
    servers.check({"checks": []})  # direct by default, nothing else needed
    for bad, said in (({**ok, "connectors": "board"}, "connectors 只能是"),
                      ({**ok, "servers": {**ok["servers"], "bench": ["x", "--config", "y"]}}, "要写成 {build"),
                      ({**ok, "servers": {**ok["servers"], "twin": ["python3", "-m", "twin"]}}, "--config"),
                      ({**ok, "robot": None}, "servers、checks 和 robot"),
                      ({**ok, "checks": [{"name": "logdiff"}]}, "检查 logdiff 不归任何服务器")):
        with pytest.raises(ValueError, match=re.escape(said)):
            servers.check(bad)


def test_a_whole_round_through_the_servers(tmp_path):
    """The build checks on the build server (its work tree moved to the round's head first), fidelity and the push
    tests on the twin server; each server call is recorded beside the run and counted by permission class."""
    rig = Rig(tmp_path)
    rig.set(static={"verdict": "FAIL", "reasons": ["src/guard.c:1: MISRA 10.4"]})
    wall = rig.round()
    got = {r["name"]: r["verdict"] for r in wall["checks"]}
    assert got == {"build": "PASS", "static": "FAIL", "unit": "PASS", "size": "PASS", "trace": "PASS", "sbom": "PASS",
                   "fidelity": "PASS", "twin": "PASS"}
    assert wall["server_held"] == [] and wall["head"] == rig.base
    assert sh(rig.workspace, "rev-parse", "HEAD").strip() == rig.base
    results = rig.root / "results" / "1"
    assert json.loads((results / "static.json").read_text())["reasons"] == ["src/guard.c:1: MISRA 10.4"]
    assert json.loads((results / "push-summary.json").read_text())["tests"] == 3
    assert [a["tool"] for a in rig.audit("twin") if a["outcome"] == "ok"] == ["run_push_tests", "run_fidelity"]
    calls = servers.tool_calls(rig.root)
    assert calls["controlled-write"] == 7 and calls["read-only"] == 7 + 2 and calls["refused"] == 0
    assert {s["server"] for s in servers.sessions(rig.root)} == {"build", "twin"}


def test_twin_waits_for_fidelity_and_a_check_the_server_judged_on_another_commit_is_blocked(tmp_path):
    rig = Rig(tmp_path)
    rig.set(fidelity={"verdict": "FAIL", "reasons": ["the twin's error is above the plan's"]},
            build={"commit": "0" * 40})
    wall = rig.round()
    rows = {r["name"]: r for r in wall["checks"]}
    assert rows["fidelity"]["verdict"] == "FAIL"
    assert rows["twin"]["verdict"] == "BLOCKED" and rows["twin"]["reasons"] == ["没跑：fidelity 还没通过"]
    assert rows["build"]["verdict"] == "BLOCKED" and "判的是 000000000000" in rows["build"]["reasons"][0]
    assert wall["server_held"] == ["build"]  # the server's problem, not the check's: a person, 重试 asks again


def test_a_refusal_blocks_that_check_and_a_server_that_exits_blocks_the_rest_of_its_checks(tmp_path):
    rig = Rig(tmp_path)
    rig.set(refuse=["run_fidelity"])
    wall = rig.round()
    rows = {r["name"]: r for r in wall["checks"]}
    assert rows["fidelity"]["verdict"] == "BLOCKED" and "twin 服务器拒绝了" in rows["fidelity"]["reasons"][0]
    assert rows["build"]["verdict"] == "PASS" and wall["server_held"] == ["fidelity"]
    assert servers.tool_calls(rig.root)["refused"] == 1
    rig.set(exit=["run_check"])
    wall = rig.round(n=2)
    rows = {r["name"]: r for r in wall["checks"]}
    assert all(rows[n]["verdict"] == "BLOCKED" for n in ("build", "static", "unit", "size", "trace", "sbom"))
    assert rows["static"]["reasons"] == rows["build"]["reasons"]  # started once: the rest are not tried again
    assert rows["fidelity"]["verdict"] == "PASS"  # the twin server is another process
    assert all(c["owner"] is None for c in wall["cases"] if c["id"] in ("build", "static"))  # a person's


def test_a_round_the_servers_cannot_start_is_held_whole(tmp_path):
    rig = Rig(tmp_path)
    rig.workspace.mkdir(parents=True)
    sh(rig.workspace, "init", "-q")  # someone else's repository at the build server's work tree
    wall = rig.round()
    assert {r["verdict"] for r in wall["checks"]} == {"BLOCKED"} and len(wall["server_held"]) == 8
    assert "不是 app 建的 git 仓库" in wall["checks"][0]["reasons"][0]


def test_one_run_at_a_time(tmp_path):
    rig = Rig(tmp_path)
    st, runs = servers.setup(rig.team), tmp_path / "data" / "runs"
    servers.take(st, "r1", runs)
    (runs / "r1").mkdir(parents=True)
    (runs / "r1" / "run.json").write_text(json.dumps({"status": "running"}), encoding="utf-8")
    with pytest.raises(servers.Unavailable, match="正被运行 r1 用着"):
        servers.take(st, "r2", runs)
    (runs / "r1" / "run.json").write_text(json.dumps({"status": "failed", "bench": {"held": {"why": "x"}}}),
                                          encoding="utf-8")
    with pytest.raises(servers.Unavailable):  # failed and waiting for a person: still its
        servers.take(st, "r2", runs)
    (runs / "r1" / "run.json").write_text(json.dumps({"status": "done"}), encoding="utf-8")
    servers.take(st, "r2", runs)
    assert json.loads(st.holder.read_text())["run"] == "r2"


def test_tests_first_on_a_temporary_commit(tmp_path):
    """The tests of the head with the code of the base, as ``run_check unit`` on the build server; a new test the
    check does not name as failing did not fail first. The work tree goes back to the head afterwards."""
    rig = Rig(tmp_path)
    (rig.wt / "tests" / "test_guard.c").write_text(
        "void test_old(void) {\n}\nvoid test_recovery_limit(void) {\n  TEST_FAIL();\n}\n"
        "void test_fall_stop(void) {\n  TEST_FAIL();\n}\n", encoding="utf-8")
    (rig.wt / "src" / "guard.c").write_text("int guard = 1;\n", encoding="utf-8")
    sh(rig.wt, "commit", "-qam", "[tester] REQ-RB1-007 tests")
    head = sh(rig.wt, "rev-parse", "HEAD").strip()
    rig.set(unit={"verdict": "FAIL", "reasons": ["tests/test_guard.c:4:test_recovery_limit:FAIL"]})
    res = asyncio.run(servers.tests_first(rig.wt, rig.team, base=rig.base, head=head,
                                          results=rig.root / "results" / "tests-first" / "1"))
    assert res["tests"] == {"new": ["test_fall_stop", "test_recovery_limit"]}
    assert res["ok"] is False and res["failed"] == ["test_recovery_limit"]
    assert res["reasons"] == ["测试 test_fall_stop 在开工提交上没有跑（没有 RUN_TEST，或它的测试程序没编出来）"]
    assert sh(rig.workspace, "rev-parse", "HEAD").strip() == head
    assert sh(rig.workspace, "status", "--porcelain").strip() == ""


def test_a_flash_through_the_robot_server_waits_for_the_console_under_a_lease(tmp_path):
    rig = Rig(tmp_path)
    rig.root.mkdir(parents=True, exist_ok=True)
    (rig.root / "run.json").write_text(json.dumps({"bench": {"plan": {"sequence": 7}}}), encoding="utf-8")
    plan = asyncio.run(servers.physical(rig.team, rig.root, "plan", "plan 1"))
    assert plan["sequence"] == 7 and plan["payload_digest"] == "ab" * 32
    assert plan["signed_with"].startswith("build 服务器的签名步骤")
    got = asyncio.run(servers.physical(rig.team, rig.root, "flash", "flash 1"))
    assert got["kind"] == "ok" and got["entry"]["result"] == "confirmed"
    tools = [(a["tool"], a["args"]) for a in rig.audit("robot") if a["outcome"] == "ok"]
    assert tools[0] == ("lease", {"action": "acquire"}) and tools[-1] == ("lease", {"action": "release"})
    assert ("request_flash", {"sequence": "7"}) in tools
    assert servers.ours("r1", rig.root / "repo") == {"rb1-team r1", "robot server (agent)"}
    rig.set(decision="refused")
    got = asyncio.run(servers.physical(rig.team, rig.root, "move", "move 1"))
    assert got["kind"] == "refused" and "not this build" in got["why"]
    assert [a["tool"] for a in rig.audit("robot") if a["outcome"] == "ok"][-1] == "lease"  # given back
    rig.set(gate_refuses="the robot is not on its stand")
    got = asyncio.run(servers.physical(rig.team, rig.root, "flash", "flash 2"))
    assert got == {"kind": "refused", "why": "the robot is not on its stand", "entry": None}
    rig.set(exit=["request_flash"])
    got = asyncio.run(servers.physical(rig.team, rig.root, "flash", "flash 3"))
    assert got["kind"] == "failed" and got["why"].startswith("robot 服务器：")
