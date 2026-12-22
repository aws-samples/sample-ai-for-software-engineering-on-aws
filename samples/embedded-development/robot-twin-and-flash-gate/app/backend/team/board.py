"""``GET /board``: exactly the ``Board`` type of ui/src/types.ts, built from the runs' state plus what KiroCrew says
about their agents right now (cheap attribute reads), so the live parts stay live between ticks."""

from __future__ import annotations

import platform
import re
from pathlib import Path
from typing import Any, Callable

from . import commits, gitwork, library, messages, roster
from . import robot as robot_mod
from . import servers as servers_mod
from .constants import APP_NAME
from .sessions import agent_fields, find_agent
from .team import ACTIVE, TeamRun, clean_risk, live_status
from .toollog import short


def _newest_first(runs: dict[str, TeamRun]) -> list[TeamRun]:
    """The runs the page lists, newest first: a run a person removed from the list (``hidden``) is not one of them."""
    shown = [r for r in runs.values() if not r.s.get("hidden")]
    return sorted(shown, key=lambda r: float(r.s.get("started_at") or 0), reverse=True)


def cards(runs: dict[str, TeamRun]) -> list[dict[str, Any]]:
    return [card(r) for r in _newest_first(runs)]


def host_os() -> str:
    """The desktop this app runs on, for the words the board uses about it and for how service.py opens a folder:
    ``mac`` or ``linux``. The board is often read from another machine (an ssh tunnel), so the browser's own platform
    is not the answer."""
    return "mac" if platform.system() == "Darwin" else "linux"


def build(runs: dict[str, TeamRun], selected: str | None, *, mgr: Any, scrub: Callable[[str], str],
          now: float, crew: Any = None) -> dict[str, Any]:
    """``run`` is the one asked for (``?run=``), else the newest active one, else the newest."""
    ordered = _newest_first(runs)
    pick = runs.get(selected) if selected else None
    if pick is not None and pick.s.get("hidden"):
        pick = None
    if pick is None:
        pick = next((r for r in ordered if not r.ended), ordered[0] if ordered else None)
    return {"at": now, "host_os": host_os(), "runs": [card(r) for r in ordered],
            "run": detail(pick, mgr=mgr, scrub=scrub, now=now, crew=crew) if pick is not None else None}


def card(run: TeamRun) -> dict[str, Any]:
    s, t = run.s, run.s["tests"]
    return {"id": s["id"], "title": s["title"], "status": s["status"], "started_at": s["started_at"],
            "ended_at": s["ended_at"],
            "roles_done": sum(run.lane(k)["status"] in ("merged", "done") for k in run.order), "roles_total": len(run.order),
            "tests": {"passed": t["passed"], "failed": t["failed"], "total": t["total"]},
            "imported": bool(s.get("imported")), "name": run.delivery()["name"], "issue": run.issue()["id"]}


