#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/build.sh: the firmware for the controller and for the host, from the same committed tree [TR §2.1-§2.3].

Configures fresh builds of the committed tree: the controller build with the project's toolchain file and the host
build with no option of the check's own. Verifies from compile_commands.json, with response files read, that every
file of the controller build lies in the tree and was compiled by `arm-none-eabi-gcc` with the flags of TR §2.1 in
effect (a later flag that undoes one counts) and as C11, with compiler extensions only in the HAL [TR §1.1, §1.5];
and that every object the link map shows linked was compiled that way, so nothing reaches the image around the
database. Then: no variable-length array (a syntax pass with `-Werror=vla`), no floating point in the sources and
headers of the controller build or in the image's symbols, no dynamic memory [TR §1.2, §1.3]; every file of the host
build has the flags of TR §2.2; no source switches warnings off or hides code from the checks. Records the SHA-256 of
the controller image, its ELF and link map, and the twin's library, all from the one commit; the evidence page shows
both digests. Runs the project's software bill of materials generator, which checks/sbom.sh judges.

The main computer's app is built when the project has one (build plan item 2, part 2).
"""

import json
import pathlib
import re
import shlex
import shutil
import subprocess
import sys

import common as c

# Run-time helpers the compiler calls for floating point on a Cortex-M3 without an FPU [TR §1.3], and dynamic memory
# [TR §1.2]. Any of them in the controller image fails the build.
SOFT_FLOAT = re.compile(r"^__aeabi_[fd](add|sub|mul|div|neg|rsub|2\w+)$|^__aeabi_c?[fd]c?r?cmp\w*$|"
                        r"^__aeabi_[iul]+2[fd]$|^__aeabi_h2f\w*$|^__aeabi_[fd]2h$|^__gnu_[hf]2[fh]_ieee$|"
                        r"^__(add|sub|mul|div|neg|cmp|eq|ne|lt|le|gt|ge|unord)[sdt]f[23]$|^__(fix|float)\w*[sdt]f\w*$")
DYNAMIC = {"malloc", "free", "calloc", "realloc", "_sbrk", "_sbrk_r", "_malloc_r", "_free_r", "_calloc_r",
           "_realloc_r"}
DYNAMIC_MEMBER = re.compile(r"\((?:lib_a-|libc_a-)?(?:malloc\w*|mallocr|nano-mallocr|sbrk\w*|freer?)\.o\)$")
FLOATING = re.compile(r"\b(float|double|_Float\d+|__fp16)\b|(?<![\w.])\d+\.\d*(?:[eE][+-]?\d+)?[fFlL]?\b|"
                      r"(?<![\w.])\.\d+(?:[eE][+-]?\d+)?[fFlL]?\b|(?<![\w.x])\d+[eE][+-]?\d+[fFlL]?\b")


def args_of(entry):
    """The compiler's arguments, with response files (@file) read in."""
    args = entry.get("arguments") or shlex.split(entry["command"])
    out = []
    for a in args:
        if a.startswith("@"):
            rsp = pathlib.Path(entry.get("directory", ".")) / a[1:]
            out += shlex.split(rsp.read_text()) if rsp.is_file() else [a]
        else:
            out.append(a)
    return out


def effective(args):
    """The flags in effect: the last -O, -mcpu, -std; whether each flag of the rule is present; warnings off."""
    eff = {"-O": None, "-mcpu=": None, "-std=": None}
    present, off = set(), []
    for a in args:
        if a == "-ansi":
            eff["-std="] = "-std=c90"
        for prefix in eff:
            if a.startswith(prefix):
                eff[prefix] = a
        present.add(a)
        if a == "-w" or a.startswith("-Wno-"):
            off.append(a)
        if a in ("-mno-thumb", "-marm"):
            present.discard("-mthumb")
        if a == "-fno-function-sections":
            present.discard("-ffunction-sections")
        if a == "-fno-data-sections":
            present.discard("-fdata-sections")
        if a.startswith("@"):
            off.append(f"{a} (a response file the check could not read)")
    return eff, present, off


def relative(path, tree):
    p = pathlib.Path(path).resolve()
    return p.relative_to(tree) if p.is_relative_to(tree) else p


def controller_problems(entry, lim, tree, compiler):
    args = args_of(entry)
    name = relative(pathlib.Path(entry.get("directory", ".")) / entry["file"], tree)
    problems = []
    if name.is_absolute():
        problems.append("compiled from outside the committed tree")
    exe = shutil.which(args[0]) or args[0]
    if pathlib.Path(exe).resolve() != compiler:
        problems.append(f"compiled by {args[0]}, not {lim['controller_compiler']} ({compiler})")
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


