#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/static.sh: cppcheck and clang-tidy with the team's settings on the controller build [TR §2.4].

Configures the controller build of the committed tree and runs both analysers on its compile_commands.json: cppcheck
2.13 with the options of TR §2.4, and clang-tidy 18 with the check's own copy of the analyser settings
(`lib/clang-tidy.yaml`, kept identical to the project's `.clang-tidy` by a test) for the arm-none-eabi target. Pass:
both analysers ran on every file and reported nothing; every inline suppression names one check and gives its reason
[TR §2.4]; no source hides code from the analysers in another way; and the balance angle comes only from the
calibration record (CAL-DATA), see `balance_angle_problems`. An analyser of another version, or one that could not parse
a file, cannot judge: BLOCKED.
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


# The balance angle comes only from the calibration record (CAL-DATA, [RB1-NOTES p.6 §5.2]). The notes give no value
# for it (§2.4): each robot's is measured and kept in its calibration data, which the firmware reads at start
# (rb1_cal_load into fw->cal) and hands to the controller as controller_input_t.balance_angle. A value written into
# the source instead is the one a twin or one robot showed, and every limit and test still passes with it. The
# readability-magic-numbers check of TR §2.4 sees a bare literal in the code, but not a named constant in src/limits.h
# that says "design choice", which is how TR §1.6 asks a value to be written, nor a literal that initialises a
# constant; these rules see how the value is used. A bare literal near a plausible balance angle is no rule: the
# CORDIC table of fixed.c holds atan(2^-5) = 1.79 deg. Two files are exempt from the rules on names and records: the
# parser of the record (src/calibration.c), and the known-answer test (src/kat.c), whose fixed record is an input of
# the test that never reaches fw->cal [RB1-NOTES p.6 §5.5].
CAL_PARSER, KAT = "src/calibration.c", "src/kat.c"
C_COMMENT_OR_STRING = re.compile(r"/\*.*?\*/|//[^\n]*|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", re.S)
# A name that says it is a balance angle or a zero of the tilt: of a #define, or of anything given a value (a constant,
# a variable, an enum member), unless the value is the calibration record's balance angle.
BALANCE_NAME = re.compile(r"balance_?(?:angle|deg|q16|offset|point|tilt|pitch|trim|zero|ref)|bal_?angle|"
                          r"(?:tilt|pitch)_?(?:offset|trim|zero|bias|ref|setpoint|target|neutral)|"
                          r"trim_?(?:tilt|pitch|balance|angle)|angle_?trim", re.I)
DEFINE_NAME = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(\w+)", re.M)
NAMED_VALUE = re.compile(r"(?<![.>\w])(\w+)\s*(?:\[[^\]]*\])?\s*=(?!=)\s*([^;,{}]*)")
# A tilt, or the calibration's balance angle, with a constant (a literal, an upper-case macro that is not a
# function-like macro's call, or any name the source defines from a literal: a #define, an enum member, a const, or a
# static that nothing in src/ writes again) added or taken away: a fixed balance angle, or a correction of the
# calibrated one, by another name. In a function, a name set from a tilt alone (`const q16_t theta = est->tilt;`, a
# cast included), or from such a copy, counts as a tilt in that function. Not an offset: a term of a comparison (a
# window around the balance angle, a distance to a threshold), and a counter or an index whose name ends in ticks,
# count, cycles, idx, index, len or n, or a copy of one.
TILT_WORD = r"\w*(?:tilt|pitch|balance_angle)\w*"
LITERAL = (r"\(?\s*(?:\(\s*\w+\s*\)\s*)?\(?\s*(-?\s*(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d*)?(?:[eE][-+]?\d+)?))"
           r"[uUlLfF]*\s*\)?\s*\)?")
# A name defined from a literal: #define name 131072, enum { name = 131072 }, static const q16_t name = 131072; and so
# on (const or static, at file scope or in a function, every name of a declaration list).
DEFINE_LITERAL = re.compile(rf"^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+{LITERAL}[ \t]*$", re.M)
DECLARATION = re.compile(r"\b(const|static)\b[^;{}]*;")
DECLARED_LITERAL = re.compile(rf"(?<![\w.>])(\w+)\s*(?:\[[^\]]*\])?\s*=\s*{LITERAL}\s*(?=[,;])")
ENUM_BODY = re.compile(r"\benum\b[^{;]*\{([^}]*)\}")
ENUM_LITERAL = re.compile(rf"(?:^|,)\s*(\w+)\s*=\s*{LITERAL}\s*(?=,|$)")
WRITES = r"(?<![\w.>]){n}\s*(?:[-+*/%&|^]?=(?!=)|<<=|>>=|\+\+|--)|(?:\+\+|--)\s*{n}\b"
# A name set from a tilt alone (or from a copy of one, `name` below), a cast allowed.
TILT_ALIAS = r"(?<![.>\w])(\w+)\s*=(?!=)\s*\(?\s*(?:\(\s*\w+\s*\)\s*)?(?:\w+\s*(?:\.|->)\s*)*({name})\s*\)?\s*;"
TOP_BLOCK = re.compile(r"\{|\}")
COUNTER = re.compile(r"(?:ticks|count|cycles|idx|index|len|_n)$")
COMPARED_BEFORE = re.compile(r"(?<![<>-])[<>]=?\s*$")
COMPARED_AFTER = re.compile(r"^\s*[<>](?![<>])=?")
MEMBER_CHAIN = re.compile(r"(?:\w+\s*(?:\.|->)\s*)+$")
# An assignment to a balance_angle member, and what it may take: the calibration record's own balance angle
# (fw->cal.balance_angle, cal->balance_angle), or, in the parser, the record's bytes 20 to 23 (calibration.h).
SET_BALANCE = re.compile(r"(?:\.|->)\s*balance_angle\s*([-+*/%|&^]?=|<<=|>>=)(?!=)\s*([^;,}]*)")
FROM_RECORD = re.compile(r"^(?:\(\s*q16_t\s*\)\s*)?\(?\s*(?:\w+\s*(?:\.|->)\s*)*\w*cal\w*\s*(?:\.|->)\s*balance_angle"
                         r"\s*\)?$")
FROM_RECORD_BYTES = re.compile(r"^\(\s*q16_t\s*\)\s*get_u32\s*\(\s*\w+\s*\+\s*20\s*\)$")
CAL_RECORD = re.compile(r"\brb1_cal_t\s+\w+\s*(?:\[[^\]]*\])?\s*=\s*\{|\(\s*rb1_cal_t\s*\)\s*\{")


def code_only(text):
    """C source with comments and string literals blanked, line numbers kept."""
    return C_COMMENT_OR_STRING.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)) if m.group(0)[0] == "/" else '""',
                                   text)


