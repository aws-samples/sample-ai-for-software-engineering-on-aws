#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/static.sh: cppcheck and clang-tidy with the team's settings on the controller build [TR §2.4].

Configures the controller build of the committed tree and runs both analysers on its compile_commands.json: cppcheck
2.13 with the options of TR §2.4, and clang-tidy 18 with the check's own copy of the analyser settings
(`lib/clang-tidy.yaml`, kept identical to the project's `.clang-tidy` by a test) for the arm-none-eabi target. Pass:
both analysers ran on every file and reported nothing; every inline suppression names one check and gives its reason
[TR §2.4]; no source hides code from the analysers in another way. An analyser of another version, or one that could
not parse a file, cannot judge: BLOCKED.
"""

import json
import pathlib
import re
import shutil
import subprocess
import sys

import common as c

CHECKS_LIB = pathlib.Path(__file__).resolve().parent
FINDING = re.compile(r"^(?P<file>[^:\s]+):(?P<line>\d+):(?P<col>\d+): (?P<sev>warning|error|style|performance|"
                     r"portability|information): (?P<msg>.*)$")
SUPPRESSION = re.compile(r"cppcheck-suppress|NOLINT")
SUPPRESSION_FORMS = (
    re.compile(r"//\s*cppcheck-suppress [\w-]+ -- \S+(?: \S+){2,}\s*$"),
    re.compile(r"//\s*NOLINT(?:NEXTLINE)?\([\w.-]+\): \S+(?: \S+){2,}\s*$"),
)


def suppression_problems(tree, files=None):
    """Inline suppressions that do not name one check and a reason, in the analysed files and the headers under src/."""
    problems = []
    paths = set(pathlib.Path(f) for f in files or []) | set((pathlib.Path(tree) / "src").rglob("*.h"))
    paths |= set((pathlib.Path(tree) / "src").rglob("*.c"))
    for path in sorted(paths):
        if path.suffix not in c.SOURCE_SUFFIXES or not path.is_file() or not path.is_relative_to(tree):
            continue
        for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            if SUPPRESSION.search(line) and not any(f.search(line) for f in SUPPRESSION_FORMS):
                problems.append(f"{path.relative_to(tree)}:{n}: a suppression must name one check and its reason "
                                f"in a form of TR §2.4: {line.strip()}")
    return problems


def gcc_includes():
    """The cross compiler's own include directories (newlib's and GCC's), so clang finds the same headers."""
    try:
        p = subprocess.run(["arm-none-eabi-gcc", "-xc", "-E", "-Wp,-v", "-"], input="", capture_output=True, text=True)
    except FileNotFoundError:
        return None
    return [ln.strip() for ln in p.stderr.splitlines() if ln.startswith(" /")]


def body(args, r):
    lim = c.limits()
    project = pathlib.Path(args.project).resolve()
    commit, why = c.judged_project(project, args.local)
    if why:
        r.reason(why)
        return c.BLOCKED, "cannot judge the tree"
    r.data["commit"], r.data["local"] = commit, args.local
    work = pathlib.Path(args.results).resolve() / "work" / "static"
    shutil.rmtree(work, ignore_errors=True)
    tree = c.materialize(project, args.local, work / "tree")
    cppcheck, tidy = c.version("cppcheck"), c.version("clang-tidy")
    r.data["tools"] = {"cppcheck": cppcheck, "clang-tidy": tidy}
    if f"Cppcheck {lim['cppcheck_version']}" not in cppcheck or \
            not re.search(rf"version {lim['clang_tidy_version']}\.", tidy):
        r.reason(f"the analysers are {cppcheck!r} and {tidy!r}, not cppcheck {lim['cppcheck_version']} and "
                 f"clang-tidy {lim['clang_tidy_version']} [TR §2.4]")
        return c.BLOCKED, "wrong analyser versions"
    build = work / "controller"
    toolchain = tree / "cmake" / "arm-none-eabi.cmake"
    if c.run(["cmake", "-S", tree, "-B", build, "-G", "Ninja", f"-DCMAKE_TOOLCHAIN_FILE={toolchain}"], r.log) != 0:
        r.reason("configuring the controller build failed; see static.log")
        return c.BLOCKED, "cannot configure"
    db = build / "compile_commands.json"
    files = sorted({e["file"] for e in json.loads(db.read_text())}) if db.is_file() else []
    if not files:
        r.reason("no file in compile_commands.json")
        return c.BLOCKED, "nothing to analyse"
    r.data["details"]["files"] = len(files)

    findings = []
    p = subprocess.run(["cppcheck", *lim["cppcheck_options"], f"--project={db}", "--quiet",
                        "--template={file}:{line}:{column}: {severity}: {id}: {message}"],
                       capture_output=True, text=True, env=c.clean_env())
    with open(r.log, "a") as f:
        f.write(p.stdout + p.stderr)
    if p.returncode != 0:
        r.reason(f"cppcheck exited with {p.returncode}; see static.log")
        return c.BLOCKED, "cppcheck did not complete"
    findings += [("cppcheck", ln) for ln in p.stderr.splitlines() if FINDING.match(ln)]

    includes = gcc_includes()
    if includes is None:
        r.reason("arm-none-eabi-gcc is not there to give clang-tidy its headers")
        return c.BLOCKED, "cannot run clang-tidy"
    extra = ["--extra-arg=--target=arm-none-eabi", "--extra-arg=-nostdinc"] + \
            [f"--extra-arg=-isystem{d}" for d in includes]
    p = subprocess.run(["clang-tidy", "-p", str(build), "--quiet", f"--config-file={CHECKS_LIB / 'clang-tidy.yaml'}",
                        *extra, *files], capture_output=True, text=True, env=c.clean_env())
    with open(r.log, "a") as f:
        f.write(p.stdout + p.stderr)
    tidy_lines = [ln for ln in p.stdout.splitlines() if FINDING.match(ln)]
    if any("[clang-diagnostic-error]" in ln for ln in tidy_lines) or (p.returncode != 0 and not tidy_lines):
        r.reason("clang-tidy could not parse every file; see static.log")
        return c.BLOCKED, "clang-tidy did not complete"
    findings += [("clang-tidy", ln) for ln in tidy_lines]

    for tool, ln in findings:
        r.reason(f"{tool}: {ln.replace(str(tree) + '/', '')}")
    for p_ in suppression_problems(tree, files) + c.hiding_problems(tree, ("src",)):
        r.reason(p_)
    r.data["details"]["findings"] = len(findings)
    if r.data["reasons"]:
        return c.FAIL, f"{len(findings)} finding(s); the team's rule set allows none [TR §2.4]"
    return c.PASS, f"no findings in {len(files)} files"


def add_args(p):
    p.add_argument("--project", default=".", help="the reference project (a git work tree)")
    p.add_argument("--local", action="store_true", help="judge a dirty tree; the release gate rejects the result")


if __name__ == "__main__":
    sys.exit(c.main("static", "n/a", add_args, body))
