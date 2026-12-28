"""The check adapter (D7, D11) with stand-in checks: small scripts that keep the protocol of checks/README.md (exit
status 0 PASS, 1 FAIL, 2 usage error, 3 BLOCKED; ``<results>/<check>.json``), run through a stand-in ``docker`` that
drops its options and runs the command."""

import asyncio
import json
import logging
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from teamkit import (SPELLINGS, TARGET_TEMPLATE, TEAM_FILE, FakeManager, act, finish, make_run, mod, sh, spelled,
                     spelled_alike)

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
    bench = Bench(tmp_path, monkeypatch)
    team = team_of(bench, bench.check("static", owner="dev", args=["project", "triage"]),
                   bench.check("logdiff", owner="dev", args=["run", "baseline", "triage"], when="after_bench"))
    wt, head = repo(tmp_path)
    triage = tmp_path / "runs" / "r1" / "triage.json"
    sh(wt, "commit", "-q", "--allow-empty", "-m", "later")  # the run branch moved on: the round judges *head*
    wall = run_round(bench, team, wt, head, n=4, triage=triage)
    assert [r["name"] for r in wall["checks"]] == ["static"]  # the phase's checks only
    results = tmp_path / "runs" / "r1" / "results" / "4"
    args = json.loads((results / "static.json").read_text())["args"]
    project = tmp_path / "runs" / "r1" / "wt" / "_checks"
    assert args == ["--results", str(results), "--project", str(project), "--triage", str(triage)]
    assert sh(project, "rev-parse", "HEAD").strip() == head and sh(wt, "rev-parse", "HEAD").strip() != head
    line = bench.log.read_text().splitlines()[-1]
    root = tmp_path / "runs" / "r1"
    ch = bench.dir / "checks"
    assert f"-v {ch}:{ch}:ro -v {root}:{root}:ro -v {results}:{results} " in line and "-e GIT_CONFIG_VALUE_0=*" in line
    assert "--name vstatd-check-" in line
    after = run_round(bench, team, wt, head, n=5, phase="after_bench", triage=triage)
    assert after["checks"][0]["verdict"] == "USAGE" and after["checks"][0]["reasons"] == ["没有 --run（logdiff 要它）"]
    # release.sh reads again every input the checks recorded, the baseline outside the run too (r11032637)
    base = tmp_path / "data" / "baseline"  # the app's data directory's baseline/
    base.mkdir(parents=True)
    rel = team_of(bench, bench.check("release", owner=None, args=["project", "triage"], when="release"))
    run_round(bench, rel, wt, head, n=6, phase="release", triage=triage, baseline=base, data_dir=tmp_path / "data")
    assert f"-v {base}:{base}:ro " in bench.log.read_text().splitlines()[-1]


def test_the_baseline_is_mounted_and_given_as_it_resolves(tmp_path, monkeypatch):
    """From #64: the baseline was mounted as written, so a symbolic link swapped after 设置 checked it would hand
    the checks' container another folder. It is mounted, and given to the check, as it resolves right then."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    bench = Bench(tmp_path, monkeypatch)
    rel = team_of(bench, bench.check("release", owner=None, args=["project", "triage", "baseline"], when="release"))
    wt, head = repo(tmp_path)
    triage = tmp_path / "runs" / "r1" / "triage.json"
    data = tmp_path / "data"  # the app's data directory; the run's work tree is outside it, as in WORK_ROOT
    (data / "baseline" / "rec-1").mkdir(parents=True)
    (data / "baseline" / "current").symlink_to(data / "baseline" / "rec-1")
    run_round(bench, rel, wt, head, n=1, phase="release", triage=triage, baseline=data / "baseline" / "current",
              data_dir=data)
    real = data / "baseline" / "rec-1"
    line = bench.log.read_text().splitlines()[-1]
    assert f"-v {real}:{real}:ro " in line and f"--baseline {real}" in line and "current" not in line


def test_a_baseline_that_no_longer_holds_right_before_docker_run_is_not_run(tmp_path, monkeypatch):
    """The same check again, on the path that would be mounted: a link in the data directory's baseline/ swapped to
    lead out, or a folder 设置 would never have taken (a hand-edited team file), starts no container."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    bench = Bench(tmp_path, monkeypatch)
    rel = team_of(bench, bench.check("release", owner=None, args=["project", "triage", "baseline"], when="release"))
    wt, head = repo(tmp_path)
    triage = tmp_path / "runs" / "r1" / "triage.json"
    data = tmp_path / "data"
    (data / "baseline").mkdir(parents=True)
    outside = tmp_path / "home" / ".ssh"
    outside.mkdir(parents=True)
    (data / "baseline" / "swapped").symlink_to(outside)  # a link swapped to lead out, after 设置 saved it
    for n, base in enumerate((data / "baseline" / "swapped", tmp_path / "elsewhere"), start=1):
        wall = run_round(bench, rel, wt, head, n=n, phase="release", triage=triage, baseline=base, data_dir=data)
        row = wall["checks"][0]
        assert row["verdict"] == "BLOCKED" and "只读挂进" in row["reasons"][0], row
        assert not bench.log.exists()  # no container was started
        assert wall["cases"][0]["owner"] is None  # a person's


