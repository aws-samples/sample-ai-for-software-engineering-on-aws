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
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="rb1-checks-test-"))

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
