"""Tests first (D3, D4 step 6, TR §4.1): the tester's new Unity tests (``void test_…(void)`` in tests/*.c) run on the
commit the run branch had when the 开工 gate was approved, in the build container (a stand-in ``docker`` here, which
prints Unity's result lines as a spec asks), and must fail there before the developer starts."""

import asyncio
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from teamkit import FakeManager, FakeTests, act, finish, make_deps, mod

checks, team_mod, servers_mod = mod("checks"), mod("team"), mod("servers")

FAKE_DOCKER = """#!{python}
import json, os, re, sys
a = sys.argv[1:]
if a[0] == "rm":
    sys.exit(0)
script = a[-1]
with open(os.environ["FAKE_DOCKER_LOG"], "a") as f:
    f.write(script + "\\n")
spec = json.load(open(os.environ["FAKE_FIRST"]))
tree = re.search(r"cmake -S (\\S+)", script).group(1)
json.dump(sorted(os.listdir(tree + "/tests")) + [open(tree + "/src/a.c").read()], open(os.environ["FAKE_TREE"], "w"))
if spec.get("build_fails"):
    print("tests/test_new.c:3:1: error: 'recovery_limit' undeclared")
    sys.exit(0)  # the script ends in `true`: a test program that does not build runs no test
for n in spec["ran"]:
    print(f"tests/test_new.c:1:{{n}}:" + ("FAIL" if n in spec.get("failing", []) else "PASS"))
sys.exit(0)
"""

NEW_TESTS = ("#include \"unity.h\"\nvoid test_recovery_limit(void) {\n  TEST_FAIL();\n}\n"
             "void test_fall_stop_kept(void) {\n  /* REQ-RB1-007 AC-5 */\n  TEST_FAIL();\n}\n")
# a check of the team file: the tester's merge is then tested only once the developer's is in
BUILD = {"name": "build", "command": ["checks/build.sh"], "when": "before_bench", "owner": "dev"}


class Setup:
    def __init__(self, tmp: Path, monkeypatch, team_checks=()) -> None:
        docker = tmp / "docker"
        docker.write_text(FAKE_DOCKER.format(python=sys.executable), encoding="utf-8")
        docker.chmod(0o755)
        self.spec, self.tree, self.log = tmp / "first.json", tmp / "tree.json", tmp / "docker.log"
        for k, v in (("FAKE_DOCKER_LOG", self.log), ("FAKE_FIRST", self.spec), ("FAKE_TREE", self.tree)):
            monkeypatch.setenv(k, str(v))
        src = tmp / "src-tree"
        (src / "src").mkdir(parents=True)
        (src / "tests").mkdir()
        (src / "src" / "a.c").write_text("int a;\n", encoding="utf-8")
        (src / "tests" / "test_old.c").write_text("void test_old_works(void) {\n}\n", encoding="utf-8")
        role = lambda key, deps, writable, **kw: {"key": key, "title": key, "depends_on": deps, "writable": writable,  # noqa: E731
                                                  "brief": f"{key}的活", **kw}
        team = team_mod.check_team({
            "roles": [role("designer", [], ["docs/**"], gate="human", gate_label="开工"),
                      role("tester", ["designer"], ["tests/**"]), role("dev", ["tester"], ["src/**"]),
                      role("reviewer", ["dev"], [])],
            "defaults": {"max_fix_rounds": 2}, "check_runner": {"docker": [str(docker), "run", "--rm"], "image": "img"},
            "checks": list(team_checks)})
        self.mgr = FakeManager()
        state = team_mod.new_state("r1214first", "", team, "{run}", tmp / "work", src, time.time(), source=src)
        self.run = team_mod.TeamRun(state, make_deps(tmp, self.mgr, FakeTests([])))

    def ran(self, ran, failing=(), build_fails=False) -> None:
        self.spec.write_text(json.dumps({"ran": list(ran), "failing": list(failing), "build_fails": build_fails}),
                             encoding="utf-8")

    async def start(self) -> None:
        """The designer's work and the 开工 gate: from then on the run branch's head is the commit tests first use."""
        run = self.run
        await run.tick()
        d = self.mgr.by_role("designer")
        act(d, {"docs/design.md": "# 设计\n"}, msg="[designer] REQ-RB1-007 design")
        finish(d)
        for _ in range(100):  # the gate opens once the designer's work is merged
            if await run.gate("designer", "approve", by="alice"):
                break
            await run.tick()
            await asyncio.sleep(0.05)
        await until(run, lambda: bool(run.s.get("build_base")))