def installed(tmp_path, monkeypatch, work_root=None):
    """The installed layout: no checks/ beside APP_ROOT, the data directory beside the app with sample.json, the run
    under WORK_ROOT (by default ~/workplace/vstatd-team), not in the data directory; and the service's own checks.
    → (bench, data, a round with *baseline* through the service, the release check's team)."""
    home, app = tmp_path / "home", tmp_path / "apps" / "vstatd-team"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("VSTATD_SAMPLE", raising=False)
    monkeypatch.setattr(mod("paths"), "APP_ROOT", app)  # installed: no checks/ beside it
    bench = Bench(tmp_path, monkeypatch)
    for d in ("reference-project", "bench/baseline"):
        (bench.dir / d).mkdir(parents=True)
    data = app / "data"
    (data / "baseline" / "own").mkdir(parents=True)
    (data / "sample.json").write_text(json.dumps({"sample": str(bench.dir)}), encoding="utf-8")
    work_root = work_root or home / "workplace" / "vstatd-team"
    rel = team_of(bench, bench.check("release", owner=None, args=["project", "triage", "baseline"], when="release"))
    wt, head = repo(work_root)
    ctx = SimpleNamespace(name="vstatd-team", logger=logging.getLogger("kcteam-test"), data_dir=str(data))
    svc = mod("service").Service(ctx, manager=FakeManager(), work_root=work_root, team_file=TEAM_FILE,
                                 template=TARGET_TEMPLATE)

    def round_(n, base):
        return asyncio.run(svc._deps.run_tests(wt, rel, head=head, results=wt.parents[1] / "results" / str(n),
                                               phase="release", triage=wt.parents[1] / "triage.json", baseline=base))
    return bench, data, round_, rel


def test_in_the_installed_layout_the_shipped_and_the_data_directory_baselines_run(tmp_path, monkeypatch):
    """From the review of #67: the check before docker run took runs/<run>/../.. for the data directory, but the
    work tree is under WORK_ROOT (~/workplace/vstatd-team), not in the data directory, and an installed app has no
    checks/ beside it, so ${sample}/bench/baseline and <data>/baseline/… were BLOCKED. The service gives the checks
    its own data directory."""
    bench, data, round_, _ = installed(tmp_path, monkeypatch)
    for n, base in enumerate((bench.dir / "bench" / "baseline", data / "baseline" / "own"), start=1):
        wall = round_(n, base)
        assert wall["checks"][0]["verdict"] == "PASS", wall["checks"][0]
        assert f"-v {base}:{base}:ro " in bench.log.read_text().splitlines()[-1]


def test_a_root_swapped_for_a_link_into_a_dot_folder_after_saving_starts_no_container(tmp_path, monkeypatch):
    """From glayyiyi's review of #67: with <data>/baseline swapped for a link to ~/.ssh after 设置 saved it, the
    check before docker run passed and the container had ~/.ssh mounted. The same for ~/workplace/vstatd-team
    swapped for a link to ~/.aws. Both are BLOCKED for a person and start no container. (The run is under another
    work root here, so swapping the team folder leaves it in place.)"""
    home = tmp_path / "home"
    bench, data, round_, _ = installed(tmp_path, monkeypatch, work_root=home / "work")
    team_dir = home / "workplace" / "vstatd-team"
    for d in (home / ".ssh", home / ".aws" / "sub", team_dir / "sub"):
        d.mkdir(parents=True)
    settings = mod("settings")
    for n, (base, root, target) in enumerate(((data / "baseline", data / "baseline", home / ".ssh"),
                                              (team_dir / "sub", team_dir, home / ".aws")), start=1):
        assert settings.baseline_refused(os.path.realpath(base), data) == ""  # what 设置 saves by
        assert round_(2 * n - 1, base)["checks"][0]["verdict"] == "PASS"
        started = len(bench.log.read_text().splitlines())
        root.rename(root.with_name(root.name + "-was"))
        root.symlink_to(target)  # swapped after 设置 saved it
        wall = round_(2 * n, base)
        row = wall["checks"][0]
        assert row["verdict"] == "BLOCKED" and "只读挂进" in row["reasons"][0], (base, row)
        assert len(bench.log.read_text().splitlines()) == started  # no container was started
        assert wall["cases"][0]["owner"] is None  # a person's


