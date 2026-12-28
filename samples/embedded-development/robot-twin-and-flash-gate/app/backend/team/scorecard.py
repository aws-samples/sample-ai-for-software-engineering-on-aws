"""``GET /scorecard`` (D7): the scenario page's figures, from the records of the runs only. A figure with no record
behind it is ``None`` (shown empty), never 0 and never estimated.

Read from each run's ``run.json`` (its state), ``events.jsonl``, the results directories beside its repository
(``runs/<run>/results/``) and the bench's action record (``actions.jsonl``, its entries tied to the run by the
requester the app gives ``gate.py``, ``rb1-team <run>``). How each figure is taken:

- Engineer hours by phase: not recorded (the app sees waits, not hours): always None.
- Candidates tried in the twin, and how many passed: the rounds whose ``twin.json`` judged (PASS or FAIL).
- Times: wall clock from the run's start to the freeze approval, to the first round whose ``twin`` passed, and to the
  sign-off. Not summed over runs.
- Check failures and BLOCKED before the flash, by check: the rounds' result files.
- The twin version and its error: ``fidelity.json``'s ``details.twin_version`` and ``details.error`` of the last
  round, when item 3B's check writes them (None until then).
- Trial starts kept and returned: the run's ``flash`` entries, ``confirmed`` or ``reverted``.
- Images refused by the gate, by reason (signature, digest, sequence number): the gate's refusals the app recorded for
  its own requests. A refusal by the bootloader shows as a returned trial start.
- Flashes and test moves approved, refused and reconciled: the console's decisions on the run's requests.
- Results by evidence tier: the tier of each check of the last round.
- Behaviour on the board the twin did not predict: a trial start returned after a round whose ``twin`` passed, on the
  same commit (a person confirms each).
- Requests refused for an unsafe robot state: the gate's refusals naming the physical gate.
- Back-to-back differences (the model-based profile): not built, None.
- Tool calls by permission class (servers mode) and commit sizes (D18, reported only).
"""

from __future__ import annotations

import calendar
import json
import re
import time
from pathlib import Path
from typing import Any

from . import commits as commits_mod
from . import resultfiles
from . import robot as robot_mod
from . import servers as servers_mod
from .store import all_events

REFUSED_FOR = (("signature", re.compile(r"signature|signed|key", re.I)),
               ("digest", re.compile(r"digest|payload|sha-?256|bytes", re.I)),
               ("sequence", re.compile(r"sequence", re.I)))
UNSAFE = re.compile(r"battery|stand|person|motion switch|moving", re.I)  # the physical gate [RB1-NOTES p.7 §6.1]


def _json(path: Path) -> Any:
    try:
        return json.loads(resultfiles.read_text(path) or "")
    except ValueError:
        return None