def detail(run: TeamRun, *, mgr: Any, scrub: Callable[[str], str], now: float,
           crew: Any = None) -> dict[str, Any]:
    s, t = run.s, run.s["tests"]
    lanes = [lane(run, k, mgr=mgr, scrub=scrub, now=now) for k in run.order]
    kb = run.team.get("knowledge") or {}
    known = [ln["credits"] for ln in lanes if ln["credits"] is not None]
    return {
        "id": s["id"], "title": s["title"], "status": s["status"], "repo": s["repo"], "folder": s["run_wt"], "base": (s["base"] or "")[:7],
        "branch": s["branch"], "started_at": s["started_at"], "ended_at": s["ended_at"],
        "wall_s": round(max(0.0, (s["ended_at"] or now) - s["started_at"] - float(s.get("paused_s") or 0)), 1),
        "serial_s": round(sum(ln["active_s"] for ln in lanes), 1),
        "credits": round(sum(known), 3) if known else None,
        "roles": lanes,
        "edges": [[dep, k] for k in run.order for dep in run.roles[k]["depends_on"]],
        "team": {"name": run.team.get("name") or "", "orchestrator": run.team.get("orchestrator") or "kirocrew-team"},
        "ownership": s.get("ownership"), "review_rounds": int(s.get("review_rounds") or 0),
        "gate_notes": dict(s.get("gate_notes") or {}),
        "gate_discuss": bool(run.team.get("defaults", {}).get("gate_discuss")),
        "plan_skip": dict(s.get("plan_skip") or {}),
        "overruled": dict(s["overruled"]) if s.get("overruled") else None,
        "sign_block": scrub(run.sign_block()),  # its why comes from the rerun's checks
        "sign_block_msg": messages.scrubbed(run.sign_block_msg(), scrub),
        "review_redo": run.review_redo(),
        "servers_held": run.servers_retry(),
        "tests": {"at": t["at"], "command": t.get("command", ""), "cases": [_case(c) for c in t["cases"]],
                  "passed": t["passed"], "failed": t["failed"], "total": t["total"],
                  "history": [{"at": h["at"], "passed": h["passed"], "failed": h["failed"]} for h in t["history"]],
                  "held": ({**messages.scrubbed(t["held"], scrub), "suggest": [], "prefill": []}
                           if t.get("held") else None), "round": int(t.get("round") or 0),
                  "running": bool(s.get("needs_test"))},
        "merges": [{k: m.get(k) for k in ("role", "sha", "at", "status", "files", "note")} for m in s["merges"]],
        "events": [{**e, "text": scrub(str(e.get("text", ""))), "code": e.get("code"),
                    "params": messages.scrubbed(e.get("params"), scrub), "data": e.get("data")}
                   for e in messages.with_codes(run.events, list(run.roles.values())) if not (e.get("kind") == "violation" and any(p in str(e.get("text", "")) for p in gitwork.HOST_PREFIXES))],
        "imported": dict(s["imported"]) if s.get("imported") else None,
        "signoff": dict(s["signoff"]) if s.get("signoff") else None,
        "risks": [{k: r.get(k) for k in ("what", "amount", "gate", "role", "at")} for r in s.get("risks") or [] if isinstance(r, dict)],
        "requirement": s.get("requirement") or "",
        "knowledge": {"source": (crew.knowledge_view(str(kb.get("source") or "")) if crew is not None else None)
                      or (source_row(str(kb["source"]), None) if kb.get("source") else None),
                      "hits": knowledge_hits(run, mgr, scrub, str(kb.get("data_dir") or "")), "docs": cited_docs(run)},
        "crew_members": crew_members(run, crew),
        "delivery": {**run.delivery(), "confirmed": bool(s.get("delivery"))},
        "issue": run.issue(),
        "pr": run.pr(),
        "bench": bench_view(run, scrub),
        "release": release_view(run, scrub),
        "backlog": None,
        "freeze": freeze_view(run, scrub),
        # D18: what the run measured (its tick when it ended, or the scorecard); read only here, the board polls often
        "commit_sizes": (commits.load(Path(s["repo"]).parent / "results")
                         if s.get("repo") and not s.get("imported") else None),
    }


EVIDENCE_SHOWN = 200_000  # characters of the evidence page the sign-off dialog gets


def release_view(run: TeamRun, scrub: Callable[[str], str] = lambda s: s) -> dict[str, Any] | None:
    """ReleaseView: the independent rerun (D9), release.sh's verdict, the checks whose verdict changed on the rerun,
    and the evidence page for the sign-off dialog (None before the rerun)."""
    r = run.s.get("rerun")
    if not r:
        return None
    evidence = None
    if r.get("evidence"):
        try:
            evidence = Path(r["evidence"]).read_text(encoding="utf-8", errors="replace")[:EVIDENCE_SHOWN]
        except OSError:
            evidence = None
    # release.sh's reasons and the evidence page carry what the checks printed: redacted as sign_block is
    return {"at": r["at"], "head": r["head"], "results": r["results"], "release": messages.scrubbed(dict(r["release"]), scrub),
            "checks": [messages.scrubbed(dict(c), scrub) for c in r["checks"]], "differs": [dict(d) for d in r["differs"]],
            "evidence": scrub(evidence) if evidence else evidence}



