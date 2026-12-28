#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Tests of the checks with small synthetic inputs: a passing and a failing example of each rule, the verdict rules
of checks/README.md, the limits against the knowledge, and the copies kept identical. Needs Python 3, git and PyYAML:

    python3 checks/test/test_checks.py

The checks' runs on the reference project, passing and with seeded faults, are in checks/examples/run-examples.sh,
which needs the build environment of reference-project/tools/Dockerfile.
"""

import hashlib
import importlib.util
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

CHECKS = pathlib.Path(__file__).resolve().parent.parent
SAMPLE = CHECKS.parent
sys.path.insert(0, str(CHECKS / "lib"))
import common as c  # noqa: E402
import check_build  # noqa: E402
import check_sbom  # noqa: E402
import check_size  # noqa: E402
import check_static  # noqa: E402
import check_trace  # noqa: E402
import check_unit  # noqa: E402

IN_VEHICLE = SAMPLE.parent / "in-vehicle-dev-server" / "checks" / "lib" / "common.py"


def flat(text):
    return " ".join(text.replace("`", "").replace("> ", "").split())


def sh(*cmd, cwd=None):
    p = subprocess.run([str(x) for x in cmd], cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def repo(path, files):
    """A git work tree with these files committed."""
    for name, text in files.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text)
    subprocess.run(["git", "init", "-q", path], check=True)
    subprocess.run(["git", "-C", path, "add", "-A"], check=True)
    subprocess.run(["git", "-C", path, "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "x"], check=True)
    return path


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="rb1-checks-test-")).resolve()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class Settings(unittest.TestCase):
    def test_limits_state_their_source(self):
        k = SAMPLE / "knowledge"
        docs = {"[TR": flat((k / "team-rules.md").read_text()),
                "[RB1-NOTES": flat((k / "rb1-robot-notes.md").read_text()),
                "[REQ-RB1-007": flat((k / "requirement.md").read_text()),
                "[VP": flat((SAMPLE / "twin" / "verification-plan.md").read_text())}
        data = json.loads((CHECKS / "limits.json").read_text())
        for key, entry in data.items():
            if key.startswith("_"):
                continue
            doc, _, text = entry["source"].partition("] ")
            where = next(v for prefix, v in docs.items() if doc.startswith(prefix))
            self.assertIn(flat(text), where, key)
        lim = c.limits()
        self.assertEqual(lim["flash_bytes"], 184 * 1024)
        self.assertEqual(lim["ram_bytes"], 64 * 1024)
        self.assertIn(" ".join(lim["controller_flags"]), docs["[TR"])
        self.assertIn(lim["hal_dirs"][0], docs["[TR"])

    def test_the_shared_part_is_the_in_vehicle_checks_own(self):
        """Both scenarios judge with the same verdict rules: the shared code is the in-vehicle one, line for line."""
        if not IN_VEHICLE.is_file():
            self.skipTest("the in-vehicle scenario is not in this checkout")

        def shared(path):
            """The code from the imports to the scenario's own part, without the constants that differ."""
            text = path.read_text()
            head = text[text.index("import argparse"):text.index("\n# ------")]
            return [ln for ln in head.splitlines() if not ln.startswith(("FINDING_ID", "SOURCE_SUFFIXES"))]

        self.assertEqual(shared(CHECKS / "lib" / "common.py"), shared(IN_VEHICLE))

    def test_the_analyser_settings_are_the_projects(self):
        self.assertEqual((CHECKS / "lib" / "clang-tidy.yaml").read_bytes(),
                         (SAMPLE / "reference-project" / ".clang-tidy").read_bytes())


class Verdicts(Tmp):
    def test_an_option_cannot_loosen_a_limit(self):
        for name in ("build", "static", "unit", "size", "trace", "sbom", "fidelity", "twin"):
            rc, out = sh(CHECKS / f"{name}.sh", "--results", self.tmp / "r", "--flash-bytes", "1000000")
            self.assertEqual(rc, 2, f"{name}: {out}")

    def test_a_dirty_tree_is_blocked(self):
        repo(self.tmp, {"a.c": "int x;\n"})
        (self.tmp / "a.c").write_text("int y;\n")
        for name in ("build", "static", "unit", "size", "trace", "sbom"):
            rc, out = sh(CHECKS / f"{name}.sh", "--project", self.tmp, "--results", self.tmp / "r")
            self.assertEqual(rc, 3, f"{name}: {out}")

    def test_a_project_in_a_subdirectory_is_blocked(self):
        repo(self.tmp, {"sub/a.c": "int x;\n"})
        self.assertIsNone(c.judged_project(self.tmp / "sub", False)[0])
        self.assertIsNotNone(c.judged_project(self.tmp, False)[0])
        rc, out = sh(CHECKS / "trace.sh", "--project", self.tmp / "sub", "--results", self.tmp / "r")
        self.assertEqual(rc, 3, out)
        self.assertIn("subdirectory", out)

    def test_the_twin_checks_are_blocked_without_a_twin(self):
        if (SAMPLE / "twin").is_dir():
            self.skipTest("the twin exists")
        for name in ("fidelity", "twin"):
            rc, out = sh(CHECKS / f"{name}.sh", "--results", self.tmp / "r")
            self.assertEqual(rc, 3, out)

    def test_the_twin_checks_are_blocked_without_their_inputs(self):
        """Outside the twin's environment, or in it without a firmware build, or with the requirement not frozen."""
        rc, out = sh(CHECKS / "fidelity.sh", "--run", self.tmp / "none", "--results", self.tmp / "r")
        self.assertEqual(rc, 3, out)
        rc, out = sh(CHECKS / "twin.sh", "--run", self.tmp / "none", "--results", self.tmp / "r")
        self.assertEqual(rc, 3, out)
        self.assertIsNone(c.facts()["PUSH-RATED"]["values"]["n_s"])
        self.assertTrue(any(x in out for x in ("needs the twin", "requirement not frozen")), out)

    def test_the_twin_check_is_blocked_on_push_tests_that_are_not_the_frozen_ones(self):
        """twin.sh is bound to the frozen push tests by their SHA-256 in limits.json, before it reads anything else, so
        a fidelity result under the twin version of edited push tests cannot make it judge them."""
        sample = self.tmp / "sample"
        for part in ("checks", "knowledge"):
            shutil.copytree(SAMPLE / part, sample / part, ignore=shutil.ignore_patterns("__pycache__"))
        rc, out = sh(sample / "checks" / "twin.sh", "--results", self.tmp / "r0")
        self.assertEqual(rc, 3, out)
        self.assertNotIn("not the frozen push tests", out)
        tests = sample / "knowledge" / "tests" / "push-tests.yaml"
        tests.write_text(tests.read_text().replace("fraction: 0.50}", "fraction: 0.40}", 1))
        rc, out = sh(sample / "checks" / "twin.sh", "--results", self.tmp / "r1")
        self.assertEqual(rc, 3, out)
        self.assertIn("not the frozen push tests", out)
        self.assertEqual(json.loads((self.tmp / "r1" / "twin.json").read_text())["inputs"]["push_tests"]["sha256"],
                         c.sha256(tests))


GOOD_FLAGS = ["-mcpu=cortex-m3", "-mthumb", "-Os", "-Wall", "-Wextra", "-Werror", "-ffunction-sections",
              "-fdata-sections", "-std=c11", "-c", "x.c"]


