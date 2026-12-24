"""GET /knowledge and /knowledge/file (知识库 on the home page): the scenario's documents with figures counted from the
files, one of them as text for the viewer (never outside the knowledge folder, never the PDF), and on the board how
often the roles cite each document."""

import asyncio
import json
import logging
import re
import shutil
import time
from types import SimpleNamespace

import yaml

from http_fakes import AppRoute, FakeWeb, call, owner_check
from teamkit import FakeManager, FakeTests, make_deps, mod, ts_types

service, handlers, constants, paths, board, team_mod = (mod("service"), mod("handlers"), mod("constants"), mod("paths"),
                                                        mod("board"), mod("team"))
KNOWLEDGE = constants.APP_ROOT.parent / "knowledge"
TEAM_FILE = constants.APP_ROOT / "team" / "team-rb1.json"


def knowledge_yaml(rel):
    """A knowledge file as YAML, so the expected figures follow the scenario's files, not this test."""
    return yaml.safe_load((KNOWLEDGE / rel).read_text(encoding="utf-8"))


def acceptance_criteria():
    """The requirement's acceptance criteria: the AC IDs of its table rows."""
    text = (KNOWLEDGE / "requirement.md").read_text(encoding="utf-8")
    return {line.split("|")[1].strip() for line in text.splitlines() if re.match(r"\| AC-\d+ \|", line)}


def scenario(tmp_path, record=True):
    sample = tmp_path / "sample"
    for d in ("checks", "reference-project"):
        (sample / d).mkdir(parents=True)
    shutil.copytree(KNOWLEDGE, sample / "knowledge")
    data = tmp_path / "data"
    data.mkdir()
    if record:
        (data / paths.SAMPLE_FILE).write_text(json.dumps({"sample": str(sample)}), encoding="utf-8")
    ctx = SimpleNamespace(name="rb1-team", logger=logging.getLogger("kcteam-test"), data_dir=str(data))
    svc = service.Service(ctx, manager=FakeManager(), work_root=tmp_path / "work", tick_s=60)
    return svc, handlers.build_routes(svc, AppRoute, web=FakeWeb, is_owner=owner_check), sample


def test_knowledge_is_owner_only(tmp_path):
    _, routes, _ = scenario(tmp_path)

    async def go():
        for path in ("/knowledge", "/knowledge/file?path=team-rules.md"):
            assert (await call(routes, "GET", path, user=None)).status == 401, path
            r = await call(routes, "GET", path, owner=False)
            assert (r.status, r.code) == (403, "owner_only"), path

    asyncio.run(go())


def test_the_documents_with_figures_from_the_files_and_the_source_state(tmp_path):
    svc, routes, sample = scenario(tmp_path)

    async def go():
        out = (await call(routes, "GET", "/knowledge")).body
        assert out["error"] == "" and out["source"] is None  # Crew's sources not read yet
        docs = {d["path"]: d for d in out["docs"]}
        assert set(ts_types()[0]["KnowledgeDoc"]) == set(out["docs"][0])
        assert list(docs) == ["rb1-robot-notes.md", "rb1-robot-notes.pdf", "team-rules.md", "requirement.md",
                              "hazard-log.md", "tests/push-tests.yaml", "tests/drive-tests.yaml",
                              "facts/parameters.yaml", "facts/rules.yaml"]
        assert not any("rehearsal" in p for p in docs)  # D9
        figures = {p: {c["label"]: c["n"] for c in d["counts"]} for p, d in docs.items()}
        assert figures["rb1-robot-notes.md"] == {"节": 35, "页": 8}
        assert figures["requirement.md"] == {"验收条件": len(acceptance_criteria())}
        assert figures["hazard-log.md"] == {"危害": 12}
        for path in ("tests/push-tests.yaml", "tests/drive-tests.yaml"):
            assert figures[path] == {"测试点": len(knowledge_yaml(path)["points"])}, path
        for path in ("facts/parameters.yaml", "facts/rules.yaml"):
            assert figures[path] == {"条目": len(knowledge_yaml(path)["facts"])}, path
        assert {p: d["key"] for p, d in docs.items() if d["key"]} == {
            "rb1-robot-notes.md": "RB1-NOTES", "team-rules.md": "TR", "requirement.md": "REQ-RB1-007", "hazard-log.md": "HL"}
        pdf = docs["rb1-robot-notes.pdf"]
        assert pdf["text"] is False and pdf["rendered_from"] == "rb1-robot-notes.md" and pdf["counts"] == []
        # counted at request time
        with (sample / "knowledge" / "tests" / "push-tests.yaml").open("a", encoding="utf-8") as f:
            f.write("- {id: PT-99, direction: front, fraction: 1.10}\n")
        again = {d["path"]: d for d in (await call(routes, "GET", "/knowledge")).body["docs"]}
        assert {c["label"]: c["n"] for c in again["tests/push-tests.yaml"]["counts"]} == {"测试点": 7}
        svc.crew["knowledge"] = [{"name": "rb1", "item_count": 9, "sync_status": "synced"}]
        src = (await call(routes, "GET", "/knowledge")).body["source"]
        assert src["name"] == "rb1" and src["present"] is True and src["items"] == 9

    asyncio.run(go())


