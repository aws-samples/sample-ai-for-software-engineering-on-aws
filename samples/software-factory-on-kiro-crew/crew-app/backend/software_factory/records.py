"""Run records for real runs (``synthetic: false``), one JSON file per run.

The format is the minimum set of fields in docs/metrics.md section 3, version ``0.1-draft``.
TODO(@xg-gh-25): the run record format and version.

``records/`` is listed in app.json ``agentReadOnlyDirs``: agents can read records, and only the app
writes them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .store import read_json, write_json

RECORD_VERSION = "0.1-draft"


def from_run(run: dict[str, Any], team: str) -> dict[str, Any]:
    return {
        "record_version": RECORD_VERSION,
        "run_id": run["id"],
        "task_id": run["task_id"],
        "line_id": run["line_id"],
        "team": team,
        "task_type": run["task_type"],
        "synthetic": False,
        "started_at": run["started_at"],
        "ended_at": run.get("ended_at"),
        "end_state": run.get("end_state") or "stopped",
        "stages": [
            {
                "name": s["name"],
                "loop": s["loop"],
                "attempt": s["attempt"],
                "started_at": s.get("started_at"),
                "ended_at": s.get("ended_at"),
                "credits": s.get("credits", 0.0),
                "verdict": (
                    {
                        "judge": s["verdict"].get("judge"),
                        "result": s["verdict"].get("result"),
                        "criteria_failed": [c.get("id") for c in s["verdict"].get("criteria") or [] if not c.get("met")],
                    }
                    if s.get("verdict")
                    else None
                ),
            }
            for s in run.get("stages") or []
        ],
        "human_actions": list(run.get("human_actions") or []),
        "knowledge": {
            "loaded": sorted(set(run.get("knowledge", {}).get("loaded") or [])),
            "cited": sorted(set(run.get("knowledge", {}).get("cited") or [])),
            "proposed": sorted(set(run.get("knowledge", {}).get("proposed") or [])),
        },
        "cost": {"credits": round(sum(s.get("credits", 0.0) for s in run.get("stages") or []), 4)},
        "rework": False,
    }


class Records:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.measured = root / "measured"
        self.synthetic_file = root / "synthetic" / "org.json"

    def write(self, record: dict[str, Any]) -> None:
        write_json(self.measured / f"{record['run_id']}.json", record)

    def measured_records(self) -> list[dict[str, Any]]:
        out = []
        for p in sorted(self.measured.glob("*.json")):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        return out

    def synthetic(self) -> dict[str, Any]:
        return read_json(self.synthetic_file, default=None) or {}

    def write_synthetic(self, org: dict[str, Any]) -> None:
        write_json(self.synthetic_file, org)