def freeze_view(run: TeamRun, scrub: Callable[[str], str] = lambda s: s) -> dict[str, Any] | None:
    """FreezeView: the 需求冻结 gate (D4 step 3): the files to freeze and their SHA-256, read again while the gate
    waits (the approval the board sends carries them), what trace.sh would still find open, whether the gate can be
    approved, the record the app wrote or kept on approval (who, when), and trace.sh on the base. None for a team
    without a freeze."""
    spec = run.team.get("freeze")
    if not isinstance(spec, dict):
        return None
    prop, fr = run.freeze_now(), run.s.get("freeze") or {}
    return {"role": spec.get("role"), "record": str(spec.get("record") or ""),
            "files": [dict(f) for f in prop.get("files") or []], "to_be_set": [scrub(str(x)) for x in prop.get("to_be_set") or []],
            "approvable": bool(prop.get("approvable")),
            "existing": prop.get("record"), "existing_holds": bool(prop.get("holds")), "error": prop.get("error"),
            "approved": dict(fr["approved"]) if fr.get("approved") else None, "kept": bool(fr.get("kept")),
            "record_approved": dict(fr["record_approved"]) if fr.get("record_approved") else None,
            "frozen": {k: str(v) for k, v in (fr.get("files") or {}).items()},
            "trace": fr.get("trace"), "trace_reasons": [scrub(str(x)) for x in fr.get("reasons") or []]}


def english(run: TeamRun, key: str, field: str) -> str:
    """A role's English name, stage or gate label: the run's team file's, else (a run that started before the team
    file had them) the current team file's, when it is the same team."""
    own = str(run.roles.get(key, {}).get(field) or "")
    return own or roster.english(run.team.get("name"), key, field)


def question(q: dict[str, Any]) -> dict[str, Any]:
    """A gate question as a role proposed it (``questions`` of the team file); its words are the role's own."""
    return {**q, "q_msg": None, "options": [{**o, "msg": None} for o in q.get("options") or []]}


def bench_history(run: TeamRun) -> list[dict[str, Any]]:
    """The bench's action record as it concerns this run, for its replay: the requests the run made and every record
    that names one of them (at most 200, oldest first)."""
    from .scorecard import records  # the whole record, read only (read_state keeps only its last 40 lines)
    me = servers_mod.ours(run.rid, run.s.get("repo"))
    recs = records(run.team.get("robot"))
    mine = {str(r.get("id")) for r in recs if r.get("event") == "request" and r.get("requested_by") in me}
    return [r for r in recs if str(r.get("id") or r.get("request") or "") in mine][-200:]



def bench_view(run: TeamRun, scrub: Callable[[str], str] = str) -> dict[str, Any] | None:
    """BenchView: the run's robot steps (flash plan, flash and trial start, test move, rerun) and the bench state,
    read now (read only). Each request waiting at the operator console comes with the console command that decides it:
    the board has no 批准 or 拒绝 for flashes, test moves or recoveries (D5)."""
    cfg = run.team.get("robot")
    if not cfg:
        return None
    b = run.s.get("bench") or {}
    held = messages.scrubbed(b.get("held"), scrub) if b.get("held") else None  # its why and params: the gate's output
    plan = b.get("plan") or None
    return {"step": b.get("step"), "running": b.get("running"), "held": held,
            "plan": {k: plan.get(k) for k in ("sequence", "payload_digest", "build_digest", "signed_with", "commit")}
            if plan else None, "flash": b.get("flash"), "move": b.get("move"),
            "actions": list(b.get("actions") or []), "state": robot_mod.read_state(cfg), "history": bench_history(run),
            "console": robot_mod.console_command(cfg), "board_decides": False}


def crew_members(run: TeamRun, crew: Any) -> list[str] | None:
    """The team's members on Crew's 「代理」 page (its workspace): now, for a run still going; as they were when it
    ended, for one that is over (none known for runs that ended before rosters were kept, or a team without one)."""
    if not run.team.get("workspace"):
        return None
    if run.ended:
        kept = run.s.get("crew_members")
        return list(kept) if isinstance(kept, list) else None
    names = crew.member_names(run.team["workspace"]) if crew is not None else None
    return sorted(names) if names is not None else None


def source_row(name: str, row: dict[str, Any] | None) -> dict[str, Any]:
    """A knowledge source as the page shows it (KnowledgeSource): *row* is Crew's, None while not read, {} when absent."""
    spend = (row or {}).get("spend") if isinstance((row or {}).get("spend"), dict) else {}
    return {"name": name, "present": None if row is None else bool(row), "items": (row or {}).get("item_count"),
            "status": str((row or {}).get("sync_status") or ""), "files_total": spend.get("files_total"),
            "files_done": spend.get("files_done"), "path": str((row or {}).get("uri") or "").replace(str(Path.home()), "~")}


def knowledge_dir(run: TeamRun) -> Path | None:
    """The scenario's knowledge folder, as the team's freeze names it (None: a team without a freeze)."""
    spec = run.team.get("freeze")
    return Path(spec["knowledge"]) if isinstance(spec, dict) and spec.get("knowledge") else None


