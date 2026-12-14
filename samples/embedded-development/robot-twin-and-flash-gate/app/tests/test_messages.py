"""What the app says by code (backend/team/messages.py): every code the backend uses has a Chinese and an English
template with the same params, the board's dictionaries (ui/src/i18n) hold the same templates, every code renders
in both languages from its params, and the audit trail speaks English on ?lang=en while an older event without a
code keeps its Chinese text."""

import json
import re

from teamkit import ROOT, mod

messages, audit = mod("messages"), mod("audit")
BACKEND = ROOT / "backend" / "team"
I18N = ROOT / "ui" / "src" / "i18n"
PARAM = re.compile(r"\{(\w+)\}")
OPT = re.compile(r"\[\[(\w+)\|")


def names(template: str) -> set[str]:
    return set(PARAM.findall(template)) | set(OPT.findall(template))


def used_codes() -> set[str]:
    """The codes the backend passes (messages.py aside): the first string of say("kind", "code", …), of _end(…, "code"),
    _bench_hold("code", …), code="…", flow.py's say("code"); and every other literal that is a template's code (the
    other branch of a choice, ``"talk.failed" if failed else "talk.answer"``), and the result.* codes of flow.py."""
    out: set[str] = set()
    for f in BACKEND.glob("*.py"):
        if f.name == "messages.py":
            continue
        text = f.read_text(encoding="utf-8")
        out |= set(re.findall(r'\.say\("\w+",\s*"([\w.]+)"', text))
        out |= set(re.findall(r'_end\("\w+",\s*"([\w.]+)"', text))
        out |= set(re.findall(r'_bench_hold\("([\w.]+)"', text))
        out |= set(re.findall(r'code="([\w.]+)"', text))
        out |= set(re.findall(r'"([a-z_]+(?:\.[a-z_]+)+)"', text)) & set(messages.ZH)
        if f.name == "flow.py":
            out |= set(re.findall(r'\bsay\("([\w.]+)"', text))
            out |= {f"result.{r}" for r in re.findall(r'"(error|approved|sent_back|refused|timeout|differs|same|fail|pass)"', text)}
    return out


def sample(template: str) -> dict:
    """A value for each param of *template*: role keys for r_/g_, a list for list-ish names, text otherwise."""
    out: dict = {}
    for n in names(template):
        out[n] = "dev-fix" if n.startswith(("r_", "g_")) else 3 if n in ("n", "rounds", "round", "red", "passed", "total", "listed", "pr") else f"<{n}>"
    for n in ("r_roles", "r_owners", "cases", "ids", "outs", "paths", "globs", "checks", "differs", "files"):
        if n in out:
            out[n] = ["dev-fix", "reviewer"] if n.startswith("r_") else ["a", "b"]
    return out


def test_every_code_has_both_languages_with_the_same_params():
    assert set(messages.ZH) == set(messages.EN)
    for code, zh in messages.ZH.items():
        assert names(zh) == names(messages.EN[code]), code


def test_every_code_the_backend_uses_exists_and_every_template_is_used():
    used = used_codes()
    assert used - set(messages.ZH) == set(), "codes without a template"
    # a list param's item template (plan.split.plan, ownership.assigned): <code>.<one of its params>
    subs = {c for c in messages.ZH if "." in c and (p := c.rsplit(".", 1))[0] in messages.ZH and p[1] in names(messages.ZH[p[0]])}
    assert set(messages.ZH) - used - subs == set(), "templates no code uses"


def test_the_boards_dictionaries_hold_the_same_templates():
    for lang, templates in (("zh", messages.ZH), ("en", messages.EN)):
        d = json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8"))
        ev = {k[3:]: v for k, v in d.items() if k.startswith("ev.") and not k.startswith("ev.sep.")}
        assert ev == templates, lang


def test_every_code_renders_in_both_languages_from_its_params():
    title = {"dev-fix": "开发 · 修复", "reviewer": "评审"}.get
    title_en = {"dev-fix": "Developer · fix", "reviewer": "Reviewer"}.get
    for code, zh in messages.ZH.items():
        p = sample(zh)
        if code == "failed.bench":
            p["why"] = {"code": "hold.restart", "params": {"step": "deploy"}}
        for lang, name in (("zh", title), ("en", title_en)):
            text = messages.render(code, p, lambda k: name(k) or k, lambda k: name(k) or k, lang)
            assert text and not re.search(r"\{\w+\}|\[\[|\]\]", text), (code, lang, text)
            if lang == "en":
                assert not re.search(r"[\u4e00-\u9fff]", text), (code, text)
    # the optional parts: shown with the param, the else branch without it
    assert messages.render("done", {"r_role": "x", "summary": ""}, str) == "x完成"
    assert messages.render("review", {"summary": None}, lang="en") == "Review: no verdict given"
    assert messages.render("handoff", {"r_from": "a", "outs": ["x.md", "y.md"], "r_role": "b"}, lang="en") == "a hands x.md, y.md to b"


