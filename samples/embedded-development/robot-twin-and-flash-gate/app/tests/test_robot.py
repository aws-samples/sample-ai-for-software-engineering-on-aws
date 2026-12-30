"""Direct mode's robot (D4 steps 11–15, D5, D6): the app asks gate.py for the flash and the test move and a person
approves each at the operator console; the board shows the console command and approves nothing; the bench state is
only read; the bootloader's files go to sbom.sh with the SHA-256 their record gives; the twin's build is staged as
#81's twin server stages it; and before sign-off the app reruns every check and checks the evidence."""

import asyncio
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import pytest

from http_fakes import AppRoute, FakeWeb, call
from robotkit import SCENARIO, Checks, fake_docker, make_run, open_values, scenario, set_open_values, team
from teamkit import FakeManager, act, finish, mod
from test_freeze import routes_for

robot, board, handlers, checks_mod, team_mod = mod("robot"), mod("board"), mod("handlers"), mod("checks"), mod("team")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def bench_state(d: Path, rid: str) -> None:
    """A bench state directory as #76's robotstate.py writes it: a flash request of run *rid* waiting at the console."""
    (d / "requests").mkdir(parents=True)
    (d / "decisions").mkdir()
    (d / "robot.json").write_text(json.dumps({"voltage_v": 8.0, "on_stand": True, "person_present": True,
                                              "motion_switch": False, "image": {"sequence": 1, "confirmed": True}}))
    (d / "target.json").write_text(json.dumps({"state": "known", "why": "booted"}))
    (d / "lease.json").write_text(json.dumps({"holder": f"rb1-team {rid}", "token": "secret-token", "expires": 9e9}))
    req = {"id": "20261214T102500-flash-3fa1", "action": "flash", "tier": "persistent write", "what": "Flash the controller",
           "digest": "c0ffee" + "0" * 58, "detail": {}, "requested_at": "2026-12-14T10:25:00Z", "expires": 9e9,
           "timeout_s": 300, "requested_by": f"rb1-team {rid}"}
    (d / "requests" / f"{req['id']}.json").write_text(json.dumps(req))
    (d / "actions.jsonl").write_text(json.dumps({"at": "2026-12-14T10:25:00Z", "event": "request", **req}) + "\n")


def test_the_bench_is_read_never_written_and_each_request_comes_with_its_console_command(tmp_path):
    sample = scenario(tmp_path)
    t = team(sample, tmp_path / "bench")
    bench_state(tmp_path / "bench" / "state", "r1")
    before = {p: p.read_bytes() for p in (tmp_path / "bench" / "state").rglob("*") if p.is_file()}
    st = robot.read_state(t["robot"])
    assert st["present"] and st["target"]["state"] == "known" and st["lease"]["holder"] == "rb1-team r1"
    assert "token" not in json.dumps(st["lease"])  # the lease's token is the holder's, never shown
    (req,) = st["pending"]
    assert req["command"].endswith("console.py approve 20261214T102500-flash-3fa1 --digest c0ffee000000")
    assert f"RB1_BENCH_STATE={tmp_path / 'bench' / 'state'}" in req["command"]
    assert {p: p.read_bytes() for p in (tmp_path / "bench" / "state").rglob("*") if p.is_file()} == before
    assert robot.next_sequence(t["robot"]) == 2
    assert [e["event"] for e in robot.actions_of(t["robot"], "r1")] == ["request"]
    assert robot.actions_of(t["robot"], "r2") == []


def test_the_board_has_no_route_that_decides_a_robot_request():
    routes = handlers.build_routes(object(), AppRoute, web=FakeWeb, is_owner=lambda r: True)
    paths = {(r.method, r.path) for r in routes}
    assert not any("decide" in p or p.startswith("/bench") for _, p in paths), sorted(paths)
    assert not any(p.endswith("/finding") for _, p in paths)
    assert "def decide" not in Path(robot.__file__).read_text()  # nothing in the app's robot module approves


def test_the_bootloader_goes_to_sbom_with_the_sha256_its_record_gives(tmp_path, monkeypatch):
    sample = scenario(tmp_path)
    t = team(sample, tmp_path / "bench")
    boot = tmp_path / "bench" / "mcuboot"
    boot.mkdir(parents=True)
    files = {n: n.encode() * 3 for n in robot.BOOTLOADER_FILES}
    for n, b in files.items():
        (boot / n).write_bytes(b)
    (boot / robot.BOOTLOADER_RECORD).write_text(json.dumps({"files": {n: sha(b) for n, b in files.items()}}))
    results = tmp_path / "runs" / "r1" / "results" / "1"
    results.mkdir(parents=True)
    ran = []

    async def fake_exec(cmd, log, timeout, name, runner=None):
        ran.append(cmd)
        out = Path(cmd[cmd.index("--out") + 1])
        out.write_text("{}")
        return 0, ""
    monkeypatch.setattr(checks_mod, "_exec", fake_exec)
    why = asyncio.run(robot.hand_over_bootloader(t["robot"], t, results, sample / "reference-project", "a" * 40))
    assert why == ""
    for n, b in files.items():
        assert (results / "artifacts" / n).read_bytes() == b
    assert (results / "artifacts" / robot.BOOTLOADER_SBOM).is_file()
    assert "make-sbom.py" in " ".join(ran[0]) and "--image" in ran[0] and "rb1-build" in ran[0]
    (boot / "bootloader.map").write_bytes(b"another map")  # not the one the record names
    why = asyncio.run(robot.hand_over_bootloader(t["robot"], t, results, sample / "reference-project", "a" * 40))
    assert "bootloader.map" in why


