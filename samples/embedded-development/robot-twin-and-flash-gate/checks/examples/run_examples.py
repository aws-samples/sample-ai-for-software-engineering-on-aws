#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Runs every check on the reference project as it is, and on copies with one seeded fault each, and compares the
verdicts with the expected ones. Run in the build environment (reference-project/tools/Dockerfile):

    checks/examples/run-examples.sh <scratch dir>

Prints one line per run and exits 1 when a verdict differs from the expected one.

The twin's checks, fidelity.sh and twin.sh, run in the twin's environment (twin/fidelity/Dockerfile) instead, on copies
of the sample with the candidates of rehearsal/seed-checks/make-candidates.sh:

    checks/examples/run-examples.sh --twin <candidates dir> <scratch dir>
"""

import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys

CHECKS = pathlib.Path(__file__).resolve().parent.parent
PROJECT = CHECKS.parent / "reference-project"
FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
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


def bootloader_listed(p, drop=None):
    """The bootloader's components as build plan item 4 lists them (fixtures/bootloader/), less `drop`."""
    import yaml

    deps = yaml.safe_load((p / "dependencies.yaml").read_text())
    frag = yaml.safe_load((FIXTURES / "bootloader" / "dependencies-bootloader.yaml").read_text())
    deps["images"]["bootloader"] = frag["images"]["bootloader"]
    deps["images"]["bootloader"]["components"] = [x for x in deps["images"]["bootloader"]["components"]
                                                  if x["name"] != drop]
    deps["licence_refs"].update(frag["licence_refs"])
    (p / "dependencies.yaml").write_text(yaml.safe_dump(deps, sort_keys=False, width=118))


def tinycrypt_not_listed(p):
    bootloader_listed(p, drop="tinycrypt")


def bootloader_artifacts(p, results):
    """What build plan item 4 hands over, after checks/build.sh: an image (a stand-in: its bytes do not matter, only
    its digest), the excerpts of its real link map and compile database, a record of their digests, and the SBOM the
    project's tools/make-sbom.py writes from the dependency list."""
    arts = results / "artifacts"
    (arts / "bootloader.bin").write_bytes(b"rb1 example: stands in for bench/tools/build-mcuboot.sh's bootloader.bin\n")
    for name in ("bootloader.map", "bootloader.compile_commands.json"):
        shutil.copy(FIXTURES / "bootloader" / name, arts / name)
    record = {"files": {n: hashlib.sha256((arts / n).read_bytes()).hexdigest()
                        for n in ("bootloader.bin", "bootloader.map", "bootloader.compile_commands.json")}}
    (arts / "bootloader-record.json").write_text(json.dumps(record, indent=2) + "\n")
    commit = subprocess.run(["git", "-C", str(p), "rev-parse", "HEAD"], capture_output=True, text=True,
                            check=True).stdout.strip()
    subprocess.run([sys.executable, str(p / "tools" / "make-sbom.py"), "--image", "bootloader", "--file",
                    str(arts / "bootloader.bin"), "--dependencies", str(p / "dependencies.yaml"), "--commit", commit,
                    "--out", str(arts / "bootloader.spdx.json")], check=True, capture_output=True)


# (name, fault, {check: expected verdict}[, step after build.sh]). The project as it is: trace is BLOCKED until the
# requirement is frozen, sbom until build plan item 4 adds the bootloader's SBOM; the last two cases add it from the
# fixtures.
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
    ("the bootloader's SBOM complete", bootloader_listed, {"build": "PASS", "sbom": "PASS"}, bootloader_artifacts),
    ("TinyCrypt linked, not in bootloader SBOM", tinycrypt_not_listed, {"build": "PASS", "sbom": "FAIL"},
     bootloader_artifacts),
]


