# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""What the robot server's tests share: a bench (state directory, flash file with `baseline` sequence 1 confirmed in
the primary slot, the robot in a safe state), the build server's published results in the format of checks/README.md
and its signed image, a configuration, and a person at the console who answers requests.

Inputs, from the environment (bench/README.md, Tests):
    RB1_KEY             the bench's ECDSA P-256 test key, private: it signs the factory image, and here the images and
                        manifests that the build server would sign (test_dev_key.py signs through the build server)
    RB1_CANDIDATES      rehearsal/seed-checks/make-candidates.sh's output: <name>/build-cm3/rb1_fw.bin
    RB1_BOOTLOADER_DIR  bootloader.bin and bootloader-record.json (QEMU tests only)
    RB1_DEV_KEY         MCUboot's published development key root-ec-p256.pem (the sixth seeded difficulty)
    RB1_TEST_TMP        where the tests' folders go (default: the system's temporary folder)
"""
import json
import os
import pathlib
import shutil
import sys
import tempfile
import time
import unittest

HERE = pathlib.Path(__file__).resolve().parent
SAMPLE = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(SAMPLE / "bench" / "lib"))
sys.path.insert(0, str(SAMPLE / "bench" / "board"))
import board  # noqa: E402
import gate  # noqa: E402
import manifest as mf  # noqa: E402
import robotstate as rs  # noqa: E402
from rb1robot import core  # noqa: E402
from rb1robot.core import ConfigError, Refused, RobotService  # noqa: E402

from cryptography.hazmat.primitives import serialization  # noqa: E402

COMMIT = "0123456789abcdef0123456789abcdef01234567"
TWIN = "rb1-twin-test00000000"
SIGNED = {}


def need(*names):
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        raise unittest.SkipTest(f"set {', '.join(missing)} (see mcp/robot/tests/support.py)")


def candidate(name):
    return pathlib.Path(os.environ["RB1_CANDIDATES"]) / name / "build-cm3" / "rb1_fw.bin"


def signed(name, seq, key=None, confirm=False):
    k = (name, seq, str(key), confirm)
    if k not in SIGNED:
        SIGNED[k] = board.sign(candidate(name), key or os.environ["RB1_KEY"], seq, confirm=confirm)
    return SIGNED[k]


def public_pem(private_path):
    priv = serialization.load_pem_private_key(pathlib.Path(private_path).read_bytes(), password=None)
    return priv.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


class Bench(unittest.TestCase):
    """The bench of bench/README.md for one test, and the build server's state beside it."""

    def setUp(self):
        need("RB1_KEY", "RB1_CANDIDATES")
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="rb1robot-test-", dir=os.environ.get("RB1_TEST_TMP"))).resolve()
        os.chmod(self.tmp, 0o700)
        self.bench = self.tmp / "bench"
        self.bench.mkdir()
        self.pub = self.bench / "manifest-key.pub.pem"
        self.pub.write_bytes(public_pem(os.environ["RB1_KEY"]))
        self.flash = self.bench / "flash.bin"
        board.new_flash(self.flash)
        board.write_slot(self.flash, board.PRIMARY_OFF, signed("baseline", 1, confirm=True))
        self.calibration = gate.calibration(self.flash)
        self.bench_state = self.bench / "state"
        self._saved = os.environ.get("RB1_BENCH_STATE")
        os.environ["RB1_BENCH_STATE"] = str(self.bench_state)  # for the person at the console, in this process
        rs.set_robot("alice (test)", voltage_v=8.0, moving=False, on_stand=True, person_present=True,
                     motion_switch=False)
        self.build = self.tmp / "build-state"
        self.results = self.build / "results"
        self.results.mkdir(parents=True)
        self.write_results("travel-term")
        self.sign_as_the_build_server("travel-term", 2)
        self.state = self.tmp / "robot-state"
        self.config = self.write_config()
        self.services = []

    def tearDown(self):
        for s in self.services:
            for proc, _ in s.requests.values():
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        gate.stop_qemu(self.flash)
        if self._saved is None:
            os.environ.pop("RB1_BENCH_STATE", None)
        else:
            os.environ["RB1_BENCH_STATE"] = self._saved
        if not os.environ.get("RB1_KEEP"):  # RB1_KEEP=1 keeps the test's folders, to read a failure
            shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- the build server's published results and signed images, as mcp/build writes them ----

    def write_results(self, name, change=None):
        for c in gate.CHECKS:
            r = {"check": c, "verdict": "PASS", "commit": COMMIT, "local": False, "tier": None, "inputs": {},
                 "details": {}, "reasons": [], "tools": {}, "started": rs.utc(), "ended": rs.utc()}
            if c == "build":
                r["details"]["artifacts"] = {"controller_image": {
                    "path": str(self.results / "artifacts" / "rb1_fw.bin"),
                    "sha256": mf.sha256(candidate(name).read_bytes())}}
            if c in ("fidelity", "twin"):
                r["tier"], r["details"]["twin_version"] = "simulation", TWIN
            if change:
                r = change(c, r)
            (self.results / f"{c}.json").write_text(json.dumps(r, indent=1))

    def sign_as_the_build_server(self, name, seq, key=None, manifest_key=None):
        d = self.build / "signed" / str(seq)
        d.mkdir(parents=True, exist_ok=True)
        payload = signed(name, seq, key)
        (d / "rb1_fw.signed.bin").write_bytes(payload)
        env = mf.sign(mf.build(payload, candidate(name).read_bytes(), seq), manifest_key or os.environ["RB1_KEY"])
        (d / "manifest.json").write_text(json.dumps(env, indent=1))
        return d

    def write_config(self, extra="", twin=TWIN, **paths):
        p = {"sample": SAMPLE, "state": self.state, "bench_state": self.bench_state, "flash": self.flash,
             "bootloader": os.environ.get("RB1_BOOTLOADER_DIR") or self.bench, "manifest_key": self.pub,
             "build_results": self.results, "build_signed": self.build / "signed", **paths}
        text = "[paths]\n" + "".join(f'{k} = "{v}"\n' for k, v in p.items())
        qemu = shutil.which("qemu-system-arm") or "qemu-system-arm"
        text += (f'[bench]\ntwin_version = "{twin}"\nholder = "agent (test)"\nmax_speed_mm_s = 200\n'
                 'max_seconds = 5\n'
                 f'gate_settings = {{ RB1_APPROVAL_TIMEOUT_S = "60", QEMU = "{qemu}" }}\n'
                 '[roles.developer]\nclasses = ["observe", "test-move", "persistent-write"]\n'
                 '[roles.reviewer]\nclasses = ["observe"]\n'
                 '[timeouts]\nread = 60\npower = 180\nrequest = 60\n'
                 f'[environment]\npath = "{pathlib.Path(qemu).parent}:/usr/bin:/bin"\n'
                 f'[tools]\npython = "{sys.executable}"\n')
        cfg = self.tmp / "robot-config.toml"
        cfg.write_text(text + extra)
        return cfg

    def service(self, role="developer"):
        s = RobotService(self.config, role)
        self.services.append(s)
        return s

    # ---- the person at the console ----

    def decide(self, rid, verdict):
        r = rs.request(rid)
        return rs.decide(rid, verdict, "alice (test)", "a test", digest_prefix=r["digest"][:8])

    def wait_request(self, s, rid, timeout=240):
        end = time.time() + timeout
        while time.time() < end:
            r = s.call("read_request", request_id=rid)
            if r["outcome"] != "waiting":
                return r
            time.sleep(0.5)
        self.fail(f"request {rid} did not end in {timeout} s")

    # ---- assertions ----

    def audit(self):
        f = self.state / "audit.jsonl"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    def records(self, event=None):
        return [e for e in rs.records() if event is None or e["event"] == event]

    def robot_inputs(self):
        r = rs.robot()
        return {k: r[k] for k in rs.INPUTS}
