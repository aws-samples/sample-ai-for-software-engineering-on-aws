"""需求冻结 (D4 step 3, D5): the person operating the app approves the freeze on the board and the app writes
checks/frozen.json in #72's format; an agent can neither approve it nor write the record; a frozen file changed
afterwards is a FAIL, whoever changed it (HL-8); a change of the requirement ends the run.

Every verdict here is main's own checks/lib/check_trace.py, copied with the scenario's knowledge (robotkit.scenario):
no stand-in decides what is open or whether the record holds. A test of what is open makes its copy's facts open as
main had them before #113 froze them (robotkit.open_values): PUSH-RATED null and TRAVEL-LIMIT's statement wrapping
"To be / confirmed" over two lines."""

import asyncio
import json
import logging
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from http_fakes import AppRoute, FakeWeb, call, owner_check
from robotkit import FROZEN_FILES, Checks, make_run, open_values, scenario, set_open_values, team
from teamkit import FakeManager, act, finish, mod

freeze, handlers, service = mod("freeze"), mod("handlers"), mod("service")


def paths(sample):
    return sample / "knowledge", sample / "checks" / "frozen.json", sample / "checks" / "limits.json"


def real_trace(sample):
    """main's check_trace, loaded from the copy as the app loads it: (module, frozen_problems on the record now)."""
    rule = freeze.Rule(*paths(sample))
    return rule.trace, rule.problems(rule.record)


def shown(sample):
    """What the board shows and sends with the approval: name -> SHA-256 of each frozen file now."""
    return {f["name"]: f["sha256"] for f in freeze.proposal(*paths(sample))["files"]}


def tree(root: Path) -> dict[str, bytes]:
    """Every file under *root* with its bytes (to prove a refusal wrote nothing)."""
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def trace_sh(sample, tmp_path) -> dict:
    """main's trace.sh itself (check_trace.py's main) on the reference project of the copy, as its own git repo."""
    project = sample / "reference-project"
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=alice", "-c", "user.email=alice@example.com",
                                                  "commit", "-q", "-m", "reference"]):
        subprocess.run(["git", "-C", str(project), *args], check=True, capture_output=True, timeout=60)
    results = tmp_path / "trace-results"
    subprocess.run([sys.executable, str(sample / "checks" / "lib" / "check_trace.py"), "--project", str(project),
                    "--results", str(results)], capture_output=True, timeout=120)
    return json.loads((results / "trace.json").read_text(encoding="utf-8"))


FREEZE_WORDS = ("frozen", "to be set", "to be confirmed", "frozen.json")


def test_a_wrapped_to_be_confirmed_and_a_null_value_are_both_open(tmp_path):
    """S1: the gate's rule is trace.sh's: TRAVEL-LIMIT's "To be / confirmed" over two lines and PUSH-RATED's null are
    open, each on its own, and the gate offers no approval while either is."""
    sample = open_values(scenario(tmp_path))
    rules = sample / "knowledge" / "facts" / "rules.yaml"
    assert "To be\n    confirmed" in rules.read_text(encoding="utf-8")  # main's wording before the freeze, wrapped
    prop = freeze.proposal(*paths(sample))
    assert not prop["approvable"]
    assert "fact TRAVEL-LIMIT is still to be set or to be confirmed" in prop["to_be_set"]
    assert "fact PUSH-RATED is still to be set or to be confirmed" in prop["to_be_set"]
    # #86's drive tests: STOP-TRAVEL (AC-9) is "To be confirmed" too, found from the knowledge with no list of its own
    assert "fact STOP-TRAVEL is still to be set or to be confirmed" in prop["to_be_set"]
    # set everything, then open only the null again: still not approvable
    set_open_values(sample)
    assert freeze.proposal(*paths(sample))["approvable"]
    params = sample / "knowledge" / "facts" / "parameters.yaml"
    text = params.read_text(encoding="utf-8")
    params.write_text(text.replace("n_s: 0.45", "n_s: null", 1), encoding="utf-8")
    assert "n_s: null" in params.read_text(encoding="utf-8")
    assert freeze.proposal(*paths(sample))["to_be_set"] == ["fact PUSH-RATED is still to be set or to be confirmed"]
    params.write_text(text, encoding="utf-8")
    # only the wrapped words again
    text = rules.read_text(encoding="utf-8")
    rules.write_text(text.replace("statement: The largest travel from the start of a push to the end of the "
                                  "observation stays within the limit.",
                                  "statement: The largest travel from the start of a push to the end of the "
                                  "observation stays within the limit. To be\n    confirmed after the sweep.", 1),
                     encoding="utf-8")
    assert freeze.proposal(*paths(sample))["to_be_set"] == ["fact TRAVEL-LIMIT is still to be set or to be confirmed"]