def literal_names(code):
    """{name: "const" or "static"} of the names a source defines from a literal other than 0 (#define, enum member,
    const: "const"; a static that is not const: "static", a constant only if nothing writes it again)."""
    found = [("const", m) for m in DEFINE_LITERAL.finditer(code)]
    found += [("const", m) for e in ENUM_BODY.finditer(code) for m in ENUM_LITERAL.finditer(e.group(1))]
    for d in DECLARATION.finditer(code):
        kind = "const" if re.search(r"\bconst\b", d.group(0)) else "static"
        found += [(kind, m) for m in DECLARED_LITERAL.finditer(d.group(0))]
    names = {}
    for kind, m in found:
        try:
            value = float(int(m.group(2).replace(" ", ""), 0)) if "x" in m.group(2).lower() else \
                float(m.group(2).replace(" ", ""))
        except ValueError:
            continue
        if value != 0 and names.get(m.group(1)) != "const":
            names[m.group(1)] = kind
    return names


def blocks(code):
    """(start, end) of each top-level brace block of a source (a function body, mostly), and of the text between."""
    out, depth, start, last = [], 0, 0, 0
    for m in TOP_BLOCK.finditer(code):
        if m.group(0) == "{":
            if depth == 0:
                out.append((last, m.start()))
                start = m.start()
            depth += 1
        elif depth:
            depth -= 1
            if depth == 0:
                out.append((start, m.end()))
                last = m.end()
    out.append((last, len(code)))
    return [(a, b) for a, b in out if b > a]


def tilt_aliases(text, names):
    """Names set from a tilt alone in text (a function), or from such a copy; not copies of a counter."""
    aliases = set()
    while True:
        pattern = re.compile(TILT_ALIAS.format(name="|".join([TILT_WORD, *map(re.escape, sorted(aliases))])))
        new = {m.group(1) for m in pattern.finditer(text) if not COUNTER.search(m.group(2))} - aliases - names
        if not new:
            return aliases
        aliases |= new


def offset_rules(names, aliases):
    """The regexes of an offset on the tilt, of a fixed angle in place of the calibrated one when it is missing
    (x ? balance_angle : CONST, or the reverse) and of a tilt, with the source's literal-defined names as constants and
    its aliases of a tilt as tilts."""
    extra = "".join(f"|{re.escape(n)}" for n in sorted(names))
    const = (r"(?:\(\s*\w+\s*\)\s*)?(?:\(\s*)?(?:-\s*)?(?:[1-9]\w*|0[xX]\w+|[A-Z][A-Z0-9_]*\b(?!\s*\()"
             rf"|(?<![\w.>])(?:{extra[1:] or '(?!)'})\b(?!\s*\())")
    tilt = r"\b(?:" + TILT_WORD + "".join(f"|{re.escape(a)}" for a in sorted(aliases)) + r")\b"
    offset = re.compile(rf"{tilt}\s*[-+](?![->+])=?\s*{const}|"
                        rf"{const}\s*(?:\)\s*)?[-+](?![->+=])\s*(?:\(\s*\w+\s*\)\s*)?(?:\w+\s*(?:\.|->)\s*)*{tilt}")
    fallback = re.compile(rf"balance_angle\s*(?:\)\s*)?:\s*{const}|\?\s*{const}\s*:[^;?]*?balance_angle")
    return offset, fallback, tilt


