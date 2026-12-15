#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The bootloader's components in reference-project/dependencies.yaml against what its link map says was linked.

Every input of bootloader.map that puts bytes into the image (as #72's checks/sbom.sh reads a map) is traced to its
source through bootloader.compile_commands.json, or is a toolchain archive, and must belong to exactly one component's
`links`; every component with `links` must claim something; the versions must be the ones bootloader-record.json
recorded. Needs RB1_BOOTLOADER_DIR (bench/tools/build-mcuboot.sh's output).
Run: python3 -m unittest -v bench/board/tests/test_bootloader_sbom.py
"""
import json
import os
import pathlib
import posixpath
import re
import unittest

import yaml

SAMPLE = pathlib.Path(__file__).resolve().parents[3]
DEPS = SAMPLE / "reference-project" / "dependencies.yaml"
WORKSPACE = "/ws/"  # the west workspace of bench/tools/Dockerfile.mcuboot
NOT_IN_IMAGE = re.compile(r"^\.(comment|ARM\.attributes|debug\w*|stab\w*|note\.gnu\.build-id|gnu\.attributes)$|"
                          r"^/DISCARD/$")
MAP_LINE = re.compile(r"^\s*(?:(?:\.\S+|COMMON|[A-Za-z_]\w*)\s+)?0x[0-9a-fA-F]+\s+0x([0-9a-fA-F]+)\s+(\S.*?)\s*$")


def map_inputs(text):
    found, section = set(), None
    for line in text.split("Linker script and memory map", 1)[1].splitlines():
        if line and not line[0].isspace():
            section = line.split()[0]
            continue
        if section is None or NOT_IN_IMAGE.match(section) or line.lstrip().startswith("*fill*"):
            continue
        m = MAP_LINE.match(line)
        if m and int(m.group(1), 16):
            found.add(m.group(2))
    return found


def where(item, entries, build):
    """What a map input is: `<workspace path>`, `build:<generated file>` or a toolchain archive's file name."""
    if item.endswith(")") and "(" in item:
        archive, member = item[:-1].split("(", 1)
        if archive.startswith("/"):
            return pathlib.PurePosixPath(archive).name
        lib = pathlib.PurePosixPath(archive).name
        name = lib[3:-2] if lib.startswith("lib") and lib.endswith(".a") else lib
        found = [e for e in entries if pathlib.PurePosixPath(e["output"]).name == member
                 and f"{name}.dir/" in e["output"]]
    else:
        found = [e for e in entries if posixpath.normpath(e["output"]) == posixpath.normpath(item)]
    if len({e["file"] for e in found}) != 1:
        return f"unknown:{item}"
    src = found[0]["file"]
    if src.startswith(WORKSPACE):
        return src[len(WORKSPACE):]
    if src.startswith(build + "/"):
        return "build:" + src[len(build) + 1:]
    return f"unknown:{item}"


def owners(path, components):
    return [c["name"] for c in components for link in c.get("links", [])
            if (link.endswith("/") and path.startswith(link)) or path == link]


class BootloaderSbom(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if not os.environ.get("RB1_BOOTLOADER_DIR"):
            raise unittest.SkipTest("set RB1_BOOTLOADER_DIR")
        d = pathlib.Path(os.environ["RB1_BOOTLOADER_DIR"])
        cls.record = json.loads((d / "bootloader-record.json").read_text())
        cls.entries = json.loads((d / "bootloader.compile_commands.json").read_text())
        cls.build = cls.entries[0]["directory"]
        cls.inputs = map_inputs((d / "bootloader.map").read_text(errors="replace"))
        cls.components = yaml.safe_load(DEPS.read_text())["images"]["bootloader"]["components"]

    def test_every_linked_input_belongs_to_one_component(self):
        self.assertGreater(len(self.inputs), 50)
        claimed, problems = {}, []
        for item in sorted(self.inputs):
            path = where(item, self.entries, self.build)
            got = owners(path, self.components)
            if len(got) != 1:
                problems.append(f"{item} ({path}): claimed by {got or 'no component'}")
            else:
                claimed.setdefault(got[0], []).append(path)
        self.assertEqual(problems, [])
        for c in self.components:
            if c.get("links"):
                self.assertIn(c["name"], claimed, f"{c['name']} is listed but nothing of it is linked")

    def test_versions_are_the_recorded_build(self):
        byname = {c["name"]: c for c in self.components}
        commits, tools = self.record["commits"], self.record["toolchain"]
        self.assertEqual(byname["mcuboot"]["version"], commits["mcuboot"])
        self.assertEqual(byname["zephyr"]["version"], commits["zephyr"])
        self.assertEqual(byname["cmsis_6"]["version"], commits["cmsis_6"])
        for name in ("tinycrypt", "mbedtls-asn1"):
            self.assertIn(commits["mcuboot"], byname[name]["version"])
        self.assertEqual(byname["picolibc"]["version"], tools["picolibc"])
        self.assertEqual(self.record["crypto"], ["CONFIG_BOOT_ECDSA_TINYCRYPT", "CONFIG_BOOT_USE_TINYCRYPT"])

    def test_the_crypto_that_is_linked_is_tinycrypt(self):
        paths = {where(i, self.entries, self.build) for i in self.inputs}
        self.assertIn("bootloader/mcuboot/ext/tinycrypt/lib/source/ecc_dsa.c", paths)
        self.assertFalse([p for p in paths if p.startswith(("modules/crypto/", "bootloader/mcuboot/ext/mbedtls-3",
                                                            "bootloader/mcuboot/ext/mbedtls-4"))])


if __name__ == "__main__":
    unittest.main(verbosity=2)