def test_params_are_one_line_and_bounded():
    p = messages.clean({"note": "a\n  b" + "x" * 400, "gone": None, "list": ["p\nq"], "obj": {"k": "v\nw", "n": None}})
    assert p == {"note": ("a b" + "x" * 400)[:messages.PARAM_MAX], "list": ["p q"], "obj": {"k": "v w"}}


def test_the_audit_trail_in_english_and_an_older_event_without_a_code():
    s = {"id": "r1", "title": "t", "status": "done", "team": {"name": "T", "roles": [
        {"key": "analyst", "title": "需求分析", "title_en": "Analyst", "gate_label": "需求冻结",
         "gate_label_en": "Requirement freeze"}]}}
    events = [
        {"seq": 1, "at": 1.0, "kind": "gate", "role": "analyst", "text": "等人批准：需求冻结", "from": "analyst",
         "to": "person", "code": "gate.wait", "params": {"g_gate": "analyst"}},
        {"seq": 2, "at": 2.0, "kind": "approved", "role": "analyst", "text": "人批准了需求冻结：好", "from": "person",
         "to": "analyst", "code": "approved", "params": {"g_gate": "analyst", "note": "好"}},
        {"seq": 3, "at": 3.0, "kind": "done", "role": "analyst", "text": "需求分析完成：旧的记录", "from": None, "to": None},
    ]
    zh = audit.build(s, events, [])
    en = audit.build(s, events, [], "en")
    assert [x["what"] for x in zh["entries"]] == ["关卡打开，等人批准：需求冻结", "人批准了需求冻结：好", "需求分析完成：旧的记录"]
    assert [x["what"] for x in en["entries"]] == ["Gate opened: Waiting for approval: Requirement freeze",
                                                   "The person approved Requirement freeze: 好", "需求分析完成：旧的记录"]
    assert [x["who"] for x in en["entries"]] == ["app", "Release owner", "Analyst"]
    md = audit.markdown(en, "en")
    assert md.startswith("# Audit trail · r1") and "| Time (UTC) | Who | What | Evidence |" in md
    assert "## 3 Gate: requirement freeze" in md
    assert audit.markdown(zh).startswith("# 审计记录 · r1")  # the audit.md written at sign-off: Chinese, as before


def test_params_go_out_redacted_as_the_text_does(tmp_path, monkeypatch):
    """The English board says an event from its params: /events, /flow and the board send them through the same
    redaction as the text, so a token in a note is hidden in both languages."""
    import asyncio
    import logging
    from types import SimpleNamespace

    from http_fakes import AppRoute, FakeWeb, call, owner_check
    from teamkit import FakeManager, make_run
    from test_flow import recorded

    service, handlers, board = mod("service"), mod("handlers"), mod("board")
    secret = "sk-ABCDEFGHIJKLMNOPQRSTUV"
    assert messages.scrubbed({"note": f"key {secret}", "why": {"code": "hold.release", "params": {"why": secret}},
                              "cases": [secret], "n": 3}, service.basic_scrub) == {
        "note": service.basic_scrub(f"key {secret}"),
        "why": {"code": "hold.release", "params": {"why": service.basic_scrub(secret)}},
        "cases": [service.basic_scrub(secret)], "n": 3}

    s, events, recs = recorded(tmp_path)
    events.append({"seq": 99, "at": events[-1]["at"] + 1, "kind": "approved", "role": "triage", "from": "person", "to": "triage",
                   "text": "人批准了分诊", "data": None, "code": "approved", "params": {"g_gate": "triage", "note": secret}})
    ctx = SimpleNamespace(name="rb1-team", logger=logging.getLogger("kcteam-test"), data_dir=str(tmp_path / "data"))
    svc = service.Service(ctx, manager=FakeManager(), work_root=tmp_path / "work", tick_s=60)
    svc.runs[s["id"]] = SimpleNamespace(rid=s["id"], s=s)
    d = tmp_path / "data" / "runs" / s["id"]
    d.mkdir(parents=True)
    (d / "events.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")
    monkeypatch.setattr(mod("scorecard"), "records", lambda d=None: recs)
    routes = handlers.build_routes(svc, AppRoute, web=FakeWeb, is_owner=owner_check)

    async def go():
        for path in (f"/runs/{s['id']}/events", f"/runs/{s['id']}/flow"):
            out = json.dumps((await call(routes, "GET", path)).body, ensure_ascii=False)
            assert secret not in out and "[REDACTED]" in out, path
    asyncio.run(go())

    run = make_run(tmp_path / "b", FakeManager())
    run.say("approved", "approved", {"g_gate": run.order[0], "note": f"token={secret}"}, role=run.order[0], frm="person")
    out = board.build({run.rid: run}, None, mgr=None, scrub=service.basic_scrub, now=1.0)["run"]
    assert secret not in json.dumps(out["events"], ensure_ascii=False)
    assert out["events"][-1]["params"]["note"] == "token=[REDACTED]"


