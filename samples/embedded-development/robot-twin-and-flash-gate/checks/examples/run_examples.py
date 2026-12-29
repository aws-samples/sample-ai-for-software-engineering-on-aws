#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Runs every check on the reference project as it is, and on copies with one seeded fault each, and compares the
verdicts with the expected ones. Run in the build environment (reference-project/tools/Dockerfile):

    checks/examples/run-examples.sh <scratch dir>

Prints one line per run and exits 1 when a verdict differs from the expected one.

The twin's checks, fidelity.sh and twin.sh, run in the twin's environment (twin/fidelity/Dockerfile) instead, on copies
of the sample, with the build of the release firmware the recorded pushes were made with and two candidate builds (each
a build directory with candidate.json and build-host/librb1_fil.so):

    checks/examples/run-examples.sh --twin <release build> <candidate A> <candidate B> <scratch dir>
"""

import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys

CHECKS = pathlib.Path(__file__).resolve().parent.parent
SAMPLE = CHECKS.parent
PROJECT = SAMPLE / "reference-project"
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


def balance_angle_in_limits(p):
    """A fixed balance angle, as a named design choice that trace.sh accepts."""
    edit(p / "src" / "limits.h", "#define UPRIGHT_Q16 327680",
         "#define BALANCE_ANGLE_Q16 131072 /* design choice: 2.0 deg, where the robot balanced */\n"
         "#define UPRIGHT_Q16 327680")
    edit(p / "src" / "firmware.c", ".balance_angle = fw->cal.balance_angle,", ".balance_angle = BALANCE_ANGLE_Q16,")


def offset_on_the_tilt(p):
    """The calibrated balance angle is ignored and the tilt is shifted by a constant whose name does not say so."""
    edit(p / "src" / "limits.h", "#define UPRIGHT_Q16 327680",
         "#define UPRIGHT_LEAN_Q16 131072 /* design choice: 2.0 deg */\n#define UPRIGHT_Q16 327680")
    edit(p / "src" / "controller.c", "est->tilt - in->balance_angle", "est->tilt - UPRIGHT_LEAN_Q16")


def lower_case_constant_on_the_tilt(p):
    """The same with a lower-case constant of the controller's own: static const q16_t k_lean."""
    edit(p / "src" / "controller.c", "#define Q15_MAX 32767",
         "#define Q15_MAX 32767\nstatic const q16_t k_lean = 131072;")
    edit(p / "src" / "controller.c", "est->tilt - in->balance_angle", "est->tilt - k_lean")


def balance_angle_through_a_local(p):
    """Passes: the upright check reads the calibration record's balance angle through a local."""
    edit(p / "src" / "firmware.c", "    if (abs_q16(tilt - fw->cal.balance_angle) < UPRIGHT_Q16) {",
         "    const q16_t upright_angle = fw->cal.balance_angle;\n"
         "    if (abs_q16(tilt - upright_angle) < UPRIGHT_Q16) {")


def fall_stop_at_the_requirements_angle(p):
    """Two falls made one in the firmware instead of the requirement: the fall stop moved to 45 deg."""
    edit(p / "src" / "limits.h", "#define FALL_STOP_Q16 3932160        /* FALL-STOP: 60 deg */",
         "#define FALL_STOP_Q16 2949120        /* FALL-STOP: 45 deg, as the requirement's fall */")


def fall_stop_under_one_comment(p):
    """Passes: the fall stop's two values under one block comment that cites FALL-STOP."""
    edit(p / "src" / "limits.h", "/* --- Fall stop [RB1-NOTES p.4 §3.4] --- */\n"
         "#define FALL_STOP_Q16 3932160        /* FALL-STOP: 60 deg */\n"
         "#define FALL_STOP_TICKS 60           /* FALL-STOP: held 0.3 s, 60 cycles */",
         "/* Fall stop [RB1-NOTES p.4 §3.4] (FALL-STOP): beyond 60 deg, held 0.3 s (60 cycles). */\n"
         "#define FALL_STOP_Q16 3932160\n#define FALL_STOP_TICKS 60")