def test_without_a_scenario_folder_the_list_says_so(tmp_path, monkeypatch):
    monkeypatch.delenv("RB1_SAMPLE", raising=False)
    monkeypatch.setattr(paths, "APP_ROOT", tmp_path / "nowhere" / "app")
    _, routes, _ = scenario(tmp_path, record=False)
    out = asyncio.run(call(routes, "GET", "/knowledge")).body
    assert out["docs"] == [] and "setup.sh" in out["error"]


def test_one_document_as_text_and_what_is_refused(tmp_path):
    _, routes, sample = scenario(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("not knowledge\n", encoding="utf-8")
    (sample / "knowledge" / "facts" / "rules.yaml").unlink()
    (sample / "knowledge" / "facts" / "rules.yaml").symlink_to(outside)

    async def get(path):
        return await call(routes, "GET", "/knowledge/file", query={"path": path})

    async def go():
        r = await get("team-rules.md")
        assert r.status == 200 and r.body["text"] == (KNOWLEDGE / "team-rules.md").read_text(encoding="utf-8")
        assert r.body["title"] == "团队规则" and r.body["size"] == (KNOWLEDGE / "team-rules.md").stat().st_size
        assert "PUSH-RATED" in (await get("facts/parameters.yaml")).body["text"]
        for bad, code in (("../knowledge/team-rules.md", "invalid_path"), (str(KNOWLEDGE / "team-rules.md"), "invalid_path"),
                          ("facts/../team-rules.md", "invalid_path"), ("", "invalid_path"), ("README.md", "not_found"),
                          ("tools/check_knowledge.py", "not_found"), ("facts/rules.yaml", "invalid_path"),
                          ("../rehearsal/seed-checks/README.md", "invalid_path")):
            r = await get(bad)
            assert r.status in (400, 404) and r.code == code, (bad, r.status, r.code)
            assert "not knowledge" not in json.dumps(r.body, ensure_ascii=False)
        r = await get("rb1-robot-notes.pdf")
        assert (r.status, r.code) == (415, "binary_file") and "rb1-robot-notes.md" in r.body["error"]
        (sample / "knowledge" / "team-rules.md").write_text("x" * 1_000_001, encoding="utf-8")
        assert (await get("team-rules.md")).status == 413

    asyncio.run(go())


def test_the_board_counts_each_documents_citations_in_the_roles_replies(tmp_path):
    roles = [{"key": "analyst", "title": "需求分析", "depends_on": [], "gate": "human", "gate_label": "需求冻结",
              "writable": ["docs/aidlc/change-review.md"], "brief": "复核"},
             {"key": "developer", "title": "开发", "depends_on": ["analyst"], "writable": ["src/**"], "brief": "改"}]
    team = team_mod.check_team({"roles": roles, "defaults": {}, "freeze": {"role": "analyst", "knowledge": str(KNOWLEDGE),
                                                                        "record": str(tmp_path / "frozen.json"),
                                                                        "limits": str(tmp_path / "limits.json")}})
    src = tmp_path / "src-tree"
    src.mkdir()
    state = team_mod.new_state("r1214kb", "", team, "{run}", tmp_path / "work", src, time.time(), source=src)
    run = team_mod.TeamRun(state, make_deps(tmp_path, FakeManager(), FakeTests([])))
    run.lane("analyst")["attempts"] = [{"n": 1, "kind": "work", "summary": "DONE: 复核",
                                        "reply": "REQ-RB1-007 AC-3 [RB1-NOTES p.4 §2.3]；HL-3 和 HL-11；[TR §4.2]"}]
    run.lane("developer")["attempts"] = [{"n": 1, "kind": "work", "summary": "按 [RB1-NOTES p.7 §6.1] 改 REQ-RB1-007"},
                                         {"n": 2, "kind": "fix", "reply": "没有引用 [TRACE]，HL-x 不算"}]
    out = board.build({run.rid: run}, None, mgr=None, scrub=lambda s: s, now=time.time())["run"]["knowledge"]["docs"]
    assert set(out[0]) == ts_types()[0]["KnowledgeChip"]
    assert [(d["key"], d["path"], d["cites"]) for d in out] == [
        ("RB1-NOTES", "rb1-robot-notes.md", 2), ("TR", "team-rules.md", 1), ("REQ-RB1-007", "requirement.md", 2),
        ("HL", "hazard-log.md", 2)]
    run.team.pop("freeze")  # a team without a freeze has no such documents
    assert board.cited_docs(run) == []


def test_the_analyst_brief_and_the_library_name_every_test_file_of_the_knowledge():
    """#83 review S1: the push tests and the drive tests (AC-8, AC-9), whatever knowledge/tests/ holds."""
    files = sorted(f"tests/{p.name}" for p in (KNOWLEDGE / "tests").glob("*.yaml"))
    assert "tests/drive-tests.yaml" in files
    analyst = next(r for r in json.loads(TEAM_FILE.read_text(encoding="utf-8"))["roles"] if r["key"] == "analyst")
    listed = {path for path, *_ in mod("library").DOCS}
    assert [f for f in files if f"`{f}`" not in analyst["brief"] or f not in listed] == []
