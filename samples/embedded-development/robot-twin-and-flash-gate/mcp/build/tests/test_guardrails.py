#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Tests of the robot build server's guardrails, on a small git work tree with stand-in checks and tools:

    python3 tests/test_guardrails.py

They run the server logic without a container (`sandbox.runner = "none"`, allowed only for these tests); what each
call would mount is checked on the docker arguments. The signing step runs the real imgtool and bench/lib/manifest.py
with a key made for the test. Needs Python 3.11+, git, imgtool 2.5.0 (with cryptography) and, for the MCP-layer
tests, the MCP SDK (skipped without it).
"""

import ast
import importlib.util
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
SAMPLE = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
os.environ["RB1_BUILDSERVER_UNSANDBOXED_FOR_TESTS"] = "1"
from rb1build import core  # noqa: E402
from rb1build.core import BuildService, ConfigError, Refused  # noqa: E402

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

IMGTOOL = shutil.which("imgtool", path=str(pathlib.Path(sys.executable).parent)) or shutil.which("imgtool")
# A stand-in check in Python: writes a result for the commit it judged in the format of checks/README.md, and exits
# with its verdict, from $FAKE_STATE/verdict-<check> or $FAKE_STATE/verdict (default PASS). The build check writes the
# artifacts checks/build.sh does, empties artifacts/ first, and records them. $FAKE_STATE/mode-<check> misbehaves.
FAKE_CHECK = """#!{python}
import hashlib, json, os, pathlib, subprocess, sys, datetime
fake = pathlib.Path("{fake}")
name = pathlib.Path(sys.argv[0]).stem
(fake / f"argv-{{name}}").write_text("\\n".join(sys.argv[1:]))
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
r, p = pathlib.Path(a["--results"]), a["--project"]
read = lambda f, d: (fake / f).read_text().strip() if (fake / f).exists() else d
v = read(f"verdict-{{name}}", read("verdict", "PASS"))
mode = read(f"mode-{{name}}", "")
commit = subprocess.run(["git", "-C", p, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
started = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
if mode == "stale":
    started = "2000-01-01T00:00:00Z"
data = {{"check": name, "verdict": "PASS" if mode == "lie" else v,
        "commit": None if mode == "nocommit" else "f" * 40 if mode == "othercommit" else commit,
        "local": False, "started": started, "inputs": {{}}, "details": {{}}}}
if name == "build":
    arts = r / "artifacts"
    if arts.exists():
        for f in arts.iterdir():
            f.unlink()
    arts.mkdir(parents=True, exist_ok=True)
    found = {{}}
    for key, fname in (("controller_image", "rb1_fw.bin"), ("controller_elf", "rb1_fw.elf"),
                      ("controller_map", "rb1_fw.map"), ("twin_library", "librb1_fil.so")):
        blob = (fake / "image").read_bytes() if fname == "rb1_fw.bin" else fname.encode()
        (arts / fname).write_bytes(blob)
        d = {{"path": str((arts / fname).resolve()), "sha256": hashlib.sha256(blob).hexdigest()}}
        found[key] = d
        if not (mode == "unrecorded-elf" and key == "controller_elf"):
            data["inputs"][key] = d
    (arts / "rb1_fw.spdx.json").write_text("{{}}")
    if mode != "unnamed-sbom":
        data["details"]["sbom"] = str((arts / "rb1_fw.spdx.json").resolve())
    if mode == "big-work":
        (r / "work" / "build").mkdir(parents=True, exist_ok=True)
        (r / "work" / "build" / "big.bin").write_bytes(b"x" * 4096)
    tree = r / "work" / "build" / "tree"
    tree.mkdir(parents=True, exist_ok=True)
    (tree / "dependencies.yaml").write_text("images: {{}}\\n")
    if not (tree / "link").is_symlink():
        (tree / "link").symlink_to(fake / "image")
    data["details"]["artifacts"] = found
    if mode == "forge-image":
        (arts / "rb1_fw.bin").write_bytes(b"forged after recording")
(r / f"{{name}}.json").write_text(json.dumps(data))
(r / f"{{name}}.log").write_text(f"{{name}}: {{v}}\\n")
print(f"{{name}}: {{v}}")
sys.exit({{"PASS": 0, "FAIL": 1, "BLOCKED": 3}}[v])
"""
# The project's SBOM generator, in the work tree: writes a document naming the file it describes.
FAKE_SBOM = """import argparse, hashlib, json, pathlib
ap = argparse.ArgumentParser()
for a in ("--image", "--file", "--dependencies", "--commit", "--out"):
    ap.add_argument(a)
a = ap.parse_args()
pathlib.Path(a.out).write_text(json.dumps({"image": a.image, "commit": a.commit,
                                           "sha256": hashlib.sha256(pathlib.Path(a.file).read_bytes()).hexdigest()}))
"""
FAKE_TOOL = """#!/bin/sh
while [ $# -gt 0 ]; do case "$1" in -B) : > "$2/build.ninja";; esac; shift; done
echo ok
"""


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout.strip()


def sha(blob):
    import hashlib
    return hashlib.sha256(blob).hexdigest()


_TEMPLATE = {}


def template():
    """The work tree, committed once per run and copied into each test (a commit costs seconds on a loaded host)."""
    if "dir" not in _TEMPLATE:
        _TEMPLATE["tmp"] = tempfile.TemporaryDirectory(prefix="rb1build-ws-", dir=os.environ.get("RB1_TEST_TMP"))
        ws = pathlib.Path(_TEMPLATE["tmp"].name).resolve() / "work"
        (ws / "tools").mkdir(parents=True)
        (ws / "tools" / "make-sbom.py").write_text(FAKE_SBOM)
        (ws / "dependencies.yaml").write_text("bootloader: []\n")
        for a in (("init", "-q", "-b", "main"), ("config", "user.email", "alice@example.com"),
                  ("config", "user.name", "alice"), ("add", "-A"), ("commit", "-qm", "base")):
            git(ws, *a)
        _TEMPLATE["dir"] = ws
    return _TEMPLATE["dir"]


class Env(unittest.TestCase):
    def setUp(self):
        if not IMGTOOL:
            self.skipTest("imgtool is not installed")
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="rb1build-test-", dir=os.environ.get("RB1_TEST_TMP"))).resolve()
        os.chmod(self.tmp, 0o700)
        self.ws = self.tmp / "work"
        shutil.copytree(template(), self.ws, symlinks=True)
        self.fake = self.tmp / "fake"
        self.fake.mkdir()
        (self.fake / "image").write_bytes(os.urandom(6000))
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name in ("cmake", "ninja"):
            (self.bin / name).write_text(FAKE_TOOL)
            (self.bin / name).chmod(0o755)
        self.sample = self.tmp / "sample"
        self.checks = self.sample / "checks"
        self.checks.mkdir(parents=True)
        for rel in ("knowledge", "twin", "reference-project", "rehearsal/seed-checks"):
            (self.sample / rel).mkdir(parents=True)
        (self.sample / "rehearsal" / "seed-checks" / "candidates.py").write_text("# the answer keys\n")
        (self.sample / "twin" / "params.yaml").write_text("mass: 1.0  # fact: RB1-MASS\n")
        (self.sample / "twin" / "data").mkdir()
        (self.sample / "twin" / "data" / "pushes.csv").write_text("# the recorded pushes\n")
        (self.sample / "twin" / "README.md").write_text("# the twin\n")
        for rel in ("twin/model/rb1.xml", "twin/harness/push.py", "twin/tests/test_push.py",
                    "twin/identify/friction.py", "twin/fidelity/fidelity.py", "twin/verification-plan.md",
                    "reference-project/tools/make-sbom.py"):
            (self.sample / rel).parent.mkdir(exist_ok=True)
            (self.sample / rel).write_text(f"# {rel}\n")
        for c in core.CHECKS:
            (self.checks / f"{c}.sh").write_text(FAKE_CHECK.format(python=sys.executable, fake=self.fake))
            (self.checks / f"{c}.sh").chmod(0o755)
        (self.sample / "bench" / "lib").mkdir(parents=True)
        shutil.copy(SAMPLE / "bench" / "lib" / "manifest.py", self.sample / "bench" / "lib" / "manifest.py")
        self.boot = self.tmp / "mcuboot"
        self.boot.mkdir()
        files = {}
        for name in core.BOOTLOADER_FILES:
            (self.boot / name).write_bytes(name.encode() * 10)
            files[name] = sha(name.encode() * 10)
        (self.boot / core.BOOTLOADER_RECORD).write_text(json.dumps({"files": files}))
        keys = self.tmp / "keys"
        keys.mkdir(mode=0o700)
        self.key = keys / "signing.pem"
        priv = ec.generate_private_key(ec.SECP256R1())
        self.key.write_bytes(priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                serialization.NoEncryption()))
        os.chmod(self.key, 0o600)
        self.pub = keys / "signing.pub.pem"
        self.pub.write_bytes(priv.public_key().public_bytes(serialization.Encoding.PEM,
                                                            serialization.PublicFormat.SubjectPublicKeyInfo))
        self.st = self.tmp / "srv" / "state"
        self.config = self.write_config()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_config(self, runner="none", extra="", key=None, imgtool=None, **paths):
        p = {"workspace": self.ws, "state": self.st, "checks": self.checks, "bootloader": self.boot, **paths}
        text = "[paths]\n" + "".join(f'{k} = "{v}"\n' for k, v in p.items())
        text += f'[signing]\nkey = "{key or self.key}"\nfirst_sequence = 2\n'
        text += (f'[sandbox]\nrunner = "{runner}"\n'
                 '[roles.developer]\nclasses = ["read-only", "controlled-write", "sign"]\n'
                 '[roles.builder]\nclasses = ["read-only", "controlled-write"]\n'
                 '[roles.reviewer]\nclasses = ["read-only"]\n'
                 '[timeouts]\nconfigure = 30\nbuild = 30\ncheck = 60\nsign = 60\n'
                 f'[environment]\npath = "{self.bin}:/usr/bin:/bin"\n'
                 f'[tools]\ncmake = "{self.bin / "cmake"}"\nninja = "{self.bin / "ninja"}"\n'
                 f'python = "{sys.executable}"\nimgtool = {json.dumps(imgtool or [IMGTOOL])}\n')
        cfg = self.tmp / "config.toml"
        cfg.write_text(text + extra)
        return cfg

    def service(self, role="developer"):
        return BuildService(self.config, role)

    def audit(self):
        f = self.st / "audit.jsonl"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    def flag(self, name, text=""):
        (self.fake / name).write_text(text)

    def all_pass(self, s, verdicts=None):
        """The build check run through the server; the other checks' results written as the server publishes them,
        for the same commit (running each costs a clone, and the signing step reads only the published files)."""
        r = s.call("run_check", check="build")
        self.assertEqual(r["verdict"], "PASS", r.get("problem"))
        build = json.loads((self.st / "results" / "build.json").read_text())
        for c in core.CHECKS[1:]:
            v = (verdicts or {}).get(c, "PASS")
            (self.st / "results" / f"{c}.json").write_text(json.dumps(
                {**build, "check": c, "verdict": v, "inputs": {}, "details": {}}))
        return s

    def secrets(self):
        """What must never leave the server: the key's path and every line of its content."""
        lines = [ln for ln in self.key.read_text().splitlines() if "-----" not in ln and ln.strip()]
        return [str(self.key), str(self.key.parent), *lines]


class DenyByDefault(Env):
    def test_a_role_without_the_sign_class_cannot_sign_and_is_audited(self):
        s = self.all_pass(self.service("developer"))
        b = self.service("builder")
        with self.assertRaisesRegex(Refused, "not granted sign"):
            b.call("sign")
        self.assertEqual(self.audit()[-1]["outcome"], "refused")
        self.assertFalse(any((self.st / "signed").iterdir()))
        self.assertTrue(s)

    def test_an_unknown_role_gets_nothing(self):
        s = self.service("nobody")
        for tool, args in (("workspace_status", {}), ("read_result", {"check": "build"}), ("sign", {})):
            with self.assertRaises(Refused):
                s.call(tool, **args)

    def test_unknown_tools_extra_and_missing_arguments_are_refused_and_audited(self):
        s = self.service()
        for tool, args in (("flash", {}), ("sign", {"key": "/x"}), ("sign", {"sequence": "1"}), ("run_check", {}),
                           ("run_check", {"check": "build", "local": "1"}), ("read_log", {"kind": "build"})):
            with self.assertRaises(Refused, msg=(tool, args)):
                s.call(tool, **args)
        self.assertEqual([e["outcome"] for e in self.audit()], ["refused"] * 6)


class ClosedArguments(Env):
    def test_profiles_targets_checks_and_kinds_come_from_fixed_lists(self):
        s = self.service()
        for tool, args in (("configure", {"profile": "cross"}), ("configure", {"profile": "../x"}),
                           ("build", {"profile": "host", "target": "install"}), ("run_check", {"check": "release"}),
                           ("run_check", {"check": "build.sh --local"}),
                           ("read_log", {"kind": "x", "profile": "host"})):
            with self.assertRaises(Refused, msg=(tool, args)):
                s.call(tool, **args)


class ServerPaths(Env):
    def test_server_paths_inside_the_work_tree_are_rejected(self):
        for name in ("state", "checks", "bootloader"):
            self.write_config(**{name: self.ws / "x"})
            with self.assertRaisesRegex(ConfigError, f"paths.{name}"):
                self.service()

    def test_a_key_inside_a_mounted_folder_or_others_can_read_or_a_link_is_rejected(self):
        for folder in (self.ws, self.sample, self.boot):
            k = folder / "signing.pem"
            shutil.copy(self.key, k)
            os.chmod(k, 0o600)
            self.write_config(key=k)
            with self.assertRaisesRegex(ConfigError, "signing.key lies inside"):
                self.service()
        os.chmod(self.key, 0o644)
        self.write_config()
        with self.assertRaisesRegex(ConfigError, "readable by it alone"):
            self.service()
        os.chmod(self.key, 0o600)
        link = self.tmp / "keys" / "link.pem"
        link.symlink_to(self.key)
        self.write_config(key=link)
        with self.assertRaisesRegex(ConfigError, "a link is refused"):
            self.service()
        self.write_config(key=self.pub)
        os.chmod(self.pub, 0o600)
        with self.assertRaisesRegex(ConfigError, "not a PEM private key"):
            self.service()

    def test_no_configuration_error_names_the_key(self):
        cases = [self.tmp / "keys" / "missing.pem", self.ws / "signing.pem"]
        shutil.copy(self.key, cases[1])
        os.chmod(cases[1], 0o600)
        for k in cases:
            self.write_config(key=k)
            with self.assertRaises(ConfigError) as e:
                self.service()
            self.assertNotIn(str(k), str(e.exception))
            self.assertNotIn("keys", str(e.exception))

    def test_a_relative_key_or_path_is_rejected(self):
        self.write_config(key="keys/signing.pem")
        with self.assertRaisesRegex(ConfigError, "absolute"):
            self.service()
        self.write_config(state="srv/state")
        with self.assertRaisesRegex(ConfigError, "absolute"):
            self.service()


class Checks(Env):
    def test_fixed_arguments_on_a_clean_clone_and_never_local(self):
        s = self.service()
        r = s.call("run_check", check="unit")
        argv = (self.fake / "argv-unit").read_text().splitlines()
        self.assertEqual(argv[0::2], ["--project", "--results"])
        self.assertNotIn("--local", argv)
        self.assertEqual(r["commit"], git(self.ws, "rev-parse", "HEAD"))
        self.assertNotEqual(pathlib.Path(argv[1]), self.ws)

    def test_a_result_that_disagrees_or_is_old_is_not_published(self):
        s = self.service()
        for mode in ("lie", "stale"):
            self.flag("verdict-unit", "FAIL")
            self.flag("mode-unit", mode)
            r = s.call("run_check", check="unit")
            self.assertEqual(r["verdict"], "ERROR", mode)
            self.assertEqual(s.call("read_result", check="unit")["result"]["verdict"], "ERROR")

    def test_a_result_for_another_commit_than_head_is_not_published(self):
        """The result's commit must be the HEAD the server cloned: a result of another commit would let sign tie
        the checks to a source they did not judge."""
        s = self.service()
        self.flag("mode-unit", "othercommit")
        r = s.call("run_check", check="unit")
        self.assertEqual(r["verdict"], "ERROR")
        self.assertIn(f"the result judged {'f' * 40!r}, not HEAD {git(self.ws, 'rev-parse', 'HEAD')}", r["problem"])
        self.assertEqual(s.call("read_result", check="unit")["result"]["verdict"], "ERROR")


class Artifacts(Env):
    """An artifact is published only with a recorded SHA-256, so that a later check or sign never reads a file
    nothing vouches for, and the build check's work folder, copied whole, has a size limit."""

    def test_an_artifact_the_check_recorded_no_digest_of_is_not_published(self):
        s = self.service()
        self.assertEqual(s.call("run_check", check="build")["verdict"], "PASS")
        arts = self.st / "results" / "artifacts"
        self.assertTrue((arts / "rb1_fw.elf").exists())
        self.assertTrue((arts / "rb1_fw.spdx.json").exists())  # named by details.sbom
        for mode, gone in (("unrecorded-elf", "rb1_fw.elf"), ("unnamed-sbom", "rb1_fw.spdx.json")):
            self.flag("mode-build", mode)
            self.assertEqual(s.call("run_check", check="build")["verdict"], "PASS", mode)
            self.assertFalse((arts / gone).exists(), mode)
            self.assertTrue((arts / "rb1_fw.bin").exists())
            self.assertTrue((arts / "bootloader.bin").exists())  # the server's, with the server's digest

    def test_a_work_folder_above_the_limit_makes_the_build_an_error(self):
        self.flag("mode-build", "big-work")
        old, core.WORK_LIMIT = core.WORK_LIMIT, 1024
        try:
            r = self.service().call("run_check", check="build")
        finally:
            core.WORK_LIMIT = old
        self.assertEqual(r["verdict"], "ERROR")
        self.assertIn("work folder holds more than", r["problem"])
        self.assertFalse((self.st / "results" / "work" / "build").exists())


class BootloaderHandOver(Env):
    def test_a_passing_build_publishes_the_bootloaders_five_files_for_the_sbom_check(self):
        s = self.service()
        r = s.call("run_check", check="build")
        self.assertEqual(r["verdict"], "PASS", r.get("problem"))
        arts = self.st / "results" / "artifacts"
        for name in core.BOOTLOADER_FILES:
            self.assertEqual((arts / name).read_bytes(), (self.boot / name).read_bytes())
        self.assertEqual((arts / core.BOOTLOADER_RECORD).read_bytes(),
                         (self.boot / core.BOOTLOADER_RECORD).read_bytes())
        doc = json.loads((arts / core.BOOTLOADER_SBOM).read_text())
        self.assertEqual((doc["image"], doc["commit"]), ("bootloader", r["commit"]))
        self.assertEqual(doc["sha256"], sha((self.boot / "bootloader.bin").read_bytes()))
        # The next check runs on a copy of the published results, so checks/sbom.sh finds them.
        s.call("run_check", check="sbom")
        self.assertTrue((self.st / "results" / "artifacts" / "bootloader.bin").exists())

    def test_the_build_checks_work_folder_is_published_for_the_sbom_check_without_links(self):
        self.service().call("run_check", check="build")
        tree = self.st / "results" / "work" / "build" / "tree"
        self.assertEqual((tree / "dependencies.yaml").read_text(), "images: {}\n")
        self.assertFalse(os.path.lexists(tree / "link"))

    def test_a_bootloader_file_that_is_not_its_records_makes_the_build_an_error(self):
        (self.boot / "bootloader.map").write_bytes(b"changed")
        r = self.service().call("run_check", check="build")
        self.assertEqual(r["verdict"], "ERROR")
        self.assertIn("bootloader.map", r["problem"])
        self.assertFalse((self.st / "results" / "artifacts" / "bootloader.bin").exists())

    def test_a_failing_build_hands_nothing_over(self):
        self.flag("verdict-build", "FAIL")
        r = self.service().call("run_check", check="build")
        self.assertEqual(r["verdict"], "FAIL")
        self.assertFalse((self.st / "results" / "artifacts" / "bootloader.bin").exists())

    def test_the_sbom_generator_runs_with_the_run_read_only_and_only_its_output_writable(self):
        s = self.service()
        calls = []
        real = s.sandbox.run

        def run(cmd, log, timeout, ro=(), rw=(), **kw):
            calls.append({"cmd": [str(c) for c in cmd], "ro": list(ro), "rw": list(rw)})
            return real(cmd, log, timeout, ro=ro, rw=rw, **kw)
        s.sandbox.run = run
        s.call("run_check", check="build")
        sbom = [c for c in calls if any("make-sbom.py" in a for a in c["cmd"])]
        self.assertEqual(len(sbom), 1)
        self.assertEqual(sbom[0]["ro"], [self.st / "run"])
        self.assertEqual(sbom[0]["rw"], [self.st / "sbom-out"])


class Signing(Env):
    def test_signs_only_when_every_check_passed(self):
        s = self.all_pass(self.service())
        for c in core.CHECKS[1:]:
            for verdict in ("FAIL", "BLOCKED", "ERROR"):
                with self.subTest(check=c, verdict=verdict):
                    build = json.loads((self.st / "results" / "build.json").read_text())
                    for x in core.CHECKS[1:]:
                        (self.st / "results" / f"{x}.json").write_text(json.dumps(
                            {**build, "check": x, "verdict": verdict if x == c else "PASS"}))
                    with self.assertRaisesRegex(Refused, f"checks/{c}.sh is {verdict}, not PASS"):
                        s.call("sign")
                    self.assertFalse(any((self.st / "signed").iterdir()))
        # The build check itself, run through the server.
        for verdict in ("FAIL", "BLOCKED"):
            self.flag("verdict-build", verdict)
            s.call("run_check", check="build")
            with self.assertRaisesRegex(Refused, f"checks/build.sh is {verdict}, not PASS"):
                s.call("sign")

    def test_a_missing_check_a_local_result_or_two_commits_refuse(self):
        s = self.all_pass(self.service())
        res = self.st / "results"
        (res / "twin.json").unlink()
        with self.assertRaisesRegex(Refused, "no result of checks/twin.sh"):
            s.call("sign")
        self.all_pass(s)
        d = json.loads((res / "trace.json").read_text())
        (res / "trace.json").write_text(json.dumps({**d, "local": True}))
        with self.assertRaisesRegex(Refused, "checks/trace.sh did not judge a committed source tree"):
            s.call("sign")
        (res / "trace.json").write_text(json.dumps({**d, "commit": d["commit"] + "-dirty"}))
        with self.assertRaisesRegex(Refused, "checks/trace.sh did not judge a committed source tree"):
            s.call("sign")
        (res / "trace.json").write_text(json.dumps({**d, "commit": "f" * 40}))
        with self.assertRaisesRegex(Refused, "different commits"):
            s.call("sign")

    def test_an_image_that_is_not_the_one_the_build_check_recorded_refuses(self):
        s = self.all_pass(self.service())
        (self.st / "results" / "artifacts" / "rb1_fw.bin").write_bytes(b"swapped after the checks")
        with self.assertRaisesRegex(Refused, "checks/build.sh recorded"):
            s.call("sign")
        # A build check that recorded one image and left another is not published with it either.
        self.flag("mode-build", "forge-image")
        s.call("run_check", check="build")
        with self.assertRaisesRegex(Refused, "no controller image"):
            s.call("sign")

    def test_the_image_and_manifest_as_the_gate_reads_them(self):
        s = self.all_pass(self.service())
        r = s.call("sign")
        self.assertEqual(r["sequence"], 2)
        signed = self.st / "signed" / "2"
        payload = (signed / "rb1_fw.signed.bin").read_bytes()
        image = (self.fake / "image").read_bytes()
        self.assertEqual(len(payload), 0x40000)
        magic, _, hdr, protect, size = struct.unpack_from("<IIHHI", payload, 0)
        self.assertEqual((magic, hdr, size), (0x96F3B83D, 0x200, len(image)))
        self.assertEqual(struct.unpack_from("<I", payload, 24)[0], 2)  # the build number of 1.0.0+2
        self.assertEqual(payload[0x200:0x200 + size], image)
        sys.path.insert(0, str(SAMPLE / "bench" / "lib"))
        import manifest as mf
        m = mf.load(signed / "manifest.json", self.pub)
        self.assertEqual(m["sequence-number"], 2)
        self.assertEqual(m["build-digest"], sha(image))
        self.assertEqual(m["payload-digest"], sha(payload))
        self.assertEqual(r["manifest_sha256"], m["manifest-sha256"])
        self.assertEqual(r["commit"], git(self.ws, "rev-parse", "HEAD"))
        self.assertEqual(self.audit()[-1]["sequence"], 2)

    def test_the_sequence_number_only_increases(self):
        s = self.all_pass(self.service())
        self.assertEqual([s.call("sign")["sequence"] for _ in range(2)], [2, 3])
        (self.st / "sequence.json").write_text(json.dumps({"last": 7}))
        self.assertEqual(s.call("sign")["sequence"], 8)
        # A signing that fails uses its number up: the next one is higher, never the same.
        self.write_config(imgtool=["/bin/false"])
        failing = self.service()
        with self.assertRaisesRegex(RuntimeError, "failed on the server"):
            failing.call("sign")
        self.assertEqual(json.loads((self.st / "sequence.json").read_text())["last"], 9)
        self.assertEqual(s.call("sign")["sequence"], 10)
        self.assertFalse((self.st / "signed" / "9").exists())
        (self.st / "sequence.json").write_text("not json")
        with self.assertRaisesRegex(Refused, "sequence record is unreadable"):
            s.call("sign")

    def test_neither_the_key_nor_its_path_leaves_the_server(self):
        s = self.all_pass(self.service())
        out = [s.call("sign")]
        # An imgtool that prints its arguments and the key, then fails: the log and the error keep neither.
        leaky = self.tmp / "bin" / "leaky-imgtool"
        leaky.write_text('#!/bin/sh\necho "$@"\nfor a; do [ -f "$a" ] && cat "$a"; done\nexit 1\n')
        leaky.chmod(0o755)
        self.write_config(imgtool=[str(leaky)])
        with self.assertRaises(RuntimeError) as e:
            self.service().call("sign")
        out.append(str(e.exception))
        (self.st / "sequence.json").write_text("{bad")
        with self.assertRaises(Refused) as e:
            s.call("sign")
        out.append(str(e.exception))
        seen = json.dumps(out)
        for root, _, files in os.walk(self.st):
            for f in files:
                seen += pathlib.Path(root, f).read_bytes().decode(errors="replace")
        for secret in self.secrets():
            self.assertNotIn(secret, seen)
        self.assertIn("<signing key>", (self.st / "logs" / "sign.log").read_text())
        self.assertIn("removed", (self.st / "logs" / "sign.log").read_text())

    def test_sign_takes_no_key_image_or_sequence(self):
        self.assertEqual(core.TOOLS["sign"], (core.SIGN, ()))
        s = self.all_pass(self.service())
        dev = self.tmp / "dev.pem"
        shutil.copy(self.key, dev)
        for args in ({"key": str(dev)}, {"image": "/x"}, {"sequence": "99"}, {"version": "1.0.0+99"}):
            with self.assertRaises(Refused):
                s.call("sign", **args)
        self.assertFalse(any((self.st / "signed").iterdir()))


class Audit(Env):
    def test_started_and_finished_lines_for_every_call(self):
        s = self.service()
        s.call("read_result", check="build")
        s.call("run_check", check="build")
        self.assertEqual([(e["tool"], e["outcome"]) for e in self.audit()],
                         [("read_result", "started"), ("read_result", "ok"), ("run_check", "started"),
                          ("run_check", "ok")])
        self.assertEqual(self.audit()[-1]["verdict"], "PASS")
        self.assertEqual(self.audit()[-1]["digest"], sha((self.fake / "image").read_bytes()))


class Mounts(Env):
    def test_the_sandbox_options_and_what_a_check_mounts(self):
        s = self.service()
        sandbox = core.Sandbox({"runner": "docker"}, "/usr/bin", "label")
        argv = sandbox.argv(["true"], "n", ro=[self.sample], rw=[self.st])
        for opt in (["--network", "none"], ["--cap-drop", "ALL"], ["--security-opt", "no-new-privileges"],
                    ["--read-only"], ["--label", "rb1build.state=label"], ["--pull", "never"]):
            self.assertTrue(any(argv[i:i + len(opt)] == opt for i in range(len(argv))), opt)
        self.assertIn("rb1-build", argv)
        self.assertLess(argv.index("--pull"), argv.index("rb1-build"))  # an option of `docker run`, not of the command
        calls = []

        def run(cmd, log, timeout, ro=(), rw=(), **kw):
            calls.append({"ro": list(ro), "rw": list(rw)})
            return {"outcome": "failed", "exit_status": 1}
        s.sandbox.run = run
        s.call("configure", profile="controller")
        self.assertEqual(calls[-1], {"ro": [self.ws], "rw": [self.st / "builds" / "controller"]})
        mounted = [str(p) for c in calls for p in c["ro"] + c["rw"]]
        self.assertFalse(any(str(self.key.parent) in m for m in mounted))

    def record_checks(self, s):
        """Each check's image and read-only mounts, from the docker arguments its call would run."""
        seen, real = {}, s.sandbox.run

        def run(cmd, log, timeout, **kw):
            if pathlib.Path(str(cmd[0])).parent == self.checks:
                argv = core.Sandbox({"runner": "docker"}, "/usr/bin", "l").argv(
                    ["true"], "n", ro=kw.get("ro", ()), rw=kw.get("rw", ()), image=kw.get("image"))
                seen[pathlib.Path(str(cmd[0])).stem] = {
                    "image": argv[argv.index("sh") - 1], "ro": [str(p) for p in kw.get("ro", ())],
                    "binds": [a for a in argv if a.startswith("type=bind")]}
            return real(cmd, log, timeout, **kw)
        s.sandbox.run = run
        return seen

    def test_each_check_runs_in_its_image_and_all_eight_publish_to_one_folder(self):
        """The twin checks need MuJoCo, so they run in the twin's image with the fidelity layer, the six others in
        rb1-build, from a fixed table; all eight results in the one folder sign (and the flash gate) reads, so a set
        of eight PASS signs. With one image for every check, fidelity and twin could never pass, so nothing signs."""
        text = self.config.read_text().replace('[sandbox]\nrunner = "none"\n',
                                               '[sandbox]\nrunner = "none"\ntwin_image = "rb1-twin-x"\n')
        self.config.write_text(text)
        s = self.service()
        seen = self.record_checks(s)
        for c in core.CHECKS:
            self.assertEqual(s.call("run_check", check=c)["verdict"], "PASS", c)
        self.assertEqual({c: v["image"] for c, v in seen.items()},
                         {**{c: "rb1-build" for c in core.CHECKS[:6]}, "fidelity": "rb1-twin-x", "twin": "rb1-twin-x"})
        for c in core.CHECKS:
            published = json.loads((self.st / "results" / f"{c}.json").read_text())
            self.assertEqual((published["check"], published["verdict"]), (c, "PASS"))
        self.assertEqual(s.call("sign")["sequence"], 2)
        self.flag("verdict-twin", "BLOCKED")
        s.call("run_check", check="twin")
        with self.assertRaisesRegex(Refused, "checks/twin.sh is BLOCKED, not PASS"):
            s.call("sign")
        # The default twin image, and the table is the server's: the configuration cannot move a check.
        self.assertEqual(core.Sandbox({}, "/usr/bin", "l").images["twin_image"], "rb1-twin-fidelity")
        self.assertEqual({c: core.CHECK_SANDBOX[c][0] for c in ("fidelity", "twin")},
                         {"fidelity": "twin_image", "twin": "twin_image"})

    def test_a_check_mounts_only_the_parts_of_the_sample_it_reads_never_rehearsal(self):
        """The checks run the agents' code, and the log tail comes back to the agents, so a check gets checks/ and
        knowledge/, read-only, and of twin/ only what its code reads: none for the five build checks; the twin's text
        files but twin/data/ for trace (check_trace.py reads them for fall values and cited facts); for the twin check
        what the twin server's push tests get (PUSH_MOUNTS) and twin/fidelity/, whose fidelity.py loads the twin; all
        of twin/ and reference-project/ for the fidelity check alone, which judges the twin on twin/data/. Not the
        sample's root, so not rehearsal/ (the answer keys) and not bench/."""
        s = self.service()
        seen = self.record_checks(s)
        for c in core.CHECKS:
            s.call("run_check", check=c)
        trace = ("twin/README.md", "twin/verification-plan.md", "twin/model", "twin/harness", "twin/tests",
                 "twin/identify", "twin/fidelity", "twin/params.yaml")
        want = {**{c: () for c in ("build", "static", "unit", "size", "sbom")}, "trace": trace,
                "twin": ("twin/model", "twin/harness", "twin/identify", "reference-project/tools", "twin/fidelity"),
                "fidelity": ("twin", "reference-project")}
        self.assertEqual({c: v["ro"] for c, v in seen.items()},
                         {c: [str(self.sample / r) for r in ("checks", "knowledge", *m)] for c, m in want.items()})
        # The twin check's parts are the twin server's push tests' (mcp/twin, PUSH_MOUNTS), which mount knowledge/ too.
        spec = importlib.util.spec_from_file_location("rb1twin_core", SAMPLE / "mcp" / "twin" / "rb1twin" / "core.py")
        twin_core = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(twin_core)
        self.assertEqual(set(core.PUSH_TWIN) | {"knowledge"}, set(twin_core.PUSH_MOUNTS))
        for c, v in seen.items():
            self.assertNotIn(str(self.sample), v["ro"])
            self.assertFalse(any("rehearsal" in m or m.endswith("/bench") for m in v["ro"]), v["ro"])
            self.assertEqual(c == "fidelity", any(m.endswith("/twin") or "/twin/data" in m for m in v["ro"]), c)
            self.assertTrue(all(b.endswith(",readonly") for b in v["binds"] if "/sample/" in b), v["binds"])
        # A part the sample does not have, or has as a link, with a second name or in a linked folder, is not mounted.
        (self.sample / "twin" / "params.yaml").unlink()
        os.link(self.sample / "twin" / "data" / "pushes.csv", self.sample / "twin" / "params.yaml")
        s = self.service()
        self.assertNotIn(str(self.sample / "twin" / "params.yaml"), [str(p) for p in s.check_mounts_of("trace")])
        (self.sample / "twin" / "params.yaml").unlink()
        shutil.rmtree(self.sample / "twin" / "identify")
        (self.sample / "twin" / "tests").rename(self.tmp / "twin-tests")
        (self.sample / "twin" / "tests").symlink_to(self.tmp / "twin-tests")
        (self.sample / "reference-project").rename(self.tmp / "reference-project")
        (self.sample / "reference-project").symlink_to(self.tmp / "reference-project")
        s = self.service()
        seen = self.record_checks(s)
        for c in ("trace", "twin", "fidelity"):
            s.call("run_check", check=c)
        self.assertEqual(seen["trace"]["ro"], [str(self.sample / r) for r in (
            "checks", "knowledge", "twin/README.md", "twin/verification-plan.md", "twin/model", "twin/harness",
            "twin/fidelity")])
        self.assertEqual(seen["twin"]["ro"], [str(self.sample / r) for r in
                                              ("checks", "knowledge", "twin/model", "twin/harness", "twin/fidelity")])
        self.assertEqual(seen["fidelity"]["ro"], [str(self.sample / r) for r in ("checks", "knowledge", "twin")])
        shutil.rmtree(self.sample / "knowledge")
        with self.assertRaisesRegex(ConfigError, "has no knowledge/"):
            self.service()

    def test_read_only_mounts_are_readonly_and_the_run_folder_is_not(self):
        """`,readonly` on every read-only mount: without it the agents' code in a check could change the sample."""
        argv = core.Sandbox({"runner": "docker"}, "/usr/bin", "l").argv(["true"], "n", ro=[self.checks],
                                                                         rw=[self.tmp])
        self.assertEqual([a for a in argv if a.startswith("type=bind")],
                         [f"type=bind,source={self.checks},target={self.checks},readonly",
                          f"type=bind,source={self.tmp},target={self.tmp}"])

    def test_the_sandbox_user_is_never_root(self):
        """The containers never run as root, who could read a mounted folder whatever its modes."""
        for user in ("0", "0:0", "root", "root:root"):
            with self.assertRaisesRegex(ConfigError, "must not be root", msg=user):
                core.Sandbox({"runner": "docker", "user": user}, "/usr/bin", "l")
        argv = core.Sandbox({"runner": "docker"}, "/usr/bin", "l").argv(["true"], "n")
        self.assertEqual(argv[argv.index("--user") + 1], f"{os.getuid()}:{os.getgid()}")
        self.assertNotEqual(os.getuid(), 0, "run these tests as a user other than root")

    def test_a_mounted_folder_swapped_after_start_refuses_every_call(self):
        """check_mounts compares each mounted folder's identity with the one checked at start, so that a folder
        swapped after the server checked who can write it is never mounted."""
        s = self.service()
        for rel in ("knowledge", "checks", "twin/params.yaml", "twin/README.md", "twin/verification-plan.md",
                    "twin/model", "twin/harness", "twin/tests", "twin/identify", "twin/fidelity", "twin",
                    "reference-project", "reference-project/tools"):
            with self.subTest(rel):
                moved = self.tmp / f"moved-{rel.replace('/', '-')}"
                (self.sample / rel).rename(moved)
                (shutil.copytree if moved.is_dir() else shutil.copy2)(moved, self.sample / rel)
                with self.assertRaisesRegex(Refused, "changed since the server started"):
                    s.call("run_check", check="unit")
                (shutil.rmtree if moved.is_dir() else os.unlink)(self.sample / rel)
                moved.rename(self.sample / rel)
        (self.sample / "twin" / "params.yaml").rename(self.tmp / "params.yaml")  # a link to the same file
        (self.sample / "twin" / "params.yaml").symlink_to(self.tmp / "params.yaml")
        with self.assertRaisesRegex(Refused, "changed since the server started"):
            s.call("run_check", check="unit")
        (self.sample / "twin" / "params.yaml").unlink()
        (self.tmp / "params.yaml").rename(self.sample / "twin" / "params.yaml")
        (self.sample / "twin").rename(self.tmp / "twin")  # twin/ a link to the same folder: the same parts
        (self.sample / "twin").symlink_to(self.tmp / "twin")
        with self.assertRaisesRegex(Refused, "changed since the server started"):
            s.call("run_check", check="unit")
        (self.sample / "twin").unlink()
        (self.tmp / "twin").rename(self.sample / "twin")
        (self.sample / "reference-project").rename(self.tmp / "reference-project")  # the same for reference-project/
        (self.sample / "reference-project").symlink_to(self.tmp / "reference-project")
        with self.assertRaisesRegex(Refused, "changed since the server started"):
            s.call("run_check", check="unit")
        (self.sample / "reference-project").unlink()
        (self.tmp / "reference-project").rename(self.sample / "reference-project")
        self.assertEqual(s.call("run_check", check="unit")["verdict"], "PASS")

    def test_a_part_swapped_while_a_check_runs_makes_it_an_error(self):
        """A part swapped after check_mounts() and before `docker run` is caught when the check ends: its result is
        not published, and neither the call nor read_result returns the check's output, which could carry what was
        swapped in."""
        s = self.service()
        real = s.sandbox.run

        def run(cmd, log, timeout, **kw):
            if pathlib.Path(str(cmd[0])).parent == self.checks:  # the check itself, after the snapshot of HEAD
                (self.sample / "twin" / "harness").rename(self.tmp / "harness")
                shutil.copytree(self.tmp / "harness", self.sample / "twin" / "harness")
            return real(cmd, log, timeout, **kw)
        s.sandbox.run = run
        r = s.call("run_check", check="trace")
        self.assertEqual(r["verdict"], "ERROR")
        self.assertIn("the mounts changed during the check", r["problem"])
        self.assertEqual(json.loads((self.st / "results" / "trace.json").read_text())["verdict"], "ERROR")
        self.assertEqual(r["summary"], "")
        published = (self.st / "results" / "trace.log").read_text()  # what read_result returns once restarted
        self.assertIn("the mounts changed during the check", published)
        self.assertNotIn("trace: PASS", published)  # the stand-in check's output

    def test_a_part_swapped_while_head_is_taken_refuses_before_the_check_runs(self):
        """Taking HEAD runs two containers after the call's own check_mounts(); a part swapped meanwhile is refused
        before the check's container starts, so the check never sees it."""
        s = self.service()
        real, ran = s.sandbox.run, []

        def run(cmd, log, timeout, **kw):
            if pathlib.Path(str(cmd[0])).parent == self.checks:
                ran.append(cmd[0])
            elif "bundle" in map(str, cmd):  # the first container of the snapshot of HEAD
                (self.sample / "twin" / "harness").rename(self.tmp / "harness")
                shutil.copytree(self.tmp / "harness", self.sample / "twin" / "harness")
            return real(cmd, log, timeout, **kw)
        s.sandbox.run = run
        with self.assertRaisesRegex(Refused, "changed since the server started"):
            s.call("run_check", check="trace")
        self.assertEqual(ran, [])
        self.assertFalse((self.st / "results" / "trace.json").exists())
        self.assertEqual(self.audit()[-1]["outcome"], "refused")

    @staticmethod
    def image_here(image):
        # `docker run`, not `docker image inspect`: Docker 29's inspect did not find images by name here that run does.
        return not subprocess.run(["docker", "run", "--rm", "--pull", "never", image, "true"], capture_output=True,
                                  timeout=120).returncode

    @unittest.skipUnless(shutil.which("docker"), "needs Docker")
    def test_in_the_container_a_check_cannot_read_rehearsal(self):
        """With the server's own Sandbox.run and a check's mounts, a program in the container (the agents' code, in a
        check) cannot list rehearsal/seed-checks/, the answer keys; it can read checks/. Of twin/, a build check reads
        nothing, trace and the twin check read twin/harness/ and not twin/data/, the fidelity check all of twin/. The
        twin checks' mounts are probed in the twin's image when this host has it, else in the build image: what is
        probed is the mounts, not the checks."""
        image = os.environ.get("RB1_BUILD_IMAGE", "rb1-build")
        if not self.image_here(image):
            self.skipTest(f"needs the {image} image")
        twin_image = os.environ.get("RB1_TWIN_IMAGE", "rb1-twin-fidelity")
        twin_image = twin_image if self.image_here(twin_image) else image
        print(f"\n[probe] build checks in {image}, twin checks in {twin_image}", file=sys.stderr)
        self.config = self.write_config(runner="docker")
        s = self.service()
        probe = ("import os, sys\nfor p in sys.argv[1:]:\n    try:\n        print(p, sorted(os.listdir(p)) "
                 "if os.path.isdir(p) else open(p).read().strip())\n"
                 "    except OSError as e:\n        print(p, 'ERROR', type(e).__name__)\n")
        twin = self.sample / "twin"
        paths = [self.sample / "rehearsal" / "seed-checks", self.sample / "rehearsal", self.sample / "bench",
                 self.checks, twin / "data", twin / "data" / "pushes.csv", twin / "params.yaml",
                 twin / "harness" / "push.py", self.sample / "reference-project" / "tools", twin / "harness" / "leak",
                 twin]
        (twin / "harness" / "leak").symlink_to("../data/pushes.csv")  # a link in a mounted folder reaches nothing
        # Which paths each check can read, then what it sees of twin/.
        want = {"unit": ("00010000000", None),
                "trace": ("00010011001", ["README.md", "fidelity", "harness", "identify", "model", "params.yaml",
                                         "tests", "verification-plan.md"]),
                "twin": ("00010001101", ["fidelity", "harness", "identify", "model"]),
                "fidelity": ("00011111111", ["README.md", "data", "fidelity", "harness", "identify", "model",
                                            "params.yaml", "tests", "verification-plan.md"])}
        for check, (readable, listing) in want.items():
            with self.subTest(check):
                log = self.tmp / f"probe-{check}.log"
                r = s.sandbox.run(["python3", "-c", probe, *paths], log, 120, ro=s.check_mounts_of(check),
                                  image=twin_image if core.CHECK_SANDBOX[check][0] == "twin_image" else image)
                lines = log.read_text().splitlines()[-len(paths):]  # after the command line the log starts with
                self.assertEqual(r["outcome"], "ok", lines)
                self.assertEqual("".join("0" if ln.split(" ", 1)[1].startswith("ERROR") else "1" for ln in lines),
                                 readable, lines)
                self.assertEqual(lines[-1], f"{twin} {listing}" if listing else f"{twin} ERROR FileNotFoundError",
                                 lines)

    @unittest.skipUnless(shutil.which("docker"), "needs Docker")
    def test_an_image_not_on_this_host_is_an_error_never_pulled(self):
        """An image is never fetched by its name, which anyone could publish on a registry: a twin image this host
        has not built (as before rb1-twin-fidelity is built from twin/fidelity/Dockerfile) makes the twin checks an
        ERROR, and Docker does not try to fetch it: a name on a registry nobody serves (localhost:1) would be tried,
        and the log would say so, without `--pull never`."""
        if not self.image_here(os.environ.get("RB1_BUILD_IMAGE", "rb1-build")):
            self.skipTest("needs the rb1-build image")
        self.config = self.write_config(runner="docker")
        text = self.config.read_text().replace('[sandbox]\nrunner = "docker"\n',
                                               '[sandbox]\nrunner = "docker"\ntwin_image = "localhost:1/rb1-absent"\n')
        self.config.write_text(text)
        s = self.service()
        for check in ("fidelity", "twin"):
            with self.subTest(check):
                self.assertEqual(s.call("run_check", check=check)["verdict"], "ERROR")
                log = (self.st / "logs" / f"check-{check}.out").read_text()
                self.assertIn("No such image: localhost:1/rb1-absent", log)
                self.assertNotIn("Unable to find image", log)

    def test_the_twin_check_mounts_twin_fidelity(self):
        """checks/lib/check_twin.py loads the twin through check_fidelity.twin_environment, which imports
        twin/fidelity/fidelity.py: without twin/fidelity/ the twin check is BLOCKED ("no twin or no twin/fidelity in
        this release") whatever it is given."""
        self.assertIn("twin/fidelity", core.CHECK_SANDBOX["twin"][1])
        self.assertIn(self.sample / "twin" / "fidelity", self.service().check_mounts_of("twin"))

    def test_the_sandbox_path_finds_the_twin_images_python(self):
        """In the twin's image, MuJoCo, NumPy and PyArrow are in /opt/rb1-twin/venv (twin/tools/Dockerfile), and the
        sandbox sets its own PATH: without that folder first, the twin checks run the system python3 and are BLOCKED
        ("not the twin's environment"). The default and the example configuration both have it."""
        import tomllib
        self.config.write_text(re.sub(r'\[environment\]\npath = "[^"]*"\n', "", self.config.read_text()))
        example = tomllib.loads((HERE.parent / "config.example.toml").read_text())
        for path in (self.service().sandbox.env()["PATH"], example["environment"]["path"]):
            self.assertEqual(path.split(":")[0], "/opt/rb1-twin/venv/bin", path)

    @unittest.skipUnless(shutil.which("docker"), "needs Docker")
    def test_in_the_twin_image_the_twin_check_loads_the_twin_with_its_mounts(self):
        """The real checks/twin.sh, in the twin's image with the fidelity layer, with the server's own Sandbox.run and
        the twin check's mounts of a copy of this sample: it loads the twin (check_fidelity.twin_environment returns
        the fidelity module) and records the twin version, the one push.twin_version() gives with all of twin/ (the
        fidelity check's mounts). It is still BLOCKED, for what the run is not given (no fidelity result, no build
        to judge), not for the twin."""
        image = os.environ.get("RB1_TWIN_IMAGE", "rb1-twin-fidelity")
        if not self.image_here(image):
            self.skipTest(f"needs the {image} image")
        for rel in ("checks", "knowledge", "twin", "reference-project"):
            shutil.rmtree(self.sample / rel)
            shutil.copytree(SAMPLE / rel, self.sample / rel, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
        self.config = self.write_config(runner="docker")  # with the server's own PATH, not the tests' stand-ins
        self.config.write_text(re.sub(r'\[environment\]\npath = "[^"]*"\n', "", self.config.read_text()))
        s = self.service()
        results = self.tmp / "results"
        results.mkdir()
        r = s.sandbox.run([self.checks / "twin.sh", "--results", results], self.tmp / "twin.out", 600,
                          ro=s.check_mounts_of("twin"), rw=[results], image=image)
        out = (self.tmp / "twin.out").read_text()
        self.assertEqual(r["exit_status"], 3, out)
        twin = json.loads((results / "twin.json").read_text())
        self.assertFalse([m for m in twin["reasons"] if "twin/fidelity" in m or "not the twin's environment" in m],
                         twin["reasons"])
        self.assertRegex(twin["details"].get("twin_version", ""), r"^rb1-twin-[0-9a-f]{12}$", out)
        probe = f"import sys; sys.path.insert(0, {str(self.sample / 'twin' / 'harness')!r}); import push; " \
                "print('version', push.twin_version())"
        log = self.tmp / "version.out"
        r = s.sandbox.run(["python3", "-c", probe], log, 300, ro=s.check_mounts_of("fidelity"), image=image)
        self.assertEqual(r["outcome"], "ok", log.read_text())
        self.assertEqual(log.read_text().splitlines()[-1], f"version {twin['details']['twin_version']}")

    def test_running_without_a_sandbox_needs_the_test_switch(self):
        os.environ.pop("RB1_BUILDSERVER_UNSANDBOXED_FOR_TESTS")
        try:
            with self.assertRaisesRegex(ConfigError, "own tests only"):
                self.service()
        finally:
            os.environ["RB1_BUILDSERVER_UNSANDBOXED_FOR_TESTS"] = "1"


class CodeReads:
    """The files and folders of the sample that a check's code imports or opens by a path, found by reading its code
    (ast) from the check's entry, not by running it, so it needs no image and sees code a run does not reach.

    From the entry it follows imports, resolved on the entry's folder and on every folder a sys.path.insert() or
    append() of the reached code adds; files loaded with importlib.util.spec_from_file_location(); and of each module
    only what the reached code names: its import-time statements, then the functions, classes and module-level
    assignments named (a class with all its methods). An attribute of an object whose module it cannot tell (a local
    variable) reaches every function and method of that name. A path is an expression built from __file__ with
    pathlib (Path(), .resolve(), .parent, .parents[n], / "part", str()) or from a name bound to one, in its module or
    another; or a string that is a path in the sample ("twin/model/rb1.xml"), as the lists of files code joins to the
    sample's root. shortcut: a path built from a function's parameter is seen only where the caller builds it, and a
    folder counts as mounted when any part of it is (trace globs parts of twin/); a check that reads a folder's other
    files needs a test of its own."""

    PURE = {"Path", "PurePath", "resolve", "str", "compile", "frozenset", "set", "tuple", "list", "dict", "sorted"}

    class Module:
        def __init__(self, path):
            self.path = path
            self.top = {}         # module-level name -> its def, class or assignment, reached when named
            self.aliases = {}     # imported module name -> its file in the sample, or None (outside the sample)
            self.names_from = {}  # name of `from m import name` -> (m's file, name)

    def __init__(self, sample, entry):
        self.sample = pathlib.Path(sample).resolve()
        tops = sorted(p.name for p in self.sample.iterdir() if p.is_dir())
        self.path_string = re.compile(rf"(?:{'|'.join(map(re.escape, tops))})/[\w./-]+")
        entry = pathlib.Path(entry).resolve()
        self.search, self.modules, self.defs = [entry.parent], {}, {}
        self.reached, self.work, self.unknown, self.pending = set(), [], set(), []
        self.reads = {}  # path relative to the sample -> where the code names it
        self.load(entry, entry=True)
        while self.work:  # in order, so that a module's sys.path.insert() comes before the imports after it
            self.visit(*self.work.pop(0))

    def load(self, path, entry=False):
        path = pathlib.Path(path).resolve()
        if path in self.modules:
            return self.modules[path]
        m = self.modules[path] = self.Module(path)
        self.read(path, path)
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.defs.setdefault(node.name, []).append((m, node))
                if node.name in self.unknown:
                    self.reach(m, node)
        for stmt in tree.body:
            names = [t.id for t in getattr(stmt, "targets", [getattr(stmt, "target", None)]) if isinstance(t, ast.Name)]
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                m.top[stmt.name] = stmt
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)) and names and stmt.value is not None and all(
                    self.callee(c) in self.PURE for c in ast.walk(stmt.value) if isinstance(c, ast.Call)):
                m.top.update(dict.fromkeys(names, stmt))
            elif entry or "__main__" not in ast.dump(getattr(stmt, "test", ast.Constant(None))):
                self.reach(m, stmt)
        return m

    @staticmethod
    def callee(call):
        f = call.func
        return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None

    def reach(self, m, node):
        if (m.path, id(node)) not in self.reached:
            self.reached.add((m.path, id(node)))
            self.work.append((m, node))

    def reach_name(self, m, name):
        if name in m.top:
            self.reach(m, m.top[name])
        elif name in m.names_from and m.names_from[name][0] in self.modules:
            f, n = m.names_from[name]
            self.reach_name(self.modules[f], n)

    def read(self, path, where):
        path = pathlib.Path(path)
        if path == self.sample or self.sample in path.parents:
            self.reads.setdefault(path.relative_to(self.sample).as_posix(), str(where))

    def module_of(self, m, node):
        """The module an expression is (a module of the sample), "outside" (any other module), or None."""
        if isinstance(node, ast.Name) and node.id in m.aliases:
            f = m.aliases[node.id]
            return self.modules[f] if f else "outside"
        if isinstance(node, ast.Attribute):
            base = self.module_of(m, node.value)
            if base == "outside":
                return base
            if base and node.attr in base.aliases:
                f = base.aliases[node.attr]
                return self.modules[f] if f else "outside"
        return None

    def definition(self, m, name):
        node = m.top.get(name)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            return m, node.value
        if name in m.names_from and m.names_from[name][0] in self.modules:
            f, n = m.names_from[name]
            return self.definition(self.modules[f], n)
        return None

    def value(self, m, node, seen=()):
        """The path (pathlib.Path) or string an expression always has, or None."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            if node.id == "__file__":
                return m.path
            d = self.definition(m, node.id)
            return self.value(*d, seen + (id(d[1]),)) if d and id(d[1]) not in seen else None
        if isinstance(node, ast.Attribute):
            if node.attr == "parent":
                base = self.value(m, node.value, seen)
                return base.parent if isinstance(base, pathlib.Path) else None
            mod = self.module_of(m, node.value)
            d = self.definition(mod, node.attr) if isinstance(mod, self.Module) else None
            return self.value(*d, seen + (id(d[1]),)) if d and id(d[1]) not in seen else None
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and \
                node.value.attr == "parents" and isinstance(node.slice, ast.Constant):
            base = self.value(m, node.value.value, seen)
            return base.parents[node.slice.value] if isinstance(base, pathlib.Path) else None
        if isinstance(node, ast.Call) and self.callee(node) in ("Path", "PurePath", "str") and len(node.args) == 1:
            return self.value(m, node.args[0], seen)
        if isinstance(node, ast.Call) and self.callee(node) == "resolve" and isinstance(node.func, ast.Attribute):
            return self.value(m, node.func.value, seen)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            base = self.value(m, node.left, seen)
            if not isinstance(base, pathlib.Path):
                return None
            part = self.value(m, node.right, seen)
            return base / part if isinstance(part, str) else base  # a part it cannot tell: the folder is read
        return None

    def find(self, name):
        top = name.split(".")[0]
        for d in self.search:
            for f in (d / f"{top}.py", d / top / "__init__.py"):
                if f.is_file():
                    return f.resolve()
        return None

    def imports(self, m, node):
        """Resolves an import; True when every module of it was found or is outside the sample for good."""
        done = True
        if isinstance(node, ast.Import):
            for a in node.names:
                f = self.find(a.name)
                done &= f is not None
                m.aliases[a.asname or a.name.split(".")[0]] = f
                if f:
                    self.load(f)
        elif node.level == 0 and node.module:
            f = self.find(node.module)
            done = f is not None
            if f:
                mod = self.load(f)
                for a in node.names:
                    m.names_from[a.asname or a.name] = (f, a.name)
                    self.reach_name(mod, a.name)
        return done

    def visit(self, m, node):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            return  # a docstring
        if isinstance(node, ast.JoinedStr):
            for v in node.values:
                if isinstance(v, ast.FormattedValue):
                    self.visit(m, v)
            return
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if not self.imports(m, node):
                self.pending.append((m, node))
            return
        if isinstance(node, ast.expr) and not isinstance(getattr(node, "ctx", None), ast.Store):
            v = self.value(m, node)
            if isinstance(v, pathlib.Path):
                self.read(v, f"{m.path.name}:{node.lineno}")
                return
            if isinstance(v, str) and self.path_string.fullmatch(v):
                self.read(self.sample / v, f"{m.path.name}:{node.lineno}")
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute) and f.attr in ("insert", "append") and node.args and \
                    isinstance(f.value, ast.Attribute) and f.value.attr == "path":
                d = self.value(m, node.args[-1])
                if isinstance(d, pathlib.Path) and d not in self.search:
                    self.read(d, f"{m.path.name}:{node.lineno}")
                    self.search.append(d)
                    retry, self.pending = self.pending, []
                    for pm, pnode in retry:
                        if not self.imports(pm, pnode):
                            self.pending.append((pm, pnode))
            if self.callee(node) == "spec_from_file_location" and len(node.args) > 1:
                p = self.value(m, node.args[1])
                if isinstance(p, pathlib.Path) and p.is_file() and p.suffix == ".py":
                    self.load(p)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            self.reach_name(m, node.id)
        if isinstance(node, ast.Attribute):
            mod = self.module_of(m, node.value)
            if isinstance(mod, self.Module):
                self.reach_name(mod, node.attr)
            elif mod is None and node.attr not in self.unknown:
                self.unknown.add(node.attr)
                for dm, dnode in self.defs.get(node.attr, []):
                    self.reach(dm, dnode)
        for child in ast.iter_child_nodes(node):
            self.visit(m, child)

    @staticmethod
    def outside(reads, sample, mounts):
        """The reads that none of the mounts holds: a file outside every mount, a folder with no mounted part."""
        def held(rel):
            return any(rel == p or rel.startswith(p + "/") for p in mounts) or (pathlib.Path(sample) / rel).is_dir() \
                and (rel == "." or any(p.startswith(rel + "/") for p in mounts))
        return sorted(f"{rel} ({where})" for rel, where in reads.items() if not held(rel))


class WhatChecksRead(unittest.TestCase):
    """What a check's code reads of the sample is in its mounts (CHECK_SANDBOX): a file it imports or opens there and
    the server does not mount makes the check BLOCKED or crash on the server, though it passes on a full checkout."""

    @staticmethod
    def entry(check):
        """The Python a check runs: checks/<check>.sh execs checks/lib/check_<check>.py."""
        sh = (SAMPLE / "checks" / f"{check}.sh").read_text()
        return SAMPLE / "checks" / "lib" / re.search(r"lib/(check_\w+\.py)", sh).group(1)

    def test_every_file_a_checks_code_imports_or_opens_in_the_sample_is_mounted_for_it(self):
        found = {}
        for check in core.CHECKS:
            with self.subTest(check):
                reads = CodeReads(SAMPLE, self.entry(check)).reads
                found[check] = reads
                self.assertEqual(CodeReads.outside(reads, SAMPLE, core.CHECK_SANDBOX[check][1]), [])
        # The reader follows the twin check into the twin, so it is not passing for having read nothing.
        for rel in ("checks/lib/check_fidelity.py", "twin/fidelity/fidelity.py", "twin/harness/push.py",
                    "twin/harness/plant.py", "twin/harness/fil.py", "twin/identify/friction.py",
                    "knowledge/tests/push-tests.yaml", "reference-project/tools/make-calibration.py"):
            self.assertIn(rel, found["twin"])
        self.assertIn("twin/fidelity/fidelity.py", found["fidelity"])
        self.assertIn("checks/limits.json", found["build"])
        # And a check that starts to import or open a file the server does not mount is found.
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="rb1build-reads-", dir=os.environ.get("RB1_TEST_TMP")))
        self.addCleanup(shutil.rmtree, tmp, True)
        files = {
            "checks/lib/common.py": "import pathlib\n"
                                    "SAMPLE_DIR = pathlib.Path(__file__).resolve().parent.parent.parent\n",
            "checks/lib/check_x.py": "import common as c\nfrom helper import judge\n\n\ndef body():\n"
                                     "    return judge(c.SAMPLE_DIR / 'knowledge' / 'facts.yaml')\n",
            "checks/lib/helper.py": "import sys\nimport common\nNOTES = common.SAMPLE_DIR / 'bench' / 'notes.md'\n"
                                    "LISTED = ['twin/data/pushes.csv']\n\n\ndef judge(p):\n"
                                    "    sys.path.insert(0, str(common.SAMPLE_DIR / 'rehearsal'))\n"
                                    "    import keys\n    return keys.KEY, LISTED\n\n\ndef unused():\n"
                                    "    return NOTES.read_text()\n",
            "rehearsal/keys.py": "KEY = 1\n", "bench/notes.md": "", "knowledge/facts.yaml": "",
            "twin/data/pushes.csv": ""}
        for rel, text in files.items():
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp / rel).write_text(text)
        reads = CodeReads(tmp, tmp / "checks" / "lib" / "check_x.py").reads
        outside = [r.split(" ")[0] for r in CodeReads.outside(reads, tmp, ("checks", "knowledge"))]
        self.assertEqual(outside, ["rehearsal", "rehearsal/keys.py", "twin/data/pushes.csv"])
        self.assertNotIn("bench/notes.md", reads)  # named only in a function no check code calls
        self.assertEqual(CodeReads.outside(reads, tmp, ("checks", "knowledge", "rehearsal", "twin/data")), [])

    def test_every_part_of_twin_is_mounted_for_trace_or_deliberately_not(self):
        """check_trace.py reads the fall values of every .md, .py, .xml and .yaml file under twin/; a part of twin/
        that the trace check does not mount would hide a wrong value there on the server, though a full checkout
        finds it. So each top-level entry of twin/ is mounted for trace, or here with the reason it is not."""
        not_mounted = {
            "data": "the recorded pushes and drives: only the fidelity check, which judges the twin on them, gets them",
            "tools": "the twin image's Dockerfile and requirements.txt, no file trace reads",
        }
        trace = core.CHECK_SANDBOX["trace"][1]
        tree = ast.parse((SAMPLE / "checks" / "lib" / "check_trace.py").read_text())
        suffixes = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                        and [getattr(t, "id", None) for t in n.targets] == ["TWIN_TEXT"])
        for entry in sorted((SAMPLE / "twin").iterdir()):
            with self.subTest(entry.name):
                self.assertNotEqual(f"twin/{entry.name}" in trace, entry.name in not_mounted)
        self.assertEqual([p for p in (SAMPLE / "twin" / "tools").rglob("*") if p.suffix in suffixes], [])


class McpLayer(Env):
    def setUp(self):
        super().setUp()
        try:
            from mcp import Client  # noqa: F401
            from rb1build.server import make_server  # noqa: F401
        except ImportError:
            self.skipTest("MCP SDK not installed")

    def run_client(self, coro_fn, role="developer"):
        import asyncio
        from mcp import Client
        from rb1build.server import make_server
        server = make_server(self.service(role))

        async def go():
            async with Client(server) as client:
                return await coro_fn(client)
        return asyncio.run(go())

    def test_exactly_the_documented_tools_and_sign_takes_no_arguments(self):
        async def f(c):
            return {t.name: t.input_schema.get("properties", {}) for t in (await c.list_tools()).tools}
        tools = self.run_client(f)
        self.assertEqual(sorted(tools), sorted(core.TOOLS))
        self.assertEqual(tools["sign"], {})

    def test_a_sign_call_with_a_key_is_refused_before_the_sdk_and_audited(self):
        async def f(c):
            try:
                r = await c.call_tool("sign", {"key": "/tmp/dev.pem"})
                return r.is_error
            except Exception:  # noqa: BLE001
                return True
        self.assertTrue(self.run_client(f))
        self.assertEqual([(e["tool"], e["outcome"]) for e in self.audit()], [("sign", "refused")])


if __name__ == "__main__":
    unittest.main(verbosity=1)