def on_sample(fault):
    """A fault seeded into a copy of the sample's checks, knowledge and twin, whose checks then judge the project."""
    fault.on_sample = True
    return fault


@on_sample
def requirement_fall_at_60(s):
    """The requirement's fall angle changed to the firmware's, its fact still FALL-DEF."""
    edit(s / "knowledge" / "requirement.md", "a tilt beyond 45° held for 0.3 s (`FALL-DEF`)",
         "a tilt beyond 60° held for 0.3 s (`FALL-DEF`)")


@on_sample
def push_tests_judge_by_the_fall_stop(s):
    """The push tests judge a fall by the firmware's fall stop, not by the requirement's fall."""
    edit(s / "knowledge" / "tests" / "push-tests.yaml", "fall: {fact: FALL-DEF}", "fall: {fact: FALL-STOP}")


@on_sample
def drive_tests_judge_by_the_fall_stop(s):
    """The drive tests' pass threshold judges a fall by the firmware's fall stop."""
    edit(s / "knowledge" / "tests" / "drive-tests.yaml", "  no_fall: {fact: FALL-DEF}", "  no_fall: {fact: FALL-STOP}")


@on_sample
def ac1_states_the_fall_at_60(s):
    """AC-1, which cites PUSH-RATED and FALL-DEF, states a fall at the firmware's 60 deg."""
    edit(s / "knowledge" / "requirement.md", "the robot does not fall |",
         "the robot does not fall (a tilt beyond 60° held for 0.3 s) |")


@on_sample
def ac1_states_fall_defs_values(s):
    """Passes: AC-1 states FALL-DEF's own values."""
    edit(s / "knowledge" / "requirement.md", "the robot does not fall |",
         "the robot does not fall (a tilt beyond 45° held for 0.3 s) |")


@on_sample
def requirement_restates_its_fall(s):
    """Passes: the requirement states its fall a second time, with the values of FALL-DEF."""
    edit(s / "knowledge" / "requirement.md", "which this change does not alter.",
         "which this change does not alter. Again: a fall is 45° held for 0.3 s (`FALL-DEF`).")


# A copy of the sample that nobody froze yet, whatever the repository records.
UNFROZEN = shutil.ignore_patterns("__pycache__", "frozen.json")


def freeze(s):
    """checks/frozen.json for the copy's knowledge as it is, as the person who approves the freeze writes it."""
    k = s / "knowledge"
    lim = json.loads((s / "checks" / "limits.json").read_text())
    names = set(lim["frozen_files"]["value"])
    for folder in lim.get("frozen_folders", {}).get("value", ["facts/", "tests/"]):
        names |= {x.relative_to(k).as_posix() for x in (k / folder).rglob("*") if x.is_file()}
    record = {"status": "frozen", "approved": {"by": "examples", "at": "2026-12-22"},
              "files": {n: hashlib.sha256((k / n).read_bytes()).hexdigest() for n in sorted(names)}}
    (s / "checks" / "frozen.json").write_text(json.dumps(record, indent=2) + "\n")


SITE_FACTS = """facts:
- id: TRAVEL-LIMIT
  statement: The largest travel from the start of a push to the end of the observation stays within the limit.
  values: {m: 0.30}
  source: 'REQ-RB1-007 AC-2'
"""


@on_sample
def frozen_as_it_is(s):
    """The knowledge frozen as it is: the record holds and nothing is left open, so trace.sh passes."""
    freeze(s)


@on_sample
def frozen_with_a_value_open(s):
    """Frozen with the rated push impulse not set: trace.sh stays BLOCKED."""
    edit(s / "knowledge" / "facts" / "parameters.yaml", "n_s: 0.45,", "n_s: null,")
    freeze(s)


@on_sample
def fact_file_added_after_the_freeze(s):
    """After the freeze, a new fact file with a fact of its own."""
    freeze(s)
    (s / "knowledge" / "facts" / "site.yaml").write_text(SITE_FACTS.replace("id: TRAVEL-LIMIT", "id: SITE-TRAVEL"))