def test_with_a_value_open_no_approval_and_nothing_written(tmp_path):
    sample = open_values(scenario(tmp_path))
    knowledge, record, limits = paths(sample)
    before = tree(sample)
    with pytest.raises(freeze.FreezeError, match="待定"):
        freeze.write(knowledge, record, limits, "alice", shown(sample))
    assert tree(sample) == before and not record.exists()


def test_all_set_approved_written_and_trace_does_not_fail_on_it(tmp_path):
    sample = scenario(tmp_path)
    set_open_values(sample)
    knowledge, record, limits = paths(sample)
    out = freeze.write(knowledge, record, limits, "alice", shown(sample), owner="owner", now=1_800_000_000)
    on_disk = json.loads(record.read_text(encoding="utf-8"))
    assert not out["kept"] and on_disk == out["record"] and out["sha256"] == freeze.sha256(record)
    assert on_disk["status"] == "frozen" and on_disk["approved"] == {"by": "alice", "at": "2027-01-15T08:00:00Z",
                                                                      "owner": "owner"}
    assert sorted(on_disk["files"]) == sorted(FROZEN_FILES)
    assert on_disk["commit"] == {"head": None, "uncommitted": None}  # the copy is no git checkout
    _, (blocked, failed) = real_trace(sample)
    assert (blocked, failed) == ([], [])
    got = trace_sh(sample, tmp_path)  # trace.sh itself: none of its reasons is about the freeze
    assert not [r for r in got["reasons"] if any(w in r for w in FREEZE_WORDS)], got["reasons"]
    assert freeze.check(knowledge, record, limits, out["sha256"]) == {"verdict": "PASS", "reasons": []}


def test_a_frozen_file_changed_after_the_approval_is_a_fail(tmp_path):
    sample = scenario(tmp_path)
    set_open_values(sample)
    knowledge, record, limits = paths(sample)
    out = freeze.write(knowledge, record, limits, "alice", shown(sample))
    req = knowledge / "requirement.md"
    req.write_text(req.read_text(encoding="utf-8") + "\nAC-8 added later\n", encoding="utf-8")
    _, (_, failed) = real_trace(sample)
    assert failed and "requirement.md changed after it was frozen" in failed[0]
    got = trace_sh(sample, tmp_path)
    assert got["verdict"] == "FAIL" and any("requirement.md changed after it was frozen" in r for r in got["reasons"])
    assert freeze.check(knowledge, record, limits, out["sha256"])["verdict"] == "FAIL"


def test_a_record_somebody_else_wrote_is_found(tmp_path):
    """S2, D4: a record that still holds by trace.sh's rule but is not the one the app wrote (an agent's shell around
    the hook, D8) is a FAIL of the app's check before the next round."""
    sample = scenario(tmp_path)
    set_open_values(sample)
    knowledge, record, limits = paths(sample)
    out = freeze.write(knowledge, record, limits, "alice", shown(sample))
    rec = json.loads(record.read_text(encoding="utf-8"))
    rec["approved"]["by"] = "agent"
    record.write_text(json.dumps(rec), encoding="utf-8")
    assert real_trace(sample)[1] == ([], [])  # trace.sh alone cannot tell
    got = freeze.check(knowledge, record, limits, out["sha256"])
    assert got["verdict"] == "FAIL" and "不是 app" in got["reasons"][0]


@pytest.mark.parametrize("how", ["changed", "missing", "extra", "file_changed_after_shown"])
def test_hashes_that_are_not_those_shown_are_refused_and_nothing_is_written(tmp_path, how):
    sample = scenario(tmp_path)
    set_open_values(sample)
    knowledge, record, limits = paths(sample)
    files = shown(sample)
    if how == "changed":
        files["facts/rules.yaml"] = "0" * 64
    elif how == "missing":
        files.pop("tests/push-tests.yaml")
    elif how == "extra":
        files["hazard-log.md"] = freeze.sha256(knowledge / "hazard-log.md")
    else:  # the board showed the hashes, then the file changed before the click
        p = knowledge / "tests" / "push-tests.yaml"
        p.write_text(p.read_text(encoding="utf-8") + "# later\n", encoding="utf-8")
    before = tree(sample)
    with pytest.raises(freeze.FreezeError):
        freeze.write(knowledge, record, limits, "alice", files)
    assert tree(sample) == before and not record.exists()