def installed_at(tmp, monkeypatch, *, home, sample_parent, sample_as):
    """:func:`installed` with the folders where a test puts them: $HOME *home*, the scenario folder made in
    *sample_parent* and recorded in sample.json as *sample_as* (as setup.sh would, through a link or not), the run
    under <tmp>/work. → (bench, data, a round with *baseline* through the service)."""
    app = tmp / "apps" / "vstatd-team"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("VSTATD_SAMPLE", raising=False)
    monkeypatch.setattr(mod("paths"), "APP_ROOT", app)
    bench = Bench(sample_parent, monkeypatch)
    for d in ("reference-project", "bench/baseline"):
        (bench.dir / d).mkdir(parents=True)
    data = app / "data"
    data.mkdir(parents=True)
    (data / "sample.json").write_text(json.dumps({"sample": str(sample_as)}), encoding="utf-8")
    rel = team_of(bench, bench.check("release", owner=None, args=["project", "triage", "baseline"], when="release"))
    wt, head = repo(tmp / "work")
    ctx = SimpleNamespace(name="vstatd-team", logger=logging.getLogger("kcteam-test"), data_dir=str(data))
    svc = mod("service").Service(ctx, manager=FakeManager(), work_root=tmp / "work", team_file=TEAM_FILE,
                                 template=TARGET_TEMPLATE)

    def round_(n, base):
        return asyncio.run(svc._deps.run_tests(wt, rel, head=head, results=wt.parents[1] / "results" / str(n),
                                               phase="release", triage=wt.parents[1] / "triage.json", baseline=base))
    return bench, data, round_


LINKED = ["workplace-on-another-disk", "home-a-link", "sample-json-through-a-link", "vstatd-sample-through-a-link"]


@pytest.mark.parametrize("layout", LINKED)
def test_a_link_above_a_root_is_followed_right_before_docker_run(tmp_path, monkeypatch, layout):
    """From glayyiyi's review of #67: the check before docker run drops a root the same way 设置 did, so with
    ~/workplace on another disk, $HOME itself a link, or ${sample} set through a link (in sample.json, or by
    VSTATD_SAMPLE), the team folder's baseline and ${sample}/bench/baseline were BLOCKED. Both run."""
    tmp = tmp_path.resolve()  # on a Mac /var is /private/var
    home, disk = tmp / "users" / "alice", tmp / "disk"
    if layout == "home-a-link":
        (home / "workplace").mkdir(parents=True)
        (tmp / "links").mkdir()
        (tmp / "links" / "alice").symlink_to(home)
        parent, home = home / "workplace", tmp / "links" / "alice"
        sample_as = home / "workplace" / "sample"
    elif layout == "workplace-on-another-disk":
        home.mkdir(parents=True)
        (disk / "workplace").mkdir(parents=True)
        (home / "workplace").symlink_to(disk / "workplace")
        parent, sample_as = disk / "workplace", home / "workplace" / "sample"
    else:
        home.mkdir(parents=True)
        (disk / "src").mkdir(parents=True)
        (tmp / "src-link").symlink_to(disk / "src")
        parent, sample_as = disk / "src", tmp / "src-link" / "sample"
    bench, data, round_ = installed_at(tmp, monkeypatch, home=home, sample_parent=parent, sample_as=sample_as)
    if layout == "vstatd-sample-through-a-link":
        (data / "sample.json").unlink()
        monkeypatch.setenv("VSTATD_SAMPLE", str(sample_as))
    (home / "workplace" / "vstatd-team" / "baseline").mkdir(parents=True)
    for n, base in enumerate((home / "workplace" / "vstatd-team" / "baseline", sample_as / "bench" / "baseline"),
                             start=1):
        row = round_(n, base)["checks"][0]
        assert row["verdict"] == "PASS", (base, row)
        real_base = os.path.realpath(base)
        assert f"-v {real_base}:{real_base}:ro " in bench.log.read_text().splitlines()[-1]


WHY = {"dot": "它解析到以 . 开头的文件夹里", "beside": "它解析到家目录旁边的文件夹里（别人的家目录一类）",
       "self-link": "它本身是链接"}
MOVED = [(where, how) for where in ("dot", "beside") for how in (None, *SPELLINGS)] + [("self-link", None)]


