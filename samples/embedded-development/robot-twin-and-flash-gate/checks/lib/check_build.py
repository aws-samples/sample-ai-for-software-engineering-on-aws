#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/build.sh: the firmware for the controller and for the host, from the same committed tree [TR §2.1-§2.3].

Configures fresh builds of the committed tree: the controller build with the project's toolchain file and the host
build with no option of the check's own. Verifies from compile_commands.json that every file of the controller build
was compiled by `arm-none-eabi-gcc` with the flags of TR §2.1 in effect (a later flag that undoes one counts) and as
C11, with compiler extensions only in the HAL [TR §1.1]; that every file of the host build had the flags of TR §2.2;
that no source switches warnings off or hides code from the checks; that the controller image uses no floating point
and no dynamic memory [TR §1.2, §1.3]. Records the SHA-256 of the controller image, of its ELF and link map, and of
the twin's library, all from the one commit; the evidence page shows both digests. Runs the project's software bill
of materials generator for the controller image, which checks/sbom.sh then judges.

The main computer's app is built when the project has one (build plan item 2, part 2).
"""

import pathlib
import re
import shlex
import shutil
import sys
import json

import common as c

# Run-time helpers the compiler calls for floating point on a Cortex-M3 without an FPU [TR §1.3], and dynamic memory
# [TR §1.2]. Any of them in the controller image fails the build.
SOFT_FLOAT = re.compile(r"^__aeabi_[fd](add|sub|mul|div|cmp\w*|2\w+|neg|rsub)$|^__aeabi_[iul]+2[fd]$|"
                        r"^__(add|sub|mul|div|neg|cmp|eq|ne|lt|le|gt|ge|unord)[sdt]f[23]$|^__(fix|float)\w*[sdt]f\w*$")
DYNAMIC = {"malloc", "free", "calloc", "realloc", "_sbrk", "_sbrk_r", "_malloc_r", "_free_r"}
FLOAT_WORD = re.compile(r"\b(float|double)\b")


def effective(args):
    """The flags in effect: the last -O, -mcpu, -std; whether each flag of the rule is present; warnings off."""
    eff = {"-O": None, "-mcpu=": None, "-std=": None}
    present, off = set(), []
    for a in args:
        for prefix in eff:
            if a.startswith(prefix):
                eff[prefix] = a
        present.add(a)
        if a == "-w" or a.startswith("-Wno-"):
            off.append(a)
        if a == "-mno-thumb" or a == "-marm":
            present.discard("-mthumb")
        if a == "-fno-function-sections":
            present.discard("-ffunction-sections")
        if a == "-fno-data-sections":
            present.discard("-fdata-sections")
    return eff, present, off


def args_of(entry):
    return entry.get("arguments") or shlex.split(entry["command"])


def relative(path, tree):
    p = pathlib.Path(path).resolve()
    return p.relative_to(tree) if p.is_relative_to(tree) else p


def controller_problems(entry, lim, tree):
    args = args_of(entry)
    name = relative(entry["file"], tree)
    problems = []
    if not pathlib.Path(args[0]).name.endswith(lim["controller_compiler"]):
        problems.append(f"compiled by {args[0]}, not {lim['controller_compiler']}")
    eff, present, off = effective(args)
    for flag in lim["controller_flags"]:
        if flag.startswith("-O") or flag.startswith("-mcpu="):
            prefix = "-O" if flag.startswith("-O") else "-mcpu="
            if eff[prefix] != flag:
                problems.append(f"{flag} not in effect ({eff[prefix] or 'missing'})")
        elif flag not in present:
            problems.append(f"missing {flag}")
    in_hal = any(str(name).startswith(d) for d in lim["hal_dirs"])
    allowed = {f"-std={lim['c_standard']}"} | ({f"-std=gnu{lim['c_standard'][1:]}"} if in_hal else set())
    if eff["-std="] not in allowed:
        problems.append(f"compiled as {eff['-std='] or 'the compiler default'}, not {sorted(allowed)[0]}"
                        + ("" if in_hal else " (compiler extensions only in the HAL, TR §1.1)"))
    if off:
        problems.append(f"warnings switched off: {' '.join(off)}")
    return [f"{name}: {p}" for p in problems]


def host_problems(entry, lim, tree):
    args = args_of(entry)
    eff, present, off = effective(args)
    problems = [f"missing {f}" for f in lim["host_flags"] if not f.startswith("-O") and f not in present]
    if eff["-O"] != "-O2":
        problems.append(f"-O2 not in effect ({eff['-O'] or 'missing'})")
    if off:
        problems.append(f"warnings switched off: {' '.join(off)}")
    return [f"{relative(entry['file'], tree)}: {p}" for p in problems]


def float_in_sources(tree, files):
    """Lines of controller sources that name float or double, outside comments and strings [TR §1.3]."""
    problems = []
    for f in sorted(set(files)):
        text = pathlib.Path(f).read_text(errors="replace")
        code = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
        code = re.sub(r"//[^\n]*", "", code)
        code = re.sub(r'"(?:\\.|[^"\\\n])*"', '""', code)
        for n, line in enumerate(code.splitlines(), 1):
            if FLOAT_WORD.search(line):
                problems.append(f"{relative(f, tree)}:{n}: floating point in the controller build (TR §1.3)")
    return problems


def symbols(elf, log):
    rc, out = c.tool_output(["arm-none-eabi-nm", elf], log)
    if rc != 0:
        return None
    return {ln.split()[-1] for ln in out.splitlines() if ln.strip()}


def entries_under(build_dir, tree, folder="src"):
    db = pathlib.Path(build_dir) / "compile_commands.json"
    entries = json.loads(db.read_text()) if db.is_file() else []
    return [e for e in entries if pathlib.Path(e["file"]).resolve().is_relative_to(tree / folder)]


def body(args, r):
    lim = c.limits()
    project = pathlib.Path(args.project).resolve()
    commit, why = c.judged_commit(project, args.local)
    if why:
        r.reason(why)
        return c.BLOCKED, "cannot judge the tree"
    r.data["commit"], r.data["local"] = commit, args.local
    results = pathlib.Path(args.results).resolve()
    work = results / "work" / "build"
    shutil.rmtree(work, ignore_errors=True)
    tree = c.materialize(project, args.local, work / "tree")
    r.data["tools"] = {"cmake": c.version("cmake"), "controller": c.version(lim["controller_compiler"]),
                       "host": c.version("cc")}
    artifacts = results / "artifacts"
    shutil.rmtree(artifacts, ignore_errors=True)
    artifacts.mkdir(parents=True)
    found = {}

    # The controller build.
    ctl = work / "controller"
    toolchain = tree / "cmake" / "arm-none-eabi.cmake"
    r.input("toolchain_file", toolchain)
    if c.run(["cmake", "-S", tree, "-B", ctl, "-G", "Ninja", f"-DCMAKE_TOOLCHAIN_FILE={toolchain}"], r.log) != 0:
        r.reason("configuring the controller build failed; see build.log")
        return c.FAIL, "configuration failed"
    entries = entries_under(ctl, tree)
    if not entries:
        r.reason("no product source in the controller build's compile_commands.json (CMAKE_EXPORT_COMPILE_COMMANDS)")
        return c.FAIL, "nothing to check"
    if c.run(["ninja", "-C", ctl, "rb1_fw.elf"], r.log) != 0:
        for ln in [ln for ln in r.log.read_text().splitlines() if "error:" in ln][:10]:
            r.reason(ln.replace(str(tree) + "/", ""))
        return c.FAIL, "controller build failed"
    for e in entries:
        for p in controller_problems(e, lim, tree):
            r.reason(p)
    for p in float_in_sources(tree, [e["file"] for e in entries]):
        r.reason(p)
    syms = symbols(ctl / "rb1_fw.elf", r.log)
    if syms is None:
        r.reason("arm-none-eabi-nm could not read rb1_fw.elf")
        return c.BLOCKED, "cannot read the controller image"
    for s in sorted(syms):
        if SOFT_FLOAT.match(s):
            r.reason(f"rb1_fw.elf links the floating-point helper {s} (TR §1.3)")
        if s in DYNAMIC:
            r.reason(f"rb1_fw.elf links {s}: no dynamic memory (TR §1.2)")
    r.data["details"]["controller_translation_units"] = len(entries)

    # The host build, for the twin and the unit tests: the project's own settings, without the sanitizers.
    host = work / "host"
    if c.run(["cmake", "-S", tree, "-B", host, "-G", "Ninja"], r.log) != 0:
        r.reason("configuring the host build failed; see build.log")
        return c.FAIL, "configuration failed"
    if c.run(["ninja", "-C", host, "rb1_fil"], r.log) != 0:
        for ln in [ln for ln in r.log.read_text().splitlines() if "error:" in ln][:10]:
            r.reason(ln.replace(str(tree) + "/", ""))
        return c.FAIL, "host build failed"
    host_entries = entries_under(host, tree)
    for e in host_entries:
        for p in host_problems(e, lim, tree):
            r.reason(p)
    for p in c.hiding_problems(tree, ("src",)):
        r.reason(p)
    r.data["details"]["host_translation_units"] = len(host_entries)

    # The main computer's app, when the project has one.
    if (tree / "app" / "CMakeLists.txt").is_file():
        app = work / "app"
        if c.run(["cmake", "-S", tree / "app", "-B", app, "-G", "Ninja"], r.log) != 0 or \
                c.run(["ninja", "-C", app], r.log) != 0:
            r.reason("the main computer's app does not build; see build.log")
        r.data["details"]["main_computer_app"] = "built"
    else:
        r.data["details"]["main_computer_app"] = "not in this release (build plan item 2, part 2)"

    if r.data["reasons"]:
        return c.FAIL, "the team's build rules are not met (TR §1.1-§1.3, §2.1-§2.2)"

    lib = next((p for p in host.glob("librb1_fil.*") if p.suffix in (".so", ".dylib")), None)
    for name, src in (("controller_image", ctl / "rb1_fw.bin"), ("controller_elf", ctl / "rb1_fw.elf"),
                      ("controller_map", ctl / "rb1_fw.map"), ("twin_library", lib)):
        if src is None or not src.is_file():
            r.reason(f"the build did not produce {name}")
            return c.FAIL, "an artifact is missing"
        dst = artifacts / src.name
        shutil.copy2(src, dst)
        found[name] = {"path": str(dst), "sha256": c.sha256(dst)}
        r.input(name, dst)
    r.data["details"]["artifacts"] = found

    # The controller image's software bill of materials, made by the project's generator; checks/sbom.sh judges it.
    gen = tree / "tools" / "make-sbom.py"
    sbom = artifacts / "rb1_fw.spdx.json"
    if gen.is_file():
        status = c.run([sys.executable, gen, "--image", "controller", "--file", artifacts / "rb1_fw.bin",
                        "--dependencies", tree / "dependencies.yaml", "--commit", commit, "--out", sbom], r.log)
        r.data["details"]["sbom"] = str(sbom) if status == 0 and sbom.is_file() else None
    else:
        r.data["details"]["sbom"] = None
    digest = found["controller_image"]["sha256"]
    return c.PASS, f"rb1_fw.bin sha256 {digest}, twin library sha256 {found['twin_library']['sha256']}"


def add_args(p):
    p.add_argument("--project", default=".", help="the reference project (a git work tree)")
    p.add_argument("--local", action="store_true", help="judge a dirty tree; the release gate rejects the result")


if __name__ == "__main__":
    sys.exit(c.main("build", "n/a", add_args, body))
