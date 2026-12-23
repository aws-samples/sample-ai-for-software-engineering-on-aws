"""The synthetic organization: AnyCompany Engineering, four teams, eight lines, twelve weeks.

Everything here is invented and generated from a fixed seed, so every install shows the same
numbers. Records use the same run record format as real runs, with ``synthetic: true``; the pages
label them Synthetic. No person appears anywhere: only roles.

How the numbers are shaped (from docs/metrics.md):

- each line's approved knowledge grows week by week, and the chance of an unplanned intervention
  falls as it grows;
- cycle time is longer in the opening weeks;
- rework stays between 3 % and 8 %;
- two edge cases are deliberate: ``platform-observability`` leaves a run record for only about 80 %
  of its released tasks (the autonomy rate must be greyed out), and ``fulfillment-returns`` has
  fewer than 10 tasks a week (numbers only, no trend arrows).
"""

from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

SEED = 20261220
FIRST_WEEK = date(2026, 9, 21)  # a Monday; twelve weeks from here
WEEKS = 12
RECORD_VERSION = "0.1-draft"

TEAMS = {
    "Storefront": ["anycompany-storefront", "storefront-search"],
    "Payments": ["payments-checkout", "payments-refunds"],
    "Fulfillment": ["fulfillment-orders", "fulfillment-returns"],
    "Platform": ["platform-identity", "platform-observability"],
}
LINE_NAMES = {
    "anycompany-storefront": "AnyCompany web storefront",
    "storefront-search": "Storefront search",
    "payments-checkout": "Checkout payments",
    "payments-refunds": "Refunds",
    "fulfillment-orders": "Order fulfillment",
    "fulfillment-returns": "Returns",
    "platform-identity": "Sign-in and identity",
    "platform-observability": "Logs and alarms",
}
#: Lines with a real YAML file in line-definitions/examples/. The rest are generated.
REAL_YAML = {"anycompany-storefront"}
LOW_COVERAGE = {"platform-observability": 0.80}
SMALL_LINES = {"fulfillment-returns": (3, 8)}
TASK_TYPES = (("feature", 0.5), ("bug-fix", 0.35), ("security-fix", 0.15))
STATIONS = ("clarify", "draft", "align", "spec", "build", "review", "release", "retro")
WAITING_STATIONS = {"align": "product_owner", "spec": "engineers", "release": "release_owner"}


def week_label(i: int) -> str:
    return (FIRST_WEEK + timedelta(weeks=i)).isoformat()


def _team_of(line_id: str) -> str:
    return next(t for t, ls in TEAMS.items() if line_id in ls)


def _prefix(line_id: str) -> str:
    last = line_id.split("-")[-1]
    return last[:3].upper()


def _task_type(rng: random.Random) -> str:
    x = rng.random()
    acc = 0.0
    for name, share in TASK_TYPES:
        acc += share
        if x < acc:
            return name
    return TASK_TYPES[-1][0]


def generate(seed: int = SEED) -> dict[str, Any]:
    rng = random.Random(seed)
    lines: list[dict[str, Any]] = []
    board: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    for team, line_ids in TEAMS.items():
        for line_id in line_ids:
            prefix = _prefix(line_id)
            knowledge = rng.randint(3, 6)
            next_entry = knowledge + 1
            lo, hi = SMALL_LINES.get(line_id, (8, 16))
            coverage = LOW_COVERAGE.get(line_id, 0.98)
            for w in range(WEEKS):
                knowledge_coverage = min(0.9, knowledge / 30)
                p_unplanned = max(0.08, 0.7 - 0.7 * knowledge_coverage - 0.01 * w)
                entered_by_type: dict[str, int] = {}
                released_by_type: dict[str, int] = {}
                for _ in range(rng.randint(lo, hi)):
                    tt = _task_type(rng)
                    entered_by_type[tt] = entered_by_type.get(tt, 0) + 1
                    released = rng.random() < 0.9
                    if released:
                        released_by_type[tt] = released_by_type.get(tt, 0) + 1
                    if released and rng.random() > coverage:
                        continue  # released, but the run left no record
                    rec, new = _record(rng, line_id, team, prefix, w, tt, released, p_unplanned, knowledge, next_entry)
                    records.append(rec)
                    if new:
                        next_entry += 1
                        knowledge += 1
                for tt in sorted(set(entered_by_type) | set(released_by_type)):
                    board.append({
                        "line_id": line_id,
                        "team": team,
                        "week": week_label(w),
                        "task_type": tt,
                        "entered": entered_by_type.get(tt, 0),
                        "released": released_by_type.get(tt, 0),
                    })
            lines.append({
                "id": line_id,
                "name": LINE_NAMES[line_id],
                "team": team,
                "synthetic": True,
                "has_yaml": line_id in REAL_YAML,
                "approved_entries": knowledge,
                "stations": _stations(rng),
            })
    return {"seed": seed, "first_week": FIRST_WEEK.isoformat(), "weeks": WEEKS, "lines": lines, "board": board, "records": records}