@pytest.mark.parametrize("where,how", MOVED, ids=[f"{w}-{h or 'plain'}" for w, h in MOVED])
def test_a_root_a_link_moved_into_a_dot_folder_or_beside_the_home_folder_starts_no_container(tmp_path, monkeypatch,
                                                                                           where, how):
    """The other side: ~/workplace swapped after 设置 saved a baseline for a link to ~/.ssh (dot) or to bob's
    workplace (beside), also written in another spelling of that folder (review of #71), or the team folder itself
    swapped for a link, is BLOCKED for a person and starts no container; the reason names the root and says why."""
    tmp = tmp_path.resolve()
    home, bob = tmp / "users" / "alice", tmp / "users" / "bob"
    workplace = home / "workplace"
    # the checks themselves (and the stand-in docker) outside ~/workplace, so that swapping it leaves them in place;
    # sample.json names a scenario folder below ~/workplace
    bench, data, round_ = installed_at(tmp, monkeypatch, home=home, sample_parent=tmp / "checks-at",
                                       sample_as=workplace / "sample")
    for top in (workplace, home / ".ssh" / "workplace", bob / "workplace"):
        (top / "vstatd-team" / "baseline").mkdir(parents=True)
        for d in ("checks", "reference-project", "bench/baseline"):
            (top / "sample" / d).mkdir(parents=True)
    if not spelled_alike(home, how):
        pytest.skip(f"this machine does not reach a folder by its {how} spelling")
    (tmp / "elsewhere" / "baseline").mkdir(parents=True)
    bases = (workplace / "vstatd-team" / "baseline", workplace / "sample" / "bench" / "baseline")
    for n, base in enumerate(bases, start=1):
        assert round_(n, base)["checks"][0]["verdict"] == "PASS"
    workplace.rename(workplace.with_name("workplace-was"))
    if where == "self-link":
        workplace.mkdir()
        (workplace / "vstatd-team").symlink_to(tmp / "elsewhere")
        cases = [(bases[0], "~/workplace/vstatd-team")]
    else:
        workplace.symlink_to(spelled(home / ".ssh" / "workplace" if where == "dot" else bob / "workplace", how))
        cases = list(zip(bases, ("~/workplace/vstatd-team", "${sample}")))
    for n, (base, root) in enumerate(cases, start=3):  # swapped after 设置 saved it
        started = len(bench.log.read_text().splitlines())
        wall = round_(n, base)
        row = wall["checks"][0]
        assert row["verdict"] == "BLOCKED" and "只读挂进" in row["reasons"][0], (base, row)
        assert f"{root} 这次不能用：{WHY[where]}" in row["reasons"][0], (base, row)
        assert len(bench.log.read_text().splitlines()) == started  # no container was started
        assert wall["cases"][0]["owner"] is None  # a person's


@pytest.mark.parametrize("to", ["bob", "home-parent"], ids=["bob-workplace", "home-parent"])
def test_beside_the_home_folder_written_as_a_link_starts_no_container(tmp_path, monkeypatch, to):
    """From glayyiyi's review of #71, right before docker run: with $HOME a link (<tmp>/home/alice ->
    <tmp>/users/alice), ~/workplace swapped after 设置 saved a baseline for a link to bob's workplace beside $HOME as
    written (<tmp>/home/bob/workplace), or to <tmp>/home itself, is BLOCKED for a person and starts no container."""
    tmp = tmp_path.resolve()
    real_home, home = tmp / "users" / "alice", tmp / "home" / "alice"
    (real_home / "workplace").mkdir(parents=True)
    home.parent.mkdir()
    home.symlink_to(real_home)
    workplace = home / "workplace"
    bench, data, round_ = installed_at(tmp, monkeypatch, home=home, sample_parent=tmp / "checks-at",
                                       sample_as=workplace / "sample")
    target = home.parent / "bob" / "workplace" if to == "bob" else home.parent
    for top in (workplace, target):
        (top / "vstatd-team" / "baseline").mkdir(parents=True)
        for d in ("checks", "reference-project", "bench/baseline"):
            (top / "sample" / d).mkdir(parents=True)
    bases = (workplace / "vstatd-team" / "baseline", workplace / "sample" / "bench" / "baseline")
    for n, base in enumerate(bases, start=1):  # $HOME a link and ~/workplace a plain folder: both run
        assert round_(n, base)["checks"][0]["verdict"] == "PASS"
    workplace.rename(workplace.with_name("workplace-was"))
    workplace.symlink_to(target)
    for n, (base, root) in enumerate(zip(bases, ("~/workplace/vstatd-team", "${sample}")), start=3):
        started = len(bench.log.read_text().splitlines())
        wall = round_(n, base)
        row = wall["checks"][0]
        assert row["verdict"] == "BLOCKED" and "只读挂进" in row["reasons"][0], (base, row)
        assert f"{root} 这次不能用：{WHY['beside']}" in row["reasons"][0], (base, row)
        assert len(bench.log.read_text().splitlines()) == started  # no container was started
        assert wall["cases"][0]["owner"] is None  # a person's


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


# --- what a check's container reads of the scenario folder (as mcp/build since #92) ------------------------------- #

EVIDENCE_STAND_IN = """#!{python}
import sys
a = sys.argv[1:]
open(a[a.index("--results") + 1] + "/evidence.md", "w").write("the page\\n")
"""


