"""Commit sizes (D18): each commit's changed, moved and not-moved lines, against real git in a temp dir."""

import asyncio
import json
from pathlib import Path

import pytest
from teamkit import OUTPUTS, FakeManager, act, drive, finish, make_run, mini_team, mod, sh

commits, scorecard = mod("commits"), mod("scorecard")

# git marks a block as moved only with at least 20 letters or digits in it: these lines have plenty
BLOCK_A = "".join(f"    int signal_value_{i} = decode_signal_from_frame(frame, {i});\n" for i in range(6))
BLOCK_B = "".join(f"    publish_signal_to_clients(table, \"vehicle.speed.{i}\", value_{i});\n" for i in range(4))


def write(wt, rel, text):
    (wt / rel).parent.mkdir(parents=True, exist_ok=True)
    (wt / rel).write_text(text, encoding="utf-8")


def commit(wt, msg):
    sh(wt, "add", "-A")
    sh(wt, "commit", "-q", "-m", msg)
    return sh(wt, "rev-parse", "--short=7", "HEAD").strip()


def repo(tmp):
    """base; a pure move; a move with two changed lines; an app commit; a leftover the app committed; a merge."""
    wt = tmp / "repo"
    wt.mkdir()
    sh(wt, "init", "-q", "-b", "main")
    write(wt, "src/service.cpp", "void run() {\n" + BLOCK_A + BLOCK_B + "}\n")
    base = commit(wt, "需求：拆分")
    write(wt, "src/service.cpp", "void run() {\n    decode();\n" + BLOCK_B + "}\n")
    write(wt, "src/decode.cpp", "void decode() {\n" + BLOCK_A + "}\n")
    moved = commit(wt, "[developer] REQ-RB1-007 搬移：decode()")
    write(wt, "src/service.cpp", "void run() {\n    decode();\n}\n")
    write(wt, "src/decode.cpp", "void decode() {\n" + BLOCK_A + "    ++decoded_frames;\n}\n")
    write(wt, "src/publish.cpp", "void publish() {\n" + BLOCK_B + "    ++published;\n}\n")
    changed = commit(wt, "[developer] REQ-RB1-007、REQ-RB1-008 修改：计数，publish() 搬出去")
    write(wt, "docs/decisions.md", "人批准了\n")
    commit(wt, "[run] 人在关卡上的决定")
    write(wt, "src/left.cpp", "int x;\n")
    commit(wt, "[tester] （app 代提交）")
    sh(wt, "checkout", "-q", "-b", "side")
    write(wt, "src/side.cpp", "int y;\n")
    side = commit(wt, "[tester] REQ-RB1-007 side")
    sh(wt, "checkout", "-q", "main")
    sh(wt, "merge", "-q", "--no-ff", "-m", "[run] 合入测试（第 1 轮）", "side")
    return wt, base, moved, changed, side


def test_moved_lines_and_what_is_not_counted(tmp_path):
    wt, base, moved, changed, side = repo(tmp_path)
    got = asyncio.run(commits.measure(wt, base, "HEAD"))
    rows = {c["sha"]: c for c in got["commits"]}
    assert list(rows) == [moved, changed, side]  # oldest first; the merge commit is not one of them
    # pure move: BLOCK_A out of run() into decode.cpp (6 + 6); the new function's signature, braces and call are not
    size = lambda sha: tuple(rows[sha][k] for k in ("files", "lines", "moved", "not_moved"))  # noqa: E731
    assert size(moved) == (2, 15, 12, 3)
    assert rows[moved]["role"] == "developer" and rows[moved]["findings"] == ["REQ-RB1-007"]
    # move and change: BLOCK_B into publish.cpp (4 + 4), its function's three lines and one counter in decode()
    assert size(changed) == (3, 12, 8, 4) and rows[changed]["findings"] == ["REQ-RB1-007", "REQ-RB1-008"]
    assert rows[side]["findings"] == ["REQ-RB1-007"] and rows[side]["role"] == "tester"
    # the app's own commits are listed apart, the leftover one recognised before its role tag is read
    assert [a["subject"] for a in got["app"]] == ["[run] 人在关卡上的决定", "[tester] （app 代提交）"]


