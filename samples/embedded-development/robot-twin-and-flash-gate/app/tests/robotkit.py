"""A scenario folder for the rb1 team's own tests: knowledge/ copied from the scenario, checks/limits.json in #72's
format (#72's checks/ is not in this stack: only the file freeze.py reads), the reference project, and the bench's
files; and a stand-in for the round of checks that answers each check's verdict from a table, writing the result
files in #72's format (``<results>/<check>.json``) as the real checks do."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any

from teamkit import TASK_TEMPLATE_FILE, make_deps, mod

team_mod, checks, paths = mod("team"), mod("checks"), mod("paths")
APP = Path(__file__).resolve().parents[1]
SCENARIO = APP.parent  # robot-twin-and-flash-gate/
TEAM_FILE = APP / "team" / "team-rb1.json"
FROZEN_FILES = ["requirement.md", "tests/push-tests.yaml", "facts/parameters.yaml", "facts/rules.yaml"]
CHECKS = ["build", "static", "unit", "size", "trace", "sbom", "fidelity", "twin"]


def scenario(tmp: Path) -> Path:
    """A scenario folder of the shape the app reads: knowledge/, checks/ (limits.json and empty scripts),
    reference-project/ (the real one), bench/lib/ (for the paths)."""
    s = tmp / "sample"
    shutil.copytree(SCENARIO / "knowledge", s / "knowledge")
    shutil.copytree(SCENARIO / "reference-project", s / "reference-project")
    (s / "checks").mkdir(parents=True)
    (s / "checks" / "limits.json").write_text(json.dumps(
        {"frozen_files": {"value": FROZEN_FILES, "source": "[REQ-RB1-007] frozen before any code"}}), encoding="utf-8")
    for name in CHECKS:
        (s / "checks" / f"{name}.sh").write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    (s / "bench" / "lib").mkdir(parents=True)
    (s / "twin" / "harness").mkdir(parents=True)
    return s


def team(sample: Path, bench: Path | None = None) -> dict[str, Any]:
    """team-rb1.json with ${sample} filled in, and the bench's files under *bench* (a folder of the test's)."""
    t = paths.expand(json.loads(TEAM_FILE.read_text(encoding="utf-8")), sample)
    if bench is not None:
        t["robot"] = {**t["robot"], **{k: str(bench / v) for k, v in (
            ("state", "state"), ("flash", "flash.bin"), ("bootloader", "mcuboot"), ("key", "keys/k.pem"),
            ("manifest_key", "keys/k.pub.pem"), ("python", "venv/bin/python"), ("imgtool", "venv/bin/imgtool"))}}
    return team_mod.check_team(t)


class Checks:
    """Deps.run_tests: each check's verdict from *verdicts* (default PASS), written as #72's result files."""

    def __init__(self, verdicts: dict[str, str] | None = None) -> None:
        self.verdicts = dict(verdicts or {})
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, run_wt: Path, team: dict[str, Any], *, head: str = "", results: Path | None = None,
                       only: list[str] | None = None, prepare: Any = None, **kw: Any) -> dict[str, Any]:
        results = Path(results or Path(run_wt).parent / "results")
        results.mkdir(parents=True, exist_ok=True)
        self.calls.append({"head": head, "results": str(results), "only": only, "prepare": prepare is not None, **kw})
        rows: list[dict[str, Any]] = []
        cases: list[dict[str, Any]] = []
        names: list[str] = []
        for c in [c for c in team["checks"] if (c["name"] in only if only else c["when"] == "before_bench")]:
            v = self.verdicts.get(c["name"], "PASS")
            names.append(c["name"])
            tier = {"unit": "mock", "fidelity": "simulation", "twin": "simulation"}.get(c["name"])
            (results / f"{c['name']}.json").write_text(json.dumps(
                {"check": c["name"], "verdict": v, "tier": tier, "commit": head, "local": False,
                 "reasons": [] if v == "PASS" else [f"{c['name']} said {v}"], "summary": v}), encoding="utf-8")
            res = {"verdict": v, "reasons": [] if v == "PASS" else [f"{c['name']} said {v}"], "tier": tier, "summary": v}
            checks.add_result(rows, cases, c, res, Path(run_wt), team, 1)
        return checks.wall(names, rows, cases, head, results)


def make_run(tmp: Path, mgr: Any, tests: Any, *, team_: dict[str, Any], rid: str = "r1214test") -> Any:
    deps = make_deps(tmp, mgr, tests)
    state = team_mod.new_state(rid, "REQ-RB1-007", team_, TASK_TEMPLATE_FILE.read_text(encoding="utf-8"), tmp / "work",
                               Path(team_["source"]), time.time(), source=Path(team_["source"]))
    return team_mod.TeamRun(state, deps)