def git(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


# --------------------------------------------------------------------------- the twin's checks (--twin <candidates>)
# Run in the twin's environment (twin/fidelity/Dockerfile), on copies of the sample's checks, knowledge and twin, with
# the candidates of rehearsal/seed-checks/make-candidates.sh. Each copy is edited only where the case says; the real
# fact entries are never changed.
SAMPLE_PARTS = ["checks", "knowledge", "twin", "reference-project/tools"]


def facts_edit(old, new):
    def edit_copy(sample):
        edit(sample / "knowledge" / "facts" / "parameters.yaml", old, new)
    return edit_copy


RATED_045 = facts_edit("values: {n_s: null, range_n_s: [0.35, 0.60]}", "values: {n_s: 0.45, range_n_s: [0.35, 0.60]}")
STALL_130 = facts_edit("values: {n_m: 0.45}\n  source: '[RB1-NOTES p.3 §2.1]'\n- id: MOTOR-NOLOAD",
                       "values: {n_m: 0.585}\n  source: '[RB1-NOTES p.3 §2.1]'\n- id: MOTOR-NOLOAD")


def a_changed_recording(sample):
    path = sample / "twin" / "data" / "recorded-pushes" / "rb1-recording.json"
    path.write_text(path.read_text().replace('"balance_angle_deg": 1.7', '"balance_angle_deg": 1.9'))


# (name, edit of the sample's copy, [(check, build, expected verdict)]); the runs of a case share one results folder,
# in order, so twin.sh reads the fidelity.json of the fidelity.sh run before it.
def twin_cases(candidates):
    base, tt, cr = candidates / "baseline", candidates / "travel-term", candidates / "capped-recovery"
    return [
        ("as it is (PUSH-RATED not set)", None, [("fidelity", base, "FAIL"), ("twin", tt, "BLOCKED")]),
        ("no fidelity result", RATED_045, [("twin", tt, "BLOCKED")]),
        ("MOTOR-STALL +30 % in the twin", STALL_130, [("fidelity", base, "FAIL")]),
        ("a recorded file changed", a_changed_recording, [("fidelity", base, "BLOCKED")]),
        ("not the robot's firmware", None, [("fidelity", tt, "BLOCKED")]),
        # The twin of #74 is not within the verification plan on the recorded pushes (fidelity.sh FAIL), so twin.sh is
        # BLOCKED for every candidate until that is resolved.
        ("PUSH-RATED 0.45 N*s, travel-term", RATED_045, [("fidelity", base, "FAIL"), ("twin", tt, "BLOCKED")]),
        ("PUSH-RATED 0.45 N*s, capped-recovery", RATED_045, [("fidelity", base, "FAIL"), ("twin", cr, "BLOCKED")]),
    ]


def twin_main(scratch, candidates):
    sample_dir = CHECKS.parent
    candidates = pathlib.Path(candidates).resolve()
    shutil.rmtree(scratch, ignore_errors=True)
    bad = total = 0
    for i, (name, fault, runs) in enumerate(twin_cases(candidates)):
        case = scratch / f"twin{i}"
        sample = case / "sample"
        for part in SAMPLE_PARTS:
            shutil.copytree(sample_dir / part, sample / part, ignore=shutil.ignore_patterns("__pycache__"))
        if fault:
            fault(sample)
        results = case / "results"
        for check, build, want in runs:
            p = subprocess.run([str(sample / "checks" / f"{check}.sh"), "--run", str(build), "--results",
                                str(results)], capture_output=True, text=True)
            got = EXIT.get(p.returncode, str(p.returncode))
            first = (p.stdout.splitlines() or [""])[0]
            total += 1
            bad += got != want
            why = re.sub(r"/\S+/", "", first.split(" - ", 1)[-1])[:90]
            print(f"{'ok ' if got == want else 'BAD'} {name:42s} {check:8s} {got:8s} (expected {want}) {why}")
    print(f"{total - bad} of {total} verdicts as expected")
    return 1 if bad else 0


def main(scratch):
    scratch = pathlib.Path(scratch).resolve()
    shutil.rmtree(scratch, ignore_errors=True)
    bad = 0
    for i, (name, fault, expected, *after) in enumerate(CASES):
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
            if check == "build" and after:
                after[0](proj, results)
    total = sum(len(case[2]) for case in CASES)
    print(f"{total - bad} of {total} verdicts as expected")
    return 1 if bad else 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--twin"] and len(args) >= 2:
        sys.exit(twin_main(pathlib.Path(args[2] if len(args) > 2 else "/tmp/rb1-twin-examples").resolve(), args[1]))
    sys.exit(main(args[0] if args else "/tmp/rb1-check-examples"))