def strip_comments_and_strings(text):
    code = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
    code = re.sub(r"//[^\n]*", "", code)
    code = re.sub(r'"(?:\\.|[^"\\\n])*"', '""', code)
    return re.sub(r"'(?:\\.|[^'\\\n])*'", "''", code)


def float_in_sources(tree, files):
    """Lines of controller sources and headers with floating-point types or literals, outside comments and strings
    [TR §1.3]."""
    problems = []
    for f in sorted(set(files)):
        code = strip_comments_and_strings(pathlib.Path(f).read_text(errors="replace"))
        for n, line in enumerate(code.splitlines(), 1):
            if FLOATING.search(line):
                problems.append(f"{relative(f, tree)}:{n}: floating point in the controller build (TR §1.3)")
    return problems


def headers_of(entries, log):
    """The project headers the controller sources include, from the compiler's own dependency output."""
    found = set()
    for e in entries:
        args = [a for a in args_of(e) if a not in ("-c",)]
        if "-o" in args:
            i = args.index("-o")
            del args[i:i + 2]
        p = subprocess.run(args + ["-MM"], cwd=e.get("directory"), capture_output=True, text=True)
        if p.returncode == 0:
            found.update(x for x in p.stdout.replace("\\\n", " ").split()[1:] if x.endswith(".h"))
    return {str(pathlib.Path(e).resolve()) for e in found}


def vla_problems(entries, tree, log):
    """A syntax pass of every controller file with -Werror=vla [TR §1.2]."""
    problems = []
    for e in entries:
        args = [a for a in args_of(e) if a != "-c"]
        if "-o" in args:
            i = args.index("-o")
            del args[i:i + 2]
        p = subprocess.run(args + ["-fsyntax-only", "-Werror=vla"], cwd=e.get("directory"), capture_output=True,
                           text=True)
        with open(log, "a") as f:
            f.write(p.stderr)
        for ln in p.stderr.splitlines():
            if "-Werror=vla" in ln or "variable length array" in ln:
                problems.append(ln.replace(str(tree) + "/", "") + " (no variable-length arrays, TR §1.2)")
    return problems


def database(build_dir):
    db = pathlib.Path(build_dir) / "compile_commands.json"
    return json.loads(db.read_text()) if db.is_file() else []


def outputs(entries, build_dir):
    """Absolute object path -> entry."""
    out = {}
    for e in entries:
        o = e.get("output")
        if o:
            out[str((pathlib.Path(e.get("directory", build_dir)) / o).resolve())] = e
    return out


def linked_problems(map_inputs, entries, build_dir, toolchain_dirs):
    """Every object in the image was compiled through the database, or is a member of the toolchain's own archives."""
    by_output = outputs(entries, build_dir)
    by_name = {pathlib.Path(k).name: v for k, v in by_output.items()}
    problems = []
    for item in sorted(map_inputs):
        if item.endswith(")") and "(" in item:
            archive, member = item[:-1].split("(", 1)
            apath = (pathlib.Path(build_dir) / archive).resolve()
            if str(apath.parent) in toolchain_dirs:
                continue
            if member in by_name and apath.is_relative_to(pathlib.Path(build_dir).resolve()):
                continue
            problems.append(f"{item} is linked into the image but was not compiled through compile_commands.json")
        elif str((pathlib.Path(build_dir) / item).resolve()) not in by_output:
            problems.append(f"{item} is linked into the image but was not compiled through compile_commands.json")
    return problems


def symbols(elf, log):
    rc, out = c.tool_output(["arm-none-eabi-nm", elf], log)
    if rc != 0:
        return None
    return {ln.split()[-1] for ln in out.splitlines() if len(ln.split()) >= 2}


def errors_in(log, tree):
    return [ln.replace(str(tree) + "/", "") for ln in log.read_text().splitlines() if "error:" in ln][:10]


