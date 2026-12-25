"""The seven measures in docs/metrics.md, computed from run records and the task board.

One function computes them for every view (organization, team, line), so each view uses the same
definitions. The rules against misuse in docs/metrics.md section 6 are applied here, not in the page:

- run record coverage is returned next to the autonomy rate, and below 90 % the autonomy rate is
  marked ``greyed``;
- with fewer than 10 released tasks in any of the last eight weeks, no trend is returned.

TODO(@xg-gh-25): the exact autonomy rate definition. Here a released task is autonomous when its run
record shows no unplanned human action; a released task with no run record counts as not autonomous.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable

COVERAGE_THRESHOLD = 0.90
MIN_TASKS_FOR_TREND = 10


def _filtered(rows: Iterable[dict[str, Any]], line: str | None, team: str | None, task_type: str | None) -> list[dict[str, Any]]:
    return [
        r for r in rows
        if (line is None or r.get("line_id") == line)
        and (team is None or r.get("team") == team)
        and (task_type is None or r.get("task_type") == task_type)
    ]


def _week_of(rec: dict[str, Any], weeks: list[str]) -> str | None:
    started = rec.get("started_at", "")[:10]
    best = None
    for w in weeks:
        if w <= started:
            best = w
    return best


def _unplanned(rec: dict[str, Any]) -> int:
    return sum(1 for a in rec.get("human_actions") or [] if a.get("kind") == "unplanned")


def _ratio(num: float, den: float) -> float | None:
    return round(num / den, 4) if den else None


def compute(
    records: list[dict[str, Any]],
    board: list[dict[str, Any]],
    *,
    line: str | None = None,
    team: str | None = None,
    task_type: str | None = None,
) -> dict[str, Any]:
    recs = _filtered(records, line, team, task_type)
    rows = _filtered(board, line, team, task_type)
    weeks = sorted({r["week"] for r in board})

    released_board = sum(r["released"] for r in rows)
    released_recs = [r for r in recs if r.get("end_state") == "released"]
    autonomous = [r for r in released_recs if _unplanned(r) == 0]
    coverage = _ratio(min(len(released_recs), released_board), released_board)
    autonomy = _ratio(len(autonomous), released_board)

    n = len(recs) or 0
    unplanned_total = sum(_unplanned(r) for r in recs)
    wait_total = sum(a.get("waited_seconds", 0) for r in recs for a in r.get("human_actions") or [])
    loaded = sum(len((r.get("knowledge") or {}).get("loaded") or []) for r in recs)
    cited = sum(len((r.get("knowledge") or {}).get("cited") or []) for r in recs)
    proposed = sum(len((r.get("knowledge") or {}).get("proposed") or []) for r in recs)
    credits = sum(float((r.get("cost") or {}).get("credits") or 0) for r in recs)
    cycles = [
        (datetime.fromisoformat(r["ended_at"]) - datetime.fromisoformat(r["started_at"])).total_seconds() / 86400
        for r in released_recs
        if r.get("ended_at") and r.get("started_at")
    ]
    rework = sum(1 for r in autonomous if r.get("rework"))

    weekly = []
    by_week_recs: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in released_recs:
        w = _week_of(r, weeks)
        if w:
            by_week_recs[w].append(r)
    for w in weeks:
        wb = sum(r["released"] for r in rows if r["week"] == w)
        wr = by_week_recs.get(w, [])
        wa = sum(1 for r in wr if _unplanned(r) == 0)
        weekly.append({
            "week": w,
            "released": wb,
            "autonomy_rate": _ratio(wa, wb),
            "coverage": _ratio(min(len(wr), wb), wb),
        })

    few_tasks = any(x["released"] < MIN_TASKS_FOR_TREND for x in weekly[-8:]) if weekly else True
    trend = None
    if len(weekly) >= 8 and not few_tasks:
        early, late = weekly[-8:-4], weekly[-4:]
        e_n, l_n = sum(x["released"] for x in early), sum(x["released"] for x in late)
        if e_n >= MIN_TASKS_FOR_TREND and l_n >= MIN_TASKS_FOR_TREND and (coverage or 0) >= COVERAGE_THRESHOLD:
            e_a = sum((x["autonomy_rate"] or 0) * x["released"] for x in early) / e_n
            l_a = sum((x["autonomy_rate"] or 0) * x["released"] for x in late) / l_n
            trend = "up" if l_a - e_a > 0.02 else "down" if e_a - l_a > 0.02 else "flat"

    return {
        "runs": n,
        "released": released_board,
        "records_released": len(released_recs),
        "coverage": coverage,
        "autonomy_rate": autonomy,
        "autonomy_greyed": coverage is None or coverage < COVERAGE_THRESHOLD,
        "autonomy_trend": trend,
        "few_tasks": few_tasks,
        "unplanned_per_task": _ratio(unplanned_total, n),
        "wait_hours_per_task": _ratio(wait_total / 3600, n),
        "knowledge_per_task": {"loaded": _ratio(loaded, n), "cited": _ratio(cited, n), "proposed": _ratio(proposed, n)},
        "credits_per_task": _ratio(credits, n),
        "cycle_days_median": round(statistics.median(cycles), 2) if cycles else None,
        "throughput_per_week": _ratio(released_board, len(weeks)) if weeks else None,
        "rework_rate": _ratio(rework, len(autonomous)),
        "weekly": weekly,
    }


def knowledge_tables(records: list[dict[str, Any]], line: str | None = None, top: int = 8) -> dict[str, Any]:
    """Most used and To review (docs/metrics.md section 5), from run records."""
    recs = _filtered(records, line, None, None)
    loads: dict[str, int] = defaultdict(int)
    flagged: dict[str, int] = defaultdict(int)
    for r in recs:
        k = r.get("knowledge") or {}
        for e in k.get("loaded") or []:
            loads[e] += 1
        if _unplanned(r) or r.get("rework"):
            for e in k.get("cited") or []:
                flagged[e] += 1
    most = sorted(loads.items(), key=lambda kv: (-kv[1], kv[0]))[:top]
    review = sorted(flagged.items(), key=lambda kv: (-kv[1], kv[0]))[:top]
    return {
        "most_used": [{"id": k, "runs": v} for k, v in most],
        "to_review": [{"id": k, "runs_with_intervention_or_rework": v} for k, v in review],
    }