def test_the_status_lines_go_out_redacted_too(tmp_path):
    """Why a run cannot be signed (from release.sh), why the checks or the bench hold the run (from their output),
    the rerun's verdicts and its evidence page: nowhere in the run's reply, and not in an error's body either."""
    import asyncio
    from http_fakes import FakeRequest, FakeWeb
    from teamkit import FakeManager, make_run

    service, board, httpkit = mod("service"), mod("board"), mod("httpkit")
    secret = "sk-ABCDEFGHIJKLMNOPQRSTUV"
    run = make_run(tmp_path, FakeManager())
    (tmp_path / "evidence.md").write_text(f"# Evidence\nrelease FAIL: token={secret}\n", encoding="utf-8")
    run.s["tests"]["held"] = {"checks": ["release"], "why": f"release FAIL: token={secret}"}
    run.s["status"], run.s["ended_at"] = "done", 1.0
    run.s["rerun"] = {"at": 1.0, "head": "c0ffee", "results": "/r", "differs": [], "evidence": str(tmp_path / "evidence.md"),
                      "checks": [{"name": "logdiff", "verdict": "FAIL", "tier": "emulation", "summary": f"token={secret}",
                                  "reasons": [f"token={secret}"]}],
                      "release": {"verdict": "FAIL", "reasons": [f"api_key={secret}"], "summary": f"token={secret}"}}
    out = board.build({run.rid: run}, None, mgr=None, scrub=service.basic_scrub, now=1.0)["run"]
    text = json.dumps(out, ensure_ascii=False)  # every key of the run
    assert secret not in text and "[REDACTED]" in json.dumps(out["release"], ensure_ascii=False)

    async def refuse(request):
        raise httpkit.AppError(run.sign_block(), "not_signable", 409, detail=f"token={secret}")
    kit = httpkit.Kit(FakeWeb, is_owner=lambda r: True, scrub=service.basic_scrub)
    body = json.dumps(asyncio.run(kit.guarded(refuse)(FakeRequest(), None)).body, ensure_ascii=False)
    assert secret not in body and "[REDACTED]" in body and '"code": "not_signable"' in body
    held = {"step": "flash", "why": f"secret={secret}", "code": "hold.release", "params": {"why": f"secret={secret}"},
            "commands": [], "at": 1.0}
    run.s["bench"] = {"held": held}
    run.team["robot"] = {k: f"/nonexistent/{k}" for k in ("python", "gate", "console", "state", "flash", "bootloader",
                                                           "key", "manifest_key")}
    view = json.dumps(board.bench_view(run, service.basic_scrub), ensure_ascii=False)
    assert secret not in view and view.count("[REDACTED]") == 2


def test_every_error_the_app_answers_with_has_both_languages():
    """The English board says an error by its code (err.<code> in ui/src/i18n): every code an AppError or the
    request guard answers with has an entry in both dictionaries."""
    import ast
    codes = set()
    for f in (ROOT / "backend").rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and (getattr(n.func, "id", None) or getattr(n.func, "attr", None)) in ("AppError", "err"):
                if len(n.args) >= 2 and isinstance(n.args[1], ast.Constant):
                    codes.add(n.args[1].value)
                codes |= {k.value.value for k in n.keywords if k.arg == "code" and isinstance(k.value, ast.Constant)}
                if (getattr(n.func, "id", None) or getattr(n.func, "attr", None)) == "AppError" and len(n.args) < 2 \
                        and not any(k.arg == "code" for k in n.keywords):
                    codes.add("bad_request")  # AppError's default code
    assert len(codes) > 40
    for lang in ("zh", "en"):
        d = json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8"))
        assert codes - {k[4:] for k in d if k.startswith("err.")} == set(), lang
