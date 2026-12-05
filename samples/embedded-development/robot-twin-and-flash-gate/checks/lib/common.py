# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Shared parts of the robot scenario's checks: verdicts, result files, limits, git, the committed tree.

Verdict rules (checks/README.md): the exit status is the verdict (0 PASS, 1 FAIL, 3 BLOCKED, 2 usage or
configuration error); no evidence is not a pass; limits come from limits.json, never from the caller.

The functions above the "robot" line are copies of the in-vehicle scenario's checks/lib/common.py; a test keeps each
one identical (checks/test/test_checks.py), so both scenarios judge with the same rules.
"""

import argparse
import datetime
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import traceback

PASS, FAIL, USAGE, BLOCKED = "PASS", "FAIL", "USAGE", "BLOCKED"
EXIT = {PASS: 0, FAIL: 1, USAGE: 2, BLOCKED: 3}

CHECKS_DIR = pathlib.Path(__file__).resolve().parent.parent
SAMPLE_DIR = CHECKS_DIR.parent
KNOWLEDGE_DIR = SAMPLE_DIR / "knowledge"
SOURCE_SUFFIXES = (".c", ".h")


class Usage(Exception):
    """Wrong arguments or configuration: exit 2."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Usage(message)


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def limits():
    """The limits of the knowledge (each with its source). The caller cannot change them."""
    data = json.loads((CHECKS_DIR / "limits.json").read_text())
    return {k: v["value"] for k, v in data.items() if not k.startswith("_")}


def clean_env(**settings):
    """The environment for tools the checks run: without variables that change test or sanitizer behaviour."""
    env = {k: v for k, v in os.environ.items()
           if not (k.startswith("GTEST_") or k.endswith("SAN_OPTIONS") or k.endswith("SAN_SYMBOLIZER_PATH"))}
    env.update(settings)
    return env


def run(cmd, log, cwd=None, env=None):
    """Runs a command, appends its output to the log file, returns its exit status. Never through a pipe."""
    with open(log, "a") as f:
        f.write(f"$ {' '.join(str(c) for c in cmd)}\n")
        f.flush()
        try:
            return subprocess.run(cmd, cwd=cwd, env=env if env is not None else clean_env(), stdout=f,
                                  stderr=subprocess.STDOUT).returncode
        except FileNotFoundError as e:
            f.write(f"{e}\n")
            return 127


def version(cmd):
    """First line of a tool's --version output that names a version, or what went wrong."""
    try:
        out = subprocess.run([cmd, "--version"], capture_output=True, text=True).stdout
    except FileNotFoundError:
        return f"{cmd}: not found"
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    return next((ln for ln in lines if "version" in ln.lower()), lines[0] if lines else "")


def git(project, *args):
    return subprocess.run(["git", "-C", str(project), *args], capture_output=True, text=True)


def judged_commit(project, local):
    """The commit a source check judges. A dirty tree is BLOCKED unless --local is given."""
    head = git(project, "rev-parse", "HEAD")
    if head.returncode != 0:
        return None, f"not a git work tree: {project}"
    commit = head.stdout.strip()
    dirty = git(project, "status", "--porcelain", "--untracked-files=normal", "--", ".")
    if dirty.returncode != 0:
        return None, dirty.stderr.strip()
    if dirty.stdout.strip():
        if not local:
            return None, "uncommitted changes in the project; commit them, or use --local for local iteration"
        return commit + "-dirty", None
    return commit, None


def materialize(project, local, dest):
    """A copy of what is judged: the committed tree of HEAD (or, with --local, the tracked and untracked files that
    git does not ignore). Ignored files in the work tree never reach a build."""
    dest = pathlib.Path(dest)
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    if not local:
        archive = dest.parent / f"{dest.name}.tar"
        if git(project, "archive", "--format=tar", "-o", str(archive), "HEAD", "--", ".").returncode != 0:
            raise Usage(f"git archive failed in {project}")
        prefix = git(project, "rev-parse", "--show-prefix").stdout.strip()
        with tarfile.open(archive) as t:
            for m in t.getmembers():
                if m.name.startswith(prefix):
                    m.name = m.name[len(prefix):]
                    if m.name:
                        t.extract(m, dest, filter="data")
        archive.unlink()
        return dest
    files = git(project, "ls-files", "-co", "--exclude-standard", "-z").stdout.split("\0")
    for f in filter(None, files):
        src = pathlib.Path(project) / f
        if src.is_file():
            (dest / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / f)
    return dest