def _record(
    rng: random.Random,
    line_id: str,
    team: str,
    prefix: str,
    w: int,
    task_type: str,
    released: bool,
    p_unplanned: float,
    knowledge: int,
    next_entry: int,
) -> tuple[dict[str, Any], bool]:
    day = FIRST_WEEK + timedelta(weeks=w, days=rng.randint(0, 4))
    start = datetime.combine(day, time(rng.randint(8, 16), rng.randint(0, 59)), tzinfo=timezone.utc)
    slow = max(0.0, 1.5 - 0.5 * w)  # the opening weeks are slower
    cycle_days = max(0.2, rng.gauss(2.0 + slow, 0.8))
    end = start + timedelta(days=cycle_days)
    unplanned = 0
    while rng.random() < p_unplanned and unplanned < 3:
        unplanned += 1
    rps = ["release"] + (["design"] if task_type == "feature" else []) + (["requirements"] if task_type == "feature" and rng.random() < 0.5 else [])
    actions = [
        {"stage": rp, "kind": "review_point", "review_point": rp, "role": _role_for(rp), "decision": "approve", "waited_seconds": rng.randint(600, 8 * 3600)}
        for rp in rps
    ] + [
        {"stage": rng.choice(["build", "review", "spec"]), "kind": "unplanned", "review_point": None, "role": "engineers", "decision": "intervene", "waited_seconds": rng.randint(300, 4 * 3600)}
        for _ in range(unplanned)
    ]
    ids = [f"{prefix}-{i:03d}" for i in range(1, knowledge + 1)]
    loaded = sorted(rng.sample(ids, k=min(len(ids), rng.randint(2, 6))))
    cited = sorted(rng.sample(loaded, k=rng.randint(0, min(3, len(loaded)))))
    new = released and rng.random() < 0.22
    proposed = [f"{prefix}-{next_entry:03d}"] if new else []
    credits = round(max(3.0, rng.gauss(12.0, 3.0) - 0.05 * knowledge), 2)
    autonomous = released and unplanned == 0
    rec = {
        "record_version": RECORD_VERSION,
        "run_id": f"syn-{line_id}-{w:02d}-{rng.randrange(16**6):06x}",
        "task_id": f"{prefix}-T{rng.randint(100, 999)}",
        "line_id": line_id,
        "team": team,
        "task_type": task_type,
        "synthetic": True,
        "started_at": start.isoformat(),
        "ended_at": end.isoformat(),
        "end_state": "released" if released else "stopped",
        "stages": [],
        "human_actions": actions,
        "knowledge": {"loaded": loaded, "cited": cited, "proposed": proposed},
        "cost": {"credits": credits},
        "rework": bool(autonomous and rng.random() < rng.uniform(0.03, 0.08)),
    }
    return rec, new


def _role_for(review_point: str) -> str:
    return {"requirements": "product_owner", "design": "engineers", "release": "release_owner"}[review_point]


def _stations(rng: random.Random) -> list[dict[str, Any]]:
    out = []
    for st in STATIONS:
        here = rng.randint(0, 4)
        waiting = rng.randint(0, here) if st in WAITING_STATIONS else 0
        out.append({
            "stage": st,
            "tasks": here,
            "waiting_on_person": waiting,
            "waiting_on_role": WAITING_STATIONS.get(st),
            "oldest_wait_hours": round(rng.uniform(0.2, 20.0), 1) if waiting else None,
        })
    return out