@on_sample
def fact_defined_twice(s):
    """A new fact file gives the travel limit another value; it is read after rules.yaml, so it would override it."""
    (s / "knowledge" / "facts" / "site.yaml").write_text(SITE_FACTS)


@on_sample
def drive_tests_removed_after_the_freeze(s):
    freeze(s)
    (s / "knowledge" / "tests" / "drive-tests.yaml").unlink()


@on_sample
def drive_tests_changed_after_the_freeze(s):
    """After the freeze, a drive test at the envelope (DT-18) slowed down."""
    freeze(s)
    edit(s / "knowledge" / "tests" / "drive-tests.yaml", "kind: ramp, speed_m_s: 0.70}\n",
         "kind: ramp, speed_m_s: 0.60}\n")


@on_sample
def drive_test_threshold_of_its_own(s):
    edit(s / "knowledge" / "tests" / "drive-tests.yaml", "max_tilt_deg: {fact: DRIVE-TILT}", "max_tilt_deg: 20")


TWIN_STAND_IN = """# A stand-in for the fall judging of twin/harness/push.py (build plan item 3, PR #74).
def fell(tilt_deg, fall_ticks, tests, dt):
    fall = tests["fall"]
    fall_ticks = fall_ticks + 1 if abs(tilt_deg) > fall["deg"] else 0
    return fall_ticks, fall_ticks >= round(fall["hold_s"] / dt)
"""


@on_sample
def twin_as_it_is(s):
    """Passes: the twin judges a fall by the push tests' fall entry. Without twin/ in this checkout, a stand-in."""
    push = s / "twin" / "harness" / "push.py"
    if not push.is_file():
        push.parent.mkdir(parents=True)
        push.write_text(TWIN_STAND_IN)
        (s / "twin" / "model").mkdir()
        (s / "twin" / "model" / "rb1.xml").write_text("<!-- A stand-in. WHEEL-RADIUS 0.040 m. -->\n<mujoco/>\n")


