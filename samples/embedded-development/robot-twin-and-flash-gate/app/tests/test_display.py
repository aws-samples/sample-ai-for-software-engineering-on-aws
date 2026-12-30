"""What the replies show of this Mac and of its people (backend/team/display.py), and that the app's own words of
every message are English in English.

A robot run is made here with this Mac's home folder, user name and host name in its events, its bench records and
its held step, so that what each test looks for in the replies is what this Mac would show. (The in-vehicle app's
first delivery, r11032637, and its events recorded before events had codes are that scenario's own: not copied.)
"""

import asyncio
import getpass
import json
import re
import socket
from pathlib import Path

from http_fakes import call
from teamkit import ROOT, FakeManager, make_run, mod
from test_messages import sample
from test_service import make

messages, display, team_mod, constants = mod("messages"), mod("display"), mod("team"), mod("constants")
display_svc = mod("service")
CJK = re.compile(r"[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]")
HOME, USER, HOST = str(Path.home()), getpass.getuser(), socket.gethostname().split(".")[0]
T0 = 1_797_000_000.0


def blank_free_text(params):
    """*params* with what people, agents and tools wrote (messages.FREE_TEXT) taken out, nested messages kept."""
    if isinstance(params, dict) and "code" in params and set(params) <= {"code", "params"}:
        return {"code": params["code"], "params": blank_free_text(params.get("params") or {})}
    if isinstance(params, dict):
        return {k: ("x" if k in messages.FREE_TEXT and not isinstance(v, dict) else blank_free_text(v)) for k, v in params.items()}
    if isinstance(params, list):
        return [blank_free_text(v) for v in params]
    return params


def test_in_english_none_of_the_apps_own_words_stay_chinese():
    """Every code in English, with what people, agents and tools write taken out: no Chinese is left."""
    left = []
    for code, template in messages.EN.items():
        text = messages.render(code, blank_free_text(sample(template)), lambda k: "Developer", lambda k: "Start", "en")
        if CJK.search(text):
            left.append((code, text))
    assert left == []