def test_kept_until_head_moves_and_the_summary(tmp_path):
    wt, base, moved, changed, side = repo(tmp_path)
    results = tmp_path / "results"
    first = asyncio.run(commits.ensure(results, wt, base))
    kept = json.loads((results / commits.FILE).read_text(encoding="utf-8"))
    assert kept["head"] == sh(wt, "rev-parse", "HEAD").strip() and len(kept["commits"]) == 3
    kept["commits"] = kept["commits"][:1]  # the kept file is what is read while HEAD stays
    (results / commits.FILE).write_text(json.dumps(kept), encoding="utf-8")
    assert len(asyncio.run(commits.ensure(results, wt, base))["commits"]) == 1
    write(wt, "src/more.cpp", "int z;\n")
    commit(wt, "[developer] REQ-RB1-007 more")
    again = asyncio.run(commits.ensure(results, wt, base))
    assert len(again["commits"]) == 4 and again["head"] != first["head"]
    # the run ended at the HEAD it was measured at: the same figures, from now on marked final
    assert asyncio.run(commits.ensure(results, wt, base, moving=False)) == {**again, "final": True}
    big = max(again["commits"], key=lambda c: c["not_moved"])
    v = sorted(c["not_moved"] for c in again["commits"])
    assert commits.summary(again) == {"commits": 4, "max_not_moved": big["not_moved"],
                                      "median_not_moved": (v[1] + v[2]) / 2, "max_sha": big["sha"]}
    assert commits.summary(None) is None and commits.summary({"commits": []}) is None


def test_the_run_measures_its_commits_the_reviewer_gets_the_table_and_an_imported_run_has_none(tmp_path):
    run = make_run(tmp_path, FakeManager(), team=mini_team())
    asyncio.run(run._setup())
    wt = tmp_path / "work" / "runs" / run.rid / "wt" / "_run"
    assert str(wt) == run.s["run_wt"]
    write(wt, "backend/server.js", "// v2\n")
    sha = commit(wt, "[backend] REQ-RB1-007 v2")
    got = asyncio.run(run.commit_sizes())
    assert [c["sha"] for c in got["commits"]] == [sha]
    assert commits.load(tmp_path / "work" / "runs" / run.rid / "results") == got
    task = run._work_task("reviewer", 1, got)
    assert f"| {sha} | backend | REQ-RB1-007 | 1 | 1 | 0 | 1 | [backend] REQ-RB1-007 v2 |" in task
    assert "| 提交 |" not in run._work_task("reviewer", 1, None)
    row = scorecard.run_figures(run.s, [], [])
    assert row["commit_sizes"] == {"commits": 1, "max_not_moved": 1, "median_not_moved": 1, "max_sha": sha}
    run.s["imported"] = {"from": "alice"}
    assert asyncio.run(run.commit_sizes()) is None
    assert scorecard.run_figures(run.s, [], [])["commit_sizes"] is None


def test_an_ended_run_compares_head_once_more_then_reads_its_final_file(tmp_path, monkeypatch):
    wt, base, *_ = repo(tmp_path)
    results = tmp_path / "results"
    mid = asyncio.run(commits.ensure(results, wt, base))  # measured mid-run (a reviewer's round, the scorecard)
    write(wt, "src/late.cpp", "int late;\n")
    late = commit(wt, "[developer] REQ-RB1-007 late")  # merged after, and the run ends with no measurement in between
    ended = asyncio.run(commits.ensure(results, wt, base, moving=False))
    assert ended["head"] != mid["head"] and late in [c["sha"] for c in ended["commits"]]
    assert ended["final"] is True and commits.load(results) == ended
    monkeypatch.setattr(commits, "measure", None)  # while HEAD stays, a final file is read as it is: nothing measured
    assert asyncio.run(commits.ensure(results, wt, base, moving=False)) == ended