def test_the_bootloader_and_push_containers_write_only_the_rounds_results_and_no_link_left_there(tmp_path, monkeypatch):
    """As in-vehicle #107: the run's folder is read-only to the containers the app starts for a round, only that
    round's results are writable, and the app writes no file through a link a container left in them."""
    sample = scenario(tmp_path)
    t = team(sample, tmp_path / "bench")
    boot = tmp_path / "bench" / "mcuboot"
    boot.mkdir(parents=True)
    files = {n: n.encode() * 3 for n in robot.BOOTLOADER_FILES}
    for n, b in files.items():
        (boot / n).write_bytes(b)
    (boot / robot.BOOTLOADER_RECORD).write_text(json.dumps({"files": {n: sha(b) for n, b in files.items()}}))
    root = tmp_path / "runs" / "r1"
    results = root / "results" / "1"
    (results / "artifacts").mkdir(parents=True)
    lib = b"\x7fELF twin library"
    (results / "artifacts" / "librb1_fil.so").write_bytes(lib)
    (results / "build.json").write_text(json.dumps({"check": "build", "verdict": "PASS", "commit": "c" * 40, "local": False,
                                                    "details": {"artifacts": {"twin_library": {
                                                        "path": "librb1_fil.so", "sha256": sha(lib)}}}}))
    outside, away = tmp_path / "outside", tmp_path / "away"
    outside.write_text("untouched\n")
    away.mkdir()
    for name in (f"artifacts/{robot.BOOTLOADER_FILES[0]}", f"artifacts/{robot.BOOTLOADER_RECORD}", "push.cmd",
                 "push-summary.json"):
        (results / name).symlink_to(outside)
    (results / robot.TWIN_RUN).symlink_to(away)
    ran = []

    async def fake_exec(cmd, log, timeout, name, runner=None):
        ran.append(" ".join(cmd) + " ")
        if "--image" in cmd:
            Path(cmd[cmd.index("--out") + 1]).write_text("{}")
        return 0, ""
    monkeypatch.setattr(checks_mod, "_exec", fake_exec)
    assert asyncio.run(robot.hand_over_bootloader(t["robot"], t, results, sample / "reference-project", "a" * 40)) == ""
    assert robot.stage_twin(results) == ""
    assert asyncio.run(robot.push_tests(t, results))["verdict"] == "PASS"
    assert outside.read_text() == "untouched\n" and os.listdir(away) == []
    assert not [p for p in results.rglob("*") if p.is_symlink()]
    assert (results / "artifacts" / robot.BOOTLOADER_FILES[0]).read_bytes() == files[robot.BOOTLOADER_FILES[0]]
    assert len(ran) == 2
    for line in ran:
        assert f"-v {root}:{root}:ro " in line and f"-v {results}:{results} " in line, line
        assert f"-v {root}:{root} " not in line, line


def test_the_twin_build_is_staged_from_the_library_build_sh_recorded(tmp_path):
    results = tmp_path / "results"
    (results / "artifacts").mkdir(parents=True)
    lib = b"\x7fELF twin library"
    (results / "artifacts" / "librb1_fil.so").write_bytes(lib)
    build = {"check": "build", "verdict": "PASS", "commit": "c" * 40, "local": False,
             "details": {"artifacts": {"twin_library": {"path": "librb1_fil.so", "sha256": sha(lib)},
                                       "controller_image": {"path": "rb1_fw.bin", "sha256": sha(b"fw")}}}}
    (results / "build.json").write_text(json.dumps(build))
    assert robot.stage_twin(results) == ""
    run = results / robot.TWIN_RUN
    assert (run / "build-host" / "librb1_fil.so").read_bytes() == lib
    rec = json.loads((run / "candidate.json").read_text())
    assert rec["sha256"] == {"build-host/librb1_fil.so": sha(lib)} and rec["commit"] == "c" * 40
    (results / "artifacts" / "librb1_fil.so").write_bytes(b"swapped")
    assert "不是 build.sh 记下的孪生库" in robot.stage_twin(results)


def test_a_flash_plan_signs_only_the_image_build_sh_recorded(tmp_path):
    results = tmp_path / "results"
    (results / "artifacts").mkdir(parents=True)
    (results / "artifacts" / "rb1_fw.bin").write_bytes(b"firmware")
    (results / "build.json").write_text(json.dumps({"verdict": "PASS", "commit": "c" * 40, "local": False,
        "details": {"artifacts": {"controller_image": {"sha256": sha(b"another firmware")}}}}))
    cfg = {"python": "/nonexistent/python", "gate": str(tmp_path / "bench/lib/gate.py"), "key": "k", "state": "s",
           "flash": "f", "bootloader": "b", "manifest_key": "m", "console": "c"}
    got = asyncio.run(robot.flash_plan(cfg, results, tmp_path / "signed", 2, tmp_path / "plan.log"))
    assert "不是 build.sh 记下的那个镜像" in got["error"]
    (results / "build.json").write_text(json.dumps({"verdict": "BLOCKED", "commit": "c" * 40, "local": False}))
    assert "没有可签的镜像" in asyncio.run(robot.flash_plan(cfg, results, tmp_path / "signed", 2, tmp_path / "plan.log"))["error"]


