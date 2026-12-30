"""GET /team (组队预览 in the start form): the default team's roles in flow order, its checks, the knowledge source and
whether each Kiro agent template's file is installed (only stat-ed)."""

import asyncio

from http_fakes import call
from teamkit import mod, ts_types
from test_knowledge import scenario


def test_team_is_owner_only(tmp_path):
    _, routes, _ = scenario(tmp_path)

    async def go():
        assert (await call(routes, "GET", "/team", user=None)).status == 401
        r = await call(routes, "GET", "/team", owner=False)
        assert (r.status, r.code) == (403, "owner_only")

    asyncio.run(go())


def test_the_roles_checks_templates_and_knowledge_of_the_default_team(tmp_path):
    """D3: five roles, the 需求冻结 and 开工 gates, the robot templates of D1; the eight checks of #72 (D4 step 8, 9)."""
    svc, routes, _ = scenario(tmp_path)
    svc.agents_dir = tmp_path / "agents"
    svc.agents_dir.mkdir()
    (svc.agents_dir / "robot-developer-agent.json").write_text("{}", encoding="utf-8")
    (svc.agents_dir / "embedded-architect-agent.json").write_text("{}", encoding="utf-8")  # the in-vehicle app's

    async def go():
        out = (await call(routes, "GET", "/team")).body
        types = ts_types()[0]
        assert set(types["TeamPreview"]) == set(out)
        assert set(types["TeamRoleView"]) == set(out["roles"][0]) and set(types["TeamCheckView"]) == set(out["checks"][0])
        assert out["error"] == "" and out["name"] == "AIDLC-Robot团队" and out["knowledge"] is None
        roles = {r["key"]: r for r in out["roles"]}
        assert list(roles) == ["analyst", "designer", "tester", "developer", "reviewer"]
        assert {k: r["gate"] for k, r in roles.items() if r["gate"]} == {"analyst": "需求冻结", "designer": "开工"}
        assert roles["analyst"]["writable"] == "docs/aidlc/change-review.md"  # not checks/frozen.json (D3)
        assert roles["developer"]["writable"] == "按设计的分工" and roles["reviewer"]["writable"] == "只读"
        assert roles["tester"]["writable"] == "tests/**、docs/aidlc/tests.md"
        assert {k: r["aidlc_agent"] for k, r in roles.items()} == {
            "analyst": "aidlc-architect-agent", "designer": "aidlc-architect-agent", "tester": "aidlc-quality-agent",
            "developer": "aidlc-developer-agent", "reviewer": "aidlc-architecture-reviewer-agent"}
        assert {t["name"]: t["present"] for t in out["templates"]} == {
            "robot-architect-agent": False, "robot-architecture-reviewer-agent": False,
            "robot-developer-agent": True, "robot-quality-agent": False}
        checks = {c["name"]: c for c in out["checks"]}
        assert list(checks) == ["build", "static", "unit", "size", "trace", "sbom", "fidelity", "twin"]
        assert {c["when"] for c in out["checks"]} == {"before_bench"}
        assert checks["build"] == {"name": "build", "when": "before_bench", "owner": "developer", "max_rounds": 3}
        assert checks["twin"]["max_rounds"] == 3 and checks["fidelity"]["owner"] is None  # the twin is nobody's
        svc.crew["knowledge"] = [{"name": "rb1", "item_count": 9, "sync_status": "synced"}]
        kb = (await call(routes, "GET", "/team")).body["knowledge"]
        assert kb["name"] == "rb1" and kb["present"] is True

    asyncio.run(go())


def test_without_a_scenario_folder_it_says_so(tmp_path, monkeypatch):
    monkeypatch.delenv("RB1_SAMPLE", raising=False)
    monkeypatch.setattr(mod("paths"), "APP_ROOT", tmp_path / "nowhere" / "app")
    _, routes, _ = scenario(tmp_path, record=False)

    async def go():
        out = (await call(routes, "GET", "/team")).body
        assert out["roles"] == [] and "setup.sh" in out["error"]

    asyncio.run(go())
