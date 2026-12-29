"""The check adapter (D7, D11) with stand-in checks: small scripts that keep the protocol of checks/README.md (exit
status 0 PASS, 1 FAIL, 2 usage error, 3 BLOCKED; ``<results>/<check>.json``), run through a stand-in ``docker`` that
drops its options and runs the command."""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest

from teamkit import FakeManager, act, finish, make_run, mod, sh

checks, team_mod, gitwork = mod("checks"), mod("team"), mod("gitwork")

FAKE_DOCKER = """#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]
if a[0] == "rm":
    sys.exit(0)
with open(os.environ["FAKE_DOCKER_LOG"], "a") as f:
    f.write(" ".join(a) + "\\n")
i = a.index("stand-in-image")
os.execv(a[i + 1], a[i + 1:])
"""

STAND_IN = """#!{python}
import json, sys, time
a = sys.argv[1:]
res = a[a.index("--results") + 1]
time.sleep({sleep})
spec = json.load(open("{spec}"))
if spec.get("write", True):
    json.dump({{"check": "{name}", "verdict": spec.get("verdict"), "reasons": spec.get("reasons", []), "tier": spec.get("tier"),
               "summary": spec.get("summary", ""), "args": a}}, open(res + "/{name}.json", "w"))
sys.exit(spec["rc"])
"""

VERDICT = {0: "PASS", 1: "FAIL", 2: "USAGE", 3: "BLOCKED"}


class Bench:
    """A scenario folder with stand-in checks whose outcome a test sets (``set(name, rc, reasons)``)."""

    def __init__(self, tmp: Path, monkeypatch) -> None:
        self.dir = tmp / "sample"
        (self.dir / "checks").mkdir(parents=True)
        (self.dir / "knowledge").mkdir()  # every check reads it (checks.SAMPLE_MOUNTS)
        docker = tmp / "docker"
        docker.write_text(FAKE_DOCKER, encoding="utf-8")
        docker.chmod(0o755)
        self.log = tmp / "docker.log"
        monkeypatch.setenv("FAKE_DOCKER_LOG", str(self.log))
        self.runner = {"docker": [str(docker), "run", "--rm"], "image": "stand-in-image"}

    def check(self, name: str, *, owner: str | None, args=("project",), rounds: int = 2, sleep: float = 0.0,
              when: str = "before_bench", timeout: float = 30) -> dict:
        spec = self.dir / "checks" / f"{name}.spec.json"
        script = self.dir / "checks" / f"{name}.sh"
        script.write_text(STAND_IN.format(python=sys.executable, sleep=sleep, spec=spec, name=name), encoding="utf-8")
        script.chmod(0o755)
        self.set(name, 0)
        return {"name": name, "command": [str(script)], "args": list(args), "when": when, "owner": owner,
                "max_rounds": rounds, "timeout_s": timeout}

    def set(self, name: str, rc: int, reasons=(), verdict: str | None = None, write: bool = True, tier=None) -> None:
        (self.dir / "checks" / f"{name}.spec.json").write_text(json.dumps(
            {"rc": rc, "verdict": verdict or VERDICT.get(rc), "reasons": list(reasons), "write": write, "tier": tier}),
            encoding="utf-8")


def team_of(bench: Bench, *checks_: dict) -> dict:
    role = lambda key, deps, writable: {"key": key, "title": key, "depends_on": deps, "writable": writable,  # noqa: E731
                                        "brief": f"{key}的活"}
    return team_mod.check_team({
        "roles": [role("dev", [], ["src/a.*"]), role("dev2", [], ["src/b.*"]), role("reviewer", ["dev", "dev2"], [])],
        "defaults": {"max_fix_rounds": 9}, "check_runner": bench.runner, "checks": list(checks_)})