def body(args, r):
    lim = c.limits()
    project = pathlib.Path(args.project).resolve()
    commit, why = c.judged_project(project, args.local)
    if why:
        r.reason(why)
        return c.BLOCKED, "cannot judge the tree"
    r.data["commit"], r.data["local"] = commit, args.local
    results = pathlib.Path(args.results).resolve()
    work = results / "work" / "build"
    shutil.rmtree(work, ignore_errors=True)
    tree = c.materialize(project, args.local, work / "tree")
    compiler = shutil.which(lim["controller_compiler"])
    r.data["tools"] = {"cmake": c.version("cmake"), "controller": c.version(lim["controller_compiler"]),
                       "host": c.version("cc")}
    if compiler is None:
        r.reason(f"{lim['controller_compiler']} is not in the build environment")
        return c.BLOCKED, "no cross compiler"
    compiler = pathlib.Path(compiler).resolve()
    artifacts = results / "artifacts"
    shutil.rmtree(artifacts, ignore_errors=True)
    artifacts.mkdir(parents=True)

    # The controller build.
    ctl = work / "controller"
    toolchain = tree / "cmake" / "arm-none-eabi.cmake"
    r.input("toolchain_file", toolchain)
    if c.run(["cmake", "-S", tree, "-B", ctl, "-G", "Ninja", f"-DCMAKE_TOOLCHAIN_FILE={toolchain}"], r.log) != 0:
        r.reason("configuring the controller build failed; see build.log")
        return c.FAIL, "configuration failed"
    entries = database(ctl)
    if not any(relative(e["file"], tree).parts[:1] == ("src",) for e in entries):
        r.reason("no product source in the controller build's compile_commands.json (CMAKE_EXPORT_COMPILE_COMMANDS)")
        return c.FAIL, "nothing to check"
    if c.run(["ninja", "-C", ctl, "rb1_fw.elf"], r.log) != 0:
        for ln in errors_in(r.log, tree):
            r.reason(ln)
        return c.FAIL, "controller build failed"
    for e in entries:
        for p in controller_problems(e, lim, tree, compiler):
            r.reason(p)
    sources = [str((pathlib.Path(e.get("directory", ctl)) / e["file"]).resolve()) for e in entries]
    headers = [h for h in headers_of(entries, r.log) if pathlib.Path(h).is_relative_to(tree)]
    headers += [str(h) for h in (tree / "src").rglob("*.h")
                if not pathlib.Path(h).is_relative_to(tree / "src" / "hal" / "host")]
    for p in float_in_sources(tree, [s for s in sources if pathlib.Path(s).is_relative_to(tree)] + headers):
        r.reason(p)
    for p in vla_problems(entries, tree, r.log):
        r.reason(p)
    map_text = (ctl / "rb1_fw.map").read_text(errors="replace") if (ctl / "rb1_fw.map").is_file() else ""
    inputs = c.map_inputs(map_text)
    if not inputs:
        r.reason("the link map rb1_fw.map has no memory map; cannot tell what was linked")
        return c.BLOCKED, "no link map"
    tdirs = c.toolchain_archive_dirs([f for f in lim["controller_flags"] if f.startswith(("-mcpu", "-mthumb"))])
    for p in linked_problems(inputs, entries, ctl, tdirs):
        r.reason(p)
    for item in sorted(inputs):
        if DYNAMIC_MEMBER.search(item):
            r.reason(f"rb1_fw.elf links {pathlib.Path(item).name}: no dynamic memory (TR §1.2)")
    syms = symbols(ctl / "rb1_fw.elf", r.log)
    if not syms or "Reset_Handler" not in syms:
        r.reason("rb1_fw.elf has no symbol table (linked with -s?); floating point and dynamic memory cannot be "
                 "judged from it")
        return (c.FAIL, "the team's build rules are not met") if len(r.data["reasons"]) > 1 else \
            (c.BLOCKED, "no symbol table")
    for s in sorted(syms):
        if SOFT_FLOAT.match(s):
            r.reason(f"rb1_fw.elf links the floating-point helper {s} (TR §1.3)")
        if s in DYNAMIC:
            r.reason(f"rb1_fw.elf links {s}: no dynamic memory (TR §1.2)")
    r.data["details"].update({"controller_translation_units": len(entries), "toolchain_archive_dirs": sorted(tdirs),
                              "controller_compile_commands": str(ctl / "compile_commands.json")})

    # The host build, for the twin and the unit tests: the project's own settings, without the sanitizers.
    host = work / "host"
    if c.run(["cmake", "-S", tree, "-B", host, "-G", "Ninja"], r.log) != 0:
        r.reason("configuring the host build failed; see build.log")
        return c.FAIL, "configuration failed"
    if c.run(["ninja", "-C", host, "rb1_fil"], r.log) != 0:
        for ln in errors_in(r.log, tree):
            r.reason(ln)
        return c.FAIL, "host build failed"
    host_entries = [e for e in database(host) if relative(e["file"], tree).parts[:1] == ("src",)]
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

    found = {}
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
    r.data["details"]["sbom"] = None
    if gen.is_file():
        status = c.run([sys.executable, gen, "--image", "controller", "--file", artifacts / "rb1_fw.bin",
                        "--dependencies", tree / "dependencies.yaml", "--commit", commit, "--out", sbom], r.log)
        if status == 0 and sbom.is_file():
            r.data["details"]["sbom"] = str(sbom)
    return c.PASS, f"rb1_fw.bin sha256 {found['controller_image']['sha256']}, twin library sha256 " \
                   f"{found['twin_library']['sha256']}"


def add_args(p):
    p.add_argument("--project", default=".", help="the reference project (a git work tree)")
    p.add_argument("--local", action="store_true", help="judge a dirty tree; the release gate rejects the result")


if __name__ == "__main__":
    sys.exit(c.main("build", "n/a", add_args, body))
