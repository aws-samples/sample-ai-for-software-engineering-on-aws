"""The scorecard (D7): figures from a run's recorded state, events, results directories and the bench's action
record; with nothing behind a figure it is empty (None), never 0. The in-vehicle figures of a findings batch (fixed,
justified, overturned, the log comparison) are not this scenario's and stay None."""

import asyncio
import json
import logging
import os
from pathlib import Path
from types import SimpleNamespace

from http_fakes import AppRoute, FakeWeb, call, owner_check
from teamkit import FakeManager, mod, ts_types

scorecard, service, handlers = mod("scorecard"), mod("service"), mod("handlers")
T0 = 1_800_000_000.0  # 2027-01-15T08:00:00Z
NAMES = ("build", "static", "unit", "size", "trace", "sbom", "fidelity", "twin")
CHECKS = [{"name": n, "when": "before_bench"} for n in NAMES]
TIER = {"unit": "mock", "fidelity": "simulation", "twin": "simulation"}


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding="utf-8")


def recorded(tmp: Path, rid: str = "r1214done") -> dict:
    """A run as the app records it, from the freeze to sign-off, with two flashes asked for by the app."""
    root = tmp / "work" / "runs" / rid
    rounds = ({"build": "FAIL", "sbom": "BLOCKED", "fidelity": "PASS", "twin": "BLOCKED"},
              {"fidelity": "PASS", "twin": "FAIL"},
              {"fidelity": "PASS", "twin": "PASS"})
    for n, verdicts in enumerate(rounds, start=1):
        for name in NAMES:
            write(root / "results" / str(n) / f"{name}.json",
                  {"verdict": verdicts.get(name, "PASS"), "tier": TIER.get(name, "simulation" if name == "twin" else None)})
    write(root / "results" / "3" / "fidelity.json", {"verdict": "PASS", "tier": "simulation",
                                                      "details": {"twin_version": "rb1-twin-0123456789ab",
                                                                  "error": {"angle_deg": 0.8}}})
    for n in range(1, 4):  # a round's time is when its folder was last written
        os.utime(root / "results" / str(n), (T0 + 3000 * n, T0 + 3000 * n))
    write(root / "results" / "tests-first" / "1" / "unit.json", {"verdict": "FAIL"})  # not a round of the checks
    events = [{"seq": 1, "at": T0, "kind": "run", "text": "运行开始"}]
    write(tmp / "data" / "runs" / rid / "events.jsonl", "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events))
    return {"id": rid, "title": "REQ-RB1-007", "status": "done", "started_at": T0, "repo": str(root / "repo"),
            "team": {"checks": CHECKS, "robot": {"state": str(tmp / "bench")}},
            "freeze": {"approved": {"by": "李工", "at": "2027-01-15T08:30:00Z"}},
            "tests": {"rounds": {"build": 1}},
            "bench": {"results": str(root / "results" / "3"), "flash": {"result": "reverted"},
                      "actions": [{"action": "plan", "outcome": "refused", "why": "the manifest's signature is not the bench key's"},
                                  {"action": "flash", "outcome": "refused", "why": "payload digest differs from the checked build"},
                                  {"action": "move", "outcome": "refused", "why": "the robot is not on its stand"},
                                  {"action": "flash", "outcome": "ok", "why": ""}]},
            "rerun": {"differs": [{"name": "twin", "was": "PASS", "now": "FAIL"}]},
            "signoff": {"by": "王经理", "at": T0 + 9000}}


def actions(rid: str) -> list:
    me, other = f"rb1-team {rid}", "rb1-team r1213else"
    return [{"event": "request", "id": "q1", "requested_by": me}, {"event": "decision", "id": "q1", "verdict": "refused"},
            {"event": "request", "id": "q2", "requested_by": me}, {"event": "decision", "id": "q2", "verdict": "approved"},
            {"event": "flash", "id": "q2", "result": "reverted"},
            {"event": "target", "state": "unknown"}, {"event": "reconcile", "by": "bench owner"},
            {"event": "request", "id": "q3", "requested_by": other}, {"event": "decision", "id": "q3", "verdict": "approved"},
            {"event": "flash", "id": "q3", "result": "confirmed"},  # another run's
            {"event": "reconcile", "by": "bench owner"},  # after another run's request: that run's
            {"event": "request", "id": "q4", "requested_by": me}, {"event": "decision", "id": "q4", "verdict": "approved"},
            {"event": "move", "id": "q4"}]


def test_the_figures_of_a_recorded_run(tmp_path):
    s = recorded(tmp_path)
    write(tmp_path / "bench" / "actions.jsonl", "".join(json.dumps(a) + "\n" for a in actions(s["id"])) + "not json\n")
    out = scorecard.build([s], tmp_path / "data" / "runs", {"state": str(tmp_path / "bench")})
    r = out["runs"][0]
    assert r["hours"] is None and r["back_to_back"] is None  # not recorded by the app, not estimated (D7)
    assert r["candidates"] == {"tried": 2, "passed": 1}  # round 1's twin was BLOCKED: no candidate judged
    assert r["times"] == {"freeze_s": 1800.0, "first_twin_pass_s": 9000.0, "signoff_s": 9000.0}
    assert r["build_rounds"] == 1
    assert r["caught"] == {**{n: 0 for n in NAMES}, "build": 1, "twin": 1}
    assert r["blocked"] == {**{n: 0 for n in NAMES}, "sbom": 1, "twin": 1}
    assert r["tiers"] == {"simulation": 2, "mock": 1, "—": 5}
    assert r["twin"] == {"version": "rb1-twin-0123456789ab", "error": {"angle_deg": 0.8}}
    assert r["refused_for"] == {"signature": 1, "digest": 1, "sequence": 0} and r["unsafe_refusals"] == 1
    assert r["not_predicted"] == 1  # the twin passed and the trial start went back
    assert r["bench"] == {"approved": 2, "refused": 1, "reconciled": 1, "confirmed": 0, "reverted": 1, "moves": 1}
    assert r["findings"] is None and r["overturned"] is None and r["logdiff"] is None
    assert r["rerun_differs"] == ["twin"] and r["signed"]
    t = out["total"]
    assert t["runs"] == 1 and t["candidates"] == {"tried": 2, "passed": 1} and t["rerun_differs"] == 1
    assert t["bench"] == r["bench"] and t["refused_for"] == r["refused_for"]
    assert "times" not in t
    types, _ = ts_types()  # exactly the Scorecard of ui/src/types.ts
    for name, obj in (("Scorecard", out), ("ScoreRun", r), ("ScoreTotal", t), ("ScoreTimes", r["times"]),
                      ("ScoreBench", r["bench"])):
        assert set(obj) == types[name], (name, set(obj) ^ types[name])


def test_a_run_that_got_nowhere_has_empty_figures_and_sums_take_only_what_exists(tmp_path):
    done = recorded(tmp_path)
    early = {"id": "r1215new", "title": "刚开始", "status": "running", "started_at": T0 + 20000,
             "repo": str(tmp_path / "work" / "runs" / "r1215new" / "repo"),
             "team": {"checks": CHECKS, "robot": {"state": str(tmp_path / "no-bench")}}, "lanes": {},
             "tests": {"history": [], "rounds": {}}}
    hidden = {**recorded(tmp_path, "r1210gone"), "hidden": True}
    out = scorecard.build([done, early, hidden], tmp_path / "data" / "runs", {"state": str(tmp_path / "no-bench")})
    assert [r["id"] for r in out["runs"]] == ["r1215new", "r1214done"]  # newest first, not what a person removed
    r = out["runs"][0]
    for k in ("candidates", "build_rounds", "caught", "blocked", "tiers", "twin", "refused_for", "unsafe_refusals",
              "not_predicted", "bench", "rerun_differs"):
        assert r[k] is None, k
    assert r["times"] == {"freeze_s": None, "first_twin_pass_s": None, "signoff_s": None} and not r["signed"]
    assert out["total"]["runs"] == 2 and out["total"]["candidates"] == {"tried": 2, "passed": 1}
    assert out["total"]["bench"] is None  # no action record: the bench figures stay empty


def test_no_runs_every_figure_is_empty_through_the_route(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    ctx = SimpleNamespace(name="rb1-team", logger=logging.getLogger("kcteam-test"), data_dir=str(tmp_path / "data"))
    svc = service.Service(ctx, manager=FakeManager(), work_root=tmp_path / "work", tick_s=60)
    routes = handlers.build_routes(svc, AppRoute, web=FakeWeb, is_owner=owner_check)

    async def go():
        r = await call(routes, "GET", "/scorecard")
        assert r.status == 200 and r.body["runs"] == []
        assert r.body["total"] == {"runs": 0, "findings": None, "overturned": None, "logdiff": None,
                                   "candidates": None, "build_rounds": None, "caught": None, "blocked": None,
                                   "refused_for": None, "bench": None, "rerun_differs": None, "tool_calls": None}

    asyncio.run(go())