def repo(tmp: Path) -> tuple[Path, str]:
    """A run branch worktree (wt/_run) with src/a.cpp and src/b.cpp committed."""
    async def go():
        src = tmp / "src-tree"
        (src / "src").mkdir(parents=True)
        (src / "src" / "a.cpp").write_text("int a;\n", encoding="utf-8")
        (src / "src" / "b.cpp").write_text("int b;\n", encoding="utf-8")
        r = tmp / "runs" / "r1" / "repo"
        base = await gitwork.create_repo(src, r, "", "x", existing=True)
        wt = tmp / "runs" / "r1" / "wt" / "_run"
        await gitwork.add_worktree(r, wt, "team/r1/run", base)
        return wt, base
    return asyncio.run(go())


def run_round(bench, team, wt, head, n=1, **kw):
    return asyncio.run(checks.run_checks(wt, team, head=head, results=wt.parents[1] / "results" / str(n), **kw))


def test_each_exit_status_is_the_verdict_and_the_result_file_must_agree(tmp_path, monkeypatch):
    bench = Bench(tmp_path, monkeypatch)
    names = ["pass", "fail", "usage", "blocked", "liar", "silent", "crash"]
    team = team_of(bench, *[bench.check(n, owner="dev") for n in names])
    bench.set("fail", 1, ["no path here"])
    bench.set("usage", 2, write=False)
    bench.set("blocked", 3, ["the triage is not approved"], tier="unit test")
    bench.set("liar", 0, verdict="FAIL")  # exit 0, but its result says FAIL
    bench.set("silent", 1, write=False)  # no result file
    bench.set("crash", 139, write=False)
    wt, head = repo(tmp_path)
    wall = run_round(bench, team, wt, head)
    got = {r["name"]: r["verdict"] for r in wall["checks"]}
    assert got == {"pass": "PASS", "fail": "FAIL", "usage": "USAGE", "blocked": "BLOCKED", "liar": "BLOCKED",
                   "silent": "BLOCKED", "crash": "BLOCKED"}
    rows = {r["name"]: r for r in wall["checks"]}
    assert rows["usage"]["reasons"] == ["检查配置错误（退出码 2）"]
    assert rows["liar"]["reasons"] == ["退出码是 PASS，结果文件 liar.json 说 FAIL：对不上"]
    assert rows["crash"]["reasons"] == ["检查没跑起来（退出码 139）"]
    cases = {c["id"]: c for c in wall["cases"]}
    assert (cases["pass"]["status"], cases["pass"]["owner"]) == ("pass", "dev")
    assert (cases["fail"]["status"], cases["fail"]["owner"], cases["fail"]["message"]) == ("fail", "dev", "no path here")
    assert (cases["blocked"]["status"], cases["blocked"]["verdict"], cases["blocked"]["owner"]) == ("blocked", "BLOCKED", None)
    assert cases["blocked"]["tier"] == "unit test" and cases["usage"]["owner"] is None  # a person, not a role
    assert (wall["passed"], wall["failed"], wall["total"], wall["head"]) == (1, 6, 7, head)
    assert set(cases["fail"]) == {"id", "ac", "name", "file", "status", "owner", "ms", "message", "verdict", "tier"}