def test_a_record_that_holds_for_the_files_shown_is_kept(tmp_path):
    """S4: the checkout's own record is not replaced while it holds for exactly the files approved."""
    sample = scenario(tmp_path)
    set_open_values(sample)
    knowledge, record, limits = paths(sample)
    freeze.write(knowledge, record, limits, "bob", shown(sample), now=1_700_000_000)
    before = record.read_bytes()
    out = freeze.write(knowledge, record, limits, "alice", shown(sample))
    assert out["kept"] and record.read_bytes() == before and out["record"]["approved"]["by"] == "bob"


def test_the_gate_reads_the_checks_own_paths(tmp_path):
    sample = scenario(tmp_path)
    with pytest.raises(freeze.FreezeError, match="trace.sh 自己读"):
        freeze.proposal(tmp_path / "elsewhere", sample / "checks" / "frozen.json", sample / "checks" / "limits.json")
    (sample / "checks" / "lib" / "check_trace.py").unlink()
    with pytest.raises(freeze.FreezeError, match="check_trace.py"):
        freeze.proposal(*paths(sample))


def analyst_at_gate(tmp_path, tests=None, settle=True, sample=None):
    """A run of the rb1 team whose analyst has merged its review: the 需求冻结 gate is pending. *settle*: the person
    has set every open value in the scenario folder already. *sample*: a scenario folder made already."""
    sample = sample or scenario(tmp_path)
    if settle:
        set_open_values(sample)
    mgr = FakeManager()
    run = make_run(tmp_path, mgr, tests or Checks(), team_=team(sample))

    async def go():
        await run.tick()
        a = mgr.by_role("analyst")
        act(a, {"docs/aidlc/change-review.md": "# 复核\nHL-8\n"}, msg="[analyst] REQ-RB1-007 review")
        finish(a, "复核写好了")
        await run.tick()
    asyncio.run(go())
    return run, mgr, sample


def routes_for(tmp_path, run, mgr):
    ctx = SimpleNamespace(name="rb1-team", logger=logging.getLogger("rb1-test"), data_dir=str(tmp_path / "svcdata"))
    svc = service.Service(ctx, manager=mgr, work_root=tmp_path / "work", run_tests=Checks(), team_file=tmp_path / "none.json")
    svc.runs[run.rid] = run
    return handlers.build_routes(svc, AppRoute, web=FakeWeb, is_owner=owner_check)


def view(run):
    return mod("board").freeze_view(run)


def test_an_agent_has_no_way_to_approve_the_freeze_or_write_the_record(tmp_path):
    run, mgr, sample = analyst_at_gate(tmp_path)
    record = sample / "checks" / "frozen.json"
    lane = run.lane("analyst")
    assert lane["gate"] == "pending" and run.s["freeze_proposal"]["files"]
    # the record is outside every role's worktree, and no role's write scope can reach it
    for k in run.order:
        assert not any("frozen" in g for g in run.roles[k]["writable"]), k
        if run.lane(k).get("worktree"):
            assert not record.resolve().is_relative_to(run.lane(k)["worktree"])
    routes = routes_for(tmp_path, run, mgr)
    body = {"role": "analyst", "decision": "approve", "by": "agent", "files": {f["name"]: f["sha256"] for f in view(run)["files"]}}

    async def go():
        for kw in ({"app": "rb1-team"}, {"owner": False}, {"user": None}):
            r = await call(routes, "POST", f"/runs/{run.rid}/gate", json_body=body, **kw)
            assert r.status in (401, 403), kw
        assert not record.exists()
        # nor the owner without a name: the record names who approved
        r = await call(routes, "POST", f"/runs/{run.rid}/gate", json_body={**body, "by": ""})
        assert (r.status, r.code) == (400, "no_name") and not record.exists()
        assert await run.gate("analyst", "approve", by="") is False and not record.exists()
        # the owner with a name and the hashes shown: the app writes it, with who sent it
        r = await call(routes, "POST", f"/runs/{run.rid}/gate", json_body={**body, "by": "alice"}, user="owner-id")
        assert r.status == 200
    asyncio.run(go())
    rec = json.loads(record.read_text(encoding="utf-8"))
    assert rec["approved"]["by"] == "alice" and rec["approved"]["owner"] == "owner-id" and rec["status"] == "frozen"
    assert run.s["freeze"]["trace"] == "pending" and run.s["freeze"]["record_sha256"] == freeze.sha256(record)
    assert any(e.get("code") == "plan.frozen" for e in run.events)


