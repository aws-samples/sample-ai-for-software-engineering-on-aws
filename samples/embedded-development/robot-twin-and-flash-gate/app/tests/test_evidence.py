"""Step 15's evidence page (#109, evidence/README.md): after the rerun the app writes the run's action entries to
``<results>/bench-actions.jsonl`` as its other result files, runs the team file's ``evidence_page`` in the check runner
mounted as a check (its parts of the scenario and the run's folder read-only, only the rerun's results writable), and enables
sign-off only with the page the generator wrote. The generator here is the scenario's real one (a copy in the test's
scenario folder, robotkit.scenario), run on the host by a stand-in docker."""

import asyncio
import hashlib
import json
import subprocess
import time
from pathlib import Path

from robotkit import SCENARIO, Checks, fake_docker, make_run, scenario, team
from teamkit import FakeManager, mod
from test_robot import run_to_review, to_the_end

robot, team_mod, paths = mod("robot"), mod("team"), mod("paths")

FW, LIB = b"rb1 controller image of alice's change", b"\x7fELF twin library"
FLASH_ID = "20261214T102500-flash-3fa1"  # the request test_robot.bench_state leaves at the console
TWIN = "rb1-twin-a11ce0000001"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_results(results: Path, commit: str | None, twin_commit: str | None = None) -> None:
    """What the real checks leave in a results folder, enough for the evidence page and robot.evidence_problems:
    build.json with both digests and their files, both SBOMs, fidelity.json and twin.json with the twin version and
    no commit of their own (check_fidelity.py and check_twin.py record none), and the other checks as robotkit.Checks
    writes them (with *commit*)."""
    arts = results / "artifacts"
    arts.mkdir(parents=True, exist_ok=True)
    (arts / "rb1_fw.bin").write_bytes(FW)
    (arts / "librb1_fil.so").write_bytes(LIB)

    def put(name, verdict="PASS", tier=None, commit_=commit, **details):
        (results / f"{name}.json").write_text(json.dumps(
            {"check": name, "verdict": verdict, "tier": tier, "commit": commit_, "local": False, "reasons": [],
             "summary": verdict, **({"details": details} if details else {})}), encoding="utf-8")
    put("build", tier="n/a", artifacts={
        "controller_image": {"path": str(arts / "rb1_fw.bin"), "sha256": sha(FW)},
        "twin_library": {"path": str(arts / "librb1_fil.so"), "sha256": sha(LIB)}})
    for name in ("static", "size", "trace", "sbom"):
        put(name, tier="n/a")
    put("unit", tier="mock")
    put("fidelity", tier="simulation", commit_=twin_commit, twin_version=TWIN, pushes=[{"passed": True}] * 12,
        max_peak_err_rel=0.08, max_stable_err_s=0.1, max_j_err_n_s=0.02)
    put("twin", tier="simulation", commit_=twin_commit, twin_version=TWIN)
    for name, image in (("rb1_fw.spdx.json", FW), (robot.BOOTLOADER_SBOM, b"bootloader")):
        (arts / name).write_text(json.dumps({
            "spdxVersion": "SPDX-2.3", "name": name, "files": [{"checksums": [{"algorithm": "SHA256",
                                                                               "checksumValue": sha(image)}]}],
            "packages": [{"name": "rb1-fw", "versionInfo": "1.0", "licenseConcluded": "MIT-0"}]}), encoding="utf-8")


class RerunChecks(Checks):
    """robotkit.Checks, and in the rerun's results folder what the real checks write (write_results). *then*: what a
    check container leaves there besides (a link, a changed file), before the app's steps after the checks."""

    def __init__(self, then=None):
        super().__init__()
        self.then = then

    async def __call__(self, run_wt, team_, *, head="", results=None, **kw):
        wall = await super().__call__(run_wt, team_, head=head, results=results, **kw)
        if Path(results).name == "rerun":
            write_results(Path(results), head)
            if self.then:
                self.then(Path(results))
        return wall


