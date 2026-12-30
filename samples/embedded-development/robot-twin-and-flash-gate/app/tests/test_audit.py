"""审计记录: GET /runs/<rid>/audit and GET /audit/bench, from a run's events and the bench's actions.jsonl (#76's
record: requests, the console's decisions, the physical gate, flashes with their trial result, the target state)."""

import asyncio
import json
import logging
from types import SimpleNamespace

from http_fakes import AppRoute, FakeWeb, call, owner_check
from teamkit import FakeManager, mod, ts_types
from test_flow import T0, ev, iso

audit, service, handlers = mod("audit"), mod("service"), mod("handlers")
CONSOLE_BY = "alice@mac (/dev/ttys003)"
ROLES = [{"key": "analyst", "title": "需求分析", "gate": "human", "gate_label": "需求冻结"},
         {"key": "designer", "title": "设计", "gate": "human", "gate_label": "开工"},
         {"key": "tester", "title": "测试"}, {"key": "developer", "title": "开发"}, {"key": "reviewer", "title": "评审"}]


def bench_file(tmp_path, rid):
    me = f"rb1-team {rid}"
    recs = [{"at": iso(T0 + 4100), "event": "request", "id": "q1", "action": "flash", "digest": "bc9372" + "0" * 58,
             "detail": "rb1 image, sequence 7", "requested_by": me, "timeout_s": 300},
            {"at": iso(T0 + 4160), "event": "decision", "id": "q1", "verdict": "approved", "action": "flash",
             "digest": "bc9372" + "0" * 58, "by": CONSOLE_BY, "reason": ""},
            {"at": iso(T0 + 4161), "event": "gate", "id": "q1", "action": "flash", "stage": "after the approval",
             "passed": True, "why": "on its stand, a person present"},
            {"at": iso(T0 + 4170), "event": "flash", "id": "q1", "result": "confirmed", "trial": "self-test passed"},
            {"at": iso(T0 + 4171), "event": "target", "state": "known", "why": "booted", "last_request": "q1"},
            {"at": iso(T0 + 4200), "event": "request", "id": "q2", "action": "move", "requested_by": me, "timeout_s": 300},
            {"at": iso(T0 + 4500), "event": "decision", "id": "q2", "verdict": "refused", "action": "move",
             "by": CONSOLE_BY, "reason": "nobody at the robot"},
            {"at": iso(T0 + 4600), "event": "request", "id": "q3", "action": "move", "requested_by": me, "timeout_s": 300},
            {"at": iso(T0 + 4900), "event": "decision", "id": "q3", "verdict": "refused", "action": "move",
             "by": "bench (timeout)", "reason": ""},
            {"at": iso(T0 + 10), "event": "request", "id": "b1", "action": "flash", "requested_by": "bench tests"},
            {"at": iso(T0 + 20), "event": "decision", "id": "b1", "verdict": "approved", "action": "flash", "by": CONSOLE_BY},
            {"at": iso(T0 + 30), "event": "flash", "id": "b1", "result": "reverted", "trial": "self-test failed"},
            {"at": iso(T0 + 4150), "event": "request", "id": "q9", "action": "flash", "requested_by": "rb1-team r1199else"}]
    d = tmp_path / "bench"
    d.mkdir()
    (d / "actions.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
    return d


def rig(tmp_path):
    rid = "r1214done"
    bench = bench_file(tmp_path, rid)
    s = {"id": rid, "title": "REQ-RB1-007", "status": "done", "started_at": T0, "repo": str(tmp_path / "work" / rid / "repo"),
         "team": {"name": "AIDLC-Robot团队", "roles": ROLES, "robot": {"state": str(bench)}},
         "base": "1111222233334444", "signoff": {"by": "王经理", "at": T0 + 6000, "tests": "8/8"},
         "answers": {"designer": [{"id": "Q1", "choice": "B", "differs": True}]},
         "merges": [{"role": "developer", "sha": "abc1234def5678", "status": "merged", "at": T0 + 3400}]}
    events = [ev(1, 0, "run", text="运行开始"),
              ev(2, 300, "done", "analyst", None, "需求分析完成：REQ-RB1-007 AC-3 与 HL-11 对不上"),
              ev(3, 610, "gate", "analyst", "analyst", "需求冻结关卡"),
              {**ev(4, 1800, "plan", "analyst", None, "需求冻结批准（李工）：app 写了 checks/frozen.json，冻结 2 个文件",
                    {"files": {"requirement.md": "aaaaaaaaaaaa", "facts/rules.yaml": "bbbbbbbbbbbb"}}),
               "code": "plan.frozen", "params": {"by": "李工", "n": 2}},
              ev(5, 1900, "tests", text="冻结之后在需求提交上跑 trace.sh：PASS", data={"phase": "freeze",
                                                                                    "checks": [["trace", "PASS"]]}),
              ev(6, 2410, "gate", "designer", "designer"), ev(7, 2500, "approved", "designer", "person", "人批准了开工"),
              ev(8, 2600, "tests", "tester", None, "测试先行：2 个新测试在开工提交上都失败了", {"first": ["test_recovery_limit"]}),
              ev(9, 3400, "merged", "developer", "developer", "开发的分支合入运行分支"),
              ev(10, 3500, "tests", text="测试 7/8", data={"checks": [["twin", "FAIL"], ["build", "PASS"]],
                                                         "phase": "before_bench"}),
              ev(11, 3501, "bounce", "developer", "tests", "twin 失败，打回开发"),
              ev(12, 4000, "bench", text="刷写计划：签好了", data={"step": "plan"}),
              ev(13, 6000, "signoff", text="王经理 签字放行")]
    ctx = SimpleNamespace(name="rb1-team", logger=logging.getLogger("kcteam-test"), data_dir=str(tmp_path / "data"))
    svc = service.Service(ctx, manager=FakeManager(), work_root=tmp_path / "work", tick_s=60)
    svc.runs[s["id"]] = SimpleNamespace(rid=s["id"], s=s)
    d = tmp_path / "data" / "runs" / s["id"]
    d.mkdir(parents=True)
    (d / "events.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")
    team = json.loads(mod("constants").TEAM_FILE.read_text(encoding="utf-8"))
    team["robot"]["state"] = str(bench)
    (tmp_path / "team.json").write_text(json.dumps(team, ensure_ascii=False), encoding="utf-8")
    svc.team_file = tmp_path / "team.json"
    return s, handlers.build_routes(svc, AppRoute, web=FakeWeb, is_owner=owner_check)


def test_the_run_trail_ties_events_and_its_bench_requests_together(tmp_path):
    s, routes = rig(tmp_path)

    async def go():
        path = f"/runs/{s['id']}/audit"
        assert (await call(routes, "GET", path, user=None)).status == 401
        assert (await call(routes, "GET", path, owner=False)).code == "owner_only"
        assert (await call(routes, "GET", "/runs/r9999none/audit")).code == "not_found"
        assert (await call(routes, "GET", path + "?format=pdf")).code == "invalid_format"
        out = (await call(routes, "GET", path)).body
        types = ts_types()[0]
        assert set(out) == types["AuditTrail"] and set(out["entries"][0]) == types["AuditEntry"]
        assert ts_types()[1]["AuditActor"] == set(audit.ACTORS)
        e = out["entries"]
        assert [x["at"] for x in e] == sorted(x["at"] for x in e)
        by = lambda what: next(x for x in e if what in x["what"])  # noqa: E731
        assert (by("运行开始")["actor"], by("运行开始")["step"]) == ("person", "")
        done = by("需求分析完成")
        assert (done["actor"], done["who"], done["step"]) == ("agent", "需求分析", "analyst")
        assert done["evidence"] == "REQ-RB1-007 AC-3 HL-11"
        frz = by("需求冻结批准")  # the person approved; the app wrote the record (D4, D5)
        assert (frz["actor"], frz["who"], frz["step"]) == ("person", "李工", "gate-freeze")
        assert frz["evidence"].startswith("checks/frozen.json requirement.md=aaaaaaaaaaaa facts/rules.yaml=bbbbbbbbbbbb")
        assert by("trace.sh")["step"] == "gate-freeze" and by("trace.sh")["evidence"].startswith("trace=PASS")
        start = by("人批准了开工")
        assert start["step"] == "gate-start" and "Q1=B（与建议不同）" in start["evidence"]
        assert by("测试先行")["step"] == "tests-first"
        assert by("合入运行分支")["evidence"] == "commit abc1234def56"
        assert (by("测试 7/8")["step"], by("测试 7/8")["evidence"]) == ("before", "twin=FAIL build=PASS")
        dec = [x for x in e if x["step"] == "bench" and x["actor"] == "person"]
        assert [(x["who"], x["what"], x["flags"]["where"]) for x in dec] == [
            (CONSOLE_BY, "操作台批准刷写", "console"), (CONSOLE_BY, "操作台拒绝测试动作：nobody at the robot", "console")]
        assert by("测试动作请求拒绝（超时）")["actor"] == "bench"  # the console's own timeout
        req = by("向操作台请求刷写")
        assert (req["actor"], req["who"]) == ("app", "app") and "摘要 bc9372" in req["evidence"]
        flash = by("刷写结果 confirmed")
        assert flash["actor"] == "bench" and flash["flags"]["result"] == "confirmed" and "self-test passed" in flash["what"]
        assert by("物理关卡")["actor"] == "bench" and by("目标状态 known")["evidence"] == "请求 q1"
        assert not any("q9" in x["evidence"] or "b1" in x["evidence"] for x in e)
        assert by("运行开始")["seq"] == 1 and flash["seq"] is None
        sig = e[-1]
        assert (sig["actor"], sig["who"], sig["step"], sig["evidence"]) == ("person", "王经理", "signoff", "测试 8/8")

        md = await call(routes, "GET", path + "?format=md")
        assert md.content_type == "text/markdown" and 'filename="audit-r1214done.md"' in md.headers["Content-Disposition"]
        assert md.text.startswith("# 审计记录 · r1214done") and "- 基线提交：1111222233334444" in md.text
        assert "## 3 关卡：需求冻结" in md.text and "## 11–14 刷写和测试动作" in md.text
        assert f"| 人 · {CONSOLE_BY} | 操作台批准刷写 |" in md.text
        js = await call(routes, "GET", path + "?format=json")
        assert js.content_type == "application/json" and json.loads(js.text)["entries"] == e

    asyncio.run(go())


def test_the_bench_trail_has_only_the_requests_no_run_made(tmp_path):
    _, routes = rig(tmp_path)

    async def go():
        assert (await call(routes, "GET", "/audit/bench", owner=False)).code == "owner_only"
        e = (await call(routes, "GET", "/audit/bench")).body["entries"]
        assert [(x["actor"], x["who"], x["what"]) for x in e] == [
            ("bench", "bench tests", "向操作台请求刷写"), ("person", CONSOLE_BY, "操作台批准刷写"),
            ("bench", "台架", "刷写结果 reverted：self-test failed")]
        md = await call(routes, "GET", "/audit/bench?format=md")
        assert "操作台批准刷写" in md.text

    asyncio.run(go())