def run_to_review(tmp_path, monkeypatch, verdicts=None, tests=None):
    """A run of the rb1 team through the freeze, the start gate, tests first and the developer, its checks as
    *verdicts* say (or *tests*), to the reviewer's DONE. Its check runner is a stand-in docker (robotkit.fake_docker):
    the evidence page generator after the rerun runs on the host."""
    sample = scenario(tmp_path)
    set_open_values(sample)  # the person set what was still to be set before the freeze
    t = team(sample, tmp_path / "bench")
    bench_state(tmp_path / "bench" / "state", "r1214test")
    fake_docker(tmp_path / "docker", monkeypatch)
    tests = tests or Checks(verdicts)
    mgr = FakeManager()
    run = make_run(tmp_path, mgr, tests, team_=t)

    async def first(run_wt, team_, *, base, head, results, **kw):
        return {"ok": True, "reasons": [], "tests": {"new": ["test_recovery_limit"]}, "results": str(results), "base": base, "head": head}
    monkeypatch.setattr(team_mod.checks, "tests_first", first)

    async def ticks(n=3):
        for _ in range(n):
            await run.tick()
            await asyncio.sleep(0)

    async def go():
        await run.tick()
        a = mgr.by_role("analyst")
        act(a, {"docs/aidlc/change-review.md": "# 复核\n"}, msg="[analyst] REQ-RB1-007 review")
        finish(a, "复核")
        await ticks()
        shown = {f["name"]: f["sha256"] for f in run.freeze_now()["files"]}
        assert await run.gate("analyst", "approve", by="alice", files=shown)
        await ticks()
        d = mgr.by_role("designer")
        act(d, {"docs/aidlc/design.md": "# 设计\n", "docs/aidlc/work-split.json": json.dumps({"roles": {"developer": ["src/guard.*"]}}),
                "docs/aidlc/plan.json": "{}"}, msg="[designer] REQ-RB1-007 design")
        finish(d, "设计")
        await ticks()
        assert await run.gate("designer", "approve")
        await ticks()
        tester = mgr.by_role("tester")
        act(tester, {"tests/test_guard.c": (sample / "reference-project/tests/test_guard.c").read_text() + "\nvoid test_recovery_limit(void) {}\n"},
            msg="[tester] REQ-RB1-007 tests")
        finish(tester, "测试")
        await ticks(4)
        dev = mgr.by_role("developer")
        act(dev, {"src/guard.c": (sample / "reference-project/src/guard.c").read_text() + "\n/* recovery limit */\n"},
            msg="[developer] REQ-RB1-007 guard")
        finish(dev, "改好了")
        await ticks(4)
        rev = mgr.by_role("reviewer")
        finish(rev, "可以交付")
        await ticks(2)
    asyncio.run(go())
    return run, tests, ticks


def to_the_end(run):
    """Ticks the run until it ends, in one loop: the evidence page generator after the rerun is a real process the
    rerun waits on (robotkit.fake_docker runs it on the host)."""
    async def go():
        for _ in range(400):
            await run.tick()
            await asyncio.sleep(0.02)
            if run.ended:
                return
    asyncio.run(go())
    assert run.ended, (run.s["status"], [e.get("code") for e in list(run.events)[-5:]])