def rerun_to_the_end(tmp_path, monkeypatch, then=None):
    """A run in direct mode through its flash and test move (each as after a person's approval at the console, the
    flash recorded in the bench's action record as gate.py records it) and its rerun, until it ends. → the run."""
    state = tmp_path / "bench" / "state"

    async def plan(cfg, results, out, sequence, log):
        return {"sequence": sequence, "image": str(out / "i.bin"), "manifest": str(out / "m.json"), "commit": "c" * 40,
                "payload_digest": "c0ffee" + "0" * 58, "payload_size": 262144, "build_digest": sha(FW),
                "signed_with": robot.SIGNED_BY_TEST_KEY, "results": str(results)}

    async def gate(cfg, args, log, rid, **kw):
        if args[0] == "state":
            return 0, json.dumps({"lease": {"holder": f"rb1-team {rid}", "expires": time.time() + 900}}), ""
        if args[0] == "lease":
            return 0, json.dumps({"holder": f"rb1-team {rid}", "token": "t0k3n-fake"}), ""
        if args[0] == "flash":
            entry = {"at": "2026-12-14T10:27:00Z", "event": "flash", "id": FLASH_ID, "result": "confirmed",
                     "digests": {"build": sha(FW), "payload": "c0ffee" + "0" * 58, "manifest": "d" * 64},
                     "kept": {"sequence": 2, "build_digest": sha(FW), "selftest": 0}}
            with (state / "actions.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({"at": "2026-12-14T10:26:00Z", "event": "decision", "id": FLASH_ID,
                                    "verdict": "approved", "by": "alice"}) + "\n" + json.dumps(entry) + "\n")
            return 0, json.dumps(entry), ""
        return 0, json.dumps({"id": "20261214T103100-move-0b1c", "result": "done"}), ""
    monkeypatch.setattr(robot, "flash_plan", plan)
    monkeypatch.setattr(robot, "gate", gate)
    run, tests, ticks = run_to_review(tmp_path, monkeypatch, tests=RerunChecks(then))
    to_the_end(run)
    return run


def docker_runs(tmp_path):
    return [json.loads(line) for line in (tmp_path / "docker" / "docker.log").read_text(encoding="utf-8").splitlines()]


def test_a_rerun_runs_the_real_generator_in_the_check_runner_and_reaches_sign_off_with_its_page(tmp_path, monkeypatch):
    run = rerun_to_the_end(tmp_path, monkeypatch)
    rerun = run.s["rerun"]
    results = Path(rerun["results"])
    assert rerun["release"] == {"verdict": "PASS", "summary": "签字前的独立重跑和证据核对", "reasons": []}, rerun["release"]
    assert run.s["status"] == "done" and run.sign_block() == ""
    page = results / "evidence.md"
    assert rerun["evidence"] == str(page) and page.is_file() and not page.is_symlink()
    text = page.read_text(encoding="utf-8")
    assert f"Source commit: `{rerun['head']}`" in text and f"`{sha(FW)}`" in text and TWIN in text
    assert f"Flash `{FLASH_ID}`: approved by alice" in text and "(the controller image of this rerun)" in text
    # the bench record the page was made from: this run's entries of the action record, as robot.actions_of gives them
    lines = (results / robot.BENCH_ACTIONS).read_text(encoding="utf-8").splitlines()
    assert [json.loads(x) for x in lines] == robot.actions_of(run.team["robot"], run.rid)
    assert [json.loads(x)["event"] for x in lines] == ["request", "decision", "flash"]
    # in the check runner, mounted as a check: what it reads of the scenario and the run's folder read-only, only the
    # results writable (each part: test_mounts.py)
    (cmd,) = [a for a in docker_runs(tmp_path) if any(w.endswith("/evidence/evidence-page.sh") for w in a)]
    sample, root = Path(run.team["evidence_page"][0]).resolve().parents[1], results.parents[1]
    mounts = [cmd[i + 1] for i, w in enumerate(cmd) if w == "-v"]
    assert mounts == [*(f"{sample / p}:{sample / p}:ro" for p in ("evidence", "checks", "README.md")),
                      f"{root}:{root}:ro", f"{results}:{results}"], mounts
    assert cmd[cmd.index("rb1-build") + 1:] == [str(sample / "evidence" / "evidence-page.sh"), "--results", str(results)]
    assert (results / "evidence-page.cmd").is_file() and "evidence page:" in (results / "evidence-page.run.log").read_text()


def test_a_link_a_check_left_at_bench_actions_is_replaced_not_written_through(tmp_path, monkeypatch):
    outside = tmp_path / "outside.txt"
    outside.write_text("untouched\n", encoding="utf-8")
    run = rerun_to_the_end(tmp_path, monkeypatch, then=lambda r: (r / robot.BENCH_ACTIONS).symlink_to(outside))
    results = Path(run.s["rerun"]["results"])
    assert outside.read_text(encoding="utf-8") == "untouched\n"
    actions = results / robot.BENCH_ACTIONS
    assert not actions.is_symlink() and actions.is_file()
    assert json.loads(actions.read_text(encoding="utf-8").splitlines()[-1])["event"] == "flash"
    assert run.s["rerun"]["release"]["verdict"] == "PASS" and run.sign_block() == ""


