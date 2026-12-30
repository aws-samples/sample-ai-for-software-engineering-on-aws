"""Servers mode against the real robot MCP server of #81 (``mcp/robot``), not a stand-in: the app's own stdio client
starts it on a bench made as ``mcp/robot/tests/support.py`` makes one (no board, no QEMU), takes the lease, asks for a
flash of the build server's signed image and reads the request until a person at the console (alice, through
``robotstate.decide`` as ``console.py`` does) refuses it; the lease is given back either way.

Needs the inputs of mcp/robot's tests (``RB1_KEY``, ``RB1_CANDIDATES``, and ``IMGTOOL`` or imgtool on PATH) and
``RB1_MCP_PYTHON``, a Python with the MCP SDK the server pins (``mcp==2.3.0``); skipped without them."""

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import robotkit
from teamkit import mod

servers = mod("servers")
ROBOT = robotkit.SCENARIO / "mcp" / "robot"
NEED = ("RB1_KEY", "RB1_CANDIDATES", "RB1_MCP_PYTHON")
pytestmark = pytest.mark.skipif(any(not os.environ.get(n) for n in NEED),
                                reason=f"set {', '.join(NEED)} (see this file's docstring)")

# the robot server from the sample's folder, as `python -m rb1robot --config … --role developer`
START = "import sys; sys.path.insert(0, sys.argv.pop(1)); from rb1robot.server import main; sys.exit(main())"
# the bench and the person at the console, in a process of their own (support.py puts bench/lib first on sys.path)
BENCH = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
import support
if sys.argv[2] == "setup":
    b = support.Bench()
    b.setUp()
    print(json.dumps({"config": str(b.config), "bench_state": str(b.bench_state), "state": str(b.state),
                      "holder": "agent (test)"}))
else:
    rid, verdict = sys.argv[3], sys.argv[4]
    r = support.rs.request(rid)
    support.rs.decide(rid, verdict, "alice (test)", "not this build", digest_prefix=r["digest"][:8])
'''


def bench(tmp: Path) -> dict:
    tmp.mkdir(mode=0o700)
    out = subprocess.run([sys.executable, "-c", BENCH, str(ROBOT / "tests"), "setup"], capture_output=True, text=True,
                         timeout=300, env={**os.environ, "RB1_TEST_TMP": str(tmp)})
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.splitlines()[-1])


def decide(b: dict, rid: str, verdict: str) -> None:
    out = subprocess.run([sys.executable, "-c", BENCH, str(ROBOT / "tests"), "decide", rid, verdict],
                         capture_output=True, text=True, timeout=60,
                         env={**os.environ, "RB1_BENCH_STATE": b["bench_state"]})
    assert out.returncode == 0, out.stderr[-2000:]


def pending(b: dict, timeout: float = 120) -> dict:
    """The request the gate put in front of the console, as the console reads it."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        for f in sorted((Path(b["bench_state"]) / "requests").glob("*.json")):
            return json.loads(f.read_text(encoding="utf-8"))
        time.sleep(0.2)
    raise AssertionError(f"no request at the console in {timeout} s")


def audit(b: dict) -> list:
    return [json.loads(x) for x in (Path(b["state"]) / "audit.jsonl").read_text().splitlines()]


def rig(tmp: Path) -> tuple:
    b = bench(tmp / "bench")
    words = {"robot": [os.environ["RB1_MCP_PYTHON"], "-c", START, str(ROBOT), "--config", b["config"], "--role",
                       "developer"]}
    for which in ("build", "twin"):  # read for their paths and timeouts only: no flash step starts them
        conf = tmp / f"{which}.toml"
        ws = f'workspace = "{tmp / "build-worktree"}"\n' if which == "build" else ""
        conf.write_text(f'[paths]\n{ws}state = "{tmp / (which + "-state")}"\n', encoding="utf-8")
        words[which] = [sys.executable, "-m", f"rb1{which}", "--config", str(conf)]
    team = {**robotkit.team(robotkit.scenario(tmp), tmp / "robot-bench"), "connectors": "servers", "servers": words}
    servers.check(team)
    root = tmp / "runs" / "r1"
    root.mkdir(parents=True)
    (root / "run.json").write_text(json.dumps({"bench": {"plan": {"sequence": 2}}}), encoding="utf-8")
    return b, team, root


def test_a_flash_through_the_real_robot_server_waits_at_the_console_and_gives_the_lease_back(tmp_path):
    b, team, root = rig(tmp_path)

    async def go():
        flash = asyncio.create_task(servers.physical(team, root, "flash", "flash 1"))
        req = await asyncio.to_thread(pending, b)
        await asyncio.to_thread(decide, b, req["id"], "refused")
        return req, await asyncio.wait_for(flash, 120)

    req, got = asyncio.run(go())
    assert got["kind"] == "refused" and got["entry"] is None, got
    assert req["action"] == "flash" and req["requested_by"] in servers.ours("r1", root / "repo")  # the board's run
    calls = [(a["tool"], a["args"], a["outcome"]) for a in audit(b) if a.get("tier")]
    assert calls[0] == ("lease", {"action": "acquire"}, "ok")
    assert ("request_flash", {"sequence": "2"}, "pending") in calls
    assert ("read_request", {"request_id": req["id"]}, "refused") in calls
    assert calls[-1] == ("lease", {"action": "release"}, "ok")
    counts = servers.tool_calls(root)
    assert counts["persistent-write"] == 1 and counts["test-move"] == 2 and counts["observe"] >= 1, counts
    assert counts["refused"] == 0
    assert [s["requesters"] for s in servers.sessions(root) if s["to"] is not None] == [["robot server (agent (test))"]]


def test_a_flash_the_server_refuses_is_held_and_the_lease_given_back(tmp_path):
    b, team, root = rig(tmp_path)
    (root / "run.json").write_text(json.dumps({"bench": {"plan": {"sequence": 99}}}), encoding="utf-8")
    got = asyncio.run(servers.physical(team, root, "flash", "flash 1"))
    assert got["kind"] == "refused" and "signed no image with sequence number 99" in got["why"], got
    calls = [(a["tool"], a["outcome"]) for a in audit(b) if a.get("tier")]
    assert calls == [("lease", "ok"), ("request_flash", "refused"), ("lease", "ok")]
    assert servers.tool_calls(root)["refused"] == 1
    # a test move: the server takes the app's arguments and the gate refuses it, as no board runs
    got = asyncio.run(servers.physical(team, root, "move", "move 1"))
    assert got["kind"] == "refused" and got["why"].endswith("refused: the gate refused: the board is not running"), got
    assert [(a["tool"], a["outcome"]) for a in audit(b) if a.get("tier")][-2:] == [("request_move", "refused"),
                                                                                  ("lease", "ok")]
    assert not list((Path(b["bench_state"]) / "requests").glob("*.json"))  # nothing at the console
