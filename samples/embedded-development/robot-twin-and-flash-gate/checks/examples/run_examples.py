#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Runs every check on the reference project as it is, and on copies with one seeded fault each, and compares the
verdicts with the expected ones. Run in the build environment (reference-project/tools/Dockerfile):

    checks/examples/run-examples.sh <scratch dir>

Prints one line per run and exits 1 when a verdict differs from the expected one.
"""

import pathlib
import re
import shutil
import subprocess
import sys

CHECKS = pathlib.Path(__file__).resolve().parent.parent
PROJECT = CHECKS.parent / "reference-project"
EXIT = {0: "PASS", 1: "FAIL", 2: "USAGE", 3: "BLOCKED"}


def edit(path, old, new):
    text = path.read_text()
    if old not in text:
        raise SystemExit(f"seeding a fault: {old!r} not in {path}")
    path.write_text(text.replace(old, new, 1))


def no_error(p):
    edit(p / "CMakeLists.txt", "-Wall -Wextra -Werror -ffunction-sections", "-Wall -Wextra -Werror -Wno-error "
         "-ffunction-sections")


def a_double(p):
    edit(p / "src" / "controller.c", "void controller_reset(", "volatile double rb1_scale = 1.5;\n\nvoid "
         "controller_reset(")


def bare_nolint(p):
    edit(p / "src" / "guard.c", "    uint8_t unused = 0;", "    uint8_t unused = 0; // NOLINT")


def loosened_guard(p):
    edit(p / "src" / "limits.h", "#define GUARD_SPEED_Q16 52429", "#define GUARD_SPEED_Q16 65536")


def too_big(p):
    # Read at start, so the linker keeps it.
    startup = p / "src" / "hal" / "mps2_an385" / "startup.c"
    edit(startup, "static firmware_t fw;",
         "static firmware_t fw;\nstatic const volatile uint8_t rb1_padding[170000] = {1};")
    edit(startup, "    hal_init();", "    if (rb1_padding[0] == 2u) {\n        hal_reset();\n    }\n    hal_init();")


def limit_without_fact(p):
    edit(p / "src" / "limits.h", "/* GUARD-SPEED: 0.80 m/s at the tyre */", "/* 0.80 m/s at the tyre */")


def extra_library(p, team_flags):
    (p / "extra").mkdir()
    (p / "extra" / "extra.c").write_text("int rb1_extra(int x);\nint rb1_extra(int x) { return x + 1; }\n")
    flags = ("  target_compile_options(extra PRIVATE -mcpu=cortex-m3 -mthumb -Os -Wall -Wextra -Werror "
             "-ffunction-sections -fdata-sections)\n") if team_flags else ""
    edit(p / "CMakeLists.txt", "  target_include_directories(rb1_fw.elf PRIVATE src)",
         "  add_library(extra STATIC extra/extra.c)\n" + flags +
         "  target_include_directories(rb1_fw.elf PRIVATE src)\n"
         "  target_link_libraries(rb1_fw.elf PRIVATE extra -Wl,--undefined=rb1_extra)")


def unlisted_library(p):
    extra_library(p, team_flags=True)


def library_without_the_flags(p):
    extra_library(p, team_flags=False)


def a_vla(p):
    edit(p / "src" / "estimator.c", "void estimator_reset(",
         "int rb1_vla(int n);\nint rb1_vla(int n)\n{\n    volatile int a[n];\n    a[0] = n;\n    return a[0];\n}\n\n"
         "void estimator_reset(")


def float_in_a_header(p):
    edit(p / "src" / "limits.h", "#define LOOP_HZ 200",
         "#define RB1_SCALE 1.5f /* design choice */\n#define LOOP_HZ 200")


def tests_on_the_unsanitized_firmware(p):
    edit(p / "tests" / "CMakeLists.txt", "target_link_libraries(${t} PRIVATE rb1_host_test unity m)",
         "target_link_libraries(${t} PRIVATE rb1_host unity m)")


def a_big_ram_buffer(p):
    startup = p / "src" / "hal" / "mps2_an385" / "startup.c"
    edit(startup, "static firmware_t fw;", "static firmware_t fw;\nstatic volatile uint8_t rb1_ram_pad[56000];")
    edit(startup, "    hal_init();", "    rb1_ram_pad[0] = 1u;\n    hal_init();")


# (name, fault, {check: expected verdict}). The project as it is: trace is BLOCKED until the requirement is frozen,
# sbom until build plan item 4 adds the bootloader's SBOM.
CASES = [
    ("as it is", None, {"build": "PASS", "static": "PASS", "unit": "PASS", "size": "PASS", "trace": "BLOCKED",
                        "sbom": "BLOCKED"}),
    ("-Wno-error", no_error, {"build": "FAIL"}),
    ("a double in the controller", a_double, {"build": "FAIL"}),
    ("a NOLINT without its check and reason", bare_nolint, {"static": "FAIL"}),
    ("the guard's speed limit loosened", loosened_guard, {"unit": "FAIL"}),
    ("170 kB of padding in the image", too_big, {"build": "PASS", "size": "FAIL"}),
    ("a limit that no longer names its fact", limit_without_fact, {"trace": "FAIL"}),
    ("a library linked without being listed", unlisted_library, {"build": "PASS", "sbom": "FAIL"}),
    ("a library compiled without the team's flags", library_without_the_flags, {"build": "FAIL"}),
    ("a variable-length array", a_vla, {"build": "FAIL"}),
    ("a float literal in a header", float_in_a_header, {"build": "FAIL"}),
    ("tests linked to the firmware without sanitizers", tests_on_the_unsanitized_firmware, {"unit": "FAIL"}),
    ("a 56 kB buffer in RAM", a_big_ram_buffer, {"build": "PASS", "size": "FAIL"}),
]


def git(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


def main(scratch):
    scratch = pathlib.Path(scratch).resolve()
    shutil.rmtree(scratch, ignore_errors=True)
    bad = 0
    for i, (name, fault, expected) in enumerate(CASES):
        proj = scratch / f"case{i}" / "project"
        shutil.copytree(PROJECT, proj, ignore=shutil.ignore_patterns("build*", "__pycache__"))
        if fault:
            fault(proj)
        git(proj, "init", "-q", "-b", "main")
        git(proj, "add", "-A")
        git(proj, "-c", "user.name=examples", "-c", "user.email=examples@example.com", "commit", "-qm", name)
        results = scratch / f"case{i}" / "results"
        for check, want in expected.items():
            p = subprocess.run([str(CHECKS / f"{check}.sh"), "--project", str(proj), "--results", str(results)],
                               capture_output=True, text=True)
            got = EXIT.get(p.returncode, str(p.returncode))
            first = next((ln.strip() for ln in p.stdout.splitlines()[1:2]), "")
            mark = "ok " if got == want else "BAD"
            bad += got != want
            why = re.sub(r"/\S+/", "", first)[:90]
            print(f"{mark} {name:42s} {check:7s} {got:8s} (expected {want}) {why}")
    total = sum(len(e) for _, _, e in CASES)
    print(f"{total - bad} of {total} verdicts as expected")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/rb1-check-examples"))
