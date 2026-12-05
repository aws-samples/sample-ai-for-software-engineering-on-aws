#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Tests of the checks with small synthetic inputs: a passing and a failing example of each rule, the verdict rules
of checks/README.md, the limits against the knowledge, and the copies kept identical. Needs Python 3, git and PyYAML:

    python3 checks/test/test_checks.py

The checks' runs on the reference project, passing and with seeded faults, are in checks/examples/run-examples.sh,
which needs the build environment of reference-project/tools/Dockerfile.
"""

import inspect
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
    return " ".join(text.split())


def sh(*cmd, cwd=None):
    p = subprocess.run([str(x) for x in cmd], cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


class Settings(unittest.TestCase):
    def test_limits_state_their_source(self):
        notes = flat((SAMPLE / "knowledge" / "rb1-robot-notes.md").read_text())
        tr = flat((SAMPLE / "knowledge" / "team-rules.md").read_text())
        data = json.loads((CHECKS / "limits.json").read_text())
        for key, entry in data.items():
            if key.startswith("_"):
                continue
            doc, _, text = entry["source"].partition("] ")
            text = text.replace("`", "")
            where = tr if doc.startswith("[TR") else notes
            self.assertIn(text, where.replace("`", ""), key)
        lim = c.limits()
        self.assertEqual(lim["flash_bytes"], 184 * 1024)
        self.assertEqual(lim["ram_bytes"], 64 * 1024)
        self.assertIn("`" + " ".join(lim["controller_flags"]) + "`", tr)

    def test_the_shared_part_is_the_in_vehicle_checks_own(self):
        """Both scenarios judge with the same verdict rules: each shared function is a copy of the in-vehicle one."""
        if not IN_VEHICLE.is_file():
            self.skipTest("the in-vehicle scenario is not in this checkout")
        import importlib.util

        spec = importlib.util.spec_from_file_location("iv_common", IN_VEHICLE)
        iv = importlib.util.module_from_spec(spec)
        sys.modules["iv_common"] = iv  # inspect finds a class's source through its module
        spec.loader.exec_module(iv)
        for name in ("Usage", "Parser", "now", "sha256", "clean_env", "run", "version", "git", "judged_commit",
                     "materialize", "hiding_problems", "Result", "main"):
            self.assertEqual(inspect.getsource(getattr(c, name)), inspect.getsource(getattr(iv, name)), name)
        self.assertEqual(c.HIDING.pattern, iv.HIDING.pattern)
        self.assertEqual(c.EXIT, iv.EXIT)

    def test_the_analyser_settings_are_the_projects(self):
        self.assertEqual((CHECKS / "lib" / "clang-tidy.yaml").read_bytes(),
                         (SAMPLE / "reference-project" / ".clang-tidy").read_bytes())


class Verdicts(unittest.TestCase):
    def test_an_option_cannot_loosen_a_limit(self):
        for name in ("build", "static", "unit", "size", "trace", "sbom"):
            rc, out = sh(CHECKS / f"{name}.sh", "--results", tempfile.mkdtemp(), "--flash-bytes", "1000000")
            self.assertEqual(rc, 2, f"{name}: {out}")

    def test_a_dirty_tree_is_blocked(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        try:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (tmp / "a.c").write_text("int x;\n")
            subprocess.run(["git", "-C", tmp, "add", "-A"], check=True)
            subprocess.run(["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "x"],
                           check=True)
            (tmp / "a.c").write_text("int y;\n")
            for name in ("size", "trace", "sbom"):
                rc, out = sh(CHECKS / f"{name}.sh", "--project", tmp, "--results", tmp / "r")
                self.assertEqual(rc, 3, f"{name}: {out}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_twin_checks_are_blocked_without_a_twin(self):
        if (SAMPLE / "twin").is_dir():
            self.skipTest("the twin exists")
        for name in ("fidelity", "twin"):
            rc, out = sh(CHECKS / f"{name}.sh", "--results", tempfile.mkdtemp())
            self.assertEqual(rc, 3, out)


GOOD_CTL = ["arm-none-eabi-gcc", "-mcpu=cortex-m3", "-mthumb", "-Os", "-Wall", "-Wextra", "-Werror",
            "-ffunction-sections", "-fdata-sections", "-std=c11", "-c", "x.c"]


class Build(unittest.TestCase):
    def entry(self, args, file="src/x.c"):
        return {"arguments": args, "file": str(pathlib.Path("/t") / file)}

    def test_the_team_flags_pass(self):
        self.assertEqual(check_build.controller_problems(self.entry(GOOD_CTL), c.limits(), pathlib.Path("/t")), [])

    def test_a_flag_undone_later_or_missing_fails(self):
        p = check_build.controller_problems(self.entry(GOOD_CTL + ["-O0", "-Wno-error", "-marm"]), c.limits(),
                                            pathlib.Path("/t"))
        self.assertTrue(any("-Os not in effect (-O0)" in x for x in p), p)
        self.assertTrue(any("missing -mthumb" in x for x in p), p)
        self.assertTrue(any("warnings switched off" in x for x in p), p)

    def test_extensions_only_in_the_hal(self):
        gnu = [a if a != "-std=c11" else "-std=gnu11" for a in GOOD_CTL]
        lim, t = c.limits(), pathlib.Path("/t")
        self.assertEqual(check_build.controller_problems(self.entry(gnu, "src/hal/mps2_an385/startup.c"), lim, t), [])
        self.assertTrue(check_build.controller_problems(self.entry(gnu, "src/controller.c"), lim, t))

    def test_floating_point_and_dynamic_memory_are_seen(self):
        for s in ("__aeabi_fmul", "__aeabi_dadd", "__aeabi_i2f", "__addsf3", "__floatsidf"):
            self.assertTrue(check_build.SOFT_FLOAT.match(s), s)
        for s in ("__aeabi_ldivmod", "__aeabi_uidiv", "__udivmoddi4", "fx_mul"):
            self.assertFalse(check_build.SOFT_FLOAT.match(s), s)
        self.assertIn("malloc", check_build.DYNAMIC)
        tmp = pathlib.Path(tempfile.mkdtemp())
        (tmp / "a.c").write_text("/* a float here is fine */\nint x; // double too\nconst char *s = \"float\";\n"
                                 "static double d;\n")
        p = check_build.float_in_sources(tmp, [tmp / "a.c"])
        self.assertEqual(len(p), 1, p)
        self.assertIn("a.c:4", p[0])
        shutil.rmtree(tmp)


READELF = """
Program Headers:
  Type           Offset   VirtAddr   PhysAddr   FileSiz MemSiz  Flg Align
  LOAD           0x000200 0x21010200 0x21010200 0x01a00 0x01a00 R E 0x200
  LOAD           0x001c00 0x20000000 0x21011c00 0x00010 0x00010 RW  0x4
  LOAD           0x000000 0x20000010 0x20000010 0x00000 0x01100 RW  0x8