def robot_run(tmp_path, monkeypatch):
    """A service holding a finished robot run whose records name this Mac's home folder, user and host."""
    bench = tmp_path / "robot-bench"
    (bench / "state").mkdir(parents=True)
    team = team_mod.load_team(constants.TEAM_FILE)
    team["robot"] = {**team["robot"], "state": str(bench / "state")}
    svc, routes = make(tmp_path, FakeManager(), tick_s=3600)
    team_file = tmp_path / "team-rb1.json"
    team_file.write_text(json.dumps(team, ensure_ascii=False), encoding="utf-8")
    svc.team_file = team_file
    run = make_run(tmp_path / "run", FakeManager(), team=team, rid="r1214disp", requirement="REQ-RB1-007")
    me = f"{constants.APP_NAME} {run.rid}"
    (bench / "state" / "actions.jsonl").write_text("".join(json.dumps(r) + "\n" for r in (
        {"at": "2026-12-14T09:00:00Z", "event": "request", "id": "q1", "action": "flash", "requested_by": me,
         "detail": f"image {HOME}/workplace/rb1-team/runs/{run.rid}/results/rerun/rb1.signed.bin"},
        {"at": "2026-12-14T09:01:00Z", "event": "decision", "id": "q1", "verdict": "approved", "action": "flash",
         "by": f"{USER}@{HOST} (/dev/ttys003)"},
        {"at": "2026-12-14T09:02:00Z", "event": "flash", "id": "q1", "result": "confirmed", "trial": "self-test passed"})),
        encoding="utf-8")
    run.say("plan", "plan.frozen", {"by": USER, "n": 4}, role="analyst", data={"files": {"requirement.md": "a" * 12}})
    run.say("retry", "retry.freeze", {"by": USER, "note": f"see {HOME}/notes.md"})
    run.s.update(status="done", ended_at=T0 + 3600, signoff={"by": USER, "at": T0 + 3600, "tests": "8/8"},
                 freeze={"approved": {"by": USER, "at": "2026-12-14T08:00:00Z"}, "files": {}})
    run.s["bench"] = {"step": "done", "results": f"{HOME}/workplace/rb1-team/runs/{run.rid}/results/3",
                      "held": {"step": "flash", "why": f"gate.py: {HOME}/workplace/robot-bench/flash.bin is locked",
                               "code": "hold.flash", "params": {"kind": "refused", "why": f"{HOME}/x locked"},
                               "commands": [f"{HOME}/x.sh"], "at": 1.0}}
    d = Path(svc.data_dir) / "runs" / run.rid
    d.mkdir(parents=True)
    (d / "events.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in run.events), encoding="utf-8")
    svc.runs[run.rid] = run
    return svc, routes, run


def replies(routes, rid, present=""):
    q = f"present={present}" if present else ""
    paths = [f"/board?run={rid}&{q}", f"/runs/{rid}/events?{q}", f"/runs/{rid}/flow?{q}", f"/runs/{rid}/audit?lang=en&{q}",
             f"/runs/{rid}/audit?lang=en&format=md&{q}", f"/runs/{rid}/audit?lang=en&format=json&{q}", f"/readiness?{q}",
             f"/audit/bench?lang=en&{q}"]

    async def go():
        out = {}
        for p in paths:
            r = await call(routes, "GET", p)
            assert r.status == 200, (p, r.status, getattr(r, "body", None))
            out[p] = r.body if isinstance(r.body, (dict, list)) else str(getattr(r, "text", r.body))
        return out
    return asyncio.run(go())


def test_no_reply_shows_the_home_folder(tmp_path, monkeypatch):
    svc, routes, run = robot_run(tmp_path, monkeypatch)
    out = replies(routes, run.rid)
    for path, body in out.items():
        text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        assert HOME not in text, path
    board = out[f"/board?run={run.rid}&"]["run"]
    assert board["bench"]["held"]["why"] == "gate.py: ~/workplace/robot-bench/flash.bin is locked"
    retry = next(e for e in board["events"] if e.get("code") == "retry.freeze")
    assert retry["params"]["note"] == "see ~/notes.md" and "~/notes.md" in retry["text"]
    assert "~/workplace/rb1-team/runs" in out[f"/runs/{run.rid}/audit?lang=en&format=md&"]
    assert run.s["bench"]["held"]["why"].startswith("gate.py: " + HOME)  # shown with ~, recorded as it was


def test_in_presentation_mode_no_reply_names_the_user(tmp_path, monkeypatch):
    svc, routes, run = robot_run(tmp_path, monkeypatch)
    for present, owner in (("en", "Release owner"), ("zh", "负责人")):
        out = replies(routes, run.rid, present)
        for path, body in out.items():
            text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
            assert USER not in text and HOME not in text and f"@{HOST}" not in text, (present, path)
        board = out[f"/board?run={run.rid}&present={present}"]["run"]
        assert board["signoff"]["by"] == owner
        frozen = next(e for e in board["events"] if e.get("code") == "plan.frozen")
        assert frozen["params"]["by"] == owner and owner in frozen["text"]
        entries = out[f"/runs/{run.rid}/audit?lang=en&present={present}"]["entries"]
        assert [e["who"] for e in entries if e["what"].startswith("approved flash")] == [owner]
    plain = replies(routes, run.rid)[f"/board?run={run.rid}&"]["run"]
    assert plain["signoff"]["by"] == USER  # off by default


def test_the_signed_audit_files_are_not_rewritten(tmp_path, monkeypatch):
    """Sign-off writes audit.md and audit.json as they are (their sha256 is on the sign-off record)."""
    svc, routes, run = robot_run(tmp_path, monkeypatch)
    run.s["repo"] = str(tmp_path / "work" / "repo")
    written = svc._write_audit(run)
    md = Path(written["dir"], "audit.md").read_text(encoding="utf-8")
    assert md.startswith("# 审计记录") and USER in md  # the record as the run has it: not the board's view
    assert ROOT.exists()


def test_the_names_are_read_again_only_when_the_records_change(tmp_path, monkeypatch):
    svc, routes, run = robot_run(tmp_path, monkeypatch)
    calls = []
    real = display_svc.scorecard.records
    monkeypatch.setattr(display_svc.scorecard, "records", lambda *a: calls.append(1) or real(*a))
    first = svc.person_names()
    assert USER in first and svc.person_names() == first and len(calls) == 1  # a second poll: nothing read
    run.events.append({"seq": 999, "at": 1.0, "kind": "run", "text": "x", "data": {"by": "bob"}})
    assert "bob" in svc.person_names() and len(calls) == 2
    assert "developer" in svc.role_keys() and "tester" in svc.role_keys()


def test_the_replays_bench_history_is_the_runs_requests_and_what_names_them(tmp_path, monkeypatch):
    svc, routes, run = robot_run(tmp_path, monkeypatch)
    state = Path(run.team["robot"]["state"])
    with open(state / "actions.jsonl", "a", encoding="utf-8") as f:
        for r in ({"at": "2026-12-14T09:03:00Z", "event": "request", "id": "q9", "requested_by": "someone else"},
                  {"at": "2026-12-14T09:04:00Z", "event": "decision", "id": "q9", "verdict": "approved"},
                  {"at": "2026-12-14T09:05:00Z", "event": "target", "state": "known"}):
            f.write(json.dumps(r) + "\n")
    got = mod("board").bench_history(run)
    assert [(r["event"], r["id"]) for r in got] == [("request", "q1"), ("decision", "q1"), ("flash", "q1")]


def test_the_replays_bench_history_reads_the_whole_record_up_to_200_entries(tmp_path, monkeypatch):
    """A long run: its records are not only the last 40 lines of actions.jsonl (what the bench panel shows now)."""
    svc, routes, run = robot_run(tmp_path, monkeypatch)
    state, me = Path(run.team["robot"]["state"]), f"{constants.APP_NAME} {run.rid}"
    with open(state / "actions.jsonl", "a", encoding="utf-8") as f:
        for i in range(60):
            f.write(json.dumps({"at": "2026-12-14T10:00:00Z", "event": "request", "id": f"m{i}", "requested_by": me}) + "\n")
            f.write(json.dumps({"at": "2026-12-14T10:00:01Z", "event": "target", "state": "known"}) + "\n")
    got = mod("board").bench_history(run)
    assert [r["id"] for r in got] == ["q1", "q1", "q1"] + [f"m{i}" for i in range(60)]
    with open(state / "actions.jsonl", "a", encoding="utf-8") as f:
        for i in range(60, 250):
            f.write(json.dumps({"at": "2026-12-14T11:00:00Z", "event": "request", "id": f"m{i}", "requested_by": me}) + "\n")
    got = mod("board").bench_history(run)
    assert len(got) == 200 and got[-1]["id"] == "m249" and got[0]["id"] == "m50"  # the newest 200, oldest first


def test_a_name_inside_a_word_or_a_path_is_left_alone():
    v = display.View("en", ["ann"])
    assert v.text("ann补登 F-032") == "Release owner补登 F-032"
    assert v.text("ann@host (/dev/ttys003)") == "Release owner"
    assert v.text("Kiro Crew 看板（ann，rb1-team）") == "Kiro Crew 看板（Release owner，rb1-team）"
    assert v.text("planning, annotate, joanna") == "planning, annotate, joanna"
    assert display.View().text(f"cd '{HOME}/a b' && ls {HOME}") == "cd ~/'a b' && ls ~"
    assert display.names_in("alice（在 Kiro 会话里让 Kiro 代点）") == {"alice"}
    assert display.names_in("Kiro Crew 看板（ann，rb1-team）") == {"ann"}
    assert display.names_in("负责人") == set() and display.names_in("bench tools") == set()


def test_a_name_in_any_case_is_found_and_a_role_key_is_never_a_name():
    v = display.View("en", ["Alice", "dev"], reserved=["dev-fix", "tester"])
    assert v.text("alice signed; ALICE@host") == "Release owner signed; Release owner"
    assert v.text("dev-fix and dev") == "dev-fix and dev"  # dev is a part of a role key


def test_a_short_login_that_is_a_word_is_matched_in_its_own_case_only(tmp_path, monkeypatch):
    """A login of 4 characters or fewer (will, mark) is a common word too: it is replaced only as written and not
    between two English words, so "will" in a sentence stays; where the records name the person (will补登, will@host,
    a by of its own) it goes. A longer name (alice) is matched in any case."""
    monkeypatch.setattr(display, "this_mac_names", lambda: set())
    v = display.View("en", ["will", "alice"])
    assert v.text("The tester will check it; Will said so") == "The tester will check it; Will said so"
    assert v.text("will补登 F-032 · will@host (/dev/ttys003) · signed by will") == \
        "Release owner补登 F-032 · Release owner · signed by Release owner"
    assert v.text("will") == "Release owner"
    assert v.text("ALICE and Alice, then alice") == "Release owner and Release owner, then Release owner"


def test_only_a_lowercase_ascii_login_is_taken_for_a_word(monkeypatch):
    """Second review of #41: the exemption is for a login of lowercase ASCII letters (will, mark), the word it may
    be; a Chinese name or a record name like Li between two words is the person."""
    monkeypatch.setattr(display, "this_mac_names", lambda: set())
    v = display.View("en", ["王工", "Li", "will"])
    assert v.text("Signed off by 王工 after the rerun") == "Signed off by Release owner after the rerun"
    assert v.text("Signed off by Li after the rerun") == "Signed off by Release owner after the rerun"
    assert v.text("The tester will check it; Will said so") == "The tester will check it; Will said so"


def test_a_short_login_right_after_by_from_or_with_is_the_person(monkeypatch):
    """Second review of #41 (optional): "Approved by will today" names the person; "The tester will check it" not.
    (Not after "to": see the next test.)"""
    monkeypatch.setattr(display, "this_mac_names", lambda: set())
    v = display.View("en", ["will"])
    assert v.text("Approved by will today; from will, with will") == (
        "Approved by Release owner today; from Release owner, with Release owner")
    assert v.text("The tester will check it") == "The tester will check it"


def test_a_short_login_after_to_is_the_word(monkeypatch):
    """Third review of #41: "to" is no sign of a person ("We need to mark the finding"); by, from and with are."""
    monkeypatch.setattr(display, "this_mac_names", lambda: set())
    v = display.View("en", ["mark"])
    assert v.text("We need to mark the finding") == "We need to mark the finding"
    assert v.text("sent by mark, with mark, from mark today") == (
        "sent by Release owner, with Release owner, from Release owner today")
