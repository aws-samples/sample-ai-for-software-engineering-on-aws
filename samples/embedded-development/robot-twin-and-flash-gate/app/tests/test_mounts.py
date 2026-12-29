"""What the containers of direct mode see of the scenario folder (checks.direct_mounts, Lin's review of d45ffed): each
check, the push tests and the evidence page get the parts the robot build server gives them (mcp/build/rb1build/
core.py CHECK_SANDBOX), the run's folder read-only and only the round's results writable; never rehearsal/, the
scenario folder or a folder above it. A part that is a link, or a script that resolves into rehearsal/, is BLOCKED and
no container is started. Last, the same in Docker's own containers (skipped without the images)."""

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from robotkit import SCENARIO, TEAM_FILE, Checks, make_run, scenario, team
from teamkit import FakeManager, mod
from test_checks import repo

checks, robot = mod("checks"), mod("robot")

BUILD_LIKE = ["checks", "knowledge"]
PUSH = ["twin/model", "twin/harness", "twin/identify", "reference-project/tools"]
# the full mount set of each check's container, written out here and not taken from checks.SCENARIO_PARTS
EXPECTED = {**{c: BUILD_LIKE for c in ("build", "static", "unit", "size", "sbom")},
            "trace": BUILD_LIKE + ["twin/README.md", "twin/model", "twin/harness", "twin/tests", "twin/identify",
                                   "twin/params.yaml"],
            "fidelity": BUILD_LIKE + PUSH + ["twin/fidelity", "twin/data/recorded-pushes"],
            "twin": BUILD_LIKE + PUSH + ["twin/fidelity"]}
PLANTED = "rehearsal/planted/planted.json"


def full_scenario(tmp: Path) -> Path:
    """robotkit.scenario with every part of the twin a check reads, twin/data's recorded and diagnostic pushes, and a
    rehearsal/ with a file planted in it."""
    s = scenario(tmp).resolve()
    for d in ("twin/model", "twin/identify", "twin/tests", "twin/fidelity", "twin/data/recorded-pushes",
              "twin/data/recorded-pushes-diagnostic", "rehearsal/planted", "rehearsal/scripts"):
        (s / d).mkdir(parents=True, exist_ok=True)
    for f, text in (("twin/README.md", "# twin\n"), ("twin/params.yaml", "fact: MASS-TOTAL\n"),
                    ("twin/data/recorded-pushes/manifest.json", "recorded\n"),
                    ("twin/data/recorded-pushes-diagnostic/manifest.json", "diagnostic\n"),
                    (PLANTED, '{"planted": "alice"}\n'), ("rehearsal/scripts/static.sh", "#!/bin/sh\nexit 0\n")):
        (s / f).write_text(text, encoding="utf-8")
    return s


def recording_exec(monkeypatch) -> list[list[str]]:
    """checks._exec replaced: each container's command line is recorded and not run; a check's script "passes"
    (its result file written), so that a check that comes after another runs too. → the recorded lines."""
    ran: list[list[str]] = []

    async def fake(cmd, log, timeout, name, runner=None):
        ran.append(list(cmd))
        script = next((w for w in cmd if w.endswith(".sh")), "")
        if Path(script).parent.name == "checks":
            res, check = Path(cmd[cmd.index("--results") + 1]), Path(script).stem
            (res / f"{check}.json").write_text(json.dumps({"check": check, "verdict": "PASS", "reasons": [],
                                                           "tier": None, "summary": ""}), encoding="utf-8")
        return 0, ""
    monkeypatch.setattr(checks, "_exec", fake)
    return ran


def mounts_of(cmd: list[str]) -> list[str]:
    return [cmd[i + 1] for i, w in enumerate(cmd) if w == "-v"]


def assert_mounts(cmd: list[str], sample: Path, parts: list[str], root: Path, results: Path) -> None:
    """The container's mounts are exactly *parts* of *sample* read-only, *root* read-only and *results* writable, and
    none is rehearsal/, in it or above it (the scenario folder and its parents are above it)."""
    mounts = mounts_of(cmd)
    want = [f"{sample / p}:{sample / p}:ro" for p in parts] + [f"{root}:{root}:ro", f"{results}:{results}"]
    assert sorted(mounts) == sorted(want) and len(mounts) == len(want), mounts
    rehearsal = sample / "rehearsal"
    for m in mounts:
        p = Path(m.split(":")[0])
        assert not (rehearsal.is_relative_to(p) or p.is_relative_to(rehearsal)), m
    assert not any("rehearsal" in w for w in cmd), cmd


def round_of(tmp_path, t):
    wt, head = repo(tmp_path)
    root = wt.parents[1]
    results = root / "results" / "1"
    wall = asyncio.run(checks.run_checks(wt, t, head=head, results=results, run=results / robot.TWIN_RUN))
    return wall, root, results