# Ways to hide code from the analysers or the compiler's warnings, other than the suppressions of TR §3.2.
HIDING = re.compile(r"__CPPCHECK__|__clang_analyzer__|__clang_tidy__|clang::suppress|NOLINTBEGIN|NOLINTEND|"
                    r"#\s*pragma\s+(?:GCC|clang)\s+(?:diagnostic|system_header|optimize)|"
                    r"no_sanitize|__SANITIZE_(?:THREAD|ADDRESS)__|__has_feature\s*\(\s*\w+_sanitizer|"
                    r"__(?:t|a|ub|l)san_default_(?:options|suppressions)|"
                    r"__attribute__\s*\(\(\s*optimize")


def hiding_problems(tree, folders=("src", "tests")):
    problems = []
    for folder in folders:
        for path in sorted((pathlib.Path(tree) / folder).rglob("*")):
            if path.suffix not in SOURCE_SUFFIXES or not path.is_file():
                continue
            for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
                m = HIDING.search(line)
                if m:
                    problems.append(f"{path.relative_to(tree)}:{n}: {m.group(0)} hides code from the checks "
                                    f"(only the suppressions of TR §3.2 are allowed)")
    return problems


class Result:
    """One check's result: written to <results>/<check>.json, and the exit status is the verdict."""

    def __init__(self, check, results_dir, tier):
        self.check = check
        self.dir = pathlib.Path(results_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.log = self.dir / f"{check}.log"
        self.log.write_text("")
        self.data = {"check": check, "verdict": None, "commit": None, "local": False, "tier": tier,
                     "inputs": {}, "details": {}, "reasons": [], "tools": {}, "started": now(), "ended": None}

    def input(self, name, path):
        p = pathlib.Path(path)
        self.data["inputs"][name] = {"path": str(p.resolve()), "sha256": sha256(p) if p.is_file() else None}

    def reason(self, text):
        self.data["reasons"].append(text)

    def finish(self, verdict, summary=None):
        self.data["verdict"] = verdict
        self.data["ended"] = now()
        if summary:
            self.data["summary"] = summary
        (self.dir / f"{self.check}.json").write_text(json.dumps(self.data, indent=2) + "\n")
        print(f"{self.check}: {verdict}" + (f" - {summary}" if summary else ""))
        for r in self.data["reasons"][:20]:
            print(f"  {r}")
        if len(self.data["reasons"]) > 20:
            print(f"  ... {len(self.data['reasons']) - 20} more in {self.dir / (self.check + '.json')}")
        return EXIT[verdict]


def main(check, tier, add_args, body):
    """Common entry point: parses arguments (no option may loosen a limit), runs body(args, result).

    A check that crashes is BLOCKED, with the traceback in its log: it could not judge."""
    parser = Parser(prog=f"checks/{check}.sh")
    parser.add_argument("--results", default="results", help="directory for <check>.json and <check>.log")
    add_args(parser)
    try:
        args = parser.parse_args()
    except Usage as e:
        print(f"{check}: usage error: {e}", file=sys.stderr)
        return EXIT[USAGE]
    result = Result(check, args.results, tier)
    try:
        verdict = body(args, result)
    except Usage as e:
        result.reason(f"configuration error: {e}")
        return result.finish(USAGE)
    except Exception as e:  # noqa: BLE001 - any crash means the check could not judge
        with open(result.log, "a") as f:
            f.write(traceback.format_exc())
        result.reason(f"the check could not judge: {type(e).__name__}: {e}")
        return result.finish(BLOCKED, "check error")
    return result.finish(*verdict) if isinstance(verdict, tuple) else result.finish(verdict)


# ---------------------------------------------------------------------------------------------------- robot

FACT_ID = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*\b")
# The words of TR §1.6 for a value no fact sets.
DESIGN_CHOICE = re.compile(r"\bdesign choice\b", re.I)
# Output sections of a link map that put nothing into the image.
NOT_IN_IMAGE = re.compile(r"^\.(comment|ARM\.attributes|debug\w*|stab\w*|note\.gnu\.build-id|gnu\.attributes)$|"
                          r"^/DISCARD/$")
MAP_LINE = re.compile(r"^\s*(?:(?:\.\S+|COMMON|[A-Za-z_]\w*)\s+)?0x[0-9a-fA-F]+\s+0x([0-9a-fA-F]+)\s+(\S.*?)\s*$")


def judged_project(project, local):
    """judged_commit, and the project must be the root of its own git work tree: what `materialize` copies is then
    the whole project (from a subdirectory, `git archive HEAD -- .` names members without the prefix)."""
    prefix = git(project, "rev-parse", "--show-prefix")
    if prefix.returncode == 0 and prefix.stdout.strip():
        return None, f"{project} is a subdirectory of a git work tree; give the project as its own work tree"
    return judged_commit(project, local)


def facts():
    """Fact ID -> entry, from the knowledge's fact files."""
    import yaml  # the build environment has PyYAML (reference-project/tools/Dockerfile)

    out = {}
    for path in sorted((KNOWLEDGE_DIR / "facts").glob("*.yaml")):
        for entry in yaml.safe_load(path.read_text())["facts"]:
            out[entry["id"]] = entry
    return out


def tool_output(cmd, log, cwd=None):
    """Runs a command for its output, which is also appended to the log; returns (status, stdout)."""
    try:
        p = subprocess.run([str(x) for x in cmd], cwd=cwd, env=clean_env(), capture_output=True, text=True)
    except FileNotFoundError as e:
        with open(log, "a") as f:
            f.write(f"$ {' '.join(str(x) for x in cmd)}\n{e}\n")
        return 127, ""
    with open(log, "a") as f:
        f.write(f"$ {' '.join(str(x) for x in cmd)}\n{p.stdout}{p.stderr}")
    return p.returncode, p.stdout


def build_result(results, commit):
    """The result of checks/build.sh for this commit, or (None, why)."""
    path = pathlib.Path(results) / "build.json"
    try:
        build = json.loads(path.read_text())
    except (OSError, ValueError):
        return None, "no result of checks/build.sh in the results directory; run it first"
    if build.get("verdict") != PASS or build.get("commit") != commit:
        return None, f"build result is {build.get('verdict')} for {build.get('commit')}, not PASS for {commit}"
    for name, art in build.get("details", {}).get("artifacts", {}).items():
        p = pathlib.Path(art["path"])
        if not p.is_file() or sha256(p) != art["sha256"]:
            return None, f"{name} ({p}) is missing or no longer has the digest checks/build.sh recorded"
    return build, None


def map_inputs(map_text):
    """The inputs that put bytes into the image, from a GNU ld map's memory map, as the paths the map gives
    (`/…/libgcc.a(_udivmoddi4.o)`, `CMakeFiles/rb1_fw.elf.dir/src/fixed.c.obj`), or None without a memory map. Only
    input sections of output sections that are in the image count, and only those with a size."""
    if "Linker script and memory map" not in map_text:
        return None
    found, section = set(), None
    for line in map_text.split("Linker script and memory map", 1)[1].splitlines():
        if line and not line[0].isspace():
            section = line.split()[0]
            continue
        if section is None or NOT_IN_IMAGE.match(section) or line.lstrip().startswith("*fill*"):
            continue
        m = MAP_LINE.match(line)
        if m and int(m.group(1), 16):
            found.add(m.group(2))
    return found


def toolchain_archive_dirs(flags):
    """The folders of the C library and libgcc that arm-none-eabi-gcc links for these flags (its multilib)."""
    dirs = set()
    for arg in ("-print-libgcc-file-name", "-print-file-name=libc_nano.a", "-print-file-name=libc.a"):
        try:
            p = subprocess.run(["arm-none-eabi-gcc", *flags, arg], capture_output=True, text=True)
        except FileNotFoundError:
            return set()
        path = pathlib.Path(p.stdout.strip())
        if p.returncode == 0 and path.is_absolute() and path.is_file():
            dirs.add(str(path.resolve().parent))
    return dirs