def test_a_run_flashes_through_gate_py_and_the_console_decides_then_reruns_and_holds_on_the_evidence(tmp_path, monkeypatch):
    asked = []

    async def plan(cfg, results, out, sequence, log):
        return {"sequence": sequence, "image": str(out / "i.bin"), "manifest": str(out / "m.json"), "commit": "c" * 40,
                "payload_digest": "c0ffee" + "0" * 58, "payload_size": 262144, "build_digest": "b" * 64,
                "signed_with": robot.SIGNED_BY_TEST_KEY, "results": str(results)}

    async def gate(cfg, args, log, rid, *, timeout=60, twin_version="", lease=""):
        asked.append((args[0], args, rid, timeout, lease))
        if args[0] == "state":  # the run's lease, still its own with time left
            return 0, json.dumps({"lease": {"holder": f"rb1-team {rid}", "expires": time.time() + 900}}), ""
        if args[0] == "lease":
            return 0, json.dumps({"holder": f"rb1-team {rid}", "token": "t0k3n-fake"}), ""
        if args[0] == "flash":  # a person approved at the console; the gate flashed and the trial start confirmed
            return 0, json.dumps({"id": "20261214T102500-flash-3fa1", "result": "confirmed", "kept": {"sequence": 2}}), ""
        return 0, json.dumps({"id": "20261214T103100-move-0b1c", "result": "done"}), ""
    monkeypatch.setattr(robot, "flash_plan", plan)
    monkeypatch.setattr(robot, "gate", gate)
    run, tests, ticks = run_to_review(tmp_path, monkeypatch)
    to_the_end(run)
    steps = [a[0] for a in asked]
    assert steps == ["lease", "flash", "state", "move", "lease"], steps
    flash = next(a for a in asked if a[0] == "flash")
    assert flash[1][1:4] == [str(Path(run.s["bench"]["plan"]["manifest"])), run.s["bench"]["plan"]["image"], "--results"]
    assert flash[2] == run.rid and flash[3] == robot.ACTION_TIMEOUT_S
    # #88: no --lease on gate.py's command line; the token goes in RB1_LEASE (robot.gate's lease=)
    assert all("--lease" not in a[1] and "t0k3n-fake" not in a[1] for a in asked), asked
    assert [a[4] for a in asked] == ["", "t0k3n-fake", "", "t0k3n-fake", "t0k3n-fake"]
    assert asked[-1][1] == ["lease", "release"]  # the run ended on a hold: no robot step comes next
    assert run.s["bench"]["lease"] is None
    assert run.s["bench"]["flash"]["result"] == "confirmed"
    # the rerun: every check again in results/rerun, and the evidence is checked before sign-off is enabled
    assert any(c["results"].endswith("results/rerun") for c in tests.calls)
    rel = run.s["rerun"]["release"]
    # the stand-in checks record no build digests: the generator writes its page, and the app's own check holds
    assert rel["verdict"] == "BLOCKED" and any("没有同一次提交的两个构建摘要" in r for r in rel["reasons"]), rel
    assert run.s["rerun"]["evidence"] and not any("没有证据页" in r for r in rel["reasons"])
    assert run.s["status"] == "failed" and run.sign_block()
    view = board.bench_view(run)
    assert view["board_decides"] is False and view["plan"]["signed_with"] == robot.SIGNED_BY_TEST_KEY
    assert view["state"]["pending"][0]["command"].endswith("--digest c0ffee000000")


FAKE_GATE = r'''
import json, os, sys, time
args = sys.argv[1:]
with open(sys.argv[0] + ".argv", "a") as f:
    f.write(json.dumps(args) + "\n")
with open(sys.argv[0] + ".lease", "a") as f:
    f.write(json.dumps(os.environ.get("RB1_LEASE")) + "\n")
if "--lease" in args:  # as the real gate.py since #88: the token comes from RB1_LEASE, the option does not exist
    sys.stderr.write("gate.py: error: unrecognized arguments: --lease\n")
    sys.exit(2)
if args[0] == "state":  # the run's lease, still its own with time left
    print(json.dumps({"lease": {"holder": os.environ["RB1_REQUESTER"], "expires": time.time() + 900}}, indent=1))
elif args[0] == "lease":
    print(json.dumps({"holder": "rb1-team", "token": "t0k3n-fake"}))
elif "--submit" in args:  # #88's submit mode: the request only, nothing decided yet
    print(json.dumps({"id": "req-" + args[0], "event": "request", "action": args[0]}))
elif args[0] == "flash":  # blocking: a person decided at the console, the gate flashed, the trial start confirmed
    print(json.dumps({"id": "req-flash", "result": "confirmed", "kept": {"sequence": 2}}, indent=1))
else:
    print(json.dumps({"id": "req-move", "result": "done"}, indent=1))
'''


def test_the_app_waits_on_gate_py_and_reads_the_entry_it_returns_once_decided(tmp_path, monkeypatch):
    """#88: gate.py flash and move block until a person decided at the console and print that entry; --submit returns
    once the request is made. The app relies on the blocking form: it never passes --submit, and takes the decided
    entry from gate.py's own output (a real subprocess here, through robot.gate)."""
    fake = tmp_path / "gate.py"
    fake.write_text(FAKE_GATE, encoding="utf-8")
    real = robot.gate

    async def plan(cfg, results, out, sequence, log):
        return {"sequence": sequence, "image": "i", "manifest": "m", "commit": "c", "payload_digest": "p" * 64,
                "payload_size": 1, "build_digest": "b" * 64, "signed_with": robot.SIGNED_BY_TEST_KEY, "results": str(results)}

    async def gate(cfg, args, log, rid, **kw):
        return await real({**cfg, "python": sys.executable, "gate": str(fake)}, args, log, rid, **kw)
    monkeypatch.setattr(robot, "flash_plan", plan)
    monkeypatch.setattr(robot, "gate", gate)
    step, ready = team_mod.TeamRun._bench_step, []

    async def bench_step(self, mgr):
        if ready:
            await step(self, mgr)
    monkeypatch.setattr(team_mod.TeamRun, "_bench_step", bench_step)
    run, tests, ticks = run_to_review(tmp_path, monkeypatch)
    ready.append(True)  # the robot steps start in the loop below, not in run_to_review's

    async def drive():  # one loop throughout: each gate.py is a real process the bench step waits on
        for _ in range(400):
            await run.tick()
            await asyncio.sleep(0.02)
            if run.ended or (run.s.get("bench") or {}).get("move"):
                return
    asyncio.run(drive())
    assert (tmp_path / "gate.py.argv").is_file(), (run.s["status"], [e.get("code") for e in list(run.events)[-4:]])
    argv = [json.loads(line) for line in (tmp_path / "gate.py.argv").read_text(encoding="utf-8").splitlines()]
    assert [a[0] for a in argv] == ["lease", "flash", "state", "move"], argv
    assert not any("--submit" in a for a in argv)
    leases = [json.loads(line) for line in (tmp_path / "gate.py.lease").read_text(encoding="utf-8").splitlines()]
    assert leases == [None, "t0k3n-fake", None, "t0k3n-fake"]  # the token in RB1_LEASE, off argv
    assert not any("t0k3n-fake" in a for a in argv)
    b = run.s["bench"]
    assert b["flash"]["result"] == "confirmed" and b["move"]["result"] == "done"
    assert [(a["action"], a["outcome"], a.get("request")) for a in b["actions"]] == [
        ("flash", "ok", "req-flash"), ("move", "ok", "req-move")]


