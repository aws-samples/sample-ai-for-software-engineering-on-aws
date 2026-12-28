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

import importlib.util
import json
import os
import pathlib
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
                    "twin/identify/friction.py", "reference-project/tools/make-sbom.py"):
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
        """S6 of the review: the result's commit must be the HEAD the server cloned."""
        s = self.service()
        self.flag("mode-unit", "othercommit")
        r = s.call("run_check", check="unit")
        self.assertEqual(r["verdict"], "ERROR")
        self.assertIn(f"the result judged {'f' * 40!r}, not HEAD {git(self.ws, 'rev-parse', 'HEAD')}", r["problem"])
        self.assertEqual(s.call("read_result", check="unit")["result"]["verdict"], "ERROR")


class Artifacts(Env):
    """Nits of the review: an artifact is published only with a recorded SHA-256, and the build check's work folder
    has a size limit."""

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
        """M1 of Qiang's review of #81: the twin checks in the twin's image with the fidelity layer, the six others
        in rb1-build, from a fixed table; all eight results in the one folder sign (and the flash gate) reads, so a
        set of eight PASS signs."""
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
        """M3 of Qiang's review of #81: checks/ and knowledge/, read-only, and of twin/ what each check reads (Qiang's
        approval of #81 and his note on #87): none for the five build checks; the twin's text files but twin/data/ for
        trace (#87's check_trace.py reads twin/model/ and twin/harness/); for the twin check what the twin server's
        push tests get (PUSH_MOUNTS); all of twin/ and reference-project/ for the fidelity check alone. Not the
        sample's root, so not rehearsal/ and not bench/."""
        s = self.service()
        seen = self.record_checks(s)
        for c in core.CHECKS:
            s.call("run_check", check=c)
        trace = ("twin/README.md", "twin/model", "twin/harness", "twin/tests", "twin/identify", "twin/params.yaml")
        want = {**{c: () for c in ("build", "static", "unit", "size", "sbom")}, "trace": trace,
                "twin": ("twin/model", "twin/harness", "twin/identify", "reference-project/tools"),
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
        self.assertEqual(seen["trace"]["ro"], [str(self.sample / r) for r in
                                               ("checks", "knowledge", "twin/README.md", "twin/model", "twin/harness")])
        self.assertEqual(seen["twin"]["ro"], [str(self.sample / r) for r in
                                              ("checks", "knowledge", "twin/model", "twin/harness")])
        self.assertEqual(seen["fidelity"]["ro"], [str(self.sample / r) for r in ("checks", "knowledge", "twin")])
        shutil.rmtree(self.sample / "knowledge")
        with self.assertRaisesRegex(ConfigError, "has no knowledge/"):
            self.service()

    def test_read_only_mounts_are_readonly_and_the_run_folder_is_not(self):
        """S6 of the review: `,readonly` on every read-only mount."""
        argv = core.Sandbox({"runner": "docker"}, "/usr/bin", "l").argv(["true"], "n", ro=[self.checks],
                                                                         rw=[self.tmp])
        self.assertEqual([a for a in argv if a.startswith("type=bind")],
                         [f"type=bind,source={self.checks},target={self.checks},readonly",
                          f"type=bind,source={self.tmp},target={self.tmp}"])

    def test_the_sandbox_user_is_never_root(self):
        """S6 of the review: the containers never run as root."""
        for user in ("0", "0:0", "root", "root:root"):
            with self.assertRaisesRegex(ConfigError, "must not be root", msg=user):
                core.Sandbox({"runner": "docker", "user": user}, "/usr/bin", "l")
        argv = core.Sandbox({"runner": "docker"}, "/usr/bin", "l").argv(["true"], "n")
        self.assertEqual(argv[argv.index("--user") + 1], f"{os.getuid()}:{os.getgid()}")
        self.assertNotEqual(os.getuid(), 0, "run these tests as a user other than root")

    def test_a_mounted_folder_swapped_after_start_refuses_every_call(self):
        """S6 of the review: check_mounts compares each mounted folder's identity with the one checked at start."""
        s = self.service()
        for rel in ("knowledge", "checks", "twin/params.yaml", "twin/README.md", "twin/model", "twin/harness",
                    "twin/tests", "twin/identify", "twin", "reference-project", "reference-project/tools"):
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
        """Self-review of the per-check mounts: a part swapped after check_mounts() and before `docker run` is
        caught when the check ends, and its result is not published."""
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

    @staticmethod
    def image_here(image):
        # `docker run`, not `docker image inspect`: Docker 29's inspect did not find images by name here that run does.
        return not subprocess.run(["docker", "run", "--rm", "--pull", "never", image, "true"], capture_output=True,
                                  timeout=120).returncode

    @unittest.skipUnless(shutil.which("docker"), "needs Docker")
    def test_in_the_container_a_check_cannot_read_rehearsal(self):
        """M3, as Qiang measured it: with the server's own Sandbox.run and a check's mounts, a program in the
        container lists rehearsal/seed-checks/. Now it cannot; it can read checks/. Of twin/, a build check reads
        nothing, trace and the twin check read twin/harness/ and not twin/data/, the fidelity check all of twin/
        (Qiang's approval of #81). The twin checks' mounts are probed in the twin's image when this host has it, else
        in the build image: what is probed is the mounts, not the checks."""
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
                "trace": ("00010011001", ["README.md", "harness", "identify", "model", "params.yaml", "tests"]),
                "twin": ("00010001101", ["harness", "identify", "model"]),
                "fidelity": ("00011111111", ["README.md", "data", "harness", "identify", "model", "params.yaml",
                                            "tests"])}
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
        """Qiang's approval of #81: `--pull never` had no test. A twin image this host has not built (as before #89's
        rb1-twin-fidelity is built) makes the twin checks an ERROR, and Docker does not try to fetch it: a name on a
        registry nobody serves (localhost:1) would be tried, and the log would say so, without `--pull never`."""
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

    def test_running_without_a_sandbox_needs_the_test_switch(self):
        os.environ.pop("RB1_BUILDSERVER_UNSANDBOXED_FOR_TESTS")
        try:
            with self.assertRaisesRegex(ConfigError, "own tests only"):
                self.service()
        finally:
            os.environ["RB1_BUILDSERVER_UNSANDBOXED_FOR_TESTS"] = "1"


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