def cited_docs(run: TeamRun) -> list[dict[str, Any]]:
    """KnowledgeChip: each citable document and how often the roles' replies (or summaries) cite it."""
    if knowledge_dir(run) is None:
        return []
    texts = [str(a.get("reply") or a.get("summary") or "") for k in run.order for a in run.lane(k)["attempts"]]
    n = library.cites(texts)
    return [{"key": k, "title": library.TITLES[k], "path": library.PATHS[k], "cites": n[k]} for k in library.CITE_KEYS]


def knowledge_hits(run: TeamRun, mgr: Any, scrub: Callable[[str], str], data_dir: str) -> list[dict[str, Any]]:
    """What the roles looked up: their 查知识库 calls, and their reads of the knowledge base's data files."""
    hits_of = getattr(mgr, "knowledge_hits", None)
    history = getattr(mgr, "history", None) or getattr(getattr(mgr, "ses", None), "history", None)
    marker = "/".join(Path(data_dir).expanduser().parts[-2:]) if data_dir else ""
    out: list[dict[str, Any]] = []
    for k in run.order:
        for att in run.lane(k)["attempts"]:
            aid = att.get("agent")
            if not aid:
                continue
            for h in (hits_of(aid) if hits_of is not None else []):
                out.append({"role": k, "at": h.get("at"), "kind": "search", "text": scrub(str(h.get("detail") or ""))})
            if marker and history is not None and str(aid).startswith("s-"):
                for c in history(aid):  # reading a data file, or copying it into the project (cp …/data/x.json …)
                    detail = str(c.get("detail") or "")
                    if c.get("tool") != "查知识库" and marker in detail:
                        names = re.findall(re.escape(marker) + r"/([\w.-]+)", detail)
                        out.append({"role": k, "at": c.get("at"), "kind": "data",
                                    "text": "、".join(dict.fromkeys(names)) or detail.rsplit("/", 1)[-1].split(":")[0]})
    out.sort(key=lambda h: float(h.get("at") or 0))
    return out[-60:]


def _case(c: dict[str, Any]) -> dict[str, Any]:
    return {k: c.get(k) for k in ("id", "ac", "name", "file", "status", "owner", "ms", "message", "verdict", "tier")}


def _duration(att: dict[str, Any], live: dict[str, Any] | None, now: float) -> float:
    """An attempt's own working time: not while it waits in KiroCrew's queue, up to now while it runs."""
    if live is not None and live["queued"]:
        return 0.0
    return max(0.0, float(att.get("ended") or now) - float(att.get("started") or att.get("requested_at") or now))