def scenario(bench: Bench, knowledge: str = "folder") -> Path:
    """The scenario folder as the repository has it: rehearsal/ (the facilitators') beside checks/ and knowledge/, a
    README at its root, the shipped baseline in bench/baseline; *knowledge* a ``folder``, a ``link`` to one or
    ``none``. → the evidence page's stand-in script."""
    files = [("rehearsal/check-examples/notes.md", "a note\n"), ("README.md", "the sample\n"),
             ("bench/baseline/baseline-result.json", "{}\n"), ("checks/limits.json", "{}\n"),
             ("reference-project/CMakeLists.txt", "\n")]
    if knowledge == "folder":
        files.append(("knowledge/facts.md", "a fact\n"))
    for rel, text in files:
        (bench.dir / rel).parent.mkdir(parents=True, exist_ok=True)
        (bench.dir / rel).write_text(text, encoding="utf-8")
    if knowledge == "link":
        (bench.dir.parent / "elsewhere").mkdir()
        (bench.dir / "knowledge").symlink_to(bench.dir.parent / "elsewhere")
    page = bench.dir / "checks" / "evidence-page.sh"
    page.write_text(EVIDENCE_STAND_IN.format(python=sys.executable), encoding="utf-8")
    page.chmod(0o755)
    return page


def mounts_of(line: str) -> dict[str, bool]:
    """The host folders a docker run command line (or the stand-in docker's log line) mounts → writable."""
    words = shlex.split(line)
    return {words[i + 1].split(":")[0]: not words[i + 1].endswith(":ro") for i, w in enumerate(words[:-1]) if w == "-v"}


def assert_reads_checks_and_knowledge(line: str, sample: Path, root: Path, knowledge: bool = True, also=()) -> None:
    """*line* mounts the scenario's checks/, its knowledge/ (when *knowledge*), *also* and the run's folder *root*
    read-only and the folder it is given as ``--results`` writable, and nothing else: not the scenario folder, nor
    rehearsal/ or a folder above it."""
    got = mounts_of(line)
    words = line.split()
    results = words[words.index("--results") + 1]
    assert Path(results).parent.parent == root
    assert got == {str(sample / "checks"): False, **({str(sample / "knowledge"): False} if knowledge else {}),
                   str(root): False, results: True, **{str(p): False for p in also}}, line
    rehearsal = sample / "rehearsal"
    assert not [h for h in map(Path, got) if h == rehearsal or rehearsal in h.parents or h in rehearsal.parents], line


@pytest.mark.parametrize("knowledge", ["folder", "none", "link"])
def test_a_check_and_the_evidence_page_read_only_the_checks_and_the_knowledge(tmp_path, monkeypatch, knowledge):
    """From #92, the build server's same fix: the container had the whole scenario folder mounted, so a check, which
    runs the project's code, could read rehearsal/ (the facilitators') and return it in its log. Direct from the
    repository's scenario folder: checks/ and the knowledge/ beside it (when it is a folder, not a link), the run's
    folder writable, and the baseline the after-bench check is given (the shipped one, in bench/baseline)."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    bench = Bench(tmp_path, monkeypatch)
    monkeypatch.setenv("VSTATD_SAMPLE", str(bench.dir))  # how 设置 and the check before docker run find ${sample}
    page = scenario(bench, knowledge)
    team = team_of(bench, bench.check("static", owner="dev", args=["project", "triage"]),
                   bench.check("logdiff", owner="dev", args=["run", "baseline", "triage"], when="after_bench"))
    wt, head = repo(tmp_path)
    root, sample = wt.parents[1], bench.dir.resolve()
    triage, run, base = root / "triage.json", root / "bench" / "run-1", sample / "bench" / "baseline"
    run.mkdir(parents=True)
    for n, (phase, name) in enumerate((("before_bench", "static"), ("after_bench", "logdiff")), start=1):
        wall = run_round(bench, team, wt, head, n=n, phase=phase, triage=triage, run=run, baseline=base)
        assert wall["checks"][0]["verdict"] == "PASS", wall["checks"][0]["reasons"]
        line = (root / "results" / str(n) / f"{name}.cmd").read_text(encoding="utf-8")
        assert_reads_checks_and_knowledge(line, sample, root, knowledge == "folder", [base] if n == 2 else [])
    results = root / "results" / "rerun"
    results.mkdir()
    assert asyncio.run(checks.evidence_page([str(page)], team, results, triage)) == results / "evidence.md"
    assert_reads_checks_and_knowledge(bench.log.read_text().splitlines()[-1], sample, root, knowledge == "folder")


def test_in_the_installed_layout_the_checks_read_only_the_checks_and_the_knowledge(tmp_path, monkeypatch):
    """The same with the app installed by setup.sh (sample.json names the scenario folder, the run is under
    ~/workplace/vstatd-team): the release check, which is given every input, and the evidence page. A baseline in the
    scenario's rehearsal/ is refused by 设置 and, right before docker run, starts no container."""
    bench, data, round_, rel = installed(tmp_path, monkeypatch)
    page = scenario(bench)
    sample, root = bench.dir.resolve(), tmp_path / "home" / "workplace" / "vstatd-team" / "runs" / "r1"
    base = sample / "bench" / "baseline"
    assert round_(1, base)["checks"][0]["verdict"] == "PASS"
    line = (root / "results" / "1" / "release.cmd").read_text(encoding="utf-8")
    assert_reads_checks_and_knowledge(line, sample, root, also=[base])
    results = root / "results" / "rerun"
    results.mkdir()
    assert asyncio.run(checks.evidence_page([str(page)], rel, results, root / "triage.json")) == results / "evidence.md"
    assert_reads_checks_and_knowledge(bench.log.read_text().splitlines()[-1], sample, root)
    started = len(bench.log.read_text().splitlines())
    for n, keys in enumerate((sample / "rehearsal", sample / "rehearsal" / "check-examples"), start=2):
        # 不能在, not 不能包含: rehearsal/ itself is refused as being in it (_in_rehearsal), not as holding it
        assert "不能在 rehearsal/" in mod("settings").baseline_refused(os.path.realpath(keys), data)
        row = round_(n, keys)["checks"][0]
        assert row["verdict"] == "BLOCKED" and "不能在 rehearsal/" in row["reasons"][0], row
    assert len(bench.log.read_text().splitlines()) == started  # no container was started
    upper = sample / "REHEARSAL" / "check-examples"
    if upper.is_dir():  # a case-insensitive disk (macOS by default): another spelling of the same folder
        assert "不能在 rehearsal/" in mod("settings").baseline_refused(str(upper), data)