def script_of(cmd: list[str]) -> str:
    return Path(next(w for w in cmd if w.endswith(".sh"))).stem


def test_each_check_mounts_only_its_parts_of_the_scenario_and_never_rehearsal(tmp_path, monkeypatch):
    s = full_scenario(tmp_path)
    ran = recording_exec(monkeypatch)
    wall, root, results = round_of(tmp_path, team(s, tmp_path / "bench"))
    assert {r["name"]: r["verdict"] for r in wall["checks"]} == {c: "PASS" for c in EXPECTED}, wall["checks"]
    by = {script_of(c): c for c in ran}
    assert sorted(by) == sorted(EXPECTED) and len(ran) == len(EXPECTED)
    for name, parts in EXPECTED.items():
        assert_mounts(by[name], s, parts, root, results)
    # the diagnostic pushes beside the recorded ones are no check's
    assert not any("recorded-pushes-diagnostic" in m for c in ran for m in mounts_of(c))


def stage(results: Path) -> None:
    """A passing build.json with its twin library, staged for push.py (robot.stage_twin)."""
    lib = b"\x7fELF twin library"
    (results / "artifacts").mkdir(parents=True)
    (results / "artifacts" / "librb1_fil.so").write_bytes(lib)
    (results / "build.json").write_text(json.dumps({
        "check": "build", "verdict": "PASS", "commit": "c" * 40, "local": False, "details": {"artifacts": {
            "twin_library": {"path": "librb1_fil.so", "sha256": hashlib.sha256(lib).hexdigest()}}}}))
    assert robot.stage_twin(results) == ""


def test_the_push_tests_and_the_evidence_page_mount_only_what_they_read(tmp_path, monkeypatch):
    s = full_scenario(tmp_path)
    t = team(s, tmp_path / "bench")
    ran = recording_exec(monkeypatch)
    root = tmp_path / "runs" / "r1"
    results = root / "results" / "1"
    stage(results)
    assert asyncio.run(robot.push_tests(t, results))["verdict"] == "PASS"
    (push,) = ran
    assert_mounts(push, s, ["checks", "knowledge", *PUSH], root, results)
    rerun = root / "results" / "rerun"
    rerun.mkdir(parents=True)
    assert asyncio.run(checks.evidence_page(t, rerun, root)) == (0, "")
    assert_mounts(ran[1], s, ["checks", "evidence", "README.md"], root, rerun)


def _link(path: Path, to: Path) -> None:
    shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink(missing_ok=True)
    path.symlink_to(to)


# (what is planted, the checks that still run, the words each of the others' reasons has)
LINKED = {
    "knowledge-link": (lambda s: _link(s / "knowledge", s / "rehearsal" / "planted"), [], "符号链接"),
    "checks-link": (lambda s: (shutil.copytree(s / "checks", s / "rehearsal" / "checks"),
                               _link(s / "checks", s / "rehearsal" / "checks")), [], "在 rehearsal/ 里"),
    "twin-link": (lambda s: (shutil.move(s / "twin", s / "rehearsal" / "twin"), (s / "twin").symlink_to(
        s / "rehearsal" / "twin")), ["build", "static", "unit", "size", "sbom"], "符号链接"),
    "twin-model-link": (lambda s: _link(s / "twin" / "model", s / "rehearsal" / "planted"),
                        ["build", "static", "unit", "size", "sbom"], "符号链接"),
    "recorded-pushes-link": (lambda s: _link(s / "twin" / "data" / "recorded-pushes", s / "rehearsal" / "planted"),
                             ["build", "static", "unit", "size", "sbom", "trace"], "符号链接"),
    "hard-link": (lambda s: (os.unlink(s / "twin" / "params.yaml"), os.link(s / PLANTED, s / "twin" / "params.yaml")),
                  ["build", "static", "unit", "size", "sbom", "fidelity", "twin"], "硬链接"),
    "script-link": (lambda s: _link(s / "checks" / "static.sh", s / "rehearsal" / "scripts" / "static.sh"),
                    ["build", "unit", "size", "trace", "sbom", "fidelity", "twin"], "在 rehearsal/ 里"),
}