class Build(Tmp):
    def setUp(self):
        super().setUp()
        self.cc = self.tmp / "arm-none-eabi-gcc"
        self.cc.write_text("#!/bin/sh\n")
        self.cc.chmod(0o755)

    def problems(self, args, file="src/x.c"):
        entry = {"arguments": [str(self.cc)] + args, "file": str(self.tmp / file), "directory": str(self.tmp)}
        return check_build.controller_problems(entry, c.limits(), self.tmp, self.cc.resolve())

    def test_the_team_flags_pass(self):
        self.assertEqual(self.problems(GOOD_FLAGS), [])

    def test_a_flag_undone_later_or_missing_fails(self):
        p = self.problems(GOOD_FLAGS + ["-O0", "-Wno-error", "-marm"])
        self.assertTrue(any("-Os not in effect (-O0)" in x for x in p), p)
        self.assertTrue(any("missing -mthumb" in x for x in p), p)
        self.assertTrue(any("warnings switched off" in x for x in p), p)

    def test_flags_in_a_response_file_are_read(self):
        (self.tmp / "f.rsp").write_text("-O0 -Wno-error\n")
        p = self.problems(GOOD_FLAGS + ["@f.rsp"])
        self.assertTrue(any("-Os not in effect (-O0)" in x for x in p), p)

    def test_another_compiler_or_a_file_outside_the_tree_fails(self):
        entry = {"arguments": ["gcc"] + GOOD_FLAGS, "file": "/elsewhere/x.c", "directory": str(self.tmp)}
        p = check_build.controller_problems(entry, c.limits(), self.tmp, self.cc.resolve())
        self.assertTrue(any("compiled by gcc" in x for x in p), p)
        self.assertTrue(any("outside the committed tree" in x for x in p), p)

    def test_extensions_only_in_the_hal(self):
        gnu = [a if a != "-std=c11" else "-std=gnu11" for a in GOOD_FLAGS]
        self.assertEqual(self.problems(gnu, "src/hal/mps2_an385/startup.c"), [])
        self.assertTrue(self.problems(gnu, "src/controller.c"))
        self.assertTrue(self.problems([a for a in GOOD_FLAGS if a != "-std=c11"] + ["-ansi"]))

    def test_floating_point_and_dynamic_memory_are_seen(self):
        for s in ("__aeabi_fmul", "__aeabi_dadd", "__aeabi_i2f", "__addsf3", "__floatsidf", "__aeabi_cfcmpeq",
                  "__aeabi_h2f", "__gnu_f2h_ieee"):
            self.assertTrue(check_build.SOFT_FLOAT.match(s), s)
        for s in ("__aeabi_ldivmod", "__aeabi_uidiv", "__udivmoddi4", "fx_mul"):
            self.assertFalse(check_build.SOFT_FLOAT.match(s), s)
        self.assertIn("malloc", check_build.DYNAMIC)
        self.assertTrue(check_build.DYNAMIC_MEMBER.search("/x/libc_nano.a(libc_a-nano-mallocr.o)"))
        (self.tmp / "a.c").write_text("/* a float here is fine, 1.5 too */\nint x; // double too\n"
                                      "const char *s = \"float 2.5\";\nstatic double d;\n#define K 1.5f\n"
                                      "int y = 0x1e3;\n#define S 1e3\n")
        p = check_build.float_in_sources(self.tmp, [self.tmp / "a.c"])
        self.assertEqual([x.split(":")[1] for x in p], ["4", "5", "7"], p)

    def test_what_is_linked_was_compiled_through_the_database(self):
        entries = [{"file": "src/a.c", "output": "CMakeFiles/fw.dir/src/a.c.obj", "directory": str(self.tmp)}]
        tool = str(self.tmp / "tc")
        inputs = {"CMakeFiles/fw.dir/src/a.c.obj", f"{tool}/libgcc.a(_udivmoddi4.o)"}
        self.assertEqual(check_build.linked_problems(inputs, entries, self.tmp, {tool}), [])
        inputs |= {"CMakeFiles/x.dir/gen/b.c.obj", "/opt/other/libz.a(inflate.o)"}
        self.assertEqual(len(check_build.linked_problems(inputs, entries, self.tmp, {tool})), 2)


MAP = """Archive member included to satisfy reference by file (symbol)

Linker script and memory map

LOAD CMakeFiles/fw.dir/src/a.c.obj
.text           0x21010200     0x1800
 *(.isr_vector)
 .isr_vector    0x21010200       0xc0 CMakeFiles/fw.dir/src/startup.c.obj
 .text.fx_mul   0x210102c0       0x40 CMakeFiles/fw.dir/src/a.c.obj
 .text.empty    0x21010300        0x0 CMakeFiles/fw.dir/src/empty.c.obj
 .text.memcpy
                0x21010300       0xec /tc/libc_nano.a(libc_a-memcpy.o)
 *fill*         0x210103ec        0x4
 COMMON         0x20000000       0x10 CMakeFiles/fw.dir/src/b.c.obj
.comment        0x00000000       0x45
 .comment       0x00000000       0x45 /opt/other/libz.a(inflate.o)
.ARM.attributes
                0x00000000       0x2c
 .ARM.attributes
                0x00000000       0x2c /opt/other/libz.a(inflate.o)
"""

READELF = """
Program Headers:
  Type           Offset   VirtAddr   PhysAddr   FileSiz MemSiz  Flg Align
  LOAD           0x000200 0x21010200 0x21010200 0x01a00 0x01a00 R E 0x200
  LOAD           0x001c00 0x20000000 0x21011c00 0x00010 0x00010 RW  0x4
  LOAD           0x000000 0x20000010 0x20000010 0x00000 0x01100 RW  0x8
  LOAD           0x002000 0x20001110 0x20001110 0x00100 0x0db00 RW  0x8
"""


class LinkMap(unittest.TestCase):
    def test_only_inputs_with_bytes_in_the_image(self):
        self.assertEqual(c.map_inputs(MAP), {"CMakeFiles/fw.dir/src/startup.c.obj", "CMakeFiles/fw.dir/src/a.c.obj",
                                             "/tc/libc_nano.a(libc_a-memcpy.o)", "CMakeFiles/fw.dir/src/b.c.obj"})
        self.assertIsNone(c.map_inputs("no memory map here"))