REAL_GATE = SCENARIO / "bench" / "lib" / "gate.py"
ROBOT_GATE = robot.gate  # before a test replaces it
LEASE_REFUSED = ("holds the lease", "hold the lease", "leased to")  # the gate's refusals at its lease check


def real_gate(cfg, state, args, log, **kw):
    """robot.gate on the real bench/lib/gate.py, with *state* as RB1_BENCH_STATE: no board and no QEMU are needed for
    what the gate refuses at its lease check."""
    cfg = {**cfg, "python": sys.executable, "gate": str(REAL_GATE), "state": str(state)}
    return asyncio.run(ROBOT_GATE(cfg, args, log, "r1", **kw))


def apps_gate_commands(tmp_path, monkeypatch):
    """A run in direct mode to its test move, and the gate.py commands it made: [(args, robot.gate's keyword
    arguments)] of the lease, the flash and the move. Each is answered as after a person's approval."""
    calls = []

    async def plan(cfg, results, out, sequence, log):
        return {"sequence": sequence, "image": str(out / "i.bin"), "manifest": str(out / "m.json"), "commit": "c",
                "payload_digest": "p" * 64, "payload_size": 1, "build_digest": "b" * 64,
                "signed_with": robot.SIGNED_BY_TEST_KEY, "results": str(results)}

    async def gate(cfg, args, log, rid, **kw):
        calls.append((list(args), kw))
        if args[0] == "state":
            return 0, json.dumps({"lease": {"holder": f"rb1-team {rid}", "expires": time.time() + 900}}), ""
        if args[0] == "lease":
            return 0, json.dumps({"holder": f"rb1-team {rid}", "token": "t0k3n-fake"}), ""
        if args[0] == "flash":
            return 0, json.dumps({"id": "req-flash", "result": "confirmed", "kept": {"sequence": 2}}), ""
        return 0, json.dumps({"id": "req-move", "result": "done"}), ""
    monkeypatch.setattr(robot, "flash_plan", plan)
    monkeypatch.setattr(robot, "gate", gate)
    run, tests, ticks = run_to_review(tmp_path, monkeypatch)
    to_the_end(run)
    assert [a[0] for a, _ in calls] == ["lease", "flash", "state", "move", "lease"], calls
    return run.team["robot"], [c for c in calls if c[0][0] in ("flash", "move")]


def test_the_apps_flash_and_move_are_commands_the_real_gate_py_takes(tmp_path, monkeypatch):
    """#88 (f0a1bf7): gate.py has no --lease option (argparse exits 2) and reads the token from RB1_LEASE. The app's
    own flash and move, run on the real gate.py without the lease or with another session's, get the gate's own
    refusal at its lease check (exit 1), not argparse's."""
    cfg, calls = apps_gate_commands(tmp_path, monkeypatch)
    log = tmp_path / "gate.log"
    none, other = tmp_path / "no-lease", tmp_path / "other-lease"
    none.mkdir()
    other.mkdir()
    rc, out, err = real_gate(cfg, other, ["lease", "acquire", "alice"], log)
    assert rc == 0 and robot.parse_entry(out)["holder"] == "alice", err
    for args, kw in calls:
        for state, refusal in ((none, "no session holds the lease"), (other, "leased to alice, not to this session")):
            rc, out, err = real_gate(cfg, state, args, log, **kw)
            assert rc != 2 and "unrecognized arguments" not in err, (args[0], rc, err)
            assert rc == 1 and err.startswith("refused: ") and refusal in err, (args[0], rc, err)