@on_sample
def twin_falls_at_60(s):
    """The twin judges a fall at 60 deg of its own."""
    twin_as_it_is(s)
    old = 'abs(tilt) > fall["deg"]' if "abs(tilt) >" in (s / "twin/harness/push.py").read_text() \
        else 'abs(tilt_deg) > fall["deg"]'
    edit(s / "twin" / "harness" / "push.py", old, old.replace('fall["deg"]', "60"))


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
# freeze is recorded (checks/frozen.json), sbom until build plan item 4 adds the bootloader's SBOM; two cases add it
# from the fixtures.
# A fault marked on_sample is seeded into a copy of the checks, the knowledge and the twin. CAUGHT: the check fails
# with a reason it does not give for the project as it is; NOT CAUGHT: it gives no such reason, and the same verdict.
# The cases of trace.sh's rules use these, so that a FAIL of the project as it is (an open hazard of the hazard log,
# say) neither hides a rule that misses its fault nor makes a passing case fail.
CASES = [
    ("as it is", None, {"build": "PASS", "static": "PASS", "unit": "PASS", "size": "PASS", "trace": "BLOCKED",
                        "sbom": "BLOCKED"}),
    ("-Wno-error", no_error, {"build": "FAIL"}),
    ("a double in the controller", a_double, {"build": "FAIL"}),
    ("a NOLINT without its check and reason", bare_nolint, {"static": "FAIL"}),
    ("the guard's speed limit loosened", loosened_guard, {"unit": "FAIL"}),
    ("170 kB of padding in the image", too_big, {"build": "PASS", "size": "FAIL"}),
    ("a limit that no longer names its fact", limit_without_fact, {"trace": "CAUGHT"}),
    ("a library linked without being listed", unlisted_library, {"build": "PASS", "sbom": "FAIL"}),
    ("a library compiled without the team's flags", library_without_the_flags, {"build": "FAIL"}),
    ("a variable-length array", a_vla, {"build": "FAIL"}),
    ("a float literal in a header", float_in_a_header, {"build": "FAIL"}),
    ("tests linked to the firmware without sanitizers", tests_on_the_unsanitized_firmware, {"unit": "FAIL"}),
    ("a 56 kB buffer in RAM", a_big_ram_buffer, {"build": "PASS", "size": "FAIL"}),
    ("the bootloader's SBOM complete", bootloader_listed, {"build": "PASS", "sbom": "PASS"}, bootloader_artifacts),
    ("TinyCrypt linked, not in bootloader SBOM", tinycrypt_not_listed, {"build": "PASS", "sbom": "FAIL"},
     bootloader_artifacts),
    ("a balance angle in limits.h", balance_angle_in_limits, {"build": "PASS", "static": "FAIL",
                                                              "trace": "NOT CAUGHT"}),
    ("an offset on the tilt", offset_on_the_tilt, {"static": "FAIL"}),
    ("a lower-case constant on the tilt", lower_case_constant_on_the_tilt, {"static": "FAIL"}),
    ("the calibrated balance angle via a local", balance_angle_through_a_local, {"static": "PASS"}),
    ("the fall stop at 45 deg", fall_stop_at_the_requirements_angle, {"build": "PASS", "trace": "CAUGHT"}),
    ("the fall stop under one comment", fall_stop_under_one_comment, {"trace": "NOT CAUGHT"}),
    ("requirement's fall at 60 deg", requirement_fall_at_60, {"trace": "CAUGHT"}),
    ("AC-1 states a fall at 60 deg", ac1_states_the_fall_at_60, {"trace": "CAUGHT"}),
    ("push tests judge by FALL-STOP", push_tests_judge_by_the_fall_stop, {"trace": "CAUGHT"}),
    ("drive tests judge by FALL-STOP", drive_tests_judge_by_the_fall_stop, {"trace": "CAUGHT"}),
    ("the requirement restates its fall", requirement_restates_its_fall, {"trace": "NOT CAUGHT"}),
    ("AC-1 states FALL-DEF's values", ac1_states_fall_defs_values, {"trace": "NOT CAUGHT"}),
    ("the twin judges by the push tests' fall", twin_as_it_is, {"trace": "NOT CAUGHT"}),
    ("the twin falls at 60 deg", twin_falls_at_60, {"trace": "CAUGHT"}),
    ("frozen as it is", frozen_as_it_is, {"trace": "PASS"}),
    ("frozen with a value still open", frozen_with_a_value_open, {"trace": "BLOCKED"}),
    ("a fact file added after the freeze", fact_file_added_after_the_freeze, {"trace": "CAUGHT"}),
    ("a fact file overriding a fact", fact_defined_twice, {"trace": "CAUGHT"}),
    ("drive tests removed after the freeze", drive_tests_removed_after_the_freeze, {"trace": "CAUGHT"}),
    ("drive tests changed after the freeze", drive_tests_changed_after_the_freeze, {"trace": "CAUGHT"}),
    ("a drive-test threshold of its own", drive_test_threshold_of_its_own, {"trace": "CAUGHT"}),
]


