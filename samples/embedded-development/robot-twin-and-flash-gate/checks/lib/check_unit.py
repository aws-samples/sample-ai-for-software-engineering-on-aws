#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/unit.sh: the unit tests against the host HAL, built with the sanitizers of [TR §2.2].

Builds the tests of the committed tree on the host with `-fsanitize=address,undefined` and verifies, for every test
binary, that every object it links (ninja's own list of its inputs) was compiled with the sanitizers in effect, the
test framework included. Then runs every test ctest knows, with a time limit, each in a clean environment with the
sanitizers set to stop at the first report. Judges by exit status and by Unity's own lines (`file:line:test:PASS`):
every Unity binary runs at least one test, none fails or is ignored, the Unity summary agrees, no sanitizer reports
anything, and the known-answer test (`test_kat`) is among them and passes, so its expected value is the host build's
[RB1-NOTES p.6 §5.5].
"""

import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys

import common as c

UNITY_LINE = re.compile(r"^(?P<file>[^:\s]+):(?P<line>\d+):(?P<test>\w+):(?P<status>PASS|FAIL|IGNORE)\b(?P<rest>.*)$")
UNITY_SUMMARY = re.compile(r"^(\d+) Tests (\d+) Failures (\d+) Ignored\s*$")
SANITIZER = re.compile(r"(ERROR: AddressSanitizer: .*|ERROR: LeakSanitizer: .*|SUMMARY: \w+Sanitizer: .*|"
                       r".*runtime error: .*)")
TEST_TIMEOUT_S = 120
SANITIZER_ENV = {"ASAN_OPTIONS": "halt_on_error=1:detect_leaks=1:abort_on_error=0",
                 "UBSAN_OPTIONS": "halt_on_error=1:print_stacktrace=1"}


def unity_results(output):
    """(tests as (name, status, detail), summary (tests, failures, ignored) or None)."""
    tests, summary = [], None
    for line in output.splitlines():
        m = UNITY_LINE.match(line.strip())
        if m:
            tests.append((m.group("test"), m.group("status"), m.group("rest").lstrip(": ")))
        s = UNITY_SUMMARY.match(line.strip())
        if s:
            summary = tuple(int(x) for x in s.groups())
    return tests, summary


def sanitized(entry, want):
    """Whether the sanitizers are in effect for this compile command: the last -fsanitize= has them all, and no
    -fno-sanitize takes one back."""
    args = entry.get("arguments") or shlex.split(entry["command"])
    on = [a.split("=", 1)[1] for a in args if a.startswith("-fsanitize=")]
    return bool(on) and set(want.split(",")) <= set(on[-1].split(",")) and \
        not any(a.startswith("-fno-sanitize") for a in args)


def sanitizer_problems(entries, tree, want):
    problems = []
    for e in entries:
        if not sanitized(e, want):
            name = pathlib.Path(e["file"]).resolve()
            problems.append(f"{name.relative_to(tree) if name.is_relative_to(tree) else name}: -fsanitize={want} not "
                            f"in effect [TR §2.2]")
    return problems


def linked_object_problems(test, objects, by_output, want):
    """Every object a test binary links comes from a compile command with the sanitizers in effect."""
    problems = []
    for obj in objects:
        e = by_output.get(obj)
        if e is None:
            problems.append(f"{test} links {obj}, which compile_commands.json does not build")
        elif not sanitized(e, want):
            problems.append(f"{test} links {obj}, compiled without -fsanitize={want} [TR §2.2]")
    return problems


def judge_binary(name, status, output):
    """Problems of one Unity test binary's run."""
    problems = []
    tests, summary = unity_results(output)
    for line in output.splitlines():
        if SANITIZER.match(line.strip()):
            problems.append(f"{name}: sanitizer report: {line.strip()}")
    if not tests:
        problems.append(f"{name}: no Unity test ran")
    for test, st, detail in tests:
        if st == "FAIL":
            problems.append(f"{name}: {test} failed: {detail}")
        elif st == "IGNORE":
            problems.append(f"{name}: {test} was ignored; a test that does not run is not a pass")
    if summary is None:
        problems.append(f"{name}: no Unity summary; the binary did not finish")
    elif summary != (len(tests), sum(t[1] == "FAIL" for t in tests), sum(t[1] == "IGNORE" for t in tests)):
        problems.append(f"{name}: the Unity summary {summary} does not match its test lines")
    if status != 0 and not problems:
        problems.append(f"{name}: exited with {status}")
    return problems, tests


def body(args, r):
    lim = c.limits()
    project = pathlib.Path(args.project).resolve()
    commit, why = c.judged_project(project, args.local)
    if why:
        r.reason(why)
        return c.BLOCKED, "cannot judge the tree"
    r.data["commit"], r.data["local"] = commit, args.local
    work = pathlib.Path(args.results).resolve() / "work" / "unit"
    shutil.rmtree(work, ignore_errors=True)
    tree = c.materialize(project, args.local, work / "tree")
    build = work / "host"
    want = lim["host_sanitizers"]
    r.data["tools"] = {"cmake": c.version("cmake"), "host": c.version("cc")}
    if c.run(["cmake", "-S", tree, "-B", build, "-G", "Ninja", f"-DRB1_SANITIZE={want}"], r.log) != 0 or \
            c.run(["ninja", "-C", build], r.log) != 0:
        for ln in [ln for ln in r.log.read_text().splitlines() if "error:" in ln][:10]:
            r.reason(ln.replace(str(tree) + "/", ""))
        return c.FAIL, "the tests do not build"
    db = json.loads((build / "compile_commands.json").read_text())
    by_output = {str((pathlib.Path(e.get("directory", build)) / e["output"]).resolve()): e for e in db
                 if e.get("output")}
    problems = c.hiding_problems(tree, ("src", "tests"))

    listing = subprocess.run(["ctest", "--test-dir", str(build), "--show-only=json-v1"], capture_output=True,
                             text=True)
    tests_known = json.loads(listing.stdout).get("tests", []) if listing.returncode == 0 else []
    if not tests_known:
        r.reason("ctest lists no tests")
        return c.BLOCKED, "no tests"
    ran, table = 0, []
    for t in tests_known:
        cmd = t["command"]
        env = c.clean_env(**SANITIZER_ENV)
        cwd = next((x["value"] for x in t.get("properties", []) if x["name"] == "WORKING_DIRECTORY"), None)
        if not pathlib.Path(cmd[0]).name.startswith("python"):
            target = os.path.relpath(cmd[0], build)
            inputs = subprocess.run(["ninja", "-C", str(build), "-t", "inputs", target], capture_output=True,
                                    text=True)
            objects = [str((build / x).resolve()) for x in inputs.stdout.split() if x.endswith((".o", ".obj"))]
            if inputs.returncode != 0 or not objects:
                problems.append(f"{t['name']}: ninja cannot list what it links")
            problems += linked_object_problems(t["name"], objects, by_output, want)
        try:
            p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=env, timeout=TEST_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            problems.append(f"{t['name']}: did not finish within {TEST_TIMEOUT_S} s")
            continue
        out = p.stdout + p.stderr
        with open(r.log, "a") as f:
            f.write(f"$ {' '.join(cmd)}\n{out}")
        if pathlib.Path(cmd[0]).name.startswith("python"):
            ok = p.returncode == 0 and out.strip().endswith("PASS")
            if not ok:
                problems.append(f"{t['name']}: {out.strip().splitlines()[-1] if out.strip() else p.returncode}")
            table.append({"binary": t["name"], "tests": 1, "passed": int(ok)})
            ran += 1
            continue
        pb, tests = judge_binary(t["name"], p.returncode, out)
        problems += pb
        ran += len(tests)
        table.append({"binary": t["name"], "tests": len(tests), "passed": sum(x[1] == "PASS" for x in tests)})
    if not any(t["binary"] == "test_kat" for t in table):
        problems.append("test_kat, the known-answer test, is not among the tests [RB1-NOTES p.6 §5.5]")
    for p_ in problems:
        r.reason(p_)
    r.data["details"].update({"tests_run": ran, "binaries": table, "sanitizers": want})
    if problems:
        return c.FAIL, "a test failed, was skipped, or the build was not as TR §2.2 says"
    return c.PASS, f"{ran} tests in {len(table)} binaries passed with -fsanitize={want}"


def add_args(p):
    p.add_argument("--project", default=".", help="the reference project (a git work tree)")
    p.add_argument("--local", action="store_true", help="judge a dirty tree; the release gate rejects the result")


if __name__ == "__main__":
    sys.exit(c.main("unit", "mock", add_args, body))