def test_a_resumed_run_that_merges_more_is_measured_again_when_it_ends_again(tmp_path):
    run = make_run(tmp_path, FakeManager(), team=mini_team())
    asyncio.run(run._setup())
    wt = Path(run.s["run_wt"])
    write(wt, "backend/server.js", "// v2\n")
    first = commit(wt, "[backend] REQ-RB1-007 v2")
    run.s["status"] = "failed"  # the run ends: measured, marked final
    ended = asyncio.run(run.commit_sizes())
    assert ended["final"] is True and [c["sha"] for c in ended["commits"]] == [first]
    run._resume()  # a person retries a developer; its work merges and the run ends again before a reviewer's round
    write(wt, "backend/server.js", "// v3\n")
    second = commit(wt, "[backend] REQ-RB1-007 v3")
    run.s["status"] = "failed"
    again = asyncio.run(run.commit_sizes())
    assert [c["sha"] for c in again["commits"]] == [first, second] and again["final"] is True


def test_a_block_copied_to_two_places_counts_every_copy_as_moved(tmp_path):
    # the not-moved figure is usually high (short moves count as not moved), but a copy counts as moved: 6 of these
    # 18 lines are new code, and none is counted as not moved
    wt = tmp_path / "repo"
    wt.mkdir()
    sh(wt, "init", "-q", "-b", "main")
    write(wt, "src/a.cpp", "int keep_this_line_in_a;\n" + BLOCK_A)
    base = commit(wt, "需求")
    write(wt, "src/a.cpp", "int keep_this_line_in_a;\n")
    write(wt, "src/b.cpp", BLOCK_A)
    write(wt, "src/c.cpp", BLOCK_A)
    commit(wt, "[developer] REQ-RB1-007 复制")
    row = asyncio.run(commits.measure(wt, base, "HEAD"))["commits"][0]
    assert (row["files"], row["lines"], row["moved"], row["not_moved"]) == (3, 18, 18, 0)


def test_a_failed_measurement_is_not_tried_again_until_head_moves(tmp_path, monkeypatch):
    wt, *_ = repo(tmp_path)
    results, calls, real = tmp_path / "results", [], commits.measure

    async def counted(*a, **kw):
        calls.append(1)
        return await real(*a, **kw)

    monkeypatch.setattr(commits, "measure", counted)
    unreachable = "0" * 40
    with pytest.raises(Exception):
        asyncio.run(commits.ensure(results, wt, unreachable))
    assert asyncio.run(commits.ensure(results, wt, unreachable)) is None and len(calls) == 1
    write(wt, "src/more.cpp", "int z;\n")
    commit(wt, "[developer] REQ-RB1-007 more")
    with pytest.raises(Exception):  # HEAD moved: tried once more
        asyncio.run(commits.ensure(results, wt, unreachable))
    assert len(calls) == 2


def test_request_ids_and_the_app_commit_subject():
    """Open question 8: subjects ``[role] REQ-RB1-007 …``, read for the table only; nothing checks them."""
    assert commits.parse_subject("[developer] REQ-RB1-007/REQ-RB1-008 slash")["findings"] == ["REQ-RB1-007", "REQ-RB1-008"]
    assert commits.parse_subject("[developer] F-005 an in-vehicle finding ID")["findings"] == []
    assert commits.parse_subject("[tester] （app 代提交）") == {"app": True, "role": None, "findings": []}
    own = commits.parse_subject("[developer] REQ-RB1-007 修改：大改（app 代提交）")
    assert own == {"app": False, "role": "developer", "findings": ["REQ-RB1-007"]}


def test_the_reviewer_round_gets_the_table_of_the_batch(tmp_path):
    mgr = FakeManager()
    run = make_run(tmp_path, mgr, team=mini_team())

    def behave(a, role):
        if role == "reviewer":
            finish(a, "可以交付")
            return
        act(a, OUTPUTS[role], msg="[backend] REQ-RB1-007 v2" if role == "backend" else "")
        finish(a)

    asyncio.run(drive(run, mgr, behave))
    sha = sh(Path(run.s["run_wt"]), "log", "--no-merges", "--format=%H", "-1", "--grep=REQ-RB1-007").strip()[:7]
    task = mgr.by_role("reviewer").task
    assert "| 提交 | 角色 | 需求 | 文件 | 行数 | 搬移 | 非搬移 | 提交说明原文 |" in task
    assert f"| {sha} | backend | REQ-RB1-007 | 1 | 1 | 0 | 1 | [backend] REQ-RB1-007 v2 |" in task