def test_a_check_gets_its_arguments_its_results_dir_and_a_snapshot_at_the_head(tmp_path, monkeypatch):
    """Robot checks take ``--project`` and ``--run`` (#72's checks/README.md); the scenario's checks/ and knowledge/
    and the run's folder are mounted read-only and only the round's results read-write, nothing else (as in-vehicle
    #107; each check's own parts of the scenario: test_mounts.py; the in-vehicle baseline is not in this app)."""
    bench = Bench(tmp_path, monkeypatch)
    team = team_of(bench, bench.check("static", owner="dev"),
                   bench.check("twin", owner="dev", args=["project", "run"]))
    wt, head = repo(tmp_path)
    sh(wt, "commit", "-q", "--allow-empty", "-m", "later")  # the run branch moved on: the round judges *head*
    run_dir = tmp_path / "runs" / "r1" / "results" / "4" / "run"
    wall = run_round(bench, team, wt, head, n=4, run=run_dir)
    assert [r["name"] for r in wall["checks"]] == ["static", "twin"]
    results = tmp_path / "runs" / "r1" / "results" / "4"
    project = tmp_path / "runs" / "r1" / "wt" / "_checks"
    assert json.loads((results / "static.json").read_text())["args"] == [
        "--results", str(results), "--project", str(project)]
    assert json.loads((results / "twin.json").read_text())["args"] == [
        "--results", str(results), "--project", str(project), "--run", str(run_dir)]
    assert sh(project, "rev-parse", "HEAD").strip() == head and sh(wt, "rev-parse", "HEAD").strip() != head
    line = bench.log.read_text().splitlines()[-1]
    root = tmp_path / "runs" / "r1"
    c, k = bench.dir / "checks", bench.dir / "knowledge"
    assert (f"-v {c}:{c}:ro -v {k}:{k}:ro -v {root}:{root}:ro -v {results}:{results} " in line
            and "-e GIT_CONFIG_VALUE_0=*" in line)
    assert line.count(" -v ") == 4, line
    assert "--name rb1-check-" in line
    without = run_round(bench, team, wt, head, n=5)
    assert without["checks"][1]["verdict"] == "USAGE" and without["checks"][1]["reasons"] == ["没有 --run（twin 要它）"]


def test_a_check_after_another_is_blocked_until_that_one_passes_and_may_run_in_its_own_image(tmp_path, monkeypatch):
    """D4 step 9: twin.sh is BLOCKED until fidelity.sh passes (section 3); a check with ``image`` runs there."""
    bench = Bench(tmp_path, monkeypatch)
    fid = bench.check("fidelity", owner=None)
    twin = {**bench.check("twin", owner="dev"), "after": "fidelity"}
    team = team_of(bench, fid, twin)
    wt, head = repo(tmp_path)
    bench.set("fidelity", 3, ["the recorded pushes are not there yet"])
    wall = run_round(bench, team, wt, head)
    rows = {r["name"]: r for r in wall["checks"]}
    assert rows["fidelity"]["verdict"] == "BLOCKED" and rows["twin"]["verdict"] == "BLOCKED"
    assert rows["twin"]["reasons"] == ["没跑：fidelity 还没通过（BLOCKED），twin 在它之后才判"]
    assert len(bench.log.read_text().splitlines()) == 1  # twin started no container
    bench.set("fidelity", 0)
    again = run_round(bench, team, wt, head, n=2)
    assert [r["verdict"] for r in again["checks"]] == ["PASS", "PASS"]
    own = team_of(bench, {**bench.check("static", owner="dev"), "image": "stand-in-image"})
    run_round(bench, own, wt, head, n=3)
    assert " stand-in-image " in bench.log.read_text().splitlines()[-1]


def test_a_failure_goes_to_the_owner_of_the_file_it_names_else_to_the_checks_default_owner(tmp_path, monkeypatch):
    bench = Bench(tmp_path, monkeypatch)
    team = team_of(bench, bench.check("build", owner="dev2"))
    wt, head = repo(tmp_path)
    project = wt.parent / "_checks"
    bench.set("build", 1, ["src/a.cpp:12:10: fatal error: systemd/sd-daemon.h: No such file or directory",
                           f"tsan: SUMMARY: ThreadSanitizer: data race {wt.parents[1]}/results/1/work/unit/tree/src/b.cpp:90 in X",
                           "collect2: error: ld returned 1 exit status", "src/gone.cpp:3: not in the project"])
    wall = run_round(bench, team, wt, head)
    assert checks.files_named(wall["checks"][0]["reasons"], project) == ["src/a.cpp", "src/b.cpp"]
    cases = {c["id"]: c for c in wall["cases"]}
    assert set(cases) == {"build#dev", "build#dev2"} and wall["checks"][0]["owners"] == ["dev", "dev2"]
    assert cases["build#dev"]["file"] == "src/a.cpp" and "sd-daemon.h" in cases["build#dev"]["message"]
    assert cases["build#dev2"]["message"].count("；") == 2  # the race in its file, and the two that name no file of the project


