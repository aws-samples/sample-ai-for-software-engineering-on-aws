#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/trace.sh: the frozen requirement and tests, and what cites what [TR §1.6, §4.1, §4.2].

Pass:
- the requirement, the push tests and the fact files are frozen: `checks/frozen.json` records a person's approval and
  the SHA-256 of each, and each still has it [TR §4.2]. Not frozen yet, or a value or a text still *to be set* or *to
  be confirmed*: BLOCKED. A frozen file changed since: FAIL, whoever changed it (HL-8);
- every acceptance criterion cites a fact entry that exists, and every setting and pass threshold of the push tests is
  a `{fact: …}` reference to one, not a number of its own [TR §4.1];
- every `#define` of the project's `src/limits.h` names the fact it implements or says "design choice" [TR §1.6];
- every hazard of the hazard log is verified by a check that exists in `checks/` or by one of the gates of the
  scenario page, section 3;
- the twin's parameters, once the twin exists (build plan item 3), each cite a fact entry.
"""

import json
import pathlib
import re
import sys

import common as c

# What the hazard log may name instead of a check: the gates of the scenario page, section 3, the guardrails of its
# section 4 and the bench tests of build plan item 4. Build plan items 4 and 6 build them.
GATES = ("the flash gate", "the bench tests of build plan item 4", "the self-test on the emulated board",
         "the `twin` server's read-only guardrail")
CHECK_NAME = re.compile(r"`checks/([\w-]+)\.sh`")
DEFINE = re.compile(r"^\s*#\s*define\s+(\w+)(?:\s+(.*?))?\s*(?:/\*(.*?)(?:\*/|$)|//(.*))?\s*$")
OPEN = re.compile(r"to be (set|confirmed)", re.I)
TEST_REFS = ("fall", "stable", "push_point", "battery")


def table_rows(md, first_col):
    """Rows of the Markdown tables whose first cell matches first_col, as lists of cells."""
    rows = []
    for line in md.splitlines():
        if line.startswith("|"):
            cells = [x.strip() for x in line.strip().strip("|").split("|")]
            if re.fullmatch(first_col, cells[0]):
                rows.append(cells)
    return rows


def frozen_problems(knowledge, record_path, frozen_files, facts):
    """(blocked reasons, fail reasons) for the freeze of the requirement and the tests."""
    if not record_path.is_file():
        return ["the requirement and the push tests are not frozen yet: no checks/frozen.json [TR §4.2]"], []
    rec = json.loads(record_path.read_text())
    blocked, failed = [], []
    if rec.get("status") != "frozen" or not rec.get("approved", {}).get("by") or not rec["approved"].get("at"):
        blocked.append("checks/frozen.json is not an approved freeze (status frozen, approved by and at)")
    for name in frozen_files:
        want = rec.get("files", {}).get(name)
        path = knowledge / name
        if not want:
            blocked.append(f"checks/frozen.json does not record {name}")
        elif not path.is_file() or c.sha256(path) != want:
            failed.append(f"{name} changed after it was frozen; a change to it is a change to the requirement, "
                          f"approved by a person [TR §4.2]")
    for fid, entry in facts.items():
        if has_null(entry.get("values") or {}) or OPEN.search(entry.get("statement", "")):
            blocked.append(f"fact {fid} is still to be set or to be confirmed")
    for name in ("requirement.md", "tests/push-tests.yaml"):
        path = knowledge / name
        if path.is_file() and OPEN.search(path.read_text()):
            blocked.append(f"{name} still has a value to be set or to be confirmed")
    return blocked, failed


def has_null(v):
    if v is None:
        return True
    if isinstance(v, dict):
        return any(has_null(x) for x in v.values())
    if isinstance(v, list):
        return any(has_null(x) for x in v)
    return False


def requirement_problems(requirement, facts):
    problems = []
    rows = table_rows(requirement, r"AC-\d+")
    if not rows:
        problems.append("requirement.md has no acceptance criteria (AC-n)")
    for cells in rows:
        cited = re.findall(r"`([A-Z][A-Z0-9-]+)`", cells[-1])
        if not cited:
            problems.append(f"requirement.md {cells[0]} cites no fact entry [TR §4.1]")
        problems += [f"requirement.md {cells[0]} cites {f}, which is not a fact entry" for f in cited
                     if f not in facts]
    return problems


def push_test_problems(tests_text, facts):
    import yaml

    tests = yaml.safe_load(tests_text)
    problems = []
    refs = [(k, tests.get(k)) for k in TEST_REFS] + [(f"pass.{k}", v) for k, v in (tests.get("pass") or {}).items()]
    if not tests.get("pass"):
        problems.append("tests/push-tests.yaml has no pass thresholds")
    for key, v in refs:
        if not isinstance(v, dict) or set(v) != {"fact"}:
            problems.append(f"tests/push-tests.yaml {key}: must be a {{fact: …}} reference, not {v!r} [TR §4.1]")
        elif v["fact"] not in facts:
            problems.append(f"tests/push-tests.yaml {key} cites {v['fact']}, which is not a fact entry")
    return problems


def limits_problems(limits_h, facts):
    problems, n = [], 0
    lines = limits_h.splitlines()
    for i, line in enumerate(lines):
        m = DEFINE.match(line)
        if not m or not m.group(2) or m.group(1).endswith("_H"):
            continue
        n += 1
        comment = m.group(3) or m.group(4) or ""
        # Without its own comment, a #define takes the block comment above it, or above the group of #defines
        # it belongs to.
        if not comment.strip():
            j = i - 1
            while j >= 0 and DEFINE.match(lines[j]) and not (DEFINE.match(lines[j]).group(3) or
                                                             DEFINE.match(lines[j]).group(4)):
                j -= 1
            if j >= 0 and lines[j].strip().endswith("*/"):
                end = j
                while j >= 0 and "/*" not in lines[j]:
                    j -= 1
                comment = " ".join(lines[j:end + 1])
        cited = [f for f in c.FACT_ID.findall(comment) if f in facts]  # single words too: TELEMETRY, LINK
        unknown = [f for f in re.findall(r"\b[A-Z][A-Z0-9]+-[A-Z0-9-]+\b", comment)
                   if f not in facts and not f.startswith(("RB1-", "REQ-", "TR-", "HL-", "AC-"))]
        if unknown:
            problems.append(f"src/limits.h {m.group(1)}: cites {', '.join(unknown)}, not a fact entry")
        if not cited and not c.DESIGN_CHOICE.search(comment):
            problems.append(f"src/limits.h {m.group(1)}: names no fact entry and does not say \"design choice\" "
                            f"[TR §1.6]")
    return problems, n


def hazard_problems(hazards, checks_dir):
    problems = []
    rows = table_rows(hazards, r"HL-\d+")
    if not rows:
        problems.append("hazard-log.md has no hazards")
    for cells in rows:
        verified = cells[-1]
        names = CHECK_NAME.findall(verified)
        for name in names:
            if not (checks_dir / f"{name}.sh").is_file():
                problems.append(f"{cells[0]} is verified by checks/{name}.sh, which does not exist")
        if not names and not any(g in verified.lower() for g in GATES):
            problems.append(f"{cells[0]} names neither a check nor a gate of the scenario page: {verified}")
    return problems, len(rows)


def body(args, r):
    lim = c.limits()
    project = pathlib.Path(args.project).resolve()
    commit, why = c.judged_project(project, args.local)
    if why:
        r.reason(why)
        return c.BLOCKED, "cannot judge the tree"
    r.data["commit"], r.data["local"] = commit, args.local
    tree = c.materialize(project, args.local, pathlib.Path(args.results).resolve() / "work" / "trace" / "tree")
    k = c.KNOWLEDGE_DIR
    facts = c.facts()
    for name in lim["frozen_files"]:
        r.input(name, k / name)
    fails = requirement_problems((k / "requirement.md").read_text(), facts)
    fails += push_test_problems((k / "tests" / "push-tests.yaml").read_text(), facts)
    lp, n_limits = limits_problems((tree / "src" / "limits.h").read_text(), facts)
    hp, n_hazards = hazard_problems((k / "hazard-log.md").read_text(), c.CHECKS_DIR)
    fails += lp + hp
    twin_params = c.SAMPLE_DIR / "twin" / "params.yaml"
    if twin_params.is_file():
        fails += [f"twin/params.yaml cites {f}, which is not a fact entry"
                  for f in re.findall(r"fact: ([A-Z][A-Z0-9-]+)", twin_params.read_text()) if f not in facts]
        r.data["details"]["twin_parameters"] = "checked"
    else:
        r.data["details"]["twin_parameters"] = "no twin in this release (build plan item 3)"
    blocked, frozen_fails = frozen_problems(k, c.CHECKS_DIR / "frozen.json", lim["frozen_files"], facts)
    fails += frozen_fails
    r.data["details"].update({"facts": len(facts), "limits": n_limits, "hazards": n_hazards})
    for p in fails + blocked:
        r.reason(p)
    if fails:
        return c.FAIL, "a citation is missing or a frozen file changed"
    if blocked:
        return c.BLOCKED, "the citations hold; the requirement is not frozen yet"
    return c.PASS, f"{len(facts)} facts, {n_limits} limits, {n_hazards} hazards traced; the requirement is frozen"


def add_args(p):
    p.add_argument("--project", default=".", help="the reference project (a git work tree)")
    p.add_argument("--local", action="store_true", help="judge a dirty tree; the release gate rejects the result")


if __name__ == "__main__":
    sys.exit(c.main("trace", "n/a", add_args, body))