class Size(unittest.TestCase):
    def test_flash_and_ram_from_the_segments(self):
        flash, ram, n = check_size.usage(READELF)
        self.assertEqual(n, 4)
        self.assertEqual(flash, 0x1a00 + 0x10 + 0x100)
        self.assertEqual(ram, 0x10 + 0x1100 + 0xdb00)  # a writable segment counts with its whole memory size
        self.assertEqual(check_size.usage("no segments")[2], 0)

    def test_the_limit_is_90_percent(self):
        lim = c.limits()
        self.assertEqual(lim["flash_bytes"] * lim["size_share_percent"] // 100, 169574)


class Static(Tmp):
    def test_a_suppression_needs_one_check_and_a_reason(self):
        (self.tmp / "src").mkdir()
        (self.tmp / "src" / "a.c").write_text(
            "int a; // cppcheck-suppress unusedVariable -- kept for the register map\n"
            "int b; // NOLINT(readability-magic-numbers): the CRC polynomial of the standard\n"
            "int c; // cppcheck-suppress unusedVariable\n"
            "int d; // NOLINT\n")
        (self.tmp / "src" / "a.h").write_text("int e; // NOLINTNEXTLINE\n")
        p = check_static.suppression_problems(self.tmp)
        self.assertEqual(sorted(x.split(":")[0] + ":" + x.split(":")[1] for x in p),
                         ["src/a.c:3", "src/a.c:4", "src/a.h:1"], p)

    def balance(self, files):
        tree = pathlib.Path(tempfile.mkdtemp(dir=self.tmp))
        for name, text in files.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(text)
        return check_static.balance_angle_problems(tree)

    GOOD = {
        "src/firmware.c": "/* tilt - 131072 here would be a balance angle; #define BALANCE_X 1 */\n"
                          "void f(fw_t *fw) {\n"
                          "    const q16_t tilt = fw->est.tilt;\n"
                          "    if (abs_q16(tilt - fw->cal.balance_angle) < UPRIGHT_Q16) { fw->n++; }\n"
                          "    if (tilt >= STAND_MIN_Q16 && tilt <= STAND_MAX_Q16) { fw->tilt_ticks += 1; }\n"
                          "    const controller_input_t in = {\n        .balance_angle =\n"
                          "            fw->cal.balance_angle,\n    };\n"
                          "    const q16_t balance_angle = fw->cal.balance_angle;\n"
                          "    if (tilt < fw->cal.balance_angle + UPRIGHT_Q16 && tilt - STAND_MIN_Q16 >= 0) { }\n"
                          "    e->tilt += FX_MUL(e->rate, DT_Q16);\n    e->tilt_hist[(e->tilt_idx + 1) % 8] = 0;\n"
                          "    e->tilt += (accel_tilt - e->tilt) / ACCEL_BLEND_CYCLES;\n"
                          "    t.tilt_centideg = to_i16((int64_t)fw->est.tilt * 100 / Q16_ONE);\n}\n",
        "src/calibration.c": "void p(rb1_cal_t *out) { out->balance_angle = (q16_t)get_u32(rec + 20); }\n",
        "src/kat.c": "#define CAL_BALANCE_Q16 112640 /* 1.71875 deg */\n"
                     "static const rb1_cal_t kat_cal = {{17, -5, -23}, {3, -11, 7}, CAL_BALANCE_Q16};\n"
                     "void k(void) { const controller_input_t in = {.balance_angle = kat_cal.balance_angle}; }\n",
        "src/limits.h": "#define BALANCE_LOOP_HZ 200 /* LOOP-PERIOD */\n#define K_TILT_GAIN GAIN(-31391, 1)\n",
        "src/fixed.c": "static const int32_t atan_table[2] = {117304, 58666};\n"
                       "q16_t a(void) { int32_t angle = 0; angle += DEG_FULL_TURN; return angle; }\n",
        "tests/test_x.c": "#define BALANCE_Q16 131072\nq16_t t(q16_t tilt) { return tilt - BALANCE_Q16; }\n",
    }

    def test_the_balance_angle_comes_only_from_the_calibration_record(self):
        """No balance angle of its own in the controller's source (CAL-DATA)."""
        self.assertEqual(self.balance(self.GOOD), [])
        self.assertEqual(check_static.balance_angle_problems(SAMPLE / "reference-project"), [])
        bad = {
            "#define BALANCE_ANGLE_Q16 131072 /* design choice */\n": "BALANCE_ANGLE_Q16 is a balance angle",
            "static const q16_t tilt_zero = 131072;\n": "tilt_zero = 131072 is a balance angle",
            "void f(void) { const q16_t balance_q16 = 131072; }\n": "balance_q16 = 131072 is a balance angle",
            "enum { BAL_ANGLE_Q16 = 131072 };\n": "BAL_ANGLE_Q16 = 131072 is a balance angle",
            "q16_t e(const est_t *est) { return est->tilt + -131072; }\n": "an offset on the tilt",
            "q16_t e(const in_t *in) { return in->balance_angle != 0 ? in->balance_angle : NOMINAL_Q16; }\n":
                "a fixed angle in place of the calibrated one",
            "q16_t e(q16_t accel_tilt) { return accel_tilt - 131072; }\n": "an offset on the tilt",
            "q16_t e(const est_t *est) { return est->tilt - UPRIGHT_LEAN_Q16; }\n": "an offset on the tilt",
            "q16_t e(const est_t *est) { return (q16_t)131072 + est->tilt; }\n": "an offset on the tilt",
            "void s(fw_t *fw) { fw->cal.balance_angle = 131072; }\n": "balance_angle = 131072",
            "void s(fw_t *fw) { in_t in = {.balance_angle = UPRIGHT_Q16}; }\n": "balance_angle = UPRIGHT_Q16",
            "void s(fw_t *fw) { in.balance_angle = in.target_speed; }\n": "balance_angle = in.target_speed",
            "static const rb1_cal_t fixed = {{0, 0, 0}, {0, 0, 0}, 131072};\n": "a calibration record written",
        }
        for i, (code, why) in enumerate(bad.items()):
            p = self.balance({**self.GOOD, f"src/bad{i}.c": code})
            self.assertEqual(len(p), 1, (code, p))
            self.assertIn(why, p[0])
            self.assertTrue(p[0].startswith(f"src/bad{i}.c:1: the balance angle comes only from the calibration"))
        p = self.balance({**self.GOOD, "src/bad.c": "void s(fw_t *fw) { fw->cal.balance_angle += 100; }\n"})
        self.assertEqual(len(p), 2, p)  # an offset, and not taken from the record
        p = self.balance({**self.GOOD, "src/calibration.c": "void p(rb1_cal_t *out) { out->balance_angle = "
                                                            "(q16_t)get_u32(rec + 20) + 6554; }\n"})
        self.assertEqual(len(p), 1, p)  # the parser reads the record, nothing else

    def test_a_name_defined_from_a_literal_is_a_constant_and_a_copy_of_the_tilt_is_a_tilt(self):
        """A lower-case constant (#define, enum, const, static) taken from the tilt, and a constant taken from a
        local copy of the tilt, are offsets on the tilt; a counter or a PWM setting named trim is not a balance
        angle."""
        bad = {
            "static const q16_t k_lean = 131072;\nq16_t e(q16_t tilt) { return tilt - k_lean; }\n": "tilt - k_lean",
            "q16_t e(const est_t *est) { const q16_t lean = 131072; return est->tilt - lean; }\n": "tilt - lean",
            "#define k_lean (131072)\nq16_t e(q16_t tilt) { return k_lean + tilt; }\n": "k_lean + tilt",
            "enum { k_lean = 0x1B333, k_next };\nq16_t e(const est_t *e) { return e->tilt - k_lean; }\n":
                "tilt - k_lean",
            "q16_t e(const est_t *est) { const q16_t theta = est->tilt; return theta - 131072; }\n":
                "theta - 131072",
            "static const q16_t nominal = 131072;\n"
            "q16_t e(const in_t *in) { return in->balance_angle != 0 ? in->balance_angle : nominal; }\n":
                "a fixed angle in place of the calibrated one",
            "static const q16_t k_a = 1, k_lean = 131072;\nq16_t e(q16_t tilt) { return tilt - k_lean; }\n":
                "tilt - k_lean",
            "int32_t e(const est_t *est) { const int32_t x = (int32_t)est->tilt; return x - 131072; }\n": "x - 131072",
            "q16_t e(const est_t *est) { q16_t x = est->tilt; q16_t y = x; return y - 131072; }\n": "y - 131072",
            "static q16_t lean = 131072;\nq16_t e(q16_t tilt) { return tilt - lean; }\n": "tilt - lean",
        }
        for i, (code, why) in enumerate(bad.items()):
            p = self.balance({**self.GOOD, f"src/bad{i}.c": code})
            self.assertEqual(len(p), 1, (code, p))
            self.assertIn(why, p[0])
        p = self.balance({**self.GOOD, "src/lean.h": "static const q16_t k_lean = 131072;\n",
                          "src/bad.c": "q16_t e(q16_t tilt) { return tilt - k_lean; }\n"})
        self.assertEqual(len(p), 1, p)  # defined in a header, used in a .c file
        good = ("static int trim_count = 0;\nstatic const uint16_t pwm_trim_us = 5;\n"
                "static const q16_t k_zero = 0;\nq16_t e(q16_t tilt) { return tilt - k_zero; }\n"
                "static const q16_t k_window = 65536;\nint w(q16_t tilt) { return tilt - k_window > 0; }\n"
                "static q16_t lean;\nq16_t v(q16_t tilt) { return tilt - lean; }\n"
                # a copy of the tilt counts in its own function only, and a copy of a counter is a counter
                "void c(const est_t *e) { q16_t x = e->tilt; (void)x; }\nint d(int x) { return x + 1; }\n"
                "uint32_t n(fw_t *fw) { uint32_t k = fw->tilt_ticks; return k + 1; }\n"
                # a static that is written again is a variable
                "static q16_t s_lp = 1;\nq16_t l(q16_t tilt) { s_lp += tilt / 8; return (tilt - s_lp) >> 3; }\n")
        self.assertEqual(self.balance({**self.GOOD, "src/good.c": good}), [])


class Unit(unittest.TestCase):
    PASSING = "/w/tests/t.c:10:test_a:PASS\n/w/tests/t.c:11:test_b:PASS\n-----\n2 Tests 0 Failures 0 Ignored\nOK\n"

    def test_a_passing_binary(self):
        self.assertEqual(check_unit.judge_binary("t", 0, self.PASSING)[0], [])

    def test_failed_ignored_missing_and_sanitizer_reports_fail(self):
        failing = "/w/t.c:10:test_a:FAIL: Expected 1 Was 2\n1 Tests 1 Failures 0 Ignored\n"
        self.assertTrue(check_unit.judge_binary("t", 1, failing)[0])
        ignored = "/w/t.c:10:test_a:IGNORE\n1 Tests 0 Failures 1 Ignored\n"
        self.assertTrue(check_unit.judge_binary("t", 0, ignored)[0])
        self.assertTrue(check_unit.judge_binary("t", 0, "nothing\n")[0])
        ubsan = self.PASSING + "/w/src/fixed.c:31:14: runtime error: signed integer overflow\n"
        self.assertTrue(check_unit.judge_binary("t", 0, ubsan)[0])
        truncated = "/w/tests/t.c:10:test_a:PASS\n"
        self.assertTrue(check_unit.judge_binary("t", 0, truncated)[0])

    def test_every_linked_object_has_the_sanitizers(self):
        want = "address,undefined"
        good = {"arguments": ["cc", f"-fsanitize={want}", "-c", "x.c"], "file": "/t/tests/x.c"}
        undone = {"arguments": ["cc", f"-fsanitize={want}", "-fno-sanitize=undefined", "-c", "x.c"],
                  "file": "/t/src/x.c"}
        plain = {"arguments": ["cc", "-c", "x.c"], "file": "/t/src/x.c"}
        by_output = {"/b/good.o": good, "/b/undone.o": undone, "/b/plain.o": plain}
        self.assertEqual(check_unit.linked_object_problems("t", ["/b/good.o"], by_output, want), [])
        p = check_unit.linked_object_problems("t", ["/b/undone.o", "/b/plain.o", "/b/unknown.o"], by_output, want)
        self.assertEqual(len(p), 3, p)


class Trace(Tmp):
    facts = {"GUARD-SPEED": {"values": {"m_s": 0.8}}, "PUSH-RATED": {"values": {"n_s": None, "range": [0.35, 0.6]}},
             "TELEMETRY": {"values": {"period_ms": 20}}}

    def test_acceptance_criteria_cite_existing_facts(self):
        self.assertEqual(check_trace.requirement_problems("| AC-1 | x | `GUARD-SPEED` |\n", self.facts), [])
        self.assertTrue(check_trace.requirement_problems("| AC-1 | x | none |\n", self.facts))
        self.assertTrue(check_trace.requirement_problems("| AC-1 | x | `NO-SUCH` |\n", self.facts))

    def test_push_tests_refer_to_facts_and_hold_no_numbers_of_their_own(self):
        ok = ("fall: {fact: GUARD-SPEED}\nstable: {fact: GUARD-SPEED}\npush_point: {fact: GUARD-SPEED}\n"
              "battery: {fact: GUARD-SPEED}\npass:\n  max_travel_m: {fact: GUARD-SPEED}\n")
        self.assertEqual(check_trace.push_test_problems(ok, self.facts), [])
        bad = ok.replace("  max_travel_m: {fact: GUARD-SPEED}", "  max_travel_m: 0.50")
        self.assertTrue(check_trace.push_test_problems(bad, self.facts))
        self.assertTrue(check_trace.push_test_problems(ok.replace("battery: {fact: GUARD-SPEED}\n", ""), self.facts))

    def test_limits_name_a_fact_or_a_design_choice(self):
        good = ("#ifndef RB1_LIMITS_H\n#define RB1_LIMITS_H\n"
                "#define GUARD_SPEED_Q16 52429 /* GUARD-SPEED: 0.80 m/s */\n"
                "#define TELE 4 // TELEMETRY: 20 ms\n"
                "#define HOLD 40 /* design choice: 0.2 s */\n"
                "/* GUARD-SPEED, as a gain. */\n#define G GAIN(1, 2)\n#define G2 GAIN(3, 4)\n")
        self.assertEqual(check_trace.limits_problems(good, self.facts)[0], [])
        bad = ("#define X 12 /* a number */\n#define Y 3 /* NO-SUCH */\n#define Z 65536U // a redesign later\n"
               "#define W ((int32_t)5)\n")
        p, n = check_trace.limits_problems(bad, self.facts)
        self.assertEqual(n, 4)
        self.assertEqual(len(p), 5, p)

    def test_the_twins_model_and_harness_cite_fact_entries_that_exist(self):
        """The twin's layout (build plan item 3): model/rb1.xml names its facts in comments, the harness reads them."""
        twin = self.tmp / "twin"
        self.assertEqual(check_trace.twin_parameter_problems(twin, self.facts),
                         ([], "no twin in this release (build plan item 3)"))
        (twin / "model").mkdir(parents=True)
        (twin / "harness").mkdir()
        (twin / "model" / "rb1.xml").write_text("<!-- MIT-0, RB-1, [RB1-NOTES p.2], SHA-256 -->\n"
                                                "<!-- GUARD-SPEED 0.80 m/s --><x/>\n")
        (twin / "harness" / "plant.py").write_text('v = facts["GUARD-SPEED"]["m_s"]\nt = facts["TELEMETRY"]\n')
        self.assertEqual(check_trace.twin_parameter_problems(twin, self.facts),
                         ([], "checked: 3 citations in 2 files"))
        (twin / "model" / "rb1.xml").write_text("<!-- WHEEL-RADUIS 0.040 m --><x/>\n")
        (twin / "harness" / "plant.py").write_text('r = facts["NO-SUCH"]\n')
        self.assertEqual(check_trace.twin_parameter_problems(twin, self.facts)[0],
                         ["twin/model/rb1.xml cites WHEEL-RADUIS, which is not a fact entry",
                          "twin/harness/plant.py cites NO-SUCH, which is not a fact entry"])
        (twin / "model" / "rb1.xml").unlink()
        self.assertIn("no model", check_trace.twin_parameter_problems(twin, self.facts)[0][0])

    def test_hazards_name_an_existing_check_or_a_gate(self):
        ok = ("| HL-1 | x | S2 | L2 | m | `checks/trace.sh`; the flash gate |\n"
              "| HL-2 | x | S2 | L2 | m | The flash gate refuses |\n")
        self.assertEqual(check_trace.hazard_problems(ok, CHECKS)[0], [])
        bad = "| HL-1 | x | S2 | L2 | m | `checks/nosuch.sh` |\n| HL-2 | x | S2 | L2 | m | someone looks |\n"
        self.assertEqual(len(check_trace.hazard_problems(bad, CHECKS)[0]), 2)

    def test_not_frozen_or_still_open_is_blocked_and_a_changed_file_fails(self):
        k = self.tmp / "knowledge"
        k.mkdir()
        (k / "requirement.md").write_text("r\n")
        record = self.tmp / "frozen.json"
        blocked, failed = check_trace.frozen_problems(k, record, ["requirement.md"], {})
        self.assertTrue(blocked and not failed)
        record.write_text(json.dumps({"status": "frozen", "approved": {"by": "p", "at": "t"},
                                      "files": {"requirement.md": c.sha256(k / "requirement.md")}}))
        self.assertEqual(check_trace.frozen_problems(k, record, ["requirement.md"], {}), ([], []))
        self.assertTrue(check_trace.frozen_problems(k, record, ["requirement.md"], self.facts)[0])  # a null value
        (k / "requirement.md").write_text("the travel limit, to be confirmed\n")
        blocked, failed = check_trace.frozen_problems(k, record, ["requirement.md"], {})
        self.assertTrue(blocked and failed)

    def test_the_freeze_covers_every_file_under_the_facts_and_tests_folders(self):
        """After the freeze, a file added, removed or changed under knowledge/facts/ or knowledge/tests/ fails, also
        one the record of limits.json's list alone does not name; a listed file not recorded leaves it blocked."""
        k = self.tmp / "knowledge"
        for name in ("requirement.md", "team-rules.md", "facts/rules.yaml", "tests/push-tests.yaml"):
            (k / name).parent.mkdir(parents=True, exist_ok=True)
            (k / name).write_text(f"{name}\n")
        record = self.tmp / "frozen.json"

        def freeze(names):
            record.write_text(json.dumps({"status": "frozen", "approved": {"by": "p", "at": "t"},
                                          "files": {n: c.sha256(k / n) for n in names}}))

        def judge():
            return check_trace.frozen_problems(k, record, ["requirement.md"], {}, ["facts/", "tests/"])

        frozen = ["requirement.md", "facts/rules.yaml", "tests/push-tests.yaml"]
        freeze(frozen)
        self.assertEqual(judge(), ([], []))
        for added in ("facts/site.yaml", "facts/.site.yaml", "tests/more/t.yaml", "facts/rules.yml"):
            (k / added).parent.mkdir(parents=True, exist_ok=True)
            (k / added).write_text("facts: []\n")
            blocked, failed = judge()
            self.assertEqual(len(failed), 1, (added, failed))
            self.assertIn(f"{added} is not in checks/frozen.json", failed[0])
            (k / added).unlink()
        (k / "facts" / "link.yaml").symlink_to(k / "facts" / "rules.yaml")
        self.assertEqual(len(judge()[1]), 1)
        (k / "facts" / "link.yaml").unlink()
        (k / "tests" / "push-tests.yaml").unlink()
        failed = judge()[1]
        self.assertEqual(len(failed), 1, failed)
        self.assertIn("tests/push-tests.yaml was frozen and is no longer there", failed[0])
        (k / "tests" / "push-tests.yaml").write_text("changed\n")
        self.assertIn("tests/push-tests.yaml changed after it was frozen", judge()[1][0])
        (k / "tests" / "push-tests.yaml").write_text("tests/push-tests.yaml\n")
        freeze(["requirement.md", "facts/rules.yaml"])  # a record of the listed files only
        self.assertIn("tests/push-tests.yaml is not in checks/frozen.json", judge()[1][0])
        freeze(["facts/rules.yaml", "tests/push-tests.yaml"])
        self.assertEqual(judge(), (["checks/frozen.json does not record requirement.md"], []))
        freeze(frozen + ["team-rules.md"])
        self.assertEqual(judge(), (["checks/frozen.json records team-rules.md, which is not a frozen file "
                                    "(limits.json)"], []))
        (k / "facts" / ".DS_Store").write_text("Finder\n")  # not frozen
        self.assertEqual(judge(), (["checks/frozen.json records team-rules.md, which is not a frozen file "
                                    "(limits.json)"], []))
        for bad in ('{"status": "pending", "files": {}}', "[]", "not json", '{"status": "frozen", "files": []}'):
            record.write_text(bad)  # not an approved freeze: blocked, and no file is "added after the freeze"
            self.assertEqual(judge(), (["checks/frozen.json is not an approved freeze (status frozen, approved by "
                                        "and at, files)"], []), bad)
        lim = c.limits()
        self.assertEqual(lim["frozen_folders"], ["facts/", "tests/"])
        self.assertEqual(check_trace.frozen_names(SAMPLE / "knowledge", lim["frozen_files"], lim["frozen_folders"]),
                         ["facts/parameters.yaml", "facts/rules.yaml", "requirement.md", "tests/drive-tests.yaml",
                          "tests/push-tests.yaml"])

    def test_a_fact_defined_twice_fails(self):
        facts = self.tmp / "facts"
        facts.mkdir()
        (facts / "rules.yaml").write_text("facts:\n- id: TRAVEL-LIMIT\n  values: {m: 0.15}\n")
        self.assertEqual(check_trace.duplicate_fact_problems(facts), [])
        (facts / "site.yaml").write_text("facts:\n- id: TRAVEL-LIMIT\n  values: {m: 0.30}\n")
        self.assertEqual(check_trace.duplicate_fact_problems(facts),
                         ["fact TRAVEL-LIMIT is defined 2 times (facts/rules.yaml, facts/site.yaml); each fact has "
                          "one entry"])
        self.assertEqual(check_trace.duplicate_fact_problems(SAMPLE / "knowledge" / "facts"), [])

    def test_the_drive_tests_refer_to_facts(self):
        text = (SAMPLE / "knowledge" / "tests" / "drive-tests.yaml").read_text()
        judge = lambda x: check_trace.push_test_problems(x, c.facts(), "drive-tests.yaml",  # noqa: E731
                                                         check_trace.DRIVE_TEST_REFS)
        self.assertEqual(judge(text), [])
        p = judge(text.replace("max_tilt_deg: {fact: DRIVE-TILT}", "max_tilt_deg: 20"))
        self.assertEqual(len(p), 1, p)
        self.assertIn("tests/drive-tests.yaml pass.max_tilt_deg: must be a {fact: …} reference", p[0])


class Fall(Tmp):
    """"Fall" means the same in the requirement, the push and drive tests, the firmware and the twin."""
    facts = {"FALL-DEF": {"values": {"deg": 45, "hold_s": 0.3}}, "FALL-STOP": {"values": {"deg": 60, "hold_s": 0.3}},
             "LOOP-PERIOD": {"values": {"ms": 5}}, "PUSH-RATED": {"values": {"n_s": None}}}
    REQ = ("| AC-1 | For every push, the robot does not fall | `PUSH-RATED`, `FALL-DEF` |\n"
           "| AC-2 | The travel stays within 0.15 m | `PUSH-RATED` |\n"
           "| AC-6 | The fall stop of `[RB1-NOTES p.4 §3.4]` is unchanged | `FALL-STOP` |\n\n"
           "## What \"fall\" means here\n\nFor this requirement a fall is a tilt beyond 45° held for 0.3 s\n"
           "(`FALL-DEF`). This is stricter than the firmware's fall stop (60° for 300 ms, `FALL-STOP`), which this\n"
           "change does not alter. Every test judges falls by this definition.\n")
    TESTS = "fall: {fact: FALL-DEF}\npass:\n  no_fall: {fact: FALL-DEF}\n"
    LIMITS = ("#define LOOP_HZ 200 /* LOOP-PERIOD */\n/* --- Fall stop [RB1-NOTES p.4 §3.4] --- */\n"
              "#define FALL_STOP_Q16 3932160        /* FALL-STOP: 60 deg */\n"
              "#define FALL_STOP_TICKS 60           /* FALL-STOP: held 0.3 s, 60 cycles */\n")
    PUSH = ('def judge(tests, tilt, fall_ticks, dt):\n    fall = tests["fall"]  # 45 deg > the 60 deg of the firmware\n'
            '    fall_ticks = fall_ticks + 1 if abs(tilt) > fall["deg"] else 0\n'
            '    if out.mode == MODE_FALLEN:\n        return round(fall_ticks * dt, 3)\n')
    README = "| AC-1 | the body's true tilt is never beyond 45° for 0.3 s (FALL-DEF) | the model |\n"

    def judge(self, req=REQ, tests=TESTS, limits=LIMITS, twin=None):
        return check_trace.fall_problems(req, tests, limits, self.facts, twin)[0]

    def twin(self, push=PUSH, readme=README):
        (self.tmp / "twin" / "harness").mkdir(parents=True, exist_ok=True)
        (self.tmp / "twin" / "harness" / "push.py").write_text(push)
        (self.tmp / "twin" / "README.md").write_text(readme)
        return self.tmp / "twin"

    def test_one_fall_everywhere_passes(self):
        self.assertEqual(self.judge(), [])
        self.assertEqual(self.judge(twin=self.twin()), [])
        problems, details = check_trace.fall_problems(self.REQ, self.TESTS, self.LIMITS, self.facts, self.tmp / "no")
        self.assertEqual(problems, [])
        self.assertIn("no twin/", details["twin"])  # no twin yet (build plan item 3): a note, not a reason
        grouped = self.LIMITS.replace("        /* FALL-STOP: 60 deg */", "").replace(
            "           /* FALL-STOP: held 0.3 s, 60 cycles */", "").replace(
            "--- Fall stop [RB1-NOTES p.4 §3.4] ---", "Fall stop (FALL-STOP): 60 deg held 0.3 s")
        self.assertEqual(self.judge(limits=grouped), [])

    def test_the_knowledge_and_the_reference_project_pass(self):
        k = SAMPLE / "knowledge"
        problems, details = check_trace.fall_problems(
            (k / "requirement.md").read_text(), (k / "tests" / "push-tests.yaml").read_text(),
            (SAMPLE / "reference-project" / "src" / "limits.h").read_text(), c.facts(), SAMPLE / "twin")
        self.assertEqual(problems, [])
        self.assertEqual((details["requirement"], details["firmware"]), ("FALL-DEF", ["FALL-STOP"]))

    def test_the_requirement_states_and_cites_one_fall(self):
        for old, new, why in [
                ("beyond 45° held", "beyond 60° held", "60° with FALL-DEF, which says 45°"),
                ("60° for 300 ms", "60° for 500 ms", "500 ms with FALL-STOP, which says 0.3 s"),
                ("held for 0.3 s\n(`FALL-DEF`)", "held for 0.3 s", "without citing a fall fact"),
                ("`PUSH-RATED`, `FALL-DEF` |", "`PUSH-RATED` |", "AC-1 judges a fall and cites no fall fact"),
                ("is unchanged | `FALL-STOP`", "is unchanged | `PUSH-RATED`", "about the fall stop and cites no"),
                ("| AC-2 | The travel stays within 0.15 m | `PUSH-RATED` |",
                 "| AC-2 | It does not fall in a drive | `FALL-STOP` |", "by more than one fact")]:
            p = self.judge(req=self.REQ.replace(old, new))
            self.assertTrue(p and any(why in x for x in p), (new, p))

    def test_numbers_of_other_facts_are_theirs(self):
        """In a criterion that cites other facts too, a number one of them states is theirs (AC-8: DRIVE-TILT's
        15°, DRIVE-PROFILE's 6 s); every other angle and hold is the fall fact's."""
        facts = dict(self.facts, **{"DRIVE-TILT": {"values": {"deg": 15}},
                                    "DRIVE-PROFILE": {"values": {"ramp_m_s2": 2, "hold_s": 6}}})
        req = self.REQ + ("| AC-8 | Driving 6 s, it does not fall and its tilt stays within 15° | `DRIVE-TILT`, "
                          "`DRIVE-PROFILE`, `FALL-DEF` |\n")
        self.assertEqual(check_trace.fall_problems(req, self.TESTS, self.LIMITS, facts)[0], [])
        req = self.REQ + "| AC-8 | Driving, it does not fall beyond 15° | `FALL-DEF` |\n"
        self.assertTrue(check_trace.fall_problems(req, self.TESTS, self.LIMITS, facts)[0])

    def test_a_tolerance_round_another_fact_is_not_a_fall_value(self):
        """A guard band written after a fall fact ("within 0.25 s of STABLE-DEF's 2.0 s") is STABLE-DEF's."""
        facts = dict(self.facts, **{"STABLE-DEF": {"values": {"deg": 5, "hold_s": 2.0}}})
        band = ("AC-1 when the recorded peak tilt is within 10 % of FALL-DEF's 45°, AC-5 when the recorded time to "
                "recover is within 0.25 s of STABLE-DEF's 2.0 s.\n")
        self.assertEqual(check_trace.fall_problems(self.REQ + "\n" + band, self.TESTS, self.LIMITS, facts)[0], [])
        for bad in [band.replace("of STABLE-DEF's 2.0 s", "of FALL-DEF's 0.3 s"),  # a tolerance round the fall itself
                    band.replace("is within 0.25 s of", "is held 0.25 s of"),  # no "within"
                    band.replace("of STABLE-DEF's 2.0 s", "of STABLE-DEF's 3.0 s"),  # not the fact's own value
                    band.replace("of STABLE-DEF's 2.0 s", "of STABLE-DEF's 2.0°"),  # another kind of unit
                    band.replace("of STABLE-DEF's 2.0 s", "of STABLE-DEF's hold")]:  # no value named
            p = check_trace.fall_problems(self.REQ + "\n" + bad, self.TESTS, self.LIMITS, facts)[0]
            self.assertTrue(any("0.25 s with FALL-DEF, which says 0.3 s" in x for x in p), (bad, p))
        wider = "A fall (FALL-DEF) is a tilt not within 60° of STABLE-DEF's 5°.\n"  # wider than what it surrounds
        p = check_trace.fall_problems(self.REQ + "\n" + wider, self.TESTS, self.LIMITS, facts)[0]
        self.assertTrue(any("60° with FALL-DEF" in x for x in p), p)

    def test_a_fall_restated_in_a_criterion_that_cites_other_facts_too_is_compared(self):
        """AC-1 cites PUSH-RATED and FALL-DEF: an angle or a hold written into it is still FALL-DEF's."""
        facts = dict(self.facts, **{"DRIVE-TILT": {"values": {"deg": 15}}})
        for new, why in [("does not fall (tilt beyond 60° for 0.3 s)", "60° with FALL-DEF, which says 45°"),
                         ("does not fall (tilt beyond 45° for 500 ms)", "500 ms with FALL-DEF, which says 0.3 s")]:
            p = check_trace.fall_problems(self.REQ.replace("does not fall", new, 1), self.TESTS, self.LIMITS, facts)[0]
            self.assertTrue(p and any(why in x for x in p), (new, p))
        same = self.REQ.replace("does not fall", "does not fall (tilt beyond 45° for 0.3 s)", 1)
        self.assertEqual(check_trace.fall_problems(same, self.TESTS, self.LIMITS, facts)[0], [])
        req = self.REQ + ("| AC-8 | Driving, it does not fall (beyond 50°) and its tilt stays within 15° | "
                          "`DRIVE-TILT`, `FALL-DEF` |\n")
        p = check_trace.fall_problems(req, self.TESTS, self.LIMITS, facts)[0]
        self.assertEqual(len(p), 1, p)
        self.assertIn("50° with FALL-DEF, which says 45°", p[0])

    def test_the_drive_tests_judge_by_the_requirements_fall(self):
        drive = "fall: {fact: FALL-DEF}\npass:\n  no_fall: {fact: FALL-DEF}\n"
        self.assertEqual(check_trace.fall_problems(self.REQ, self.TESTS, self.LIMITS, self.facts, None, drive)[0],
                         [])
        p = check_trace.fall_problems(self.REQ, self.TESTS, self.LIMITS, self.facts, None,
                                      drive.replace("no_fall: {fact: FALL-DEF}", "no_fall: {fact: FALL-STOP}"))[0]
        self.assertEqual(p, ["tests/drive-tests.yaml pass.no_fall cites FALL-STOP; the requirement judges a fall by "
                             "FALL-DEF"])
        p = check_trace.fall_problems(self.REQ, self.TESTS, self.LIMITS, self.facts, None,
                                      drive.replace("  no_fall: {fact: FALL-DEF}\n", "  max_tilt_deg: 15\n"))[0]
        self.assertEqual(p, ["tests/drive-tests.yaml has no pass.no_fall; it judges a fall by the requirement's fall "
                             "fact"])
        p = check_trace.fall_problems(self.REQ, self.TESTS.replace("fall: {fact: FALL-DEF}\n", "", 1), self.LIMITS,
                                      self.facts)[0]
        self.assertEqual(p, ["tests/push-tests.yaml has no fall; it judges a fall by the requirement's fall fact"])

    def test_the_push_tests_judge_by_the_requirements_fall(self):
        p = self.judge(tests=self.TESTS.replace("fall: {fact: FALL-DEF}\n", "fall: {fact: FALL-STOP}\n", 1))
        self.assertEqual(p, ["tests/push-tests.yaml fall cites FALL-STOP; the requirement judges a fall by FALL-DEF"])
        p = self.judge(req=self.REQ.replace("`PUSH-RATED`, `FALL-DEF`", "`PUSH-RATED`, `FALL-STOP`"))
        self.assertEqual(len(p), 2, p)  # fall and pass.no_fall now disagree with the requirement

    def test_the_firmwares_fall_stop_is_its_fact(self):
        for old, new, why in [
                ("FALL_STOP_Q16 3932160", "FALL_STOP_Q16 2949120", "FALL_STOP_Q16 is 2949120, but FALL-STOP gives "
                                                                    "3932160"),
                ("FALL_STOP_TICKS 60", "FALL_STOP_TICKS 100", "FALL_STOP_TICKS is 100, but FALL-STOP gives 60"),
                ("3932160        /* FALL-STOP: 60 deg", "2949120        /* FALL-DEF: 45 deg",
                 "the fall stop cites FALL-DEF, FALL-STOP; the requirement's fall-stop criterion cites FALL-STOP"),
                ("FALL_STOP_TICKS 60 ", "FALL_STOP_HOLD 60 ", "cannot compare it"),
                ("FALL_STOP_Q16 3932160", "FALL_STOP_Q16 (60 * Q16_ONE)", "cannot compare it"),
                ("#define FALL_STOP_TICKS 60           /* FALL-STOP: held 0.3 s, 60 cycles */\n", "",
                 "needs an angle and a hold")]:
            p = self.judge(limits=self.LIMITS.replace(old, new))
            self.assertTrue(p and any(why in x for x in p), (new, p))
        self.assertEqual(self.judge(limits=self.LIMITS.replace("3932160 ", "(3932160) ")), [])

    def test_the_twin_judges_by_the_push_tests_fall(self):
        p = self.judge(twin=self.twin(push=self.PUSH.replace('fall["deg"]', "60")))
        self.assertEqual(p, ["twin/harness/push.py:3: a number of the twin's own (60) where it judges a tilt or a "
                             "fall; the twin judges a fall by the push tests' fall entry"])
        judged = 'abs(tilt) > fall["deg"]'
        line3 = '    fall_ticks = fall_ticks + 1 if abs(tilt) > fall["deg"] else 0\n'
        for edits in [[(judged, 'abs(tilt) > max(fall["deg"], 60)')],
                      [('fall = tests["fall"]', 'fall = tests["fall"]\n    n_fall = round(0.5 / dt)')],
                      [('def judge(', 'FALL_DEG = 60.0\n\n\ndef judge(')],
                      # a tilt by another name, in radians
                      [(line3, '    if abs(pitch) > 0.785:\n        fall_ticks = fall_ticks + 1\n')],
                      [(line3, '    if abs(d.qpos[4]) > 0.785:\n        fall_ticks = fall_ticks + 1\n')],
                      # a limit of its own in a variable
                      [('    fall = tests["fall"]', '    lim = 60.0\n    fall = tests["fall"]'),
                       (judged, "abs(tilt) > lim")],
                      [('def judge(', 'LIM = -60.0\n\n\ndef judge('), (judged, "-tilt < LIM")],
                      [('def judge(', 'lim: float = (60.0)\n\n\ndef judge('), (judged, "(abs(tilt) > lim)")],
                      [(line3, '    if abs(pitch) > -(0.785):\n        fall_ticks = fall_ticks + 1\n')]]:
            push = self.PUSH
            for old, new in edits:
                self.assertIn(old, push)
                push = push.replace(old, new)
            p = self.judge(twin=self.twin(push=push))
            self.assertEqual(len(p), 1, (edits, p))
        self.assertEqual(check_trace.twin_own_numbers('MODE_IDLE, MODE_FALLEN = range(5)\n"""a fall at 60 deg"""\n'
                                                      'res["fall_t_s"] = round(t, 3)\n'), [])
        p = self.judge(twin=self.twin(push=self.PUSH.replace('tests["fall"]', 'tests["stable"]')))
        self.assertTrue(any("no code reads the push tests' fall entry" in x for x in p), p)
        p = self.judge(twin=self.twin(readme=self.README.replace("45°", "60°")))
        self.assertEqual(len(p), 1, p)
        self.assertIn("twin/README.md: 60° with FALL-DEF, which says 45°", p[0])


class Sbom(Tmp):
    comps = [{"name": "rb1-firmware", "version": "1.0.0", "licence": "MIT-0", "links": ["src/"]},
             {"name": "newlib-nano", "version": "4.4", "licence": "LicenseRef-newlib-per-file",
              "links": ["libc_nano.a"]}]
    refs = {"LicenseRef-newlib-per-file": "Per file, BSD-style."}

    def setUp(self):
        super().setUp()
        self.image = self.tmp / "rb1_fw.bin"
        self.image.write_bytes(b"\x01\x02")

    def doc(self, drop=None, licence_text="Per file, BSD-style.", sha1=True):
        data = self.image.read_bytes()
        sums = [{"algorithm": "SHA256", "checksumValue": hashlib.sha256(data).hexdigest()}]
        if sha1:
            sums.append({"algorithm": "SHA1", "checksumValue": hashlib.sha1(data).hexdigest()})
        packages = [{"name": x["name"], "SPDXID": f"SPDXRef-Package-{x['name']}", "versionInfo": x["version"],
                     "downloadLocation": "NOASSERTION", "licenseConcluded": x["licence"],
                     "licenseDeclared": x["licence"]} for x in self.comps if x["name"] != drop]
        return {"spdxVersion": "SPDX-2.3", "dataLicense": "CC0-1.0", "SPDXID": "SPDXRef-DOCUMENT", "name": "n",
                "documentNamespace": "https://x", "creationInfo": {"created": "t", "creators": ["Tool: t"]},
                "files": [{"fileName": "./rb1_fw.bin", "SPDXID": "SPDXRef-File-image", "checksums": sums}],
                "packages": packages,
                "relationships": [{"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
                                   "relatedSpdxElement": "SPDXRef-File-image"}],
                "hasExtractedLicensingInfos": [{"licenseId": "LicenseRef-newlib-per-file",
                                                "extractedText": licence_text}]}

    def judge(self, doc):
        return check_sbom.judge_document(doc, self.image, self.comps, self.refs)

    def test_a_complete_document_passes(self):
        self.assertEqual(self.judge(self.doc()), [])

    def test_a_missing_component_wrong_image_or_licence_text_fails(self):
        self.assertTrue(self.judge(self.doc(drop="newlib-nano")))
        self.assertTrue(self.judge(self.doc(sha1=False)))
        self.assertTrue(self.judge(self.doc(licence_text="See the source.")))
        stale = self.doc()
        self.image.write_bytes(b"\x04")
        self.assertTrue(self.judge(stale))
        self.assertTrue(check_sbom.licence_problems("MIT; rm -rf /", set()))
        self.assertTrue(check_sbom.licence_problems("AND MIT", set()))
        self.assertEqual(check_sbom.licence_problems("GPL-3.0-or-later WITH GCC-exception-3.1", set()), [])

    def test_every_linked_input_is_claimed(self):
        tree = self.tmp / "tree"
        (tree / "src").mkdir(parents=True)
        (tree / "extra").mkdir()
        entries = [{"file": str(tree / "src/a.c"), "output": "CMakeFiles/fw.dir/src/a.c.obj", "directory": str(tree)},
                   {"file": str(tree / "extra/b.c"), "output": "CMakeFiles/x.dir/extra/b.c.obj",
                    "directory": str(tree)}]
        inputs = {"CMakeFiles/fw.dir/src/a.c.obj", "/tc/libc_nano.a(libc_a-memcpy.o)", "CMakeFiles/x.dir/extra/b.c.obj",
                  "/elsewhere/libc_nano.a(libc_a-memset.o)", "/tc/libm.a(s_sin.o)"}
        claimed, unclaimed = check_sbom.owners(inputs, self.comps, entries, tree, tree, {"/tc"})
        self.assertEqual(claimed, {"CMakeFiles/fw.dir/src/a.c.obj": "rb1-firmware",
                                   "/tc/libc_nano.a(libc_a-memcpy.o)": "newlib-nano"})
        self.assertEqual(sorted(unclaimed), ["/elsewhere/libc_nano.a(libc_a-memset.o)", "/tc/libm.a(s_sin.o)",
                                             "CMakeFiles/x.dir/extra/b.c.obj"])


class BootloaderSbom(Tmp):
    """The bootloader's half, on excerpts of build plan item 4's real link map and compile database."""
    fixtures = CHECKS / "examples" / "fixtures" / "bootloader"
    TINYCRYPT = ["zephyr/libzephyr.a(ecc.c.obj)", "zephyr/libzephyr.a(ecc_dsa.c.obj)",
                 "zephyr/libzephyr.a(sha256.c.obj)", "zephyr/libzephyr.a(utils.c.obj)"]

    def setUp(self):
        import yaml

        super().setUp()
        frag = yaml.safe_load((self.fixtures / "dependencies-bootloader.yaml").read_text())
        self.comps, self.refs = frag["images"]["bootloader"]["components"], frag["licence_refs"]
        self.entries = json.loads((self.fixtures / "bootloader.compile_commands.json").read_text())
        self.inputs = c.map_inputs((self.fixtures / "bootloader.map").read_text())
        self.arts = self.tmp / "artifacts"
        self.arts.mkdir()

    def without(self, name):
        return [x for x in self.comps if x["name"] != name]

    def hand_over(self, comps=None, sbom_comps=None, record=True, skip=()):
        """The artifacts of item 4: an image, the fixtures' map and database, their record, the SBOM."""
        spec = importlib.util.spec_from_file_location("make_sbom", SAMPLE / "reference-project/tools/make-sbom.py")
        make_sbom = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(make_sbom)
        (self.arts / "bootloader.bin").write_bytes(b"\x01\x02\x03")
        for name in ("bootloader.map", "bootloader.compile_commands.json"):
            if name not in skip:
                shutil.copy(self.fixtures / name, self.arts / name)
        if record:
            files = {n: hashlib.sha256((self.arts / n).read_bytes()).hexdigest() for n in
                     ("bootloader.bin", "bootloader.map", "bootloader.compile_commands.json") if n not in skip}
            (self.arts / "bootloader-record.json").write_text(json.dumps({"files": files}))
        deps = {"images": {"bootloader": {"components": sbom_comps or comps or self.comps}}, "licence_refs": self.refs}
        doc = make_sbom.document("bootloader", str(self.arts / "bootloader.bin"), deps, "c0ffee", "2026-12-11T00:00Z")
        (self.arts / "bootloader.spdx.json").write_text(json.dumps(doc))

    def judge(self, comps=None):
        return check_sbom.judge_bootloader(self.arts, self.comps if comps is None else comps, self.refs,
                                           c.Result("sbom", self.tmp / "results", "n/a"))

    def test_every_input_of_the_real_map_is_claimed_once(self):
        self.assertEqual(check_sbom.boot_link_problems(self.comps), [])
        claimed, problems = check_sbom.boot_owners(self.inputs, self.comps, self.entries)
        self.assertEqual(problems, [])  # init.c.obj and isr_tables.c.obj also come from arch/common: by target
        self.assertEqual(sorted(claimed), sorted(self.inputs))
        self.assertEqual({k for k, v in claimed.items() if v == "tinycrypt"}, set(self.TINYCRYPT))
        self.assertEqual(claimed["app/libapp.a(autogen-pubkey.c.obj)"], "mcuboot")  # build:zephyr/autogen-pubkey.c
        self.assertEqual(claimed["zephyr/CMakeFiles/offsets.dir/./arch/arm/core/offsets/offsets.c.obj"], "zephyr")
        self.assertEqual([v for k, v in claimed.items() if k.endswith("libc.a(memcpy.c.o)")], ["picolibc"])

    def test_tinycrypt_linked_but_not_listed_fails(self):
        _, problems = check_sbom.boot_owners(self.inputs, self.without("tinycrypt"), self.entries)
        self.assertEqual(len(problems), 4)
        self.assertTrue(all("ext/tinycrypt/" in p and "no component" in p for p in problems))

    def test_a_listed_component_that_claims_nothing_fails(self):
        self.assertEqual([x["links"] for x in self.comps if x["name"] == "cmsis_6"], [[]])  # and passes above
        unused = self.comps + [{"name": "unused", "version": "1", "licence": "MIT", "links": ["modules/unused/"]}]
        _, problems = check_sbom.boot_owners(self.inputs, unused, self.entries)
        self.assertEqual(problems, ["component unused has links but claims no input of the link map; a stale entry?"])

    def test_what_cannot_be_told_apart_is_refused(self):
        e = [dict(x) for x in self.entries]
        twin = next(x for x in e if x["file"].endswith("tinycrypt/lib/source/utils.c"))
        e.append(dict(twin, file="/ws/zephyr/lib/utils/utils.c",
                      output=twin["output"].replace("tinycrypt/lib/source", "zephyr/lib/utils")))
        e.append(dict(twin, file="/home/me/extra.c", output="zephyr/CMakeFiles/zephyr.dir/home/me/extra.c.obj"))
        inputs = {"zephyr/libzephyr.a(utils.c.obj)", "zephyr/libzephyr.a(extra.c.obj)", "/opt/other/libc.a(x.o)",
                  "zephyr/libzephyr.a(missing.c.obj)"}
        _, problems = check_sbom.boot_owners(inputs, self.comps, e)
        text = "\n".join(problems)
        self.assertEqual(len(problems), 4, text)
        self.assertIn("gives 2 sources", text)
        self.assertIn("gives 0 sources", text)
        self.assertIn("in neither the west workspace", text)
        self.assertIn("neither the toolchain's", text)
        two_dirs = e + [dict(e[0], directory="/tmp/other")]
        self.assertIn("2 build folders", check_sbom.boot_owners(self.inputs, self.comps, two_dirs)[1][0])
        two_cc = e + [dict(e[0], command="/usr/bin/gcc -c x.c")]
        self.assertIn("2 compilers", check_sbom.boot_owners(self.inputs, self.comps, two_cc)[1][0])
        both = self.comps + [{"name": "x", "version": "1", "licence": "MIT", "links": ["bootloader/mcuboot/"]}]
        self.assertTrue(any("claimed by mcuboot and x" in p for p in
                            check_sbom.boot_owners(self.inputs, both, self.entries)[1]))

    def test_the_links_notation(self):
        good = [{"name": "a", "links": ["zephyr/", "build:zephyr/isr_tables.c", "build:zephyr/misc/", "libc.a"]}]
        self.assertEqual(check_sbom.boot_link_problems(good), [])
        for bad in ("/ws/zephyr/", "../zephyr/", "zephyr/kernel/init.c", "libc.so", "build:/tmp/x.c", "zephyr//x/",
                    "build:"):
            self.assertEqual(len(check_sbom.boot_link_problems([{"name": "a", "links": [bad]}])), 1, bad)

    def test_verdicts(self):
        self.assertEqual(self.judge()[0], c.BLOCKED)  # nothing handed over: as on main today
        self.hand_over()
        self.assertEqual(self.judge(comps=[])[0], c.BLOCKED)
        self.assertEqual(self.judge(), (c.PASS, []))
        self.hand_over(comps=self.without("tinycrypt"))  # left out of the list and so of the SBOM, still linked
        verdict, problems = self.judge(comps=self.without("tinycrypt"))
        self.assertEqual((verdict, len(problems)), (c.FAIL, 4))
        self.hand_over(sbom_comps=self.without("tinycrypt"))  # listed, but not in the SBOM
        self.assertEqual(self.judge(), (c.FAIL, ["component tinycrypt of the dependency list is missing"]))
        self.hand_over(record=False)
        (self.arts / "bootloader-record.json").unlink()
        self.assertEqual(self.judge()[0], c.BLOCKED)
        self.hand_over()
        (self.arts / "bootloader.map").write_text((self.arts / "bootloader.map").read_text() + "\n")
        verdict, problems = self.judge()
        self.assertEqual((verdict, problems), (c.FAIL, ["bootloader.map is not the file bootloader-record.json "
                                                        "recorded for this build"]))


if __name__ == "__main__":
    unittest.main(verbosity=1)