def _iso(text: Any) -> float | None:
    try:
        return float(calendar.timegm(time.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ")))
    except ValueError:
        return None


def _since(start: float, at: float | None) -> float | None:
    return round(max(0.0, at - start), 1) if at is not None else None


def records(cfg: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The bench's whole action record (read only; [] when there is none). *cfg*: the team file's ``robot``, else
    the bench's default state folder ``~/.rb1-bench``."""
    d = robot_mod.path(cfg, "state") if cfg else Path.home() / ".rb1-bench"
    try:
        lines = (d / "actions.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


def bench_actions(rid: str, recs: list[dict[str, Any]], repo: Any = None) -> dict[str, Any] | None:
    """The console's decisions on the run's requests, the reconciles after its latest one, and its flashes' trial
    results (None: the run asked for nothing)."""
    me = servers_mod.ours(rid, repo)
    mine: set[str] = set()
    last = None
    out = {"approved": 0, "refused": 0, "reconciled": 0, "confirmed": 0, "reverted": 0, "moves": 0}
    for r in recs:
        ev = r.get("event")
        if ev == "request":
            last = r.get("requested_by")
            if last in me:
                mine.add(str(r.get("id")))
        elif ev == "decision" and str(r.get("id")) in mine and r.get("verdict") in ("approved", "refused"):
            out[r["verdict"]] += 1
        elif ev == "reconcile" and last in me:
            out["reconciled"] += 1
        elif ev == "flash" and str(r.get("id")) in mine and r.get("result") in ("confirmed", "reverted"):
            out[r["result"]] += 1
        elif ev == "move" and str(r.get("id")) in mine:
            out["moves"] += 1
    return out if mine else None


def _rounds(results: Path) -> list[Path]:
    """The rounds of the checks before the flash: ``results/<n>/``, in order."""
    if not results.is_dir():
        return []
    return sorted((p for p in results.iterdir() if p.is_dir() and p.name.isdigit()), key=lambda p: int(p.name))


def _after(results: Path) -> list[Path]:
    """The rounds after the bench (``results/after-<n>/``), which flow.py (as the in-vehicle app has it) counts as check
    rounds too. This scenario has none: its rerun is ``results/rerun/``, counted by flow.py's rerun segment."""
    if not results.is_dir():
        return []
    return sorted((p for p in results.iterdir() if p.is_dir() and re.fullmatch(r"after-\d+", p.name)),
                  key=lambda p: int(p.name[6:]))


def run_figures(s: dict[str, Any], events: list[dict[str, Any]], recs: list[dict[str, Any]]) -> dict[str, Any]:
    """One run's figures."""
    root = Path(str(s.get("repo") or "")).parent
    started = float(s.get("started_at") or 0)
    checks = (s.get("team") or {}).get("checks") or []
    results = root / "results"
    rounds = _rounds(results) if s.get("repo") else []
    names = [c["name"] for c in checks if c.get("when") == "before_bench"]

    twin_rounds = [(r, (_json(r / "twin.json") or {})) for r in rounds]
    judged = [(r, d) for r, d in twin_rounds if d.get("verdict") in ("PASS", "FAIL")]
    candidates = {"tried": len(judged), "passed": sum(d["verdict"] == "PASS" for _, d in judged)} if rounds else None
    first_twin = next((r for r, d in judged if d["verdict"] == "PASS"), None)

    fr = s.get("freeze") or {}
    sign = s.get("signoff") or {}
    times = {"freeze_s": _since(started, _iso((fr.get("approved") or {}).get("at"))) if fr.get("approved") else None,
             "first_twin_pass_s": _since(started, first_twin.stat().st_mtime) if first_twin else None,
             "signoff_s": _since(started, float(sign["at"])) if sign.get("at") else None}

    caught = blocked = None
    if rounds and names:
        caught = {n: sum((_json(r / f"{n}.json") or {}).get("verdict") == "FAIL" for r in rounds) for n in names}
        blocked = {n: sum((_json(r / f"{n}.json") or {}).get("verdict") == "BLOCKED" for r in rounds) for n in names}
    last = rounds[-1] if rounds else None
    tiers = None
    if last is not None:
        tiers = {}
        for n in names:
            tier = (_json(last / f"{n}.json") or {}).get("tier")
            tiers[str(tier or "—")] = tiers.get(str(tier or "—"), 0) + 1
    fid = ((_json(last / "fidelity.json") or {}).get("details") or {}) if last is not None else {}
    twin = {"version": fid.get("twin_version"), "error": fid.get("error")} if fid.get("twin_version") else None

    b = s.get("bench") or {}
    refusals = [a for a in b.get("actions") or [] if a.get("outcome") == "refused"]
    refused_for = {k: sum(bool(rx.search(str(a.get("why") or ""))) for a in refusals) for k, rx in REFUSED_FOR} \
        if b else None
    unsafe = sum(bool(UNSAFE.search(str(a.get("why") or ""))) for a in refusals) if b else None
    flash = b.get("flash") or {}
    not_predicted = None
    if b.get("flash") is not None:
        twin_passed = (_json(Path(str(b.get("results") or "")) / "twin.json") or {}).get("verdict") == "PASS"
        not_predicted = int(twin_passed and flash.get("result") == "reverted")

    rerun = s.get("rerun")
    return {"id": s["id"], "title": s.get("title") or "", "status": s.get("status") or "", "started_at": started,
            "signed": bool(sign), "hours": None, "candidates": candidates, "times": times,
            "build_rounds": int((s.get("tests") or {}).get("rounds", {}).get("build", 0)) if rounds else None,
            "caught": caught, "blocked": blocked, "tiers": tiers, "twin": twin,
            "refused_for": refused_for, "unsafe_refusals": unsafe, "not_predicted": not_predicted,
            "back_to_back": None,
            "bench": bench_actions(s["id"], recs, s.get("repo")) if (s.get("team") or {}).get("robot") else None,
            # kept for the in-vehicle scorecard view: this scenario has no findings batch and no log comparison
            "findings": None, "overturned": None, "logdiff": None,
            "tool_calls": servers_mod.tool_calls(root) if s.get("repo") and not s.get("imported") else None,
            "commit_sizes": commits_mod.summary(commits_mod.load(results)) if s.get("repo") and not s.get("imported")
            else None,
            "rerun_differs": [str(x.get("name")) for x in rerun.get("differs") or []] if rerun else None}


def _sum(values: list[Any]) -> Any:
    """The sum of the figures that exist: ints, or dicts of ints key by key (None when none exists)."""
    have = [v for v in values if v is not None]
    if not have:
        return None
    if isinstance(have[0], dict):
        keys = list(dict.fromkeys(k for v in have for k in v))
        return {k: sum(int(v.get(k) or 0) for v in have) for k in keys}
    return sum(have)


def total(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Over the runs. Times are per run only: a sum of separate runs' durations measures nothing."""
    return {"runs": len(rows), "findings": None, "overturned": None, "logdiff": None,
            "candidates": _sum([r["candidates"] for r in rows]),
            "build_rounds": _sum([r["build_rounds"] for r in rows]),
            "caught": _sum([r["caught"] for r in rows]),
            "blocked": _sum([r["blocked"] for r in rows]),
            "refused_for": _sum([r["refused_for"] for r in rows]),
            "bench": _sum([r["bench"] for r in rows]),
            "tool_calls": _sum([r["tool_calls"] for r in rows]),
            "rerun_differs": _sum([len(r["rerun_differs"]) if r["rerun_differs"] is not None else None for r in rows])}


def build(states: list[dict[str, Any]], runs_dir: Path, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """The Scorecard of ui/src/types.ts: the runs on the page's list (not those a person removed), newest first.
    Blocking (it reads the runs' files): call it in a thread."""
    shown = sorted((s for s in states if not s.get("hidden")), key=lambda s: float(s.get("started_at") or 0), reverse=True)
    recs = records(cfg)
    rows = [run_figures(s, all_events(Path(runs_dir) / s["id"] / "events.jsonl"), recs) for s in shown]
    return {"runs": rows, "total": total(rows)}