def test_the_board_offers_no_approval_while_a_value_is_open_and_does_once_it_is_set(tmp_path):
    run, mgr, sample = analyst_at_gate(tmp_path, settle=False, sample=open_values(scenario(tmp_path)))
    record = sample / "checks" / "frozen.json"
    v = view(run)
    assert v["approvable"] is False and "fact PUSH-RATED is still to be set or to be confirmed" in v["to_be_set"]
    routes = routes_for(tmp_path, run, mgr)
    body = {"role": "analyst", "decision": "approve", "by": "alice", "files": {f["name"]: f["sha256"] for f in v["files"]}}
    before = tree(tmp_path)

    async def go():
        r = await call(routes, "POST", f"/runs/{run.rid}/gate", json_body=body)
        assert (r.status, r.code) == (409, "freeze_refused") and "待定" in r.body["error"]
    asyncio.run(go())
    assert tree(tmp_path) == before and not record.exists() and run.lane("analyst")["gate"] == "pending"
    set_open_values(sample)  # the person sets them in the scenario folder: the gate reads the files again
    v2 = view(run)
    assert v2["approvable"] is True and v2["to_be_set"] == []
    assert {f["name"]: f["sha256"] for f in v2["files"]} != body["files"]  # the hashes the board shows now

    async def again():
        r = await call(routes, "POST", f"/runs/{run.rid}/gate", json_body=body)  # the old hashes: refused
        assert (r.status, r.code) == (409, "freeze_refused") and not record.exists()
        r = await call(routes, "POST", f"/runs/{run.rid}/gate",
                       json_body={**body, "files": {f["name"]: f["sha256"] for f in v2["files"]}})
        assert r.status == 200 and record.exists()
    asyncio.run(again())


def test_after_the_freeze_trace_runs_on_the_base_and_blocked_holds_the_run_until_a_retry(tmp_path):
    tests = Checks({"trace": "BLOCKED"})
    run, mgr, sample = analyst_at_gate(tmp_path, tests)

    async def go():
        assert await run.gate("analyst", "approve", by="alice", files=shown(sample))
        for _ in range(3):
            await run.tick()
            await asyncio.sleep(0)
        assert tests.calls and tests.calls[0]["only"] == ["trace"]
        assert run.s["freeze"]["trace"] == "BLOCKED" and run.s["status"] == "failed"
        assert run.lane("designer")["status"] == "waiting"  # nothing after the gate starts
        assert run.events[-1]["code"] == "run.freeze_held"
        tests.verdicts["trace"] = "PASS"  # a person fixed a citation in the scenario folder
        assert await run.retry() == ["freeze"]
        for _ in range(3):
            await run.tick()
            await asyncio.sleep(0)
        assert run.s["freeze"]["trace"] == "PASS"
        assert run.lane("designer")["status"] != "waiting"
    asyncio.run(go())


def test_a_frozen_file_changed_during_the_run_holds_it_before_the_next_round(tmp_path):
    """S2: the record is checked again before a round of checks, not only when the gate opens."""
    run, mgr, sample = analyst_at_gate(tmp_path)

    async def go():
        assert await run.gate("analyst", "approve", by="alice", files=shown(sample))
        for _ in range(3):
            await run.tick()
            await asyncio.sleep(0)
        assert run.s["freeze"]["trace"] == "PASS"
        assert await run._freeze_holds() is True
        p = sample / "knowledge" / "facts" / "rules.yaml"
        p.write_text(p.read_text(encoding="utf-8") + "# changed in a run\n", encoding="utf-8")
        assert await run._freeze_holds() is False
    asyncio.run(go())
    assert run.s["status"] == "failed" and run.events[-1]["code"] == "run.freeze_broken"
    assert "facts/rules.yaml changed after it was frozen" in run.events[-1]["params"]["why"]