def test_power_and_lease_release_take_the_token_from_rb1_lease_and_the_log_never_shows_it(tmp_path):
    """The lease's token reaches the real gate.py in RB1_LEASE (robot.gate's lease=) for each command that takes it:
    the gate refuses a missing or another session's lease, and goes past its lease check with the right one. The
    token is in neither the gate's log the app writes nor what robot.gate returns as the error."""
    cfg = team(scenario(tmp_path), tmp_path / "bench")["robot"]
    log = tmp_path / "gate.log"
    none, other, held = tmp_path / "no-lease", tmp_path / "other-lease", tmp_path / "held"
    for d in (none, other, held):
        d.mkdir()
    assert real_gate(cfg, other, ["lease", "acquire", "alice"], log)[0] == 0
    refusals = {"power": ("no session holds the lease", "leased to alice, not to this session"),
                "lease": ("this session does not hold the lease", "this session does not hold the lease")}
    for args in (["power", "off"], ["lease", "release"]):
        for state, refusal in zip((none, other), refusals[args[0]]):
            rc, out, err = real_gate(cfg, state, args, log, lease="not-the-token")
            assert rc == 1 and err.startswith("refused: ") and refusal in err, (args, rc, err)
    rc, out, err = real_gate(cfg, held, ["lease", "acquire", "rb1-team r1"], log)  # as _robot_action asks for it
    token = (robot.parse_entry(out) or {}).get("token")
    assert rc == 0 and token, err
    flash = Path(cfg["flash"])
    flash.parent.mkdir(parents=True, exist_ok=True)
    flash.write_bytes(b"\xff" * 16)
    rc, out, err = real_gate(cfg, held, ["flash", str(tmp_path / "m.json"), str(tmp_path / "i.bin"), "--results",
                                         str(tmp_path)], log, lease=token)
    assert rc == 1 and "manifest" in err and not any(w in err for w in LEASE_REFUSED), err  # past the lease check
    rc, out, err = real_gate(cfg, held, ["power", "off"], log, lease=token)
    assert rc != 2 and not any(w in err for w in LEASE_REFUSED), (rc, err)
    rc, out, err = real_gate(cfg, held, ["lease", "release"], log, lease=token)
    assert rc == 0 and not (held / "lease.json").exists(), err
    text = log.read_text(encoding="utf-8")
    assert "$ gate.py lease release" in text and token not in text and "not-the-token" not in text


def direct_run(tmp_path, monkeypatch, lease_s):
    """A run in direct mode whose robot.gate is the real bench/lib/gate.py on a bench state of the test's, its leases
    *lease_s* seconds long (RB1_LEASE_S), and its bench at the flash: the plan's manifest does not exist, so a flash
    that gets past the gate's lease check is refused on the manifest. → (run, its bench, the gate's state folder)."""
    t = team(scenario(tmp_path), tmp_path / "bench")
    state = Path(t["robot"]["state"])
    state.mkdir(parents=True)
    Path(t["robot"]["flash"]).write_bytes(b"\xff" * 16)
    env = robot.gate_env
    monkeypatch.setattr(robot, "gate_env", lambda *a, **kw: {**env(*a, **kw), "RB1_LEASE_S": str(lease_s)})

    async def gate(cfg, args, log, rid, **kw):
        return await ROBOT_GATE({**cfg, "python": sys.executable, "gate": str(REAL_GATE)}, args, log, rid, **kw)
    monkeypatch.setattr(robot, "gate", gate)
    run = make_run(tmp_path, FakeManager(), Checks(), team_=t)
    run.s["bench"] = {"head": "h", "n": 1, "step": "flash", "running": None, "held": None, "actions": [],
                      "results": str(tmp_path), "plan": {"manifest": str(tmp_path / "m.json"),
                                                         "image": str(tmp_path / "i.bin")},
                      "flash": None, "move": None, "lease": None}
    return run, run.s["bench"], state


def past_the_lease_check(res):
    return res["kind"] == "refused" and not any(w in res["why"] for w in LEASE_REFUSED)


def acquire(state, holder="alice"):
    """A lease taken on the real gate.py by someone else (a person at the bench): its lease.json."""
    cfg = {"python": sys.executable, "gate": str(REAL_GATE), "state": str(state)}
    rc, out, err = asyncio.run(ROBOT_GATE({**cfg, "flash": "f", "bootloader": "b", "manifest_key": "k"},
                                          ["lease", "acquire", holder], state.parent / "alice.log", "r1"))
    assert rc == 0, err
    return json.loads((state / "lease.json").read_text())


def test_a_lease_that_expired_between_rounds_is_taken_again_before_the_next_flash_and_move(tmp_path, monkeypatch):
    """The gate's lease lasts RB1_LEASE_S and has no renewal: the run's lease of an earlier round can have expired
    (a repair round of more than 15 minutes). Before each flash and move the app reads gate.py state and takes the
    lease again; the step gets past the gate's lease check."""
    run, b, state = direct_run(tmp_path, monkeypatch, lease_s=2)
    log = tmp_path / "bench.log"
    first = asyncio.run(run._robot_action(b, "flash", log))
    assert past_the_lease_check(first) and "manifest" in first["why"], first
    token = b["lease"]
    time.sleep(2.2)
    second = asyncio.run(run._robot_action(b, "flash", log))
    assert past_the_lease_check(second) and "manifest" in second["why"], second
    assert b["lease"] and b["lease"] != token
    time.sleep(2.2)
    move = asyncio.run(run._robot_action(b, "move", log))
    assert past_the_lease_check(move), move
    assert json.loads((state / "lease.json").read_text())["holder"] == f"rb1-team {run.rid}"
    assert b["lease"] not in log.read_text(encoding="utf-8")


