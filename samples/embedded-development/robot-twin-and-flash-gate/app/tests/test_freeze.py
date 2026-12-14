"""需求冻结 (D4 step 3, D5): the person operating the app approves the freeze on the board and the app writes
checks/frozen.json in #72's format; an agent can neither approve it nor write the record; a frozen file changed
afterwards is a FAIL, whoever changed it (HL-8); a change of the requirement ends the run."""

import asyncio
import json
import logging
import sys
from types import SimpleNamespace

import pytest

from http_fakes import AppRoute, FakeWeb, call, owner_check
from robotkit import FROZEN_FILES, SCENARIO, Checks, make_run, scenario, team
from teamkit import FakeManager, act, finish, mod

freeze, handlers, service = mod("freeze"), mod("handlers"), mod("service")


def paths(sample):
    return sample / "knowledge", sample / "checks" / "frozen.json", sample / "checks" / "limits.json"


def test_the_record_is_72s_format_and_a_frozen_file_changed_since_is_a_fail(tmp_path):
    sample = scenario(tmp_path)
    knowledge, record, limits = paths(sample)
    assert freeze.check(knowledge, record, limits)["verdict"] == "BLOCKED"  # not frozen: not a pass
    data = freeze.write(knowledge, record, limits, "alice", now=1_800_000_000)
    on_disk = json.loads(record.read_text(encoding="utf-8"))
    assert on_disk == data and on_disk["status"] == "frozen"
    assert on_disk["approved"] == {"by": "alice", "at": "2027-01-15T08:00:00Z"}
    assert sorted(on_disk["files"]) == sorted(FROZEN_FILES)
    assert on_disk["files"]["requirement.md"] == freeze.sha256(knowledge / "requirement.md")
    assert freeze.check(knowledge, record, limits) == {"verdict": "PASS", "reasons": []}
    (knowledge / "requirement.md").write_text((knowledge / "requirement.md").read_text() + "\nAC-8 added later\n")
    got = freeze.check(knowledge, record, limits)
    assert got["verdict"] == "FAIL" and "requirement.md 在冻结之后改过" in got["reasons"][0]


def test_72s_trace_check_reads_the_record_the_app_writes(tmp_path):
    """When #72's checks are in the scenario folder: its own frozen_problems on the app's record (skipped until #72 is
    in this checkout; the end-to-end run of the report uses #72's checks the same way)."""
    lib = SCENARIO / "checks" / "lib"
    if not (lib / "check_trace.py").is_file():
        pytest.skip(f"#72's checks are not in this checkout ({lib}); freeze.check stands in for them")
    sys.path.insert(0, str(lib))
    try:
        import check_trace
    finally:
        sys.path.remove(str(lib))
    sample = scenario(tmp_path)
    knowledge, record, limits = paths(sample)
    freeze.write(knowledge, record, limits, "alice")
    facts = check_trace.c.facts() if hasattr(check_trace.c, "facts") else {}
    blocked, failed = check_trace.frozen_problems(knowledge, record, FROZEN_FILES, facts)
    assert not failed
    (knowledge / "tests" / "push-tests.yaml").write_text("changed\n")
    _, failed = check_trace.frozen_problems(knowledge, record, FROZEN_FILES, facts)
    assert failed and "push-tests.yaml" in failed[0]


def test_what_the_gate_shows_and_a_name_is_required(tmp_path):
    sample = scenario(tmp_path)
    knowledge, record, limits = paths(sample)
    prop = freeze.proposal(knowledge, record, limits)
    assert [f["name"] for f in prop["files"]] == FROZEN_FILES and all(f["sha256"] for f in prop["files"])
    assert prop["record"] is None and prop["to_be_set"], "PUSH-RATED and TRAVEL-LIMIT are still to be set"
    with pytest.raises(freeze.FreezeError):
        freeze.write(knowledge, record, limits, "  ")
    assert not record.exists()


def analyst_at_gate(tmp_path, tests=None):
    """A run of the rb1 team whose analyst has merged its review: the 需求冻结 gate is pending."""
    sample = scenario(tmp_path)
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
    # the gate route is the dashboard owner's alone: an app token (what an agent could use) and another user are refused
    ctx = SimpleNamespace(name="rb1-team", logger=logging.getLogger("rb1-test"), data_dir=str(tmp_path / "svcdata"))
    svc = service.Service(ctx, manager=mgr, work_root=tmp_path / "work", run_tests=Checks(), team_file=tmp_path / "none.json")
    svc.runs[run.rid] = run
    routes = handlers.build_routes(svc, AppRoute, web=FakeWeb, is_owner=owner_check)
    body = {"role": "analyst", "decision": "approve", "by": "agent"}

    async def go():
        for kw in ({"app": "rb1-team"}, {"owner": False}, {"user": None}):
            r = await call(routes, "POST", f"/runs/{run.rid}/gate", json_body=body, **kw)
            assert r.status in (401, 403), kw
        assert not record.exists()
        # nor the owner without a name: the record names who approved
        r = await call(routes, "POST", f"/runs/{run.rid}/gate", json_body={"role": "analyst", "decision": "approve"})
        assert (r.status, r.code) == (400, "no_name") and not record.exists()
        assert await run.gate("analyst", "approve", by="") is False and not record.exists()
        # the owner with a name: the app writes it
        r = await call(routes, "POST", f"/runs/{run.rid}/gate", json_body={**body, "by": "alice"})
        assert r.status == 200
    asyncio.run(go())
    rec = json.loads(record.read_text(encoding="utf-8"))
    assert rec["approved"]["by"] == "alice" and rec["status"] == "frozen"
    assert run.s["freeze"]["trace"] == "pending"
    assert any(e.get("code") == "plan.frozen" for e in run.events)


def test_after_the_freeze_trace_runs_on_the_base_and_blocked_holds_the_run_until_a_retry(tmp_path):
    tests = Checks({"trace": "BLOCKED"})
    run, mgr, sample = analyst_at_gate(tmp_path, tests)

    async def go():
        assert await run.gate("analyst", "approve", by="alice")
        for _ in range(3):
            await run.tick()
            await asyncio.sleep(0)
        assert tests.calls and tests.calls[0]["only"] == ["trace"]
        assert run.s["freeze"]["trace"] == "BLOCKED" and run.s["status"] == "failed"
        assert run.lane("designer")["status"] == "waiting"  # nothing after the gate starts
        assert run.events[-1]["code"] == "run.freeze_held"
        tests.verdicts["trace"] = "PASS"  # a person set what was to be set in the scenario folder
        assert await run.retry() == ["freeze"]
        for _ in range(3):
            await run.tick()
            await asyncio.sleep(0)
        assert run.s["freeze"]["trace"] == "PASS"
        assert run.lane("designer")["status"] != "waiting"
    asyncio.run(go())


def test_a_change_to_the_frozen_requirement_ends_the_run(tmp_path):
    run, mgr, sample = analyst_at_gate(tmp_path)

    async def go():
        assert await run.gate("analyst", "change", note="AC-8 要先定", by="alice")
    asyncio.run(go())
    assert run.s["status"] == "stopped" and run.events[-1]["code"] == "run.requirement_change"
    assert not (sample / "checks" / "frozen.json").exists()