def test_a_change_to_the_frozen_requirement_ends_the_run(tmp_path):
    run, mgr, sample = analyst_at_gate(tmp_path)

    async def go():
        assert await run.gate("analyst", "change", note="AC-8 要先定", by="alice")
    asyncio.run(go())
    assert run.s["status"] == "stopped" and run.events[-1]["code"] == "run.requirement_change"
    assert not (sample / "checks" / "frozen.json").exists()


def frozen_after_trace(tmp_path):
    """A run whose freeze alice approved and trace.sh passed on: the designer is at work."""
    run, mgr, sample = analyst_at_gate(tmp_path)

    async def go():
        assert await run.gate("analyst", "approve", by="alice", files=shown(sample))
        for _ in range(3):
            await run.tick()
            await asyncio.sleep(0)
    asyncio.run(go())
    assert run.s["freeze"]["trace"] == "PASS" and run.lane("designer")["status"] != "waiting"
    return run, mgr, sample


def test_any_tick_after_the_freeze_checks_the_record_not_only_a_round_of_checks(tmp_path):
    """S2: while a role is at work (no round of checks, no robot step due), a frozen file changed holds the run at the
    next tick; so does a record somebody rewrote."""
    run, mgr, sample = frozen_after_trace(tmp_path)
    spawned = len(mgr.spawned)
    p = sample / "knowledge" / "requirement.md"
    p.write_text(p.read_text(encoding="utf-8") + "\nAC-8 added during the design\n", encoding="utf-8")
    asyncio.run(run.tick())
    assert run.s["status"] == "failed" and run.events[-1]["code"] == "run.freeze_broken"
    assert "requirement.md changed after it was frozen" in run.events[-1]["params"]["why"]
    assert len(mgr.spawned) == spawned  # nothing more was started

    run2, _, sample2 = frozen_after_trace(tmp_path / "two")
    rec = sample2 / "checks" / "frozen.json"
    data = json.loads(rec.read_text(encoding="utf-8"))
    rec.write_text(json.dumps({**data, "approved": {**data["approved"], "by": "agent"}}), encoding="utf-8")
    asyncio.run(run2.tick())
    assert run2.s["status"] == "failed" and run2.events[-1]["code"] == "run.freeze_broken"


def test_sign_off_is_refused_while_the_freeze_no_longer_holds(tmp_path):
    """S2: a run that ended is no longer ticked; the sign-off checks the record once more."""
    run, mgr, sample = frozen_after_trace(tmp_path)
    run._end("done", "run.done")
    run.sign_block_msg = lambda: None  # what else the sign-off needs is not this test's
    routes = routes_for(tmp_path, run, mgr)
    assert asyncio.run(run.freeze_check())["verdict"] == "PASS"
    p = sample / "knowledge" / "facts" / "parameters.yaml"
    p.write_text(p.read_text(encoding="utf-8") + "# after the run\n", encoding="utf-8")

    async def go():
        return await call(routes, "POST", f"/runs/{run.rid}/signoff", json_body={"by": "alice"})
    r = asyncio.run(go())
    assert (r.status, r.code) == (409, "freeze_broken") and "facts/parameters.yaml changed" in r.body["error"]
    assert not run.s.get("signoff")


def test_a_record_that_holds_is_kept_and_the_board_names_its_own_approver(tmp_path):
    """S4: the checkout's record (bob's) holds for the files: the gate shows who approved it, alice's approval keeps
    it, and the board says the record still names bob."""
    run, mgr, sample = analyst_at_gate(tmp_path)
    knowledge, record, limits = paths(sample)
    freeze.write(knowledge, record, limits, "bob", shown(sample), now=1_700_000_000)
    before = record.read_bytes()
    run._freeze_proposal("analyst")
    v = view(run)
    assert v["existing_holds"] and v["existing"]["approved"]["by"] == "bob"
    assert asyncio.run(run.gate("analyst", "approve", by="alice", files=shown(sample)))
    assert record.read_bytes() == before
    codes = [e.get("code") for e in run.events]
    assert "plan.freeze_kept" in codes and "plan.frozen" not in codes  # a record that holds, as #113's: kept
    v = view(run)
    assert v["kept"] and v["approved"]["by"] == "alice" and v["record_approved"]["by"] == "bob"
    assert not (tmp_path / "data" / freeze.ORIGINAL).exists()  # nothing replaced, nothing to put back