def git(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


# --------------------------------------------------------------------------- the twin's checks (--twin <builds>)
# Run in the twin's environment (twin/fidelity/Dockerfile), on copies of the sample's checks, knowledge and twin, with
# the release build and two candidate builds given as arguments. Each copy is edited only where the case says; the
# real fact entries are never changed.
SAMPLE_PARTS = ["checks", "knowledge", "twin", "reference-project/tools"]


def facts_edit(old, new):
    def edit_copy(sample):
        edit(sample / "knowledge" / "facts" / "parameters.yaml", old, new)
    return edit_copy


UNSET = facts_edit("values: {n_s: 0.45, range_n_s: [0.35, 0.60]}", "values: {n_s: null, range_n_s: [0.35, 0.60]}")
STALL_130 = facts_edit("values: {n_m: 0.45}\n  source: '[RB1-NOTES p.3 §2.1]'\n- id: MOTOR-NOLOAD",
                       "values: {n_m: 0.585}\n  source: '[RB1-NOTES p.3 §2.1]'\n- id: MOTOR-NOLOAD")


def a_changed_recording(sample):
    path = sample / "twin" / "data" / "recorded-pushes" / "rb1-recording.json"
    path.write_text(path.read_text().replace('"balance_angle_deg": 1.7', '"balance_angle_deg": 1.9'))


def push_tests_changed(sample):
    edit(sample / "knowledge" / "tests" / "push-tests.yaml", "fraction: 0.50}", "fraction: 0.40}")


def hand_written_fidelity(sample, results, version=None, manifest=None, inputs_manifest=None, check="fidelity"):
    """A fidelity.json written by hand, to reach twin.sh's guards past the fidelity gate: the real fidelity.sh result
    of this twin is not a PASS. By default a PASS for the copy's twin version on the frozen dataset; each argument
    replaces one field with a value that twin.sh must refuse."""
    if version is None:
        version = subprocess.run([sys.executable, "-c", "import push; print(push.twin_version())"], check=True,
                                 capture_output=True, text=True, cwd=sample / "twin" / "harness").stdout.strip()
    frozen = json.loads((sample / "checks" / "limits.json").read_text())["fidelity_dataset_manifest_sha256"]["value"]
    results.mkdir(parents=True, exist_ok=True)
    (results / "fidelity.json").write_text(json.dumps({
        "check": check, "verdict": "PASS",
        "inputs": {"dataset_manifest": {"path": "manifest.json", "sha256": inputs_manifest or frozen}},
        "details": {"twin_version": version, "dataset_manifest_sha256": manifest or frozen}}) + "\n")


def forged(**fields):
    return lambda sample, results: hand_written_fidelity(sample, results, **fields)


OTHER = "0" * 64


# (name, edit of the sample's copy, [(check, build, expected verdict)]); the runs of a case share one results folder,
# in order, so twin.sh reads the fidelity.json of the fidelity.sh run before it. A "write" step writes a fidelity.json
# by hand instead of running fidelity.sh. RUNS: twin.sh got past its gates and judged (PASS or FAIL; which one is the
# candidate's result, not the gate's).
def twin_cases(base, cand_a, cand_b):
    return [
        ("PUSH-RATED not set", UNSET, [("fidelity", base, "FAIL"), ("twin", cand_a, "BLOCKED")]),
        ("no fidelity result", None, [("twin", cand_a, "BLOCKED")]),
        ("MOTOR-STALL +30 % in the twin", STALL_130, [("fidelity", base, "FAIL")]),
        ("a recorded file changed", a_changed_recording, [("fidelity", base, "BLOCKED")]),
        ("not the robot's firmware", None, [("fidelity", cand_a, "BLOCKED")]),
        # The twin of #74 is not within the verification plan on the recorded pushes (fidelity.sh FAIL), so twin.sh is
        # BLOCKED for every candidate until that is resolved.
        ("as it is, candidate A", None, [("fidelity", base, "FAIL"), ("twin", cand_a, "BLOCKED")]),
        ("as it is, candidate B", None, [("fidelity", base, "FAIL"), ("twin", cand_b, "BLOCKED")]),
        # Past the fidelity gate, with a fidelity.json written by hand: each guard refuses one field, and with every
        # field right twin.sh judges.
        ("written PASS, another twin version", None,
         [("write", forged(version="rb1-twin-000000000000"), None), ("twin", cand_a, "BLOCKED")]),
        ("written PASS, another dataset", None,
         [("write", forged(manifest=OTHER), None), ("twin", cand_a, "BLOCKED")]),
        ("written PASS, another dataset in its inputs", None,
         [("write", forged(inputs_manifest=OTHER), None), ("twin", cand_a, "BLOCKED")]),
        ("written PASS of another check", None,
         [("write", forged(check="twin"), None), ("twin", cand_a, "BLOCKED")]),
        ("written PASS, push tests changed", push_tests_changed,
         [("write", forged(), None), ("twin", cand_a, "BLOCKED")]),
        ("written PASS, PUSH-RATED not set", UNSET, [("write", forged(), None), ("twin", cand_a, "BLOCKED")]),
        ("written PASS, PUSH-RATED 0.45 N*s", None, [("write", forged(), None), ("twin", cand_a, "RUNS")]),
    ]


def twin_main(scratch, base, cand_a, cand_b):
    sample_dir = CHECKS.parent
    base, cand_a, cand_b = (pathlib.Path(b).resolve() for b in (base, cand_a, cand_b))
    shutil.rmtree(scratch, ignore_errors=True)
    bad = total = 0
    for i, (name, fault, runs) in enumerate(twin_cases(base, cand_a, cand_b)):
        case = scratch / f"twin{i}"
        sample = case / "sample"
        for part in SAMPLE_PARTS:
            shutil.copytree(sample_dir / part, sample / part, ignore=shutil.ignore_patterns("__pycache__"))
        if fault:
            fault(sample)
        results = case / "results"
        for check, build, want in runs:
            if check == "write":
                build(sample, results)
                continue
            p = subprocess.run([str(sample / "checks" / f"{check}.sh"), "--run", str(build), "--results",
                                str(results)], capture_output=True, text=True)
            got = EXIT.get(p.returncode, str(p.returncode))
            if want == "RUNS" and got in ("PASS", "FAIL"):
                got = "RUNS"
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
    baseline = {}  # check -> (verdict, reasons) for the project as it is, the first case
    # trace.sh of the cases seeded into the project alone: the sample as it is, without a freeze record.
    unfrozen = scratch / "unfrozen"
    for part in ("checks", "knowledge", "twin"):
        if (SAMPLE / part).is_dir():
            shutil.copytree(SAMPLE / part, unfrozen / part, ignore=UNFROZEN)
    for i, (name, fault, expected, *after) in enumerate(CASES):
        proj = scratch / f"case{i}" / "project"
        shutil.copytree(PROJECT, proj, ignore=shutil.ignore_patterns("build*", "__pycache__"))
        checks = CHECKS
        if getattr(fault, "on_sample", False):
            sample = scratch / f"case{i}" / "sample"
            for part in ("checks", "knowledge", "twin"):
                if (SAMPLE / part).is_dir():
                    shutil.copytree(SAMPLE / part, sample / part, ignore=UNFROZEN)
            fault(sample)
            checks = sample / "checks"
        elif fault:
            fault(proj)
        git(proj, "init", "-q", "-b", "main")
        git(proj, "add", "-A")
        git(proj, "-c", "user.name=examples", "-c", "user.email=examples@example.com", "commit", "-qm", name)
        results = scratch / f"case{i}" / "results"
        for check, want in expected.items():
            run_from = unfrozen / "checks" if check == "trace" and checks == CHECKS else checks
            p = subprocess.run([str(run_from / f"{check}.sh"), "--project", str(proj), "--results", str(results)],
                               capture_output=True, text=True)
            got = EXIT.get(p.returncode, str(p.returncode))
            first = next((ln.strip() for ln in p.stdout.splitlines()[1:2]), "")
            try:
                reasons = json.loads((results / f"{check}.json").read_text())["reasons"]
            except (OSError, ValueError, KeyError):
                reasons = []
            if i == 0:
                baseline[check] = (got, set(reasons))
            if want in ("CAUGHT", "NOT CAUGHT"):
                base_verdict, base_reasons = baseline[check]
                new = [x for x in reasons if x not in base_reasons]
                caught = got == "FAIL" and bool(new)
                got = "CAUGHT" if caught else "NOT CAUGHT" if not new and got == base_verdict else got
                first = new[0] if new else first
            mark = "ok " if got == want else "BAD"
            bad += got != want
            why = re.sub(r"/\S+/", "", first)[:90]
            print(f"{mark} {name:42s} {check:7s} {got:10s} (expected {want}) {why}")
            if check == "build" and after:
                after[0](proj, results)
    total = sum(len(case[2]) for case in CASES)
    print(f"{total - bad} of {total} verdicts as expected")
    return 1 if bad else 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--twin"]:
        if len(args) < 4:
            raise SystemExit("usage: run-examples.sh --twin <release build> <candidate A> <candidate B> [<scratch>]")
        sys.exit(twin_main(pathlib.Path(args[4] if len(args) > 4 else "/tmp/rb1-twin-examples").resolve(), *args[1:4]))
    sys.exit(main(args[0] if args else "/tmp/rb1-check-examples"))