def test_a_baseline_in_rehearsal_is_refused_with_the_scenario_folder_inside_the_team_folder(tmp_path, monkeypatch):
    """From the independent review: the rule was judged under the root the baseline matched first, so with the
    scenario folder inside ~/workplace/vstatd-team a baseline in its rehearsal/ was below the team folder and let in."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    sample = home / "workplace" / "vstatd-team" / "sample"
    for d in ("checks", "reference-project", "rehearsal/check-examples", "bench/baseline"):
        (sample / d).mkdir(parents=True)
    monkeypatch.setenv("VSTATD_SAMPLE", str(sample))
    refused = mod("settings").baseline_refused
    assert refused(str(sample / "bench" / "baseline"), None) == ""
    assert "rehearsal/" in refused(str(sample / "rehearsal" / "check-examples"), None)


def test_a_baseline_holding_rehearsal_is_refused_with_the_scenario_folder_inside_the_team_folder(tmp_path,
                                                                                                 monkeypatch):
    """From the review of #97: only a baseline in rehearsal/ was refused, not one holding it, so with the scenario
    folder inside ~/workplace/vstatd-team the scenario folder itself was below the team folder and let in, and with it
    rehearsal/ was mounted into the checks' container. Its bench/baseline still is a baseline."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    sample = home / "workplace" / "vstatd-team" / "sample"
    for d in ("checks", "reference-project", "rehearsal/check-examples", "bench/baseline"):
        (sample / d).mkdir(parents=True)
    monkeypatch.setenv("VSTATD_SAMPLE", str(sample))
    refused = mod("settings").baseline_refused
    assert refused(os.path.realpath(sample / "bench" / "baseline"), None) == ""
    assert "不能包含 rehearsal/" in refused(os.path.realpath(sample), None)
    upper = sample.parent / "SAMPLE"
    if upper.is_dir():  # a case-insensitive disk (macOS by default): another spelling of the same folder
        assert "不能包含 rehearsal/" in refused(os.path.join(os.path.realpath(sample.parent), "SAMPLE"), None)


def test_a_baseline_holding_rehearsal_starts_no_container(tmp_path, monkeypatch):
    """From the review of #97: a round with the scenario folder (inside ~/workplace/vstatd-team) as the baseline is
    BLOCKED right before docker run and starts no container; with its bench/baseline the check runs."""
    tmp = tmp_path.resolve()  # on a Mac /var is /private/var
    home = tmp / "home"
    team_dir = home / "workplace" / "vstatd-team"
    bench, _, round_ = installed_at(tmp, monkeypatch, home=home, sample_parent=team_dir, sample_as=team_dir / "sample")
    scenario(bench)
    assert round_(1, bench.dir / "bench" / "baseline")["checks"][0]["verdict"] == "PASS"
    started = len(bench.log.read_text().splitlines())
    row = round_(2, bench.dir)["checks"][0]
    assert row["verdict"] == "BLOCKED" and "不能包含 rehearsal/" in row["reasons"][0], row
    assert len(bench.log.read_text().splitlines()) == started  # no container was started