def lane(run: TeamRun, key: str, *, mgr: Any, scrub: Callable[[str], str], now: float) -> dict[str, Any]:
    role, ln = run.roles[key], run.lane(key)
    atts = ln["attempts"]
    att = atts[-1] if atts else None
    live = None
    if att is not None and att.get("agent") and not att.get("ended"):
        info = find_agent(mgr, att["agent"])
        live = agent_fields(info) if info is not None else None
    status = ln["status"]
    if status in ACTIVE and live is not None and not live["done"]:
        status = live_status(att["kind"], live)
    credits = [a["credits"] for a in atts if a.get("credits") is not None]
    defaults = run.team.get("defaults", {})
    return {
        "key": key, "title": role["title"], "title_en": english(run, key, "title_en"), "emoji": role.get("emoji", ""),
        "model": role.get("model") or defaults.get("model") or "", "status": status,
        "depends_on": list(role["depends_on"]), "writable": list(role["writable"]), "attempt": max(1, len(atts)),
        "agent": agent(att, live, mgr=mgr, scrub=scrub, now=now) if att is not None and att.get("agent") else None,
        "worktree": ln["worktree"], "branch": ln["branch"], "files": [f for f in ln["files"] if not gitwork.is_host_path(f["path"])], "lines": dict(ln["lines"]),
        "commits": list(ln["commits"]), "violations": [p for p in ln["violations"] if not gitwork.is_host_path(p)],
        "owns_tests": [c["id"] for c in run.s["tests"]["cases"] if c.get("owner") == key],
        "started_at": ln["started_at"], "done_at": ln["done_at"],
        "active_s": round(sum(_duration(a, live if a is att else None, now) for a in atts), 1),
        "credits": round(sum(credits), 3) if credits else None, "summary": ln["summary"],
        "phase": role.get("phase") or "", "stage": role.get("stage") or "", "stage_en": english(run, key, "stage_en"),
        "mission": role.get("mission") or "", "mission_en": english(run, key, "mission_en"),
        "aidlc_agent": role.get("aidlc_agent") or "", "gate": ln.get("gate") if role.get("gate") == "human" else None,
        "gate_label": role.get("gate_label") or "", "gate_label_en": english(run, key, "gate_label_en"), "gate_preset": str(role.get("gate_preset") or ""),
        "gate_revise_preset": str(role.get("gate_revise_preset") or ""),
        "gate_revise_risk": clean_risk(role.get("gate_revise_risk")),
        "kinds": [a["kind"] for a in atts],
        "session": _session(atts, mgr),
        "icon": str(role.get("icon") or key),
        "assignment": run.assignment(key),
        "doing": str((att or {}).get("label") or run.assignment(key)),
        "doing_msg": messages.label_of((att or {}).get("label")),  # a round's own words (修 build、unit …) by code
        "member": role.get("member") or role.get("template") or "", "member_kind": _member_kind(atts, mgr),
        "optional": bool(role.get("optional")), "overrule": bool(ln.get("overrule")),
        "awaiting_member": str(ln.get("awaiting_member") or "") or None,
        "delivery_gate": bool(role.get("delivery")),
        "questions": [question(q) for q in (run.s.get("questions") or {}).get(key) or []],
        "answers": [{k: a[k] for k in ("id", "choice", "option", "text", "differs")} for a in (run.s.get("answers") or {}).get(key) or []],
        "talk": [{k: x.get(k) for k in ("who", "text", "at", "changed")} for x in (run.s.get("talks") or {}).get(key) or []],
        "can_discuss": role.get("gate") == "human" and run.discuss_allowed(key),
        "tests_first": (ln.get("first") or {}).get("status"),
    }


def _member_kind(atts: list[dict[str, Any]], mgr: Any) -> str | None:
    """How the role's session was booted: as its Crew member, from the template of that name, or Crew's default."""
    agent_of = getattr(mgr, "agent_of", None)
    for att in reversed(atts):
        got = agent_of(att.get("agent")) if agent_of is not None and att.get("agent") else None
        if got:
            return got.get("kind") or "default"
    return None


def _session(atts: list[dict[str, Any]], mgr: Any) -> str | None:
    """The Kiro Crew session the role works in (the session runner), for 「在 Crew 里打开会话」."""
    slot_of = getattr(mgr, "slot_of", None)
    if slot_of is None:
        return None
    for att in reversed(atts):
        for aid in [att.get("agent"), *att.get("dead", [])]:
            slot = slot_of(aid) if aid else None
            if slot:
                return slot
    return None


def agent(att: dict[str, Any], live: dict[str, Any] | None, *, mgr: Any, scrub: Callable[[str], str],
          now: float) -> dict[str, Any]:
    """AgentLive for the lane's current (or last) attempt: live from its session, else what was kept when it ended."""
    snap = att.get("snap") or {}
    aid = att["agent"]
    started = float((live or {}).get("started") or att.get("started") or att.get("requested_at") or now)
    recent = list(mgr.recent(aid)) if mgr is not None else []
    if live is not None:
        tail = (live["text"] or live["result"]).strip()
        view = {"turns": live["turns"], "tool_count": live["tool_count"], "last_tool": short(scrub(live["last_tool"])),
                "last_activity": live["last_activity"], "text_tail": tail[-300:] or None,
                "queued_reason": live["queued_reason"] if live["queued"] else None, "error": live["error"] or att.get("error")}
    else:
        view = {k: snap.get(k) for k in ("turns", "tool_count", "last_tool", "last_activity", "text_tail")}
        view.update(turns=view["turns"] or 0, tool_count=view["tool_count"] or 0, last_tool=view["last_tool"] or "",
                    queued_reason=None, error=att.get("error"))
    return {"id": aid, "turns": view["turns"], "tool_count": view["tool_count"], "last_tool": view["last_tool"],
            "last_activity": view["last_activity"], "started": started,
            "elapsed_s": round(max(0.0, float(att.get("ended") or now) - started), 1),
            "queued_reason": view["queued_reason"], "error": view["error"],
            "recent_tools": recent or list(snap.get("recent_tools") or []), "text_tail": view["text_tail"],
            "credits": att.get("credits")}