@pytest.mark.parametrize("case", sorted(LINKED))
def test_a_linked_part_is_blocked_and_starts_no_container(tmp_path, monkeypatch, case):
    plant, still, words = LINKED[case]
    s = full_scenario(tmp_path)
    t = team(s, tmp_path / "bench")
    plant(s)
    ran = recording_exec(monkeypatch)
    wall, _, _ = round_of(tmp_path, t)
    assert sorted(script_of(c) for c in ran) == sorted(still), ran
    for r in wall["checks"]:
        if r["name"] in still:
            assert r["verdict"] == "PASS", r
        elif r["name"] == "twin" and "fidelity" not in still:  # after fidelity, which did not pass
            assert r["verdict"] == "BLOCKED" and "fidelity 还没通过" in r["reasons"][0], r
        else:
            assert r["verdict"] == "BLOCKED" and r["reasons"][0].startswith("没跑：") and words in r["reasons"][0], r
            assert r["summary"] == "检查目录不能挂进容器", r
    for c in ran:
        assert not any("rehearsal" in w for w in c), c


def test_a_check_written_into_rehearsal_is_blocked(tmp_path, monkeypatch):
    """A team file's command whose folder resolves into rehearsal/ (``checks/../rehearsal/...``), whatever its case."""
    s = full_scenario(tmp_path)
    t = team(s, tmp_path / "bench")
    (s / "rehearsal" / "Checks").mkdir()
    (s / "rehearsal" / "Checks" / "unit.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    for c in t["checks"]:
        if c["name"] == "static":
            c["command"] = [str(s / "checks" / ".." / "rehearsal" / "scripts" / "static.sh")]
        if c["name"] == "unit":
            c["command"] = [str(s / "REHEARSAL" / ".." / "rehearsal" / "Checks" / "unit.sh")]
    ran = recording_exec(monkeypatch)
    wall, _, _ = round_of(tmp_path, t)
    rows = {r["name"]: r for r in wall["checks"]}
    for name in ("static", "unit"):
        assert rows[name]["verdict"] == "BLOCKED" and "在 rehearsal/ 里" in rows[name]["reasons"][0], rows[name]
    assert "static" not in [script_of(c) for c in ran] and "unit" not in [script_of(c) for c in ran]


def test_the_push_tests_and_the_evidence_page_through_a_link_start_no_container(tmp_path, monkeypatch):
    s = full_scenario(tmp_path)
    t = team(s, tmp_path / "bench")
    ran = recording_exec(monkeypatch)
    root = tmp_path / "runs" / "r1"
    results = root / "results" / "1"
    stage(results)
    shutil.move(s / "twin" / "harness", tmp_path / "harness")  # a link out of the scenario, not into rehearsal/
    (s / "twin" / "harness").symlink_to(tmp_path / "harness")
    got = asyncio.run(robot.push_tests(t, results))
    assert got["verdict"] == "BLOCKED" and got["why"].startswith("没跑：") and "符号链接" in got["why"], got
    assert json.loads((results / "push-summary.json").read_text())["verdict"] == "BLOCKED"
    shutil.move(s / "evidence", s / "rehearsal" / "evidence")
    (s / "evidence").symlink_to(s / "rehearsal" / "evidence")
    rerun = root / "results" / "rerun"
    rerun.mkdir(parents=True)
    rc, why = asyncio.run(checks.evidence_page(t, rerun, root))
    assert rc is None and why.startswith("没跑：") and "rehearsal/" in why, why
    assert (rerun / "evidence-page.run.log").read_text(encoding="utf-8").startswith("没跑：")
    assert ran == []


def test_push_tests_that_may_not_be_mounted_hold_the_fidelity_check(tmp_path, monkeypatch):
    """team._prepare before fidelity: push tests BLOCKED by their mounts (here a team file whose push.py is in
    rehearsal/) start no container, and the fidelity check is BLOCKED with their reason."""
    s = full_scenario(tmp_path)
    t = team(s, tmp_path / "bench")
    t["twin"] = {**t["twin"], "push": ["python3", str(s / "rehearsal" / "twin" / "harness" / "push.py")]}
    ran = recording_exec(monkeypatch)
    run = make_run(tmp_path, FakeManager(), Checks(), team_=t)
    results = tmp_path / "runs" / run.rid / "results" / "1"
    stage(results)
    why = asyncio.run(run._prepare("fidelity", results, s / "reference-project", "c" * 40, {}))
    assert why.startswith("推测试没跑：") and "在 rehearsal/ 里" in why, why
    assert ran == []


def test_the_run_folder_may_not_be_the_scenario_above_it_or_in_rehearsal(tmp_path):
    s = full_scenario(tmp_path)
    script = str(s / "checks" / "build.sh")
    assert isinstance(checks.direct_mounts(script, "checks", "build", [(str(tmp_path / "runs"), False)]), list)
    for bad in (s, s.parent, s / "rehearsal" / "runs" / "r1", s / "twin" / "Rehearsal"):
        why = checks.direct_mounts(script, "checks", "build", [(str(bad), True)])
        assert isinstance(why, str) and ("之上" in why or "rehearsal/" in why), (bad, why)
    assert "不是绝对路径" in checks.direct_mounts("checks/build.sh", "checks", "build", [])
    shutil.rmtree(s / "knowledge")
    assert checks.direct_mounts(script, "checks", "build", []) == "场景里没有 knowledge/"


# --- in Docker's own containers ------------------------------------------------------------------------------------ #

PROBE = """#!/bin/sh
exec python3 - <<'EOF'
import os
for p in {paths!r}:
    try:
        print(p, sorted(os.listdir(p)) if os.path.isdir(p) else (open(p).read().strip().splitlines() or [""])[0])
    except OSError as e:
        print(p, "ERROR", type(e).__name__)
EOF
"""


@pytest.mark.parametrize("check, image", [("build", "rb1-build"), ("fidelity", "rb1-twin-fidelity")])
def test_in_the_container_a_check_cannot_read_rehearsal(tmp_path, check, image):
    """What run_checks mounts for a check, used by a program in the check's image in the check's place: it reads
    checks/ and knowledge/ (and fidelity the recorded pushes), and not rehearsal/, the scenario page or the diagnostic
    pushes (in-vehicle #97's probe)."""
    docker = shutil.which("docker")
    if not docker or subprocess.run([docker, "image", "inspect", image], capture_output=True, timeout=60).returncode:
        pytest.skip(f"needs Docker and the {image} image")
    s = full_scenario(tmp_path)
    t = team(s, tmp_path / "bench")
    t["check_runner"] = {**t["check_runner"], "docker": [docker, "run", "--rm"], "image": "rb1-build"}
    assert next(c for c in t["checks"] if c["name"] == check).get("image", "rb1-build") == image
    paths = [s / PLANTED, s / "rehearsal", s / "README.md", s / "twin" / "data" / "recorded-pushes-diagnostic",
             s / "checks" / "limits.json", s / "knowledge",
             s / "twin" / "data" / "recorded-pushes" / "manifest.json"]
    (s / "checks" / f"{check}.sh").write_text(PROBE.format(paths=[str(p) for p in paths]), encoding="utf-8")
    (s / "checks" / f"{check}.sh").chmod(0o755)
    wt, head = repo(tmp_path)
    results = wt.parents[1] / "results" / "1"
    asyncio.run(checks.run_checks(wt, t, head=head, results=results, run=results / robot.TWIN_RUN, only=[check]))
    log = (results / f"{check}.run.log").read_text(encoding="utf-8")
    lines = log.splitlines()[-len(paths):]
    assert [ln.split(" ", 2)[1] == "ERROR" for ln in lines] == [True, True, True, True, False, False,
                                                                 check != "fidelity"], log
    assert lines[4].startswith(f"{paths[4]} {{"), log
    if check == "fidelity":
        assert lines[-1] == f"{paths[-1]} recorded", log


TWIN_PROBE = """import sys
sys.path.insert(0, {lib!r})
import check_fidelity
class Result:
    def reason(self, why):
        print("REASON", why)
env = check_fidelity.twin_environment(Result())
print("MODULE", env and env[0].__name__)
if env:
    print("VERSION", env[0]._twin_modules()[1].twin_version())
"""


@pytest.mark.parametrize("check", ["fidelity", "twin"])
def test_in_the_team_files_image_the_twin_checks_find_the_fidelity_module_and_the_twin(check):
    """Lin's review of 61e1a90: fidelity and twin ran in rb1-twin, which has no PyArrow, so fidelity.py could not be
    imported and both were BLOCKED on every run. In the image the team file gives them, with the mounts direct_mounts
    gives them of the real scenario, check_fidelity.twin_environment returns the module and the twin names its
    version."""
    image = next(c for c in json.loads(TEAM_FILE.read_text(encoding="utf-8"))["checks"] if c["name"] == check)["image"]
    docker = shutil.which("docker")
    if not docker or subprocess.run([docker, "image", "inspect", image], capture_output=True, timeout=60).returncode:
        pytest.skip(f"needs Docker and the {image} image")
    s = SCENARIO.resolve()
    mounts = checks.direct_mounts(str(s / "checks" / f"{check}.sh"), "checks", check, [])
    assert isinstance(mounts, list), mounts
    code = TWIN_PROBE.format(lib=str(s / "checks" / "lib"))
    runner = {"docker": [docker, "run", "--rm"], "image": image}
    cmd = checks.docker_command(runner, mounts, ["python3", "-B", "-c", code])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "REASON" not in r.stdout and "MODULE fidelity" in r.stdout, r.stdout + r.stderr
    version = [ln.split(" ", 1)[1] for ln in r.stdout.splitlines() if ln.startswith("VERSION ")]
    assert len(version) == 1 and re.fullmatch(r"rb1-twin-[0-9a-f]{12}", version[0]), r.stdout