def test_a_checks_folder_that_is_a_link_starts_no_container(tmp_path, monkeypatch):
    """From glayyiyi's review of 56ad320: the mounts followed a checks/ that is a symbolic link (here into rehearsal/),
    and mounted where it led and the knowledge/ beside that; mcp/build's ``real_dir`` refuses a link. Nothing is
    mounted: the check is BLOCKED for a person and the evidence page is not made, and neither starts a container."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    bench = Bench(tmp_path, monkeypatch)
    monkeypatch.setenv("VSTATD_SAMPLE", str(bench.dir))
    page = scenario(bench)
    team = team_of(bench, bench.check("static", owner="dev", args=["project", "triage"]))
    keys = bench.dir / "rehearsal"
    (bench.dir / "checks").rename(keys / "checks")
    (bench.dir / "checks").symlink_to(keys / "checks")
    (keys / "knowledge").mkdir()
    assert checks.check_dirs(str(page)) == []
    wt, head = repo(tmp_path)
    root = wt.parents[1]
    row = run_round(bench, team, wt, head, triage=root / "triage.json")["checks"][0]
    assert row["verdict"] == "BLOCKED" and row["reasons"] == [f"没跑：检查目录 {bench.dir / 'checks'} 是符号链接，"
                                                              "不跟着它挂进容器"], row
    results = root / "results" / "rerun"
    results.mkdir()
    assert asyncio.run(checks.evidence_page([str(page)], team, results, root / "triage.json")) is None
    assert "是符号链接" in (results / "evidence-page.run.log").read_text(encoding="utf-8")
    assert not bench.log.exists()  # no container was started


def test_a_link_above_the_checks_folder_or_a_script_that_is_a_link_mounts_only_the_checks_folder(tmp_path,
                                                                                               monkeypatch):
    """The inputs beside the review's: a link above checks/ (the scenario folder reached through a link, as setup.sh
    may record it) is followed, as the roots of 设置 are; a script that is itself a link (here into rehearsal/) mounts
    the folder it is written in, not the one it leads to. knowledge/ a link stays out (the earlier test)."""
    tmp = tmp_path.resolve()
    bench = Bench(tmp, monkeypatch)
    page = scenario(bench)
    (tmp / "via").symlink_to(bench.dir)
    sample = bench.dir
    assert checks.check_dirs(str(tmp / "via" / "checks" / page.name)) == [(str(sample / "checks"), False),
                                                                        (str(sample / "knowledge"), False)]
    link = sample / "checks" / "linked.sh"
    link.symlink_to(sample / "rehearsal" / "check-examples" / "notes.md")
    assert checks.check_dirs(str(link)) == [(str(sample / "checks"), False), (str(sample / "knowledge"), False)]
    # from the diff-only review: a team file's checks/../rehearsal/x.sh, also in another case, or a relative path
    # (the app's working folder) mounted rehearsal/ or that folder; nothing is mounted
    monkeypatch.chdir(sample / "rehearsal")
    for script in (sample / "checks" / ".." / "rehearsal" / "r.sh", sample / "checks" / ".." / "REHEARSAL" / "r.sh",
                   Path("check-examples") / "r.sh"):
        if script.parent.is_dir():  # REHEARSAL/ exists only on a case-insensitive disk
            assert checks.check_dirs(str(script)) == [] and checks.checks_refused(str(script)), script


def test_a_baseline_holding_the_checks_folders_rehearsal_is_refused_without_sample_json(tmp_path, monkeypatch):
    """From glayyiyi's review of 56ad320: the baseline was judged against the rehearsal/ of ${sample} and the team
    folder, but the mounts come from where the scripts are. With no sample.json (nor VSTATD_SAMPLE) and the scripts in
    ~/workplace/vstatd-team/<x>/checks, a baseline of <x> passed and mounted <x>/rehearsal. The rehearsal/ beside the
    checks folder is judged too: <x> and the team folder hold it, <x>/rehearsal/… is in it; <x>/bench/baseline runs."""
    tmp = tmp_path.resolve()
    home = tmp / "home"
    team_dir = home / "workplace" / "vstatd-team"
    team_dir.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("VSTATD_SAMPLE", raising=False)
    monkeypatch.setattr(mod("paths"), "APP_ROOT", tmp / "apps" / "vstatd-team")  # installed, and no sample.json
    bench = Bench(team_dir, monkeypatch)
    scenario(bench)
    team = team_of(bench, bench.check("release", owner=None, args=["project", "triage", "baseline"], when="release"))
    wt, head = repo(tmp / "work")
    x = bench.dir

    def round_(n, base):
        return run_round(bench, team, wt, head, n=n, phase="release", triage=wt.parents[1] / "triage.json",
                         baseline=base)["checks"][0]
    assert round_(1, x / "bench" / "baseline")["verdict"] == "PASS"
    started = len(bench.log.read_text().splitlines())
    # the team folder itself is no baseline at all (a baseline is below a root), with or without this rule
    for n, (base, why) in enumerate(((x, "不能包含 rehearsal/"), (team_dir, "只读挂进"),
                                     (x / "rehearsal" / "check-examples", "不能在 rehearsal/")), start=2):
        row = round_(n, base)
        assert row["verdict"] == "BLOCKED" and why in row["reasons"][0], (base, row)
    assert len(bench.log.read_text().splitlines()) == started  # no container was started


@pytest.mark.parametrize("which", ["triage", "run"])
def test_a_triage_or_run_that_leads_out_of_the_run_folder_starts_no_container(tmp_path, monkeypatch, which):
    """From the independent review: only the baseline was checked before docker run, and a triage or run directory
    resolving outside runs/<run> was mounted where it led. A check's container can write runs/<run>, so code an earlier
    check ran could leave a link there into rehearsal/. Only the baseline may lie outside the run's folder."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    bench = Bench(tmp_path, monkeypatch)
    monkeypatch.setenv("VSTATD_SAMPLE", str(bench.dir))
    scenario(bench)
    team = team_of(bench, bench.check("release", owner=None, args=["project", "triage", "run"], when="release"))
    wt, head = repo(tmp_path)
    root = wt.parents[1]
    triage, run = root / "triage.json", root / "bench" / "run-1"
    run.mkdir(parents=True)
    triage.write_text("{}\n", encoding="utf-8")
    first = run_round(bench, team, wt, head, n=1, phase="release", triage=triage, run=run)
    assert first["checks"][0]["verdict"] == "PASS", first["checks"][0]
    started = len(bench.log.read_text().splitlines())
    keys = bench.dir / "rehearsal" / "check-examples"
    if which == "triage":
        triage.unlink()
        triage.symlink_to(keys / "notes.md")
    else:
        shutil.rmtree(run)
        run.symlink_to(keys)
    row = run_round(bench, team, wt, head, n=2, phase="release", triage=triage, run=run)["checks"][0]
    assert row["verdict"] == "BLOCKED" and f"--{which} 指向 run 文件夹之外的" in row["reasons"][0], row
    assert len(bench.log.read_text().splitlines()) == started  # no container was started