def test_a_generator_that_refuses_holds_the_run_with_what_it_said(tmp_path, monkeypatch):
    def tamper(results):
        (results / "artifacts" / "rb1_fw.bin").write_bytes(b"another image")  # not the one build.json recorded
        (results / "evidence.md").write_text("# a page left from before\n", encoding="utf-8")
    run = rerun_to_the_end(tmp_path, monkeypatch, then=tamper)
    rerun = run.s["rerun"]
    rel, results = rerun["release"], Path(rerun["results"])
    assert rel["verdict"] == "BLOCKED", rel
    why = rel["reasons"][0]
    assert why.startswith("没有证据页：evidence-page.sh 退出码 1：evidence-page: refused, no page written: "), why
    assert "artifacts/rb1_fw.bin no longer has the SHA-256 build.json recorded" in why
    held = run.s["bench"]["held"]
    assert held["code"] == "hold.release" and "refused, no page written" in held["why"]
    assert run.s["status"] == "failed" and "没有证据页" in run.sign_block()
    assert rerun["evidence"] is None and not (results / "evidence.md").exists()
    assert not any("不是同一个提交" in r for r in rel["reasons"])


def test_without_a_generator_or_a_page_there_is_no_evidence(tmp_path, monkeypatch):
    """What else reaches team._evidence_page: no evidence_page in the team file; a generator that exits 0 and writes
    nothing; one that exits with another status. Each is a reason the rerun holds; a page left before is not used."""
    sample = scenario(tmp_path)
    log = fake_docker(tmp_path / "docker", monkeypatch)
    t = team(sample, tmp_path / "bench")
    run = make_run(tmp_path, FakeManager(), Checks(), team_=t)
    root = tmp_path / "runs" / run.rid
    results = root / "results" / "rerun"
    results.mkdir(parents=True)

    def ask(page):
        run.team = {**t, "evidence_page": page} if page else {k: v for k, v in t.items() if k != "evidence_page"}
        (results / "evidence.md").write_text("# a page left from before\n", encoding="utf-8")
        return asyncio.run(run._evidence_page(results, root))
    assert ask(None) == ["没有证据页：团队文件没写 evidence_page（证据页生成器）"]
    stand_in = sample / "evidence" / "silent.sh"  # in the scenario's evidence/, the folder that is mounted for it
    stand_in.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    stand_in.chmod(0o755)
    assert ask([str(stand_in)]) == ["没有证据页：evidence-page.sh 退出码 0，但没有写出 evidence.md"]
    stand_in.write_text("#!/bin/sh\necho 'evidence-page: usage error: alice' >&2\nexit 2\n", encoding="utf-8")
    assert ask([str(stand_in)]) == ["没有证据页：evidence-page.sh 退出码 2：evidence-page: usage error: alice"]
    assert not (results / "evidence.md").exists()
    assert len(log.read_text(encoding="utf-8").splitlines()) == 2  # no generator: nothing was run for it


def test_the_team_file_names_the_scenarios_generator():
    t = paths.expand(json.loads((SCENARIO / "app" / "team" / "team-rb1.json").read_text(encoding="utf-8")), SCENARIO)
    (exe,) = t["evidence_page"]
    assert Path(exe) == SCENARIO / "evidence" / "evidence-page.sh" and Path(exe).is_file()
    assert Path(exe).stat().st_mode & 0o111  # the check runner runs it as a command
    assert team_mod.check_team(t)["evidence_page"] == [exe]


def test_the_commit_check_ignores_results_that_record_no_commit_as_the_generator_does(tmp_path):
    """fidelity.json and twin.json record no commit (check_fidelity.py, check_twin.py): a rerun of one real commit is
    one commit, as evidence_page.py counts it; two real commits are still two."""
    results = tmp_path / "rerun"
    write_results(results, "c" * 40)
    flash = [{"id": FLASH_ID, "result": "confirmed", "kept": {"sequence": 2}}]
    assert robot.evidence_problems(results, flash, {"build_digest": sha(FW)}) == []
    static = json.loads((results / "static.json").read_text(encoding="utf-8"))
    (results / "static.json").write_text(json.dumps({**static, "commit": "d" * 40}), encoding="utf-8")
    assert "重跑的检查判的不是同一个提交（2 个）" in robot.evidence_problems(results, flash, {"build_digest": sha(FW)})
    # the generator refuses both: two commits, and results of which none names a commit
    gen = SCENARIO / "evidence" / "evidence-page.sh"
    two = subprocess.run([str(gen), "--results", str(results)], capture_output=True, text=True, timeout=60)
    assert two.returncode == 1 and "more than one commit" in two.stderr, two.stderr
    none = tmp_path / "none"
    write_results(none, None)
    got = subprocess.run([str(gen), "--results", str(none)], capture_output=True, text=True, timeout=60)
    assert got.returncode == 1 and "records no commit" in got.stderr, got.stderr