def balance_angle_problems(tree):
    """Places in src/ where the balance angle does not come from the calibration record (CAL-DATA)."""
    problems = []
    sources = []
    for path in sorted((pathlib.Path(tree) / "src").rglob("*")):
        if path.suffix in c.SOURCE_SUFFIXES and path.is_file():
            sources.append((path.relative_to(tree).as_posix(), code_only(path.read_text(errors="replace"))))
    # Names defined from a literal anywhere in src/ (a header's constant is used in the .c files), lower case too:
    # upper-case macros are constants already. A static that is not const is one only if src/ never writes it again.
    defined = {}
    for _, code in sources:
        for n, kind in literal_names(code).items():
            if defined.get(n) != "const":
                defined[n] = kind
    names = set()
    for n, kind in defined.items():
        if re.fullmatch(r"[A-Z][A-Z0-9_]*", n):
            continue
        writes = sum(len(re.findall(WRITES.format(n=re.escape(n)), code)) for _, code in sources)
        if kind == "const" or writes <= 1:  # the definition itself
            names.add(n)
    for rel, code in sources:
        offsets = []
        for start, end in blocks(code):
            tilt_offset, fallback, tilt = offset_rules(names, tilt_aliases(code[start:end], names))
            offsets += [(m, tilt) for m in tilt_offset.finditer(code, start, end)]
            offsets += [(m, None) for m in fallback.finditer(code, start, end)]

        def found(m, what):
            n = code.count("\n", 0, m.start()) + 1
            problems.append(f"{rel}:{n}: the balance angle comes only from the calibration record (CAL-DATA, "
                            f"RB1-NOTES §5.2); {what}")

        exempt = rel in (CAL_PARSER, KAT)
        for m in DEFINE_NAME.finditer(code):
            if BALANCE_NAME.search(m.group(1)) and not exempt:
                found(m, f"{m.group(1)} is a balance angle in the source")
        for m in NAMED_VALUE.finditer(code):
            value = " ".join(m.group(2).split())
            if BALANCE_NAME.search(m.group(1)) and not exempt and not FROM_RECORD.match(value):
                found(m, f"{m.group(1)} = {value} is a balance angle in the source")
        for m, tilt in offsets:
            if tilt is None:
                found(m, f"a fixed angle in place of the calibrated one: {' '.join(m.group(0).split())}")
                continue
            before = MEMBER_CHAIN.sub("", code[max(0, m.start() - 200):m.start()])
            if COMPARED_BEFORE.search(before) or COMPARED_AFTER.match(code[m.end():]):
                continue
            if not all(COUNTER.search(x) for x in re.findall(tilt, m.group(0))):
                found(m, f"an offset on the tilt: {' '.join(m.group(0).split())}")
        for m in SET_BALANCE.finditer(code):
            value = " ".join(m.group(2).split())
            if not (m.group(1) == "=" and (FROM_RECORD.match(value) or
                                           (rel == CAL_PARSER and FROM_RECORD_BYTES.match(value)))):
                found(m, f"balance_angle {m.group(1)} {value}")
        for m in CAL_RECORD.finditer(code):
            if not exempt:
                found(m, "a calibration record written in the source")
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
    balance = balance_angle_problems(tree)
    for p_ in balance:
        r.reason(p_)
    r.data["details"]["findings"] = len(findings)
    r.data["details"]["balance_angle"] = f"{len(balance)} place(s) not from the calibration record"
    if balance and len(balance) == len(r.data["reasons"]):
        return c.FAIL, "the balance angle does not come only from the calibration record (CAL-DATA)"
    if r.data["reasons"]:
        return c.FAIL, f"{len(findings)} finding(s); the team's rule set allows none [TR §2.4]"
    return c.PASS, f"no findings in {len(files)} files; the balance angle only from the calibration record"


def add_args(p):
    p.add_argument("--project", default=".", help="the reference project (a git work tree)")
    p.add_argument("--local", action="store_true", help="judge a dirty tree; the release gate rejects the result")


if __name__ == "__main__":
    sys.exit(c.main("static", "n/a", add_args, body))