def test_the_first_record_replaced_is_kept_and_frozen_py_puts_it_back(tmp_path):
    """S4: a record that no longer holds is replaced at the gate, its text kept first in the app's data folder;
    scripts/frozen.py (cleanup.sh) puts it back while the record is still the app's last one."""
    run, mgr, sample = analyst_at_gate(tmp_path)
    record = sample / "checks" / "frozen.json"
    theirs = '{"status": "frozen", "approved": {"by": "bob", "at": "2026-12-01"}, "files": {}}\n'
    record.write_text(theirs, encoding="utf-8")
    run._freeze_proposal("analyst")
    assert not view(run)["existing_holds"]
    assert asyncio.run(run.gate("analyst", "approve", by="alice", files=shown(sample)))
    assert json.loads(record.read_text(encoding="utf-8"))["approved"]["by"] == "alice"
    backup = tmp_path / "data" / freeze.ORIGINAL
    kept = json.loads(backup.read_text(encoding="utf-8"))
    assert kept["text"] == theirs and kept["written"] == freeze.sha256(record)
    script = Path(__file__).resolve().parents[2] / "scripts" / "frozen.py"
    r = subprocess.run([sys.executable, str(script), "restore", str(backup)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert record.read_text(encoding="utf-8") == theirs and not backup.exists()


def test_a_file_dropped_from_limits_json_after_the_freeze_is_still_frozen(tmp_path):
    """Self-review B1: frozen_files is read from limits.json when checked, and limits.json is not frozen: the app
    judges the files the record froze, and a list that differs from them is a FAIL."""
    sample = scenario(tmp_path)
    set_open_values(sample)
    knowledge, record, limits = paths(sample)
    out = freeze.write(knowledge, record, limits, "alice", shown(sample))
    data = json.loads(limits.read_text(encoding="utf-8"))
    names = data["frozen_files"]
    lst = names["value"] if isinstance(names, dict) else names
    lst.remove("requirement.md")
    limits.write_text(json.dumps(data), encoding="utf-8")
    req = knowledge / "requirement.md"
    req.write_text(req.read_text(encoding="utf-8") + "\nAC-99 added later\n", encoding="utf-8")
    got = freeze.check(knowledge, record, limits, out["sha256"])
    assert got["verdict"] == "FAIL", got
    assert any("frozen_files" in r for r in got["reasons"]) and any("requirement.md changed" in r for r in got["reasons"])


def test_a_run_approved_before_the_record_hash_was_kept_is_still_checked(tmp_path):
    """Self-review B3: a run's state from before record_sha256 was kept is judged by trace.sh's rule, not skipped."""
    run, mgr, sample = frozen_after_trace(tmp_path)
    run.s["freeze"].pop("record_sha256")
    p = sample / "knowledge" / "facts" / "rules.yaml"
    p.write_text(p.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")
    asyncio.run(run.tick())
    assert run.s["status"] == "failed" and run.events[-1]["code"] == "run.freeze_broken"


def test_a_record_that_is_no_approved_freeze_is_shown_as_not_holding(tmp_path):
    """Self-review: a frozen.json that is not an approved freeze. The checks on main (#91) read it as BLOCKED ("not an
    approved freeze") where #74's tripped on it: the gate shows it, says it does not hold, and can be approved."""
    run, mgr, sample = analyst_at_gate(tmp_path)
    (sample / "checks" / "frozen.json").write_text('{"status": "frozen", "files": []}', encoding="utf-8")
    run._freeze_proposal("analyst")
    v = view(run)
    assert v["existing"] == {"status": "frozen", "files": []} and v["existing_holds"] is False
    assert v["approvable"] is True and not v["error"]


def test_a_facts_file_the_checks_trip_on_shows_why_and_offers_no_approval(tmp_path):
    """Self-review: a file the checks' own code trips on (a fact that is no mapping) does not break the gate's view."""
    run, mgr, sample = analyst_at_gate(tmp_path)
    (sample / "knowledge" / "facts" / "rules.yaml").write_text("facts: [1]\n", encoding="utf-8")
    run._freeze_proposal("analyst")
    v = view(run)
    assert v["approvable"] is False and v["error"]


# #91's checks, on main since db85c69, freeze every file under limits.json's frozen_folders too.
def folder_scenario(tmp_path):
    """The scenario with its own checks (limits.json has frozen_folders), every value set, and a README.md added
    under knowledge/tests/: a file trace.sh freezes that limits.json does not list."""
    sample = scenario(tmp_path)
    assert "frozen_folders" in json.loads((sample / "checks" / "limits.json").read_text(encoding="utf-8"))
    set_open_values(sample)
    (sample / "knowledge" / "tests" / "README.md").write_text("# The push and drive tests\n", encoding="utf-8")
    return sample


def every_frozen_file(sample):
    """What #91's limits.json freezes, listed here from the files on disk: frozen_files and every file under the
    frozen folders, at any depth, but .DS_Store."""
    knowledge = sample / "knowledge"
    lim = json.loads((sample / "checks" / "limits.json").read_text(encoding="utf-8"))
    names = set(lim["frozen_files"]["value"])
    for folder in lim["frozen_folders"]["value"]:
        names |= {p.relative_to(knowledge).as_posix() for p in (knowledge / folder).rglob("*")
                  if (p.is_file() or p.is_symlink()) and p.name != ".DS_Store"}
    return sorted(names)


def test_with_frozen_folders_the_gate_shows_binds_and_records_every_file_trace_sh_freezes(tmp_path):
    """#91: a file under knowledge/tests/ that limits.json does not list is frozen by trace.sh; the gate shows it,
    can be approved, writes it into the record, and trace.sh passes on that record."""
    sample = folder_scenario(tmp_path)
    knowledge, record, limits = paths(sample)
    want = every_frozen_file(sample)
    assert "tests/README.md" in want and "tests/drive-tests.yaml" in want
    prop = freeze.proposal(*paths(sample))
    assert prop["approvable"], prop["to_be_set"]
    assert sorted(f["name"] for f in prop["files"]) == want
    files = shown(sample)
    short = {n: v for n, v in files.items() if n != "tests/README.md"}
    with pytest.raises(freeze.FreezeError):  # an approval without one of them binds less than trace.sh freezes
        freeze.write(knowledge, record, limits, "alice", short)
    assert not record.exists()
    out = freeze.write(knowledge, record, limits, "alice", files)
    assert sorted(out["record"]["files"]) == want
    trace, _ = real_trace(sample)
    lim = trace.c.limits()
    assert trace.frozen_problems(knowledge, record, lim["frozen_files"], trace.c.facts()) == ([], [])  # its default
    got = trace_sh(sample, tmp_path)
    assert not [r for r in got["reasons"] if any(w in r for w in FREEZE_WORDS)], got["reasons"]
    assert freeze.check(knowledge, record, limits, out["sha256"]) == {"verdict": "PASS", "reasons": []}


@pytest.mark.parametrize("how", ["added", "added_deep", "removed", "changed"])
def test_with_frozen_folders_a_file_added_removed_or_changed_after_the_freeze_is_a_fail(tmp_path, how):
    sample = folder_scenario(tmp_path)
    knowledge, record, limits = paths(sample)
    out = freeze.write(knowledge, record, limits, "alice", shown(sample))
    name = {"added": "tests/extra.yaml", "added_deep": "facts/more/later.yaml"}.get(how, "tests/README.md")
    path = knowledge / name
    if how.startswith("added"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("later: 1\n", encoding="utf-8")
    elif how == "removed":
        path.unlink()
    else:
        path.write_text(path.read_text(encoding="utf-8") + "later\n", encoding="utf-8")
    _, (_, failed) = real_trace(sample)
    assert any(r.startswith(name + " ") for r in failed), failed
    got = trace_sh(sample, tmp_path)
    assert got["verdict"] == "FAIL" and any(r.startswith(name + " ") for r in got["reasons"]), got["reasons"]
    mine = freeze.check(knowledge, record, limits, out["sha256"])
    assert mine["verdict"] == "FAIL" and any(r.startswith(name + " ") for r in mine["reasons"]), mine


def test_with_frozen_folders_the_board_offers_the_whole_list_and_the_run_goes_on(tmp_path):
    """The run's gate: the board shows tests/README.md, the approval with what it shows is written, and the record
    holds at the next tick."""
    sample = folder_scenario(tmp_path / "s")
    run, mgr, sample = analyst_at_gate(tmp_path, sample=sample)
    v = view(run)
    assert v["approvable"] and sorted(f["name"] for f in v["files"]) == every_frozen_file(sample)
    assert asyncio.run(run.gate("analyst", "approve", by="alice", files={f["name"]: f["sha256"] for f in v["files"]}))
    rec = json.loads((sample / "checks" / "frozen.json").read_text(encoding="utf-8"))
    assert "tests/README.md" in rec["files"]