def test_a_check_that_hangs_is_blocked_and_its_container_removed(tmp_path, monkeypatch):
    bench = Bench(tmp_path, monkeypatch)
    team = team_of(bench, bench.check("unit", owner="dev", sleep=5, timeout=0.5))
    wt, head = repo(tmp_path)
    t0 = time.monotonic()
    wall = run_round(bench, team, wt, head)
    assert time.monotonic() - t0 < 4
    assert wall["checks"][0]["verdict"] == "BLOCKED" and wall["checks"][0]["reasons"] == ["超过 0.5 秒没跑完"]


# --- in the orchestrator ------------------------------------------------------------------------------------------ #

def make(tmp_path, monkeypatch, *specs):
    bench = Bench(tmp_path, monkeypatch)
    team = team_of(bench, *[bench.check(**s) for s in specs])
    mgr = FakeManager()
    run = make_run(tmp_path, mgr, checks.run_checks, team=team)
    return bench, mgr, run


def work(a, role):
    if role == "dev":
        act(a, {"src/a.cpp": f"// {a.id}\n"})
    elif role == "dev2":
        act(a, {"src/b.cpp": f"// {a.id}\n"})
    finish(a, "可以交付" if role == "reviewer" else "做了")


async def until(run, mgr, cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        await run.tick()
        if cond():
            return
        for a in mgr.live():
            work(a, mgr.role_of(a))
        await asyncio.sleep(0.05)
    raise AssertionError(f"{run.s['status']}: {[e['text'] for e in run.events][-5:]}")


def test_the_tick_is_not_held_while_the_checks_run(tmp_path, monkeypatch):
    bench, mgr, run = make(tmp_path, monkeypatch, {"name": "build", "owner": "dev", "sleep": 1.5})

    async def go():
        await until(run, mgr, lambda: run._tests is not None)
        t0 = time.monotonic()
        await run.tick()
        assert time.monotonic() - t0 < 0.5 and run._tests is not None and run.s["needs_test"]  # still running
        assert run.lane("reviewer")["status"] == "waiting"
        await until(run, mgr, lambda: run.ended)
        assert run.s["status"] == "done" and run.s["tests"]["checks"][0]["verdict"] == "PASS"
        assert run.s["tests"]["results"] == str(Path(run.s["repo"]).parent / "results" / "1")

    asyncio.run(go())


def test_a_failure_goes_back_to_its_owner_until_the_check_is_out_of_rounds_then_to_a_person(tmp_path, monkeypatch):
    bench, mgr, run = make(tmp_path, monkeypatch, {"name": "build", "owner": "dev2", "rounds": 2})
    bench.set("build", 1, ["src/a.cpp:3:1: error: expected ';'"])

    async def go():
        await until(run, mgr, lambda: run.ended)
        fixes = [a.task for a in mgr.agents.values() if mgr.role_of(a) == "dev" and " attempt=" in a.task.split("\n")[0]]
        assert len(fixes) == 2 and "build.sh（src/a.cpp）：src/a.cpp:3:1: error: expected ';'" in fixes[0]
        assert "/results/1/<检查>.json" in fixes[0] and "node --test" not in fixes[0]
        assert run.s["tests"]["rounds"] == {"build": 2} and not any(mgr.role_of(a) == "dev2" and " attempt=" in a.task for a in mgr.agents.values())
        assert run.s["status"] == "failed" and run.lane("reviewer")["status"] == "waiting"
        assert run.events[-1]["text"].startswith("运行停下，交给人决定：build 修了 2 轮仍不过：src/a.cpp:3:1")
        assert run.sign_block().startswith("运行失败了")

    asyncio.run(go())


def test_blocked_goes_to_a_person_not_to_a_role_unless_another_check_failed_first(tmp_path, monkeypatch):
    bench, mgr, run = make(tmp_path, monkeypatch, {"name": "build", "owner": "dev"}, {"name": "size", "owner": "dev2"})
    bench.set("build", 1, ["collect2: error: ld returned 1 exit status"])
    bench.set("size", 3, ["no result of checks/build.sh in the results directory"])

    async def go():
        await until(run, mgr, lambda: run.s["tests"].get("rounds"))
        assert run.s["tests"]["rounds"] == {"build": 1} and not run.s["tests"].get("held")  # the failure goes back first
        assert run.lane("dev")["status"] in ("fixing", "queued") and run.lane("dev2")["status"] == "merged"
        bench.set("build", 0)
        await until(run, mgr, lambda: run.ended)
        assert run.s["status"] == "failed" and run.s["tests"]["held"]["checks"] == ["size"]
        assert [a for a in mgr.agents.values() if mgr.role_of(a) == "dev2" and " attempt=" in a.task] == []
        assert "size 没法判定：no result of checks/build.sh" in run.events[-1]["text"]

    asyncio.run(go())


def test_a_misconfigured_check_stops_the_run_for_a_person(tmp_path, monkeypatch):
    bench, mgr, run = make(tmp_path, monkeypatch, {"name": "build", "owner": "dev"}, {"name": "static", "owner": "dev"})
    bench.set("build", 1, ["src/a.cpp:1: error"])
    bench.set("static", 2, write=False)

    async def go():
        await until(run, mgr, lambda: run.ended)
        assert run.s["tests"]["held"]["checks"] == ["static"] and not run.s["tests"]["rounds"]
        assert "static 检查配置错误" in run.events[-1]["text"]

    asyncio.run(go())


def test_a_merge_while_the_checks_run_starts_them_again_on_the_new_head(tmp_path, monkeypatch):
    bench, mgr, run = make(tmp_path, monkeypatch, {"name": "build", "owner": "dev", "sleep": 1.0})

    async def go():
        await until(run, mgr, lambda: run._tests is not None)
        old = run._tests[1]
        sh(Path(run.s["run_wt"]), "commit", "-q", "--allow-empty", "-m", "[run] moved")
        run._head = None
        await run.tick()
        assert old.cancelled() or old.done()
        assert run._tests is not None and run._tests[0] == sh(Path(run.s["run_wt"]), "rev-parse", "HEAD").strip()
        await until(run, mgr, lambda: run.ended)
        assert run.s["tests"]["round"] == 2

    asyncio.run(go())


@pytest.mark.parametrize("made_before", [False, True])
def test_a_round_cancelled_while_git_makes_its_worktree_leaves_the_next_round_one_it_can_use(tmp_path, made_before):
    """A merge or a stop cancels the round in flight. Git killed half way left ``wt/_checks`` half made, and every
    later round of the run failed on it. The smudge filter holds git inside its checkout while the round is
    cancelled (as in-vehicle #106)."""
    run_wt = tmp_path / "wt" / "_run"
    run_wt.mkdir(parents=True)
    sh(run_wt, "init", "-q")
    sh(run_wt, "config", "filter.slow.smudge", "sleep 1; cat")
    (run_wt / ".gitattributes").write_text("*.txt filter=slow\n", encoding="utf-8")
    (run_wt / "a.txt").write_text("one\n", encoding="utf-8")
    sh(run_wt, "add", "-A")
    sh(run_wt, "commit", "-q", "-m", "one")
    first = sh(run_wt, "rev-parse", "HEAD").strip()
    (run_wt / "a.txt").write_text("two\n", encoding="utf-8")
    sh(run_wt, "commit", "-q", "-am", "two")
    second = sh(run_wt, "rev-parse", "HEAD").strip()

    async def go():
        if made_before:
            await checks.snapshot(run_wt, second)
        task = asyncio.create_task(checks.snapshot(run_wt, first))
        await asyncio.sleep(0.4)  # git is in the filter
        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return await checks.snapshot(run_wt, second)

    wt = asyncio.run(go())
    assert (wt / "a.txt").read_text(encoding="utf-8") == "two\n"
    assert sh(wt, "rev-parse", "HEAD").strip() == second
    assert sh(wt, "status", "--porcelain").strip() == ""


def test_a_snapshot_worktree_left_locked_by_a_killed_app_is_made_again(tmp_path):
    """The app killed while git made or moved ``wt/_checks`` leaves an index.lock (and, from `worktree add`, a locked
    entry) behind."""
    run_wt = tmp_path / "wt" / "_run"
    run_wt.mkdir(parents=True)
    sh(run_wt, "init", "-q")
    sh(run_wt, "commit", "-q", "--allow-empty", "-m", "one")
    head = sh(run_wt, "rev-parse", "HEAD").strip()
    wt = asyncio.run(checks.snapshot(run_wt, head))
    admin = run_wt / ".git" / "worktrees" / "_checks"
    (admin / "index.lock").write_text("", encoding="utf-8")
    (admin / "locked").write_text("initializing", encoding="utf-8")
    assert asyncio.run(checks.snapshot(run_wt, head)) == wt
    assert sh(wt, "rev-parse", "HEAD").strip() == head and not (admin / "index.lock").exists()


def test_a_link_in_place_of_the_snapshot_worktree_leaves_its_target_alone(tmp_path):
    wt, head = repo(tmp_path)
    other = wt.parent / "dev"
    sh(wt, "worktree", "add", "-q", "--detach", str(other), head)
    (other / "uncommitted.txt").write_text("work\n", encoding="utf-8")
    (wt.parent / "_checks").symlink_to(other)
    made = asyncio.run(checks.snapshot(wt, head))
    assert not made.is_symlink() and sh(made, "rev-parse", "HEAD").strip() == head
    assert (other / "uncommitted.txt").read_text(encoding="utf-8") == "work\n"


def test_the_app_follows_no_link_a_check_left_in_the_results(tmp_path, monkeypatch):
    """A check writes the round's results folder; what the app opens there afterwards must be its own file (as
    in-vehicle #107)."""
    bench = Bench(tmp_path, monkeypatch)
    team = team_of(bench, bench.check("static", owner="dev"), bench.check("unit", owner="dev"))
    wt, head = repo(tmp_path)
    results = tmp_path / "runs" / "r1" / "results" / "1"
    results.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.write_text("untouched\n", encoding="utf-8")
    for name in ("unit.run.log", "unit.cmd", "static.run.log"):
        (results / name).symlink_to(outside)
    run_round(bench, team, wt, head)
    assert outside.read_text(encoding="utf-8") == "untouched\n"
    assert not [p for p in results.iterdir() if p.is_symlink()]


def test_what_is_not_a_plain_file_in_the_results_neither_stops_nor_feeds_the_app(tmp_path, monkeypatch):
    """A FIFO would hang the app (it reads and writes on its event loop), a folder would end the round in an error."""
    bench = Bench(tmp_path, monkeypatch)
    team = team_of(bench, bench.check("static", owner="dev"), bench.check("unit", owner="dev"))
    wt, head = repo(tmp_path)
    results = tmp_path / "runs" / "r1" / "results" / "1"
    results.mkdir(parents=True)
    os.mkfifo(results / "static.cmd")
    os.mkfifo(results / "static.json")
    os.mkfifo(results / "static.run.log")
    (results / "unit.cmd").mkdir()
    wall = run_round(bench, team, wt, head)
    assert [r["verdict"] for r in wall["checks"]] == ["PASS", "PASS"]
    os.mkfifo(results / "pipe")
    (results / "link").symlink_to(results / "static.cmd")
    files = mod("resultfiles")
    (results / "folder.json").mkdir()
    fds = len(os.listdir("/dev/fd"))
    assert [files.read_text(results / n) for n in ("pipe", "link", "absent", "folder.json")] == [None] * 4
    assert len(os.listdir("/dev/fd")) == fds
    assert mod("scorecard")._json(results / "folder.json") is None  # the scorecard reads the checks' results too
    assert not files.is_plain(results / "link", results) and files.is_plain(results / "unit.cmd", results)


def test_stopping_the_run_cancels_its_checks(tmp_path, monkeypatch):
    bench, mgr, run = make(tmp_path, monkeypatch, {"name": "build", "owner": "dev", "sleep": 5})

    async def go():
        await until(run, mgr, lambda: run._tests is not None)
        task = run._tests[1]
        assert await run.stop()
        await asyncio.sleep(0.1)
        assert task.cancelled() and run._tests is None

    asyncio.run(go())


def test_a_failing_check_whose_owner_is_out_of_rounds_holds_the_run_it_never_ends_done(tmp_path, monkeypatch):
    bench, mgr, run = make(tmp_path, monkeypatch, {"name": "build", "owner": "dev", "rounds": 9})
    run.team["defaults"]["max_fix_rounds"] = 1
    bench.set("build", 1, ["src/a.cpp:1: error"])

    async def go():
        await until(run, mgr, lambda: run.ended)
    asyncio.run(go())
    assert run.s["status"] == "failed" and run.s["tests"]["held"]["checks"] == ["build"]
    assert run.s["tests"]["held"]["params"]["items"][0]["what"]["code"] == "held.owner"


def test_with_no_reviewer_a_check_that_keeps_failing_holds_the_run_even_when_fix_rounds_end_in_errors(tmp_path,
                                                                                                    monkeypatch):
    """A team with checks and no reviewer; build always fails; dev's fix rounds end in a session error. However the
    rounds go, the run never ends done while the last round fails: it is held for a person."""
    bench = Bench(tmp_path, monkeypatch)
    role = {"key": "dev", "title": "dev", "depends_on": [], "writable": ["src/a.*"], "brief": "dev的活"}
    team = team_mod.check_team({"roles": [role], "defaults": {"max_fix_rounds": 2}, "check_runner": bench.runner,
                                "checks": [bench.check("build", owner="dev", rounds=5)]})
    mgr = FakeManager()
    run = make_run(tmp_path, mgr, checks.run_checks, team=team)
    bench.set("build", 1, ["src/a.cpp:1: error"])

    async def go():
        end = time.monotonic() + 30
        while not run.ended and time.monotonic() < end:
            await run.tick()
            for a in mgr.live():
                if " attempt=" not in a.task.splitlines()[0]:  # its first round: the work, merged
                    work(a, "dev")
                else:
                    finish(a, None, error="session error")  # every fix round ends without a merge
            await asyncio.sleep(0.05)
    asyncio.run(go())
    assert run.s["status"] == "failed" and (run.s["tests"].get("held") or {}).get("checks") == ["build"], \
        [(e.get("code"), e["text"][:80]) for e in list(run.events)[-8:]]


def test_with_a_reviewer_and_no_bench_a_review_over_failing_checks_does_not_end_done(tmp_path, monkeypatch):
    bench, mgr, run = make(tmp_path, monkeypatch, {"name": "build", "owner": "dev", "rounds": 1})
    run.team["defaults"]["max_fix_rounds"] = 1
    bench.set("build", 1, ["src/a.cpp:1: error"])

    async def go():
        await until(run, mgr, lambda: run.ended)
    asyncio.run(go())
    assert run.s["status"] == "failed" and run.s["tests"]["held"]["checks"] == ["build"]
    assert not any(e.get("code") in ("run.done_red", "run.done") for e in run.events)
