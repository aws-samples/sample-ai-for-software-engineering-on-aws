"""A scenario folder for the rb1 team's own tests: knowledge/ copied from the scenario, the scenario's own
checks/limits.json and checks/lib/ (``trace.sh``'s rule, which freeze.py loads), the reference project, and the bench's
files; and a stand-in for the round of checks that answers each check's verdict from a table, writing the result
files in #72's format (``<results>/<check>.json``) as the real checks do. The freeze is never a stand-in: every
freeze judgement in these tests is main's check_trace.py on the copied knowledge."""

from __future__ import annotations

import json
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import yaml

from teamkit import TASK_TEMPLATE_FILE, make_deps, mod

team_mod, checks, paths = mod("team"), mod("checks"), mod("paths")
APP = Path(__file__).resolve().parents[1]
SCENARIO = APP.parent  # robot-twin-and-flash-gate/
TEAM_FILE = APP / "team" / "team-rb1.json"
FROZEN_FILES = ["requirement.md", "tests/push-tests.yaml", "tests/drive-tests.yaml", "facts/parameters.yaml",
                "facts/rules.yaml"]  # main's checks/limits.json frozen_files, and all its frozen_folders hold
CHECKS = ["build", "static", "unit", "size", "trace", "sbom", "fidelity", "twin"]


def scenario(tmp: Path) -> Path:
    """A scenario folder of the shape the app reads: knowledge/, checks/ (the scenario's limits.json and lib/, and
    scripts that are never run: the round of checks is ``Checks``), reference-project/ (the real one), bench/lib/
    (for the paths)."""
    s = tmp / "sample"
    shutil.copytree(SCENARIO / "knowledge", s / "knowledge")
    shutil.copytree(SCENARIO / "reference-project", s / "reference-project")
    shutil.copytree(SCENARIO / "checks" / "lib", s / "checks" / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(SCENARIO / "checks" / "limits.json", s / "checks" / "limits.json")
    # the real evidence page generator (#109) and the scenario page it quotes the evidence tiers from
    shutil.copytree(SCENARIO / "evidence", s / "evidence", ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copy2(SCENARIO / "README.md", s / "README.md")
    for name in CHECKS:
        (s / "checks" / f"{name}.sh").write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    (s / "bench" / "lib").mkdir(parents=True)
    (s / "twin" / "harness").mkdir(parents=True)
    return s


OPEN_WORDS = re.compile(r"\s*\(\*to be (?:set|confirmed)\*\)|\s*To be\s+(?:set|confirmed)\b[^.]*\.", re.I)


def set_open_values(sample: Path, value: float = 0.45) -> list[str]:
    """What a person does before the freeze, in the copy: each null value of a fact entry set (to *value*), and the
    words *to be set* / *to be confirmed* taken out of the facts and the requirement. → the fact IDs it set."""
    k, done = sample / "knowledge", []
    for path in sorted((k / "facts").glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        for entry in data["facts"]:
            vals, statement = entry.get("values") or {}, entry.get("statement", "")
            if any(v is None for v in vals.values()) or OPEN_WORDS.search(statement):
                entry["values"] = {n: value if v is None else v for n, v in vals.items()}
                entry["statement"] = OPEN_WORDS.sub("", statement).strip()
                done.append(entry["id"])
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8")
    for name in ("requirement.md", "tests/push-tests.yaml"):
        (k / name).write_text(OPEN_WORDS.sub("", (k / name).read_text(encoding="utf-8")), encoding="utf-8")
    return done


# What main's fact files said before #113 froze REQ-RB1-007 (RB1-NOTES rev 1.2): (file, text once set, text while open).
OPEN_BEFORE_THE_FREEZE = [
    ("parameters.yaml",
     "  statement: The rated push impulse RB-1 withstands without falling.\n"
     "  values: {n_s: 0.45, range_n_s: [0.35, 0.60]}\n",
     "  statement: The rated push impulse RB-1 withstands without falling. To be set after the twin's sweep.\n"
     "  values: {n_s: null, range_n_s: [0.35, 0.60]}\n"),
    ("rules.yaml",
     "  statement: The largest travel from the start of a push to the end of the observation stays within the limit.\n"
     "  values: {m: 0.15}\n",
     "  statement: The largest travel from the start of a push to the end of the observation stays within the limit."
     " To be\n    confirmed after the twin's sweep.\n  values: {m: 0.15}\n"),
    ("rules.yaml",
     "    observation stays within the limit.\n  values: {m: 0.70}\n",
     "    observation stays within the limit. To be confirmed with the twin's measured error.\n  values: {m: 0.70}\n"),
]


def open_values(sample: Path) -> Path:
    """The copy's facts as main had them before the freeze, whichever the checkout has: PUSH-RATED's n_s null and
    TRAVEL-LIMIT's ("To be / confirmed" over two lines) and STOP-TRAVEL's statements to be confirmed, for a test of
    what is open (#113 sets them in knowledge/). → *sample*"""
    for name, set_, open_ in OPEN_BEFORE_THE_FREEZE:
        path = sample / "knowledge" / "facts" / name
        text = path.read_text(encoding="utf-8")
        if open_ not in text:
            assert set_ in text, f"{name} has neither the open nor the set text: {set_!r}"
            path.write_text(text.replace(set_, open_, 1), encoding="utf-8")
    return sample


def team(sample: Path, bench: Path | None = None) -> dict[str, Any]:
    """team-rb1.json with ${sample} filled in, and the bench's files under *bench* (a folder of the test's)."""
    t = paths.expand(json.loads(TEAM_FILE.read_text(encoding="utf-8")), sample)
    if bench is not None:
        t["robot"] = {**t["robot"], **{k: str(bench / v) for k, v in (
            ("state", "state"), ("flash", "flash.bin"), ("bootloader", "mcuboot"), ("key", "keys/k.pem"),
            ("manifest_key", "keys/k.pub.pem"), ("python", "venv/bin/python"), ("imgtool", "venv/bin/imgtool"))}}
    return team_mod.check_team(t)


FAKE_DOCKER = """#!{python}
import json, os, sys
a = sys.argv[1:]
if a[0] == "rm":
    sys.exit(0)
with open({log!r}, "a") as f:
    f.write(json.dumps(a) + "\\n")
i = 1  # after "run": the options, then the image, then the command
while a[i].startswith("-"):
    i += 1 if a[i] == "--rm" else 2
os.execv(a[i + 1], a[i + 1:])
"""


def fake_docker(tmp: Path, monkeypatch: Any) -> Path:
    """A stand-in for ``docker`` (checks.DOCKER_BIN): it records each ``docker run`` (one JSON list per line in the
    returned log) and runs the command on the host without its container. → the log."""
    tmp.mkdir(parents=True, exist_ok=True)
    exe, log = tmp / "docker", tmp / "docker.log"
    exe.write_text(FAKE_DOCKER.format(python=sys.executable, log=str(log)), encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setattr(checks, "DOCKER_BIN", str(exe))
    return log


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