def test_a_lease_about_to_expire_is_given_back_and_taken_again_and_a_live_one_is_kept(tmp_path, monkeypatch):
    """The gate checks the lease again when the person's approval comes (up to RB1_APPROVAL_TIMEOUT_S later): the run's
    own lease with less than robot.LEASE_MARGIN_S left is given back and taken again; one with more is kept."""
    run, b, state = direct_run(tmp_path, monkeypatch, lease_s=robot.LEASE_MARGIN_S - 60)
    log = tmp_path / "bench.log"
    assert past_the_lease_check(asyncio.run(run._robot_action(b, "flash", log)))
    token = b["lease"]
    assert past_the_lease_check(asyncio.run(run._robot_action(b, "flash", log)))
    assert b["lease"] and b["lease"] != token
    run, b, state = direct_run(tmp_path / "long", monkeypatch, lease_s=robot.LEASE_MARGIN_S + 600)
    assert past_the_lease_check(asyncio.run(run._robot_action(b, "flash", log)))
    token = b["lease"]
    assert past_the_lease_check(asyncio.run(run._robot_action(b, "move", log)))
    assert b["lease"] == token


def test_a_lease_someone_else_took_after_the_runs_expired_holds_the_step_and_is_not_given_back(tmp_path, monkeypatch):
    run, b, state = direct_run(tmp_path, monkeypatch, lease_s=2)
    log = tmp_path / "bench.log"
    assert past_the_lease_check(asyncio.run(run._robot_action(b, "flash", log)))
    stale = b["lease"]
    time.sleep(2.2)
    theirs = acquire(state)
    res = asyncio.run(run._robot_action(b, "flash", log))
    assert res["kind"] == "refused" and "alice" in res["why"], res
    b["lease"] = stale  # as if the run still had its token: giving it back cannot take alice's lease
    asyncio.run(run.release_lease())
    assert json.loads((state / "lease.json").read_text()) == theirs
    assert b["lease"] is None  # the gate's refusal: no longer the run's lease, nothing to give back
    assert not any(e.get("code") == "bench.lease_kept" for e in run.events)


def test_the_run_gives_its_lease_back_when_it_is_cancelled_and_at_sign_off(tmp_path, monkeypatch):
    """No robot step comes after a cancel, a failed end, a final hold or the sign-off: the run gives the lease back
    (gate.py lease release, the token in RB1_LEASE) and forgets the token. A release that fails is an event only."""
    run, b, state = direct_run(tmp_path, monkeypatch, lease_s=600)
    log = tmp_path / "bench.log"
    assert past_the_lease_check(asyncio.run(run._robot_action(b, "flash", log)))
    assert (state / "lease.json").exists()
    assert asyncio.run(run.stop())
    assert not (state / "lease.json").exists() and b["lease"] is None
    assert not any(e.get("code") == "bench.lease_kept" for e in run.events)
    (saved, _), = run.d.store.load_all()
    assert saved["bench"]["lease"] is None  # on disk too: stop() saves after the release

    run, b, state = direct_run(tmp_path / "s", monkeypatch, lease_s=600)
    assert past_the_lease_check(asyncio.run(run._robot_action(b, "flash", log)))
    run._end("done", "run.done")  # ended with the lease still held (a run ended before the app gave leases back)
    run.sign_block_msg = lambda: None  # what else the sign-off needs is not this test's
    r = asyncio.run(call(routes_for(tmp_path / "s", run, FakeManager()), "POST", f"/runs/{run.rid}/signoff",
                         json_body={"by": "alice"}))
    assert r.status == 200, r.body
    assert not (state / "lease.json").exists() and b["lease"] is None

    async def timed_out(cfg, args, log, rid, **kw):
        return None, "", "gate.py lease 超过 60 秒没结束"

    async def unwritable(cfg, args, log, rid, **kw):
        raise PermissionError(13, "Permission denied", str(log.parent))
    for name, broken in (("t", timed_out), ("w", unwritable)):
        run, b, state = direct_run(tmp_path / name, monkeypatch, lease_s=600)
        assert past_the_lease_check(asyncio.run(run._robot_action(b, "flash", log)))
        token = b["lease"]
        run._end("done", "run.done")
        run.sign_block_msg = lambda: None
        monkeypatch.setattr(robot, "gate", broken)
        r = asyncio.run(call(routes_for(tmp_path / name, run, FakeManager()), "POST", f"/runs/{run.rid}/signoff",
                             json_body={"by": "alice"}))
        assert r.status == 200, (name, r.body)  # the sign-off goes through and is saved
        (saved, _), = run.d.store.load_all()
        assert saved["signoff"]["by"] == "alice"
        kept = [e for e in run.events if e.get("code") == "bench.lease_kept"]
        assert kept and token not in json.dumps(kept), name
        assert b["lease"] == token  # not given back: kept, so that a later release or step can still use it
    assert "Permission denied" in kept[-1]["text"]


def test_a_lease_about_to_expire_that_cannot_be_given_back_is_still_used(tmp_path, monkeypatch):
    run, b, state = direct_run(tmp_path, monkeypatch, lease_s=robot.LEASE_MARGIN_S - 60)
    log = tmp_path / "bench.log"
    assert past_the_lease_check(asyncio.run(run._robot_action(b, "flash", log)))
    token, real = b["lease"], robot.gate

    async def no_release(cfg, args, log, rid, **kw):
        if args == ["lease", "release"]:
            return None, "", "gate.py lease 超过 60 秒没结束"
        return await real(cfg, args, log, rid, **kw)
    monkeypatch.setattr(robot, "gate", no_release)
    res = asyncio.run(run._robot_action(b, "flash", log))
    assert past_the_lease_check(res) and "manifest" in res["why"], res
    assert b["lease"] == token