PROBE = """#!/bin/sh
exec python3 - <<'EOF'
import os
for p in {paths!r}:
    try:
        print(p, sorted(os.listdir(p)) if os.path.isdir(p) else open(p).read().strip())
    except OSError as e:
        print(p, "ERROR", type(e).__name__)
EOF
"""


def test_in_the_container_a_check_cannot_read_rehearsal(tmp_path, monkeypatch):
    """What run_checks mounts for a check, used by a program in the build container in the check's place: it reads
    checks/ and knowledge/, and not rehearsal/ (the facilitators') or the rest of the scenario folder (#92's probe)."""
    image = os.environ.get("VSTATD_BUILD_IMAGE") or f"vstatd-build:{checks.host_arch()}"
    docker = shutil.which("docker")
    if not docker or subprocess.run([docker, "image", "inspect", image], capture_output=True, timeout=60).returncode:
        pytest.skip(f"needs Docker and the {image} image")
    bench = Bench(tmp_path, monkeypatch)
    scenario(bench)
    bench.runner = {"docker": [docker, "run", "--rm"], "image": image}
    sample = bench.dir.resolve()
    paths = [sample / "rehearsal" / "check-examples" / "notes.md", sample / "rehearsal", sample / "README.md",
             sample / "checks" / "limits.json", sample / "knowledge" / "facts.md"]
    team = team_of(bench, bench.check("probe", owner="dev"))
    (bench.dir / "checks" / "probe.sh").write_text(PROBE.format(paths=[str(p) for p in paths]), encoding="utf-8")
    wt, head = repo(tmp_path)
    run_round(bench, team, wt, head)
    log = (wt.parents[1] / "results" / "1" / "probe.run.log").read_text(encoding="utf-8")
    lines = log.splitlines()[-len(paths):]
    assert [ln.split(" ", 2)[1] == "ERROR" for ln in lines] == [True, True, True, False, False], log
    assert lines[-1] == f"{paths[-1]} a fact", log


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
    cancelled."""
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
    """A check writes the round's results folder; what the app opens there afterwards must be its own file."""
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
    # the board and the scorecard read the checks' results too
    assert [mod(m)._json(results / "folder.json") for m in ("board", "scorecard")] == [None, None]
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