"""


class Size(unittest.TestCase):
    def test_flash_and_ram_from_the_segments(self):
        flash, ram = check_size.usage(READELF)
        self.assertEqual(flash, 0x1a00 + 0x10)
        self.assertEqual(ram, 0x10 + 0x1100)

    def test_the_limit_is_90_percent(self):
        lim = c.limits()
        self.assertEqual(lim["flash_bytes"] * lim["size_share_percent"] // 100, 169574)


class Static(unittest.TestCase):
    def test_a_suppression_needs_one_check_and_a_reason(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        (tmp / "src").mkdir()
        (tmp / "src" / "a.c").write_text(
            "int a; // cppcheck-suppress unusedVariable -- kept for the register map\n"
            "int b; // NOLINT(readability-magic-numbers): the CRC polynomial of the standard\n"
            "int c; // cppcheck-suppress unusedVariable\n"
            "int d; // NOLINT\n")
        p = check_static.suppression_problems(tmp)
        self.assertEqual([x.split(":")[1] for x in p], ["3", "4"], p)
        shutil.rmtree(tmp)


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

    def test_sanitizers_must_be_in_effect(self):
        good = {"arguments": ["cc", "-fsanitize=address,undefined", "-c", "x.c"], "file": "/t/tests/x.c"}
        bad = {"arguments": ["cc", "-fsanitize=address,undefined", "-fno-sanitize=undefined", "-c", "x.c"],
               "file": "/t/tests/x.c"}
        self.assertEqual(check_unit.sanitizer_problems([good], pathlib.Path("/t"), "address,undefined"), [])
        self.assertTrue(check_unit.sanitizer_problems([bad], pathlib.Path("/t"), "address,undefined"))


class Trace(unittest.TestCase):
    facts = {"GUARD-SPEED": {"values": {"m_s": 0.8}}, "PUSH-RATED": {"values": {"n_s": None}}}

    def test_acceptance_criteria_cite_existing_facts(self):
        ok = "| AC-1 | x | `GUARD-SPEED` |\n"
        self.assertEqual(check_trace.requirement_problems(ok, self.facts), [])
        self.assertTrue(check_trace.requirement_problems("| AC-1 | x | none |\n", self.facts))
        self.assertTrue(check_trace.requirement_problems("| AC-1 | x | `NO-SUCH` |\n", self.facts))

    def test_limits_name_a_fact_or_a_design_choice(self):
        good = ("#define GUARD_SPEED_Q16 52429 /* GUARD-SPEED: 0.80 m/s */\n"
                "#define HOLD 40 /* design choice: 0.2 s */\n"
                "/* GUARD-SPEED, as a gain. */\n#define G GAIN(1, 2)\n")
        self.assertEqual(check_trace.limits_problems(good, self.facts)[0], [])
        bad = "#define X 12 /* a number */\n#define Y 3 /* NO-SUCH */\n"
        p, n = check_trace.limits_problems(bad, self.facts)
        self.assertEqual(n, 2)
        self.assertEqual(len(p), 3, p)

    def test_hazards_name_an_existing_check_or_a_gate(self):
        ok = ("| HL-1 | x | S2 | L2 | m | `checks/trace.sh`; the flash gate |\n"
              "| HL-2 | x | S2 | L2 | m | the flash gate |\n")
        self.assertEqual(check_trace.hazard_problems(ok, CHECKS)[0], [])
        bad = "| HL-1 | x | S2 | L2 | m | `checks/nosuch.sh` |\n| HL-2 | x | S2 | L2 | m | someone looks |\n"
        self.assertEqual(len(check_trace.hazard_problems(bad, CHECKS)[0]), 2)

    def test_not_frozen_is_blocked_and_a_changed_file_fails(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        k = tmp / "knowledge"
        k.mkdir()
        (k / "requirement.md").write_text("r\n")
        record = tmp / "frozen.json"
        blocked, failed = check_trace.frozen_problems(k, record, ["requirement.md"], {})
        self.assertTrue(blocked and not failed)
        record.write_text(json.dumps({"status": "frozen", "approved": {"by": "p", "at": "t"},
                                      "files": {"requirement.md": c.sha256(k / "requirement.md")}}))
        self.assertEqual(check_trace.frozen_problems(k, record, ["requirement.md"], {}), ([], []))
        self.assertTrue(check_trace.frozen_problems(k, record, ["requirement.md"], self.facts)[0])  # to be set
        (k / "requirement.md").write_text("loosened\n")
        self.assertTrue(check_trace.frozen_problems(k, record, ["requirement.md"], {})[1])
        shutil.rmtree(tmp)


class Sbom(unittest.TestCase):
    comps = [{"name": "rb1-firmware", "version": "1.0.0", "licence": "MIT-0", "links": ["src/"]},
             {"name": "newlib-nano", "version": "4.4", "licence": "LicenseRef-newlib-per-file",
              "links": ["libc_nano.a"]}]

    def doc(self, digest="ab" * 32, drop=None, licence_info=True):
        packages = [{"name": x["name"], "SPDXID": f"SPDXRef-Package-{x['name']}", "versionInfo": x["version"],
                     "licenseConcluded": x["licence"], "licenseDeclared": x["licence"]}
                    for x in self.comps if x["name"] != drop]
        d = {"spdxVersion": "SPDX-2.3", "dataLicense": "CC0-1.0", "SPDXID": "SPDXRef-DOCUMENT", "name": "n",
             "documentNamespace": "https://x", "creationInfo": {},
             "files": [{"SPDXID": "SPDXRef-File-image",
                        "checksums": [{"algorithm": "SHA256", "checksumValue": digest}]}],
             "packages": packages,
             "relationships": [{"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
                                "relatedSpdxElement": "SPDXRef-File-image"}]}
        if licence_info:
            d["hasExtractedLicensingInfos"] = [{"licenseId": "LicenseRef-newlib-per-file"}]
        return d

    def test_a_complete_document_passes(self):
        self.assertEqual(check_sbom.judge_document(self.doc(), "ab" * 32, self.comps), [])

    def test_a_missing_component_wrong_image_or_unexplained_licence_fails(self):
        self.assertTrue(check_sbom.judge_document(self.doc(drop="newlib-nano"), "ab" * 32, self.comps))
        self.assertTrue(check_sbom.judge_document(self.doc(), "cd" * 32, self.comps))
        self.assertTrue(check_sbom.judge_document(self.doc(licence_info=False), "ab" * 32, self.comps))
        self.assertTrue(check_sbom.licence_problems("MIT; rm -rf /", set()))
        self.assertEqual(check_sbom.licence_problems("GPL-3.0-or-later WITH GCC-exception-3.1", set()), [])

    def test_what_the_link_map_says_was_linked(self):
        text = ("Archive member included\nLinker script and memory map\n"
                " .text          0x21010200      0x120 CMakeFiles/rb1_fw.elf.dir/src/fixed.c.obj\n"
                " .text          0x21010320        0x0 CMakeFiles/rb1_fw.elf.dir/src/empty.c.obj\n"
                " .text.memcpy\n                0x21011744       0xec /usr/lib/x/libc_nano.a(libc_a-memcpy.o)\n"
                " .text          0x21011800       0x40 /usr/lib/x/libm.a(s_sin.o)\n")
        linked = check_sbom.linked_inputs(text)
        self.assertEqual(linked, {"src/fixed.c", "libc_nano.a(libc_a-memcpy.o)", "libm.a(s_sin.o)"})
        unclaimed = [x for x in linked if check_sbom.owner(x, self.comps) is None]
        self.assertEqual(unclaimed, ["libm.a(s_sin.o)"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