async def until(run, cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        await run.tick()
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError([e["text"] for e in run.events][-5:])


def test_a_new_test_that_passes_on_the_base_goes_back_to_the_tester(tmp_path, monkeypatch):
    t = Setup(tmp_path, monkeypatch)
    run, mgr = t.run, t.mgr
    t.ran(["test_old_works", "test_recovery_limit", "test_fall_stop_kept"], failing=["test_recovery_limit"])

    async def go():
        await t.start()
        base = run.s["build_base"]
        tester = mgr.by_role("tester")
        act(tester, {"tests/test_new.c": NEW_TESTS, "src/a.c": "int a = 1;\n"}, msg="[tester] REQ-RB1-007 tests")
        finish(tester)
        await until(run, lambda: len(run.lane("tester")["attempts"]) == 2)
        first = run.lane("tester")["first"]
        assert first["status"] == "sent_back"
        assert first["reasons"] == [f"测试 test_fall_stop_kept 在开工提交 {base[:12]} 上是 PASS，它要先失败（TR §4.1）"]
        assert first["tests"] == {"new": ["test_fall_stop_kept", "test_recovery_limit"]} and first["base"] == base
        # the tests of the tester's head, on the base's code: its own change to src/ is not in the tree
        assert json.loads(t.tree.read_text()) == ["test_new.c", "test_old.c", "int a;\n"]
        script = t.log.read_text().splitlines()[-1]
        assert "cmake -S " in script and "ninja -k 0 -C " in script and "/results/tests-first/1/" in script
        task = run.lane("tester")["attempts"][-1]["task"]
        assert "test_fall_stop_kept 在开工提交" in task and "TR §4.1" in task
        assert run.lane("dev")["status"] == "waiting" and not run._ready("dev")
        t.ran(["test_old_works", "test_recovery_limit", "test_fall_stop_kept"],
              failing=["test_recovery_limit", "test_fall_stop_kept"])
        again = mgr.by_role("tester")
        act(again, {"tests/test_new.c": NEW_TESTS + "/* AC-5 asserts the stop */\n"}, msg="[tester] REQ-RB1-007 fails first")
        finish(again)
        await until(run, lambda: run.lane("dev")["status"] != "waiting")
        assert run.lane("tester")["first"]["status"] == "passed"
        assert "/results/tests-first/2" in run.lane("tester")["first"]["results"]

    asyncio.run(go())


def test_when_every_new_test_fails_on_the_base_the_developers_start(tmp_path, monkeypatch):
    t = Setup(tmp_path, monkeypatch)
    run, mgr = t.run, t.mgr
    t.ran(["test_old_works", "test_recovery_limit", "test_fall_stop_kept"],
          failing=["test_recovery_limit", "test_fall_stop_kept"])

    async def go():
        await t.start()
        tester = mgr.by_role("tester")
        act(tester, {"tests/test_new.c": NEW_TESTS}, msg="[tester] REQ-RB1-007 tests")
        finish(tester)
        await until(run, lambda: run.lane("dev")["status"] != "waiting")
        assert run.lane("tester")["first"]["status"] == "passed" and len(run.lane("tester")["attempts"]) == 1
        assert any("新测试在开工提交上都失败了，开发开工" in e["text"] for e in run.events)

    asyncio.run(go())


@pytest.mark.parametrize("team_checks", [(), [BUILD]], ids=["no-checks", "team-checks"])
def test_a_missing_test_or_one_that_does_not_build_on_the_base_goes_back_and_the_rounds_run_out(tmp_path, monkeypatch,
                                                                                                team_checks):
    t = Setup(tmp_path, monkeypatch, team_checks=team_checks)
    run, mgr = t.run, t.mgr
    t.ran([], build_fails=True)

    async def go():
        await run.tick()
        await t.start()
        for n in range(3):  # the work round and two send-backs (max_fix_rounds 2)
            a = mgr.by_role("tester")
            act(a, {"tests/test_new.c": "void test_recovery_limit(void) {\n  TEST_FAIL();\n}\n" + "//\n" * n},
                msg=f"[tester] REQ-RB1-007 round {n}")
            finish(a)
            await until(run, lambda: len(run.lane("tester")["attempts"]) == n + 2 or run.ended)
        first = run.lane("tester")["first"]
        assert first["reasons"] == ["测试 test_recovery_limit 在开工提交上没有跑（没有 RUN_TEST，或它的测试程序没编出来）"]
        assert run.lane("tester")["status"] == "failed" and run.lane("dev")["status"] == "waiting"
        assert run.ended and run.s["status"] == "failed"
        assert not servers_mod.holds(run.s)

    asyncio.run(go())


@pytest.mark.parametrize("team_checks", [(), [BUILD]], ids=["no-checks", "team-checks"])
def test_a_send_back_round_with_no_change_fails_the_tester_and_the_run_ends(tmp_path, monkeypatch, team_checks):
    """Tests first sends the tester back, and its round after that commits nothing (r1119826c): the tester fails and
    the run ends for a person, instead of running on with nothing left to move; 重试 gives it that round again."""
    t = Setup(tmp_path, monkeypatch, team_checks=team_checks)
    run, mgr = t.run, t.mgr
    t.ran(["test_old_works", "test_recovery_limit", "test_fall_stop_kept"], failing=["test_recovery_limit"])

    async def go():
        await run.tick()
        await t.start()
        tester = mgr.by_role("tester")
        act(tester, {"tests/test_new.c": NEW_TESTS}, msg="[tester] REQ-RB1-007 tests")
        finish(tester)
        await until(run, lambda: len(run.lane("tester")["attempts"]) == 2)
        assert run.lane("tester")["first"]["status"] == "sent_back"
        finish(mgr.by_role("tester"), "Nothing committed yet. Reading the sources I need.")
        await until(run, lambda: run.ended, timeout=10.0)
        lane = run.lane("tester")
        assert lane["status"] == "failed" and lane["first"]["status"] == "failed"
        assert run.s["status"] == "failed" and run.events[-1]["code"] == "run.failed_roles"
        assert [e["code"] for e in run.events if e["kind"] == "failed"] == ["failed.nochange", "failed.role"]
        assert run.lane("dev")["status"] == "waiting"
        assert not servers_mod.holds(run.s)

        assert await run.retry(by="alice") == ["tester"]
        assert not run.ended and lane["first"]["status"] == "sent_back"
        assert len(lane["attempts"]) == 3 and lane["attempts"][-1]["kind"] == "revise"
        assert "test_fall_stop_kept 在开工提交" in lane["attempts"][-1]["task"]

    asyncio.run(go())


@pytest.mark.parametrize("team_checks", [(), [BUILD]], ids=["no-checks", "team-checks"])
def test_a_send_back_round_that_fails_fails_the_tester_and_retry_sends_it_back(tmp_path, monkeypatch, team_checks):
    """The tester's round after a send-back ends on an error, not with no change: tests first gives up on it as well,
    so the run ends for a person instead of waiting on it, and 重试 sends it back once more."""
    t = Setup(tmp_path, monkeypatch, team_checks=team_checks)
    run, mgr = t.run, t.mgr
    t.ran(["test_old_works", "test_recovery_limit", "test_fall_stop_kept"], failing=["test_recovery_limit"])

    async def go():
        await run.tick()
        await t.start()
        tester = mgr.by_role("tester")
        act(tester, {"tests/test_new.c": NEW_TESTS}, msg="[tester] REQ-RB1-007 tests")
        finish(tester)
        await until(run, lambda: len(run.lane("tester")["attempts"]) == 2)
        assert run.lane("tester")["first"]["status"] == "sent_back"
        finish(mgr.by_role("tester"), None, error="Tool error: permission denied")
        await until(run, lambda: run.ended, timeout=10.0)
        lane = run.lane("tester")
        assert lane["status"] == "failed" and lane["first"]["status"] == "failed" and not run.s["needs_test"]
        assert run.s["status"] == "failed" and run.events[-1]["code"] == "run.failed_roles"
        assert run.lane("dev")["status"] == "waiting"
        assert not servers_mod.holds(run.s)

        assert await run.retry(by="alice") == ["tester"]
        assert not run.ended and lane["first"]["status"] == "sent_back"
        assert len(lane["attempts"]) == 3 and lane["attempts"][-1]["kind"] == "revise"

    asyncio.run(go())


def test_a_folder_a_call_left_is_not_used_again_nor_written_through(tmp_path, monkeypatch):
    """The app stopped while tests first ran: the folder was writable to that container, so links may be in it (as
    in-vehicle #107)."""
    Setup(tmp_path, monkeypatch)
    wt = tmp_path / "runs" / "r1" / "wt" / "_run"
    (wt / "tests").mkdir(parents=True)
    (wt / "src").mkdir()

    def git(*a):
        return subprocess.run(["git", "-C", str(wt), "-c", "user.name=t", "-c", "user.email=t@example.com", *a],
                              check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    (wt / "src" / "a.c").write_text("int a;\n", encoding="utf-8")
    (wt / "tests" / "test_old.c").write_text("void test_old_works(void) {\n}\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    (wt / "tests" / "test_new.c").write_text(NEW_TESTS, encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "tests")
    (tmp_path / "first.json").write_text(json.dumps({"ran": [], "failing": [], "build_fails": True}), encoding="utf-8")
    outside = tmp_path / "outside"
    outside.write_text("untouched\n", encoding="utf-8")
    left = tmp_path / "runs" / "r1" / "results" / "tests-first" / "1"
    left.mkdir(parents=True)
    for name in ("tree.tar", "tests-first.log", "tests-first.cmd"):
        (left / name).symlink_to(outside)
    team = {"check_runner": {"docker": [str(tmp_path / "docker"), "run", "--rm"], "image": "img"}}
    res = asyncio.run(checks.tests_first(wt, team, base=base, head=git("rev-parse", "HEAD"), results=left))
    assert res["results"] != str(left) and not res["ok"]
    assert outside.read_text(encoding="utf-8") == "untouched\n"
    root, new = tmp_path / "runs" / "r1", res["results"]
    cmd = (Path(new) / "tests-first.cmd").read_text(encoding="utf-8")
    assert f"-v {root}:{root}:ro -v {new}:{new} " in cmd, cmd  # only its own results folder is writable
