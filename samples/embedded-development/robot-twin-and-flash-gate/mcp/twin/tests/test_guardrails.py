#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Tests of the twin server's guardrails:

    python3 tests/test_guardrails.py

Most run the server logic without a container (`sandbox.runner = "none"`, allowed only for these tests), on a sample
with a stand-in push.py; what each call mounts is checked on the docker arguments. `InTheContainer`
runs the real twin (`twin/harness/push.py`, MuJoCo) in its container `rb1-twin` on the real sample and probes what a
run can see; it needs Docker with that image and RB1_CANDIDATES (rehearsal/seed-checks/make-candidates.sh's output),
and is skipped without them. The MCP-layer test needs the MCP SDK.
"""
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
SAMPLE = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
os.environ["RB1_TWINSERVER_UNSANDBOXED_FOR_TESTS"] = "1"
from rb1twin import core  # noqa: E402
from rb1twin.core import ConfigError, Refused, TwinService  # noqa: E402

COMMIT = "0123456789abcdef0123456789abcdef01234567"
# A stand-in push.py: records its arguments, refuses a library that is not its record's (as fil.py does), and writes
# the output files of the real one with $FAKE/verdict (default PASS).
FAKE_PUSH = """#!{python}
import hashlib, json, pathlib, sys
fake = pathlib.Path("{fake}")
(fake / "argv-push").write_text("\\n".join(sys.argv[1:]))
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
rec = json.loads(pathlib.Path(a["--record"]).read_text())
want = [v for k, v in rec["sha256"].items() if k.endswith(pathlib.Path(a["--lib"]).name)]
if [hashlib.sha256(pathlib.Path(a["--lib"]).read_bytes()).hexdigest()] != want:
    print("REFUSED: digest", file=sys.stderr)
    sys.exit(3)
v = (fake / "verdict").read_text().strip() if (fake / "verdict").exists() else "PASS"
out = pathlib.Path(a["--out"])
rows = [{{"test": "PT-01", "direction": "front", "impulse_n_s": 0.1, "seed": s, "passed": v == "PASS",
         "acs": {{"AC-1": True}}, "twin_version": "rb1-twin-fake00000000"}} for s in (1, 2)]
(out / "results.jsonl").write_text("".join(json.dumps(r) + "\\n" for r in rows))
(out / "verdicts.txt").write_text("twin rb1-twin-fake00000000\\n" + "".join(
    f"PT-01 front 0.100 N*s seed {{r['seed']}}: {{'PASS' if r['passed'] else 'FAIL AC-5'}} (x)\\n" for r in rows))
(out / "trace-fields.json").write_text(json.dumps({{"fields": [{{"name": "t_s"}}]}}))
(out / "PT-01-seed01.csv").write_text("t_s\\n0.005\\n")
(out / "elsewhere.txt").write_text("not a trace")
sys.exit({{"PASS": 0, "FAIL": 1}}[v])
"""
def sha(blob):
    return hashlib.sha256(blob).hexdigest()


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="rb1twin-test-", dir=os.environ.get("RB1_TEST_TMP"))).resolve()
        os.chmod(self.tmp, 0o700)
        self.fake = self.tmp / "fake"
        self.fake.mkdir()
        self.sample = self.tmp / "sample"
        for rel in (*core.PUSH_MOUNTS, "checks", "twin/data/recorded-pushes", "rehearsal/reference-model"):
            (self.sample / rel).mkdir(parents=True, exist_ok=True)
        (self.sample / "twin" / "harness" / "push.py").write_text(FAKE_PUSH.format(python=sys.executable,
                                                                                  fake=self.fake))
        self.results = self.tmp / "build" / "results"
        (self.results / "artifacts").mkdir(parents=True)
        self.lib = b"\x7fELF a twin library"
        self.publish_build()
        self.st = self.tmp / "state"
        self.config = self.write_config()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def publish_build(self, lib=None, **change):
        lib = self.lib if lib is None else lib
        (self.results / "artifacts" / "librb1_fil.so").write_bytes(lib)
        build = {"check": "build", "verdict": "PASS", "commit": COMMIT, "local": False, "details": {"artifacts": {
            "twin_library": {"path": str(self.results / "artifacts" / "librb1_fil.so"), "sha256": sha(self.lib)}}}}
        build.update(change)
        (self.results / "build.json").write_text(json.dumps(build))

    def write_config(self, runner="none", extra="", sample=None, results=None, rated="0.45"):
        text = (f'[paths]\nsample = "{sample or self.sample}"\nstate = "{self.st}"\n'
                f'build_results = "{results or self.results}"\n'
                f'[twin]\nrated_n_s = {rated}\n[sandbox]\nrunner = "{runner}"\n'
                '[roles.developer]\nclasses = ["read-only", "controlled-write"]\n'
                '[roles.reviewer]\nclasses = ["read-only"]\n'
                f'[timeouts]\npush = 600\n[tools]\npython = "{sys.executable}"\n')
        cfg = self.tmp / "config.toml"
        cfg.write_text(text + extra)
        return cfg

    def service(self, role="developer"):
        return TwinService(self.config, role)

    def audit(self):
        f = self.st / "audit.jsonl"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    def recording(self, s):
        calls = []
        real = s.sandbox.run

        def run(cmd, log, timeout, ro=(), rw=(), workdir=None, extra=()):
            calls.append({"cmd": [str(c) for c in cmd], "ro": [str(p) for p in ro], "rw": [str(p) for p in rw]})
            return real(cmd, log, timeout, ro=ro, rw=rw, workdir=workdir, extra=extra)
        s.sandbox.run = run
        return calls


class NoTestFileSeedOrPath(Env):
    def test_no_tool_takes_a_test_file_a_seed_list_an_impulse_or_a_path(self):
        self.assertEqual({k: v[1] for k, v in core.TOOLS.items()},
                         {"run_push_tests": (), "read_push_results": (), "read_trace": ("point", "seed")})
        s = self.service()
        for args in ({"tests": "/tmp/easy.yaml"}, {"seeds": "1"}, {"rated": "0.01"}, {"lib": "/x"},
                     {"points": "PT-01"}):
            with self.assertRaises(Refused, msg=args):
                s.call("run_push_tests", **args)
        self.assertFalse((self.fake / "argv-push").exists())

    def test_push_py_runs_the_frozen_tests_with_every_seed_at_the_configured_impulse(self):
        r = self.service().call("run_push_tests")
        argv = (self.fake / "argv-push").read_text().splitlines()
        self.assertEqual(argv[0::2], ["--lib", "--record", "--rated", "--out"])
        self.assertEqual(argv[5], "0.45")
        for opt in ("--tests", "--seeds", "--points", "--no-traces"):
            self.assertNotIn(opt, argv)
        self.assertEqual((r["verdict"], r["twin_version"], r["tests"], r["passed"], r["tier"]),
                         ("PASS", "rb1-twin-fake00000000", 2, 2, "simulation"))

    def test_the_rated_impulse_must_be_set_in_the_configuration(self):
        for bad in ("0", "-1", '"0.45"', "true"):
            self.write_config(rated=bad)
            with self.assertRaisesRegex(ConfigError, "rated_n_s"):
                self.service()


class TheRecordedBuild(Env):
    def test_the_library_is_the_one_checks_build_sh_recorded(self):
        s = self.service()
        self.publish_build(lib=b"another library")
        with self.assertRaisesRegex(Refused, "not the twin library checks/build.sh recorded"):
            s.call("run_push_tests")
        self.assertFalse((self.fake / "argv-push").exists())
        for change, why in (({"verdict": "FAIL"}, "not PASS"), ({"local": True}, "not PASS"),
                            ({"commit": COMMIT + "-dirty"}, "not PASS"), ({"details": {}}, "no twin library")):
            self.publish_build(**change)
            with self.assertRaisesRegex(Refused, why, msg=change):
                s.call("run_push_tests")
        (self.results / "build.json").unlink()
        with self.assertRaisesRegex(Refused, "no result of checks/build.sh"):
            s.call("run_push_tests")

    def test_the_build_record_push_py_checks_again_has_the_recorded_digest(self):
        s = self.service()
        calls = self.recording(s)
        s.call("run_push_tests")
        record = pathlib.Path(calls[0]["cmd"][calls[0]["cmd"].index("--record") + 1])
        self.assertFalse(record.exists(), "the run folder is cleared after the run")
        # The record as it was written: the server's, from build.json.
        argv = (self.fake / "argv-push").read_text().splitlines()
        self.assertEqual(argv[1].split("/")[-1], "librb1_fil.so")


class WhatARunCanSee(Env):
    def test_every_file_the_twin_version_hashes_is_mounted_for_the_push_tests(self):
        """twin/harness/push.py hashes TWIN_FILES and INPUT_FILES into the twin version and reads each one; a file not
        under a push mount makes every run an ERROR in the container (twin/identify/friction.py, added by #74)."""
        import ast
        tree = ast.parse((SAMPLE / "twin" / "harness" / "push.py").read_text())
        consts = {t.id: n.value for n in tree.body if isinstance(n, ast.Assign) for t in n.targets
                  if isinstance(t, ast.Name)}
        files = []
        for name in ("TWIN_FILES", "INPUT_FILES"):
            for e in consts[name].elts:
                files.append(e.value if isinstance(e, ast.Constant) else consts[e.id].value)
        self.assertIn("twin/identify/friction.py", files)
        # The build server's twin check mounts the same parts (PUSH_TWIN): mcp/build/tests/test_guardrails.py
        # test_a_check_mounts_only_the_parts_of_the_sample_it_reads_never_rehearsal holds PUSH_TWIN plus knowledge/
        # equal to PUSH_MOUNTS, so this test covers it too.
        for rel in files:
            self.assertTrue(any(rel == m or rel.startswith(m + "/") for m in core.PUSH_MOUNTS), rel)

    def test_the_push_tests_mount_neither_the_recorded_pushes_nor_rehearsal(self):
        s = self.service()
        calls = self.recording(s)
        s.call("run_push_tests")
        mounted = calls[0]["ro"] + calls[0]["rw"]
        self.assertEqual(calls[0]["ro"][:len(core.PUSH_MOUNTS)], [str(self.sample / r) for r in core.PUSH_MOUNTS])
        for m in mounted:
            self.assertFalse(m == str(self.sample) or m == str(self.sample / "twin"), m)
            self.assertFalse(m.startswith(str(self.sample / "twin" / "data")), m)
            self.assertFalse(m.startswith(str(self.sample / "rehearsal")), m)
        self.assertEqual(calls[0]["rw"], [str(self.st / "run" / "out")])

    def test_the_docker_arguments_carry_only_those_mounts(self):
        s = self.service()
        argv = core.Sandbox({"runner": "docker"}, "/usr/bin", "label").argv(
            ["true"], "n", ro=s.mounts(core.PUSH_MOUNTS))
        binds = [a for a in argv if a.startswith("type=bind")]
        self.assertEqual(len(binds), len(core.PUSH_MOUNTS))
        self.assertTrue(all(b.endswith(",readonly") for b in binds))
        self.assertFalse(any("rehearsal" in b or "twin/data" in b for b in binds))
        for opt in (["--network", "none"], ["--read-only"], ["--cap-drop", "ALL"], ["--pull", "never"]):
            self.assertTrue(any(argv[i:i + len(opt)] == opt for i in range(len(argv))), opt)
        self.assertIn("rb1-twin", argv)

    def test_a_trace_is_read_only_for_a_point_and_seed_of_the_published_run(self):
        s = self.service()
        s.call("run_push_tests")
        self.assertEqual(s.call("read_trace", point="PT-01", seed="1")["trace_csv"], "t_s\n0.005\n")
        for point, seed in (("PT-01", "3"), ("../../twin/data/recorded-pushes/x", "1"), ("PT-01", "1/../2"),
                            ("PT-99", "1")):
            with self.assertRaises(Refused, msg=(point, seed)):
                s.call("read_trace", point=point, seed=seed)
        self.assertFalse((self.st / "results" / "push" / "elsewhere.txt").exists())

    def test_a_point_the_run_named_is_still_read_by_the_trace_pattern_only(self):
        """results.jsonl is written in the container, where the agents' library runs, so a point it
        names is checked against the trace file-name pattern too."""
        s = self.service()
        s.call("run_push_tests")
        push = self.st / "results" / "push"
        (push / "results.jsonl").write_text(json.dumps({"test": "../../audit", "seed": 1}) + "\n")
        (self.st / "audit-seed01.csv").write_text("the server's own file\n")
        with self.assertRaisesRegex(Refused, "no trace of that test point and seed"):
            s.call("read_trace", point="../../audit", seed="1")

    def test_a_malformed_trace_fields_file_is_a_refusal(self):
        """A trace-fields.json that is not JSON is refused, as the agents' library may write it, not an error."""
        s = self.service()
        s.call("run_push_tests")
        (self.st / "results" / "push" / "trace-fields.json").write_text("{not json")
        with self.assertRaisesRegex(Refused, "trace-fields.json is not JSON"):
            s.call("read_trace", point="PT-01", seed="1")
        self.assertEqual(self.audit()[-1]["outcome"], "refused")


class NothingTheGateAccepts(Env):
    """The twin server writes nothing the flash gate would take as check results: its runs explore with any
    library."""

    def test_the_gate_refuses_every_folder_the_server_writes(self):
        sys.path.insert(0, str(SAMPLE / "bench" / "lib"))
        import gate
        self.assertEqual(sorted(core.TOOLS), ["read_push_results", "read_trace", "run_push_tests"])
        r = self.service().call("run_push_tests")
        self.assertEqual(r["verdict"], "PASS")
        folders = [pathlib.Path(d) for d, _, _ in os.walk(self.st)]
        self.assertIn(self.st / "results" / "push", folders)
        for d in folders:
            problems, _ = gate.check_results(d, sha(self.lib), r["twin_version"])
            self.assertTrue(problems, d)
            self.assertIn("no result of checks/build.sh", problems, d)
        names = {f for _, _, files in os.walk(self.st) for f in files}
        self.assertFalse(names & {f"{c}.json" for c in gate.CHECKS}, names)


class DenyByDefault(Env):
    def test_a_read_only_role_cannot_run_the_twin(self):
        s = self.service("reviewer")
        with self.assertRaisesRegex(Refused, "not granted"):
            s.call("run_push_tests")
        s.call("read_push_results")
        self.assertEqual([e["outcome"] for e in self.audit()], ["refused", "started", "ok"])

    def test_the_audit_names_the_twin_version_and_the_library(self):
        self.service().call("run_push_tests")
        last = self.audit()[-1]
        self.assertEqual((last["verdict"], last["twin_version"], last["twin_library_sha256"], last["commit"]),
                         ("PASS", "rb1-twin-fake00000000", sha(self.lib), COMMIT))


def docker_image(name):
    try:
        # `docker run`, not `docker image inspect`: Docker 29's inspect did not find images by name that run does.
        return subprocess.run(["docker", "run", "--rm", "--pull", "never", name, "true"], capture_output=True,
                              timeout=120).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class InTheContainer(Env):
    """The real twin in its container, on the real sample."""

    def setUp(self):
        if not os.environ.get("RB1_CANDIDATES") or not docker_image("rb1-twin"):
            self.skipTest("needs Docker with the rb1-twin image and RB1_CANDIDATES")
        super().setUp()
        self.candidate = pathlib.Path(os.environ["RB1_CANDIDATES"]) / "travel-term"
        self.lib = (self.candidate / "build-host" / "librb1_fil.so").read_bytes()
        self.publish_build()
        self.config = self.write_config(runner="docker", sample=SAMPLE,
                                        extra='[environment]\npath = "/opt/rb1-twin/venv/bin:/usr/bin:/bin"\n')
        self.config.write_text(self.config.read_text().replace(f'python = "{sys.executable}"', 'python = "python3"'))

    def test_a_run_sees_neither_the_recorded_pushes_nor_rehearsal(self):
        s = self.service()
        probe = ("import os, sys; print({p: os.path.exists(p) for p in sys.argv[1:]})")
        paths = [SAMPLE / "rehearsal", SAMPLE / "twin" / "data", SAMPLE / "twin" / "harness" / "push.py",
                 SAMPLE / "knowledge" / "tests" / "push-tests.yaml", s.state,
                 SAMPLE / "twin" / "identify" / "friction.py"]  # hashed into the twin version (#74)
        log = self.tmp / "probe.log"
        r = s.sandbox.run(["python3", "-c", probe, *paths], log, 120, ro=s.mounts(core.PUSH_MOUNTS))
        self.assertEqual(r["outcome"], "ok", log.read_text())
        seen = eval(log.read_text().splitlines()[-1])  # noqa: S307 - our own probe's dict of paths and booleans
        self.assertEqual([seen[str(p)] for p in paths], [False, False, True, True, False, True])

    def test_the_frozen_push_tests_run_on_the_recorded_library(self):
        r = self.service().call("run_push_tests")
        self.assertIn(r["verdict"], ("PASS", "FAIL"), r["log_tail"])
        self.assertRegex(r["twin_version"], r"^rb1-twin-[0-9a-f]{12}$")
        self.assertEqual(r["twin_library_sha256"], sha(self.lib))
        self.assertEqual(r["tests"], 120)  # 6 points x 20 seeds of knowledge/tests/push-tests.yaml
        print(f"\n    travel-term in the twin: {r['verdict']} {r['passed']}/{r['tests']}, {r['twin_version']}")


class McpLayer(Env):
    def setUp(self):
        super().setUp()
        try:
            from mcp import Client  # noqa: F401
        except ImportError:
            self.skipTest("MCP SDK not installed")

    def test_exactly_the_documented_tools_without_arguments_for_the_runs(self):
        import asyncio
        from mcp import Client
        from rb1twin.server import make_server

        async def go():
            async with Client(make_server(self.service())) as c:
                return {t.name: t.input_schema.get("properties", {}) for t in (await c.list_tools()).tools}
        tools = asyncio.run(go())
        self.assertEqual(sorted(tools), sorted(core.TOOLS))
        self.assertEqual(tools["run_push_tests"], {})


if __name__ == "__main__":
    unittest.main(verbosity=1)