def test_a_trial_start_that_goes_back_sends_the_change_back_to_the_developer(tmp_path, monkeypatch):
    async def plan(cfg, results, out, sequence, log):
        return {"sequence": sequence, "image": "i", "manifest": "m", "commit": "c", "payload_digest": "p" * 64,
                "payload_size": 1, "build_digest": "b" * 64, "signed_with": robot.SIGNED_BY_TEST_KEY, "results": str(results)}

    asked = []

    async def gate(cfg, args, log, rid, *, timeout=60, twin_version="", lease=""):
        asked.append((args, lease))
        if args[0] == "lease":
            return 0, json.dumps({"token": "tok"}), ""
        return 0, json.dumps({"id": "q", "result": "reverted", "trial": "self-test failed (0x40)", "kept": {"selftest": 64}}), ""
    monkeypatch.setattr(robot, "flash_plan", plan)
    monkeypatch.setattr(robot, "gate", gate)
    run, tests, ticks = run_to_review(tmp_path, monkeypatch)
    asyncio.run(ticks(4))
    dev = run.lane("developer")
    assert dev["status"] == "fixing" and dev["attempts"][-1]["kind"] == "fix"
    assert "MCUboot 退回了上一个镜像" in dev["attempts"][-1]["task"]
    assert any(e.get("code") == "bench.reverted" for e in run.events)
    assert (["lease", "release"], "tok") in asked and run.s["bench"] is None  # free while the developer fixes it


def test_a_gate_refusal_holds_the_step_with_the_console_command(tmp_path, monkeypatch):
    async def plan(cfg, results, out, sequence, log):
        return {"sequence": sequence, "image": "i", "manifest": "m", "commit": "c", "payload_digest": "p" * 64,
                "payload_size": 1, "build_digest": "b" * 64, "signed_with": robot.SIGNED_BY_TEST_KEY, "results": str(results)}

    asked = []

    async def gate(cfg, args, log, rid, *, timeout=60, twin_version="", lease=""):
        asked.append((args, lease))
        if args[0] == "lease":
            return 0, json.dumps({"token": "tok"}), ""
        return 1, "", "refused: twin is BLOCKED, not PASS"
    monkeypatch.setattr(robot, "flash_plan", plan)
    monkeypatch.setattr(robot, "gate", gate)
    run, tests, ticks = run_to_review(tmp_path, monkeypatch)
    asyncio.run(ticks(4))
    held = run.s["bench"]["held"]
    assert held["code"] == "hold.flash" and "twin is BLOCKED" in held["why"]
    assert held["commands"] and "console.py" in held["commands"][0]
    assert run.s["status"] == "failed"
    assert asked[-1] == (["lease", "release"], "tok") and run.s["bench"]["lease"] is None  # held: given back


def test_twin_waits_for_fidelity_and_fidelity_has_no_owner_so_it_holds_for_a_person(tmp_path):
    sample = scenario(tmp_path)
    t = team(sample)
    fid = next(c for c in t["checks"] if c["name"] == "fidelity")
    tw = next(c for c in t["checks"] if c["name"] == "twin")
    assert fid["owner"] is None and tw["after"] == "fidelity" and tw["max_rounds"] == 3
    # the twin's image with the fidelity layer (PyArrow), as the build server runs them (core.py twin_image); the
    # push tests need only the twin's image
    assert fid["image"] == tw["image"] == "rb1-twin-fidelity" and t["twin"]["image"] == "rb1-twin"
    res = {"verdict": "FAIL", "reasons": ["the twin's error is out of the plan"], "tier": "simulation", "summary": ""}
    assert checks_mod.attribute(fid, res, sample, t) == {None: ["the twin's error is out of the plan"]}
    with pytest.raises(ValueError):
        team_mod.check_team({**t, "checks": [{**tw, "after": "nothing"}]})


def test_the_rated_impulse_is_the_facts_and_provisional_while_push_rated_is_null(tmp_path):
    """S5: not the team file's 0.45 shown as the rated impulse: PUSH-RATED's value once it is set; until then the
    team file's, said to be provisional."""
    sample = open_values(scenario(tmp_path))
    t = team(sample)
    assert robot.rated_impulse(t) == (0.45, True)  # main's facts before the freeze: PUSH-RATED n_s is null
    set_open_values(sample, value=0.5)
    assert robot.rated_impulse(t) == (0.5, False)
    said = mod("messages").render("tests.push", {"verdict": "PASS", "passed": 6, "total": 6, "rated": 0.45,
                                                 "provisional": True})
    assert "暂定冲量 0.45 N·s，未冻结" in said and "额定冲量" not in said  # not said to be the rated value
    set_ = mod("messages").render("tests.push", {"verdict": "PASS", "passed": 6, "total": 6, "rated": 0.5})
    assert "额定冲量 0.5 N·s" in set_ and "暂定" not in set_